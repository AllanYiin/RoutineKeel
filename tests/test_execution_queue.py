"""Durable execution ID precedes Run ID and survives independent worker restart."""
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from queue import Empty, Queue
from threading import Barrier, Thread

import pytest
from flow_base.core.queue import QueueStore, queue_claim_receipt
from flow_base.core.service import WorkflowService
from flow_base.core.types import StartRequest, SubmitRequest
from flow_base.execution.queue_worker import run_queue_worker
from flow_base.runtime import FlowError, Runtime


def test_submit_idempotency_then_independent_worker_completes(workspace):
    source = workspace / 'input.txt'
    source.write_text('queued result', encoding='utf-8')
    service = WorkflowService(workspace)
    request = SubmitRequest(task='fixture_copy', source=source, output=workspace / 'result',
                            idempotency_key='queue-fixture')
    submitted = service.submit_workflow(request)
    assert submitted.status == 'queued' and submitted.execution_id.startswith('execution_')
    assert submitted.run_id is None
    replay = service.submit_workflow(request)
    assert replay.execution_id == submitted.execution_id
    assert replay.receipt_id == submitted.receipt_id and replay.receipt_id.startswith('receipt_')
    queued = service.get_workflow_status(submitted.execution_id)
    assert queued['status'] == 'queued' and '等待 Worker' in queued['display_text']
    with pytest.raises(FlowError) as mismatch:
        service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
            output=workspace / 'different', idempotency_key='queue-fixture'))
    assert mismatch.value.code == 'IDEMPOTENCY_CONFLICT'
    processed = run_queue_worker(workspace, once=True, poll_interval=0.1)
    assert processed['processed'] == 1
    status = WorkflowService(workspace).get_workflow_status(submitted.execution_id)
    assert status['status'] == 'succeeded' and status['run_id'].startswith('run_')
    result = service.get_workflow_result(submitted.execution_id)
    assert result['result_available'] and result['run_id'] == status['run_id']
    assert any(item['path'] == 'artifacts/result.bin' for item in result['artifacts'])
    assert (workspace / 'result/artifacts/result.bin').read_text(encoding='utf-8') == 'queued result'
    evidence = service.inspect_efficiency(status['run_id'])['queue_observation']
    assert evidence['execution_id'] == submitted.execution_id and evidence['queue_wait_ms'] >= 0
    assert evidence['idempotent_run_link'] and evidence['queue_status'] == evidence['run_status'] == 'succeeded'
    assert evidence['recovery_events'] == [] and 'worker_token' not in evidence


def terminate_at_queue_boundary(tmp_path, home, operation, boundary, inputs):
    script = """
import json
import os
import sys
import time
from pathlib import Path
from flow_base.core import queue
from flow_base.runtime import Runtime

home, operation, boundary, body = sys.argv[1:]
def pause(evidence):
    print(json.dumps({'pid': os.getpid(), **evidence}), flush=True)
    time.sleep(30)

append = queue.append_receipt
def before_return(db, **receipt):
    receipt_id = append(db, **receipt)
    if boundary == 'before_commit' and receipt['status'] == 'committed':
        pause({**receipt['evidence'], 'receipt_id': receipt_id})
    return receipt_id

queue.append_receipt = before_return
store = queue.QueueStore(Runtime(Path(home)))
inputs = json.loads(body)
if operation == 'submit':
    row = store.submit(**inputs)
    pause({'execution_id': row['execution_id'], 'receipt_id': row['receipt_id']})
else:
    receipt_id = store.mark_running(**inputs)
    pause({'execution_id': inputs['execution_id'], 'run_id': inputs['run_id'], 'receipt_id': receipt_id})
"""
    # The Windows virtualenv redirector can start another process. Use the
    # interpreter itself so the PID we terminate is the SQLite writer.
    command = [sys._base_executable, '-B', '-c', script, str(home), operation, boundary, json.dumps(inputs)]
    environment = {**os.environ, 'PYTHONPATH': os.pathsep.join(filter(None, sys.path))}
    process = subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    evidence = Queue(maxsize=1)
    reader = Thread(target=lambda: evidence.put(process.stdout.readline()), daemon=True)
    reader.start()
    try:
        try:
            line = evidence.get(timeout=25)
        except Empty:
            pytest.fail('Submission process did not reach the durable boundary')
        if not line:
            pytest.fail(process.communicate(timeout=5)[1])
        first = json.loads(line)
        assert first['pid'] == process.pid and process.poll() is None
    finally:
        if process.poll() is None:
            process.kill()
        reader.join(timeout=5)
        process.communicate(timeout=5)
    assert process.returncode != 0
    (tmp_path / 'boundary.json').write_text(json.dumps(first, indent=2) + '\n', encoding='utf-8')
    return first, process.returncode


@pytest.mark.parametrize('boundary', ['before_commit', 'after_commit'])
def test_submission_receipts_survive_process_death_without_duplicate_enqueue(tmp_path, boundary):
    home = tmp_path / 'state'
    inputs = {'workflow_id': 'fixture', 'flow_id': 'flow_fixture', 'source': 'source', 'output': 'output',
              'overrides': {}, 'offline': True, 'spec_hash': 'fixture_hash', 'idempotency_key': 'same_request'}
    first, returncode = terminate_at_queue_boundary(tmp_path, home, 'submit', boundary, inputs)

    runtime = Runtime(home)
    with closing(runtime.connect()) as db:
        assert db.execute('SELECT count(*) FROM execution_queue').fetchone()[0] == int(boundary == 'after_commit')
        assert db.execute('SELECT count(*) FROM handoff_receipts').fetchone()[0] == (2 if boundary == 'after_commit' else 0)

    replayed = QueueStore(runtime).submit(**inputs)
    repeated = QueueStore(Runtime(home)).submit(**inputs)
    assert replayed['execution_id'] == repeated['execution_id']
    assert replayed['receipt_id'] == repeated['receipt_id']
    if boundary == 'after_commit':
        assert repeated['execution_id'] == first['execution_id'] and repeated['receipt_id'] == first['receipt_id']
    with pytest.raises(FlowError) as changed:
        QueueStore(runtime).submit(**{**inputs, 'flow_id': 'different_formal_flow'})
    assert changed.value.code == 'IDEMPOTENCY_CONFLICT'
    with closing(runtime.connect()) as db:
        assert db.execute('SELECT count(*) FROM execution_queue').fetchone()[0] == 1
        rows = {row['status']: row for row in db.execute('SELECT * FROM handoff_receipts')}
        assert set(rows) == {'intent', 'committed'}
        assert rows['intent']['input_sha256'] == rows['committed']['input_sha256']
        assert json.loads(rows['committed']['parent_receipt_ids_json']) == [rows['intent']['receipt_id']]
        assert json.loads(rows['committed']['evidence_json'])['execution_id'] == repeated['execution_id']
    (tmp_path / 'replay.json').write_text(json.dumps({
        'boundary': boundary, 'first': first, 'returncode': returncode,
        'first_replay': {key: replayed[key] for key in ('execution_id', 'receipt_id')},
        'second_replay': {key: repeated[key] for key in ('execution_id', 'receipt_id')},
        'enqueue_count': 1, 'committed_receipts': 1, 'conflict_code': changed.value.code,
    }, indent=2) + '\n', encoding='utf-8')


@pytest.mark.parametrize('boundary', ['before_commit', 'after_commit'])
def test_run_link_receipt_survives_process_death_with_original_run(tmp_path, boundary):
    home = tmp_path / 'state'
    runtime = Runtime(home)
    flow_id = runtime.register_flow('fixture', '1.0.0', 'fixture', 'Fixture')
    store = QueueStore(runtime)
    submitted = store.submit(workflow_id='fixture', flow_id=flow_id, source='source', output=tmp_path / 'out',
                             overrides={}, offline=True, spec_hash='fixture_hash', idempotency_key='original')
    execution_id = submitted['execution_id']
    assert store.claim(execution_id, 'worker')
    run_id = runtime.start_run(flow_id, 'source', tmp_path / 'out', idempotency_key='execution:' + execution_id)
    inputs = {'execution_id': execution_id, 'token': 'worker', 'run_id': run_id}
    first, returncode = terminate_at_queue_boundary(tmp_path, home, 'run_link', boundary, inputs)
    assert first['run_id'] == run_id

    recovered = QueueStore(Runtime(home))
    assert recovered.get(execution_id)['run_id'] == (run_id if boundary == 'after_commit' else None)
    receipt_id = recovered.mark_running(**inputs)
    assert QueueStore(Runtime(home)).mark_running(**inputs) == receipt_id
    if boundary == 'after_commit':
        assert receipt_id == first['receipt_id']
    with closing(Runtime(home).connect()) as db:
        assert db.execute('SELECT count(*) FROM runs').fetchone()[0] == 1
        rows = {row['status']: row for row in db.execute("SELECT * FROM handoff_receipts WHERE stage='queue.run_link'")}
        assert set(rows) == {'intent', 'committed'} and rows['committed']['receipt_id'] == receipt_id
        reserve = db.execute("SELECT receipt_id FROM handoff_receipts WHERE stage='run.reserve' AND status='committed'").fetchone()
        claim = queue_claim_receipt(db, execution_id, 'worker')
        assert json.loads(rows['intent']['parent_receipt_ids_json']) == [reserve['receipt_id'], claim['receipt_id']]
    (tmp_path / 'replay.json').write_text(json.dumps({
        'boundary': boundary, 'first': first, 'returncode': returncode, 'execution_id': execution_id,
        'run_id': run_id, 'receipt_id': receipt_id, 'run_count': 1, 'committed_receipts': 1,
    }, indent=2) + '\n', encoding='utf-8')


def test_two_clients_share_one_committed_submission_receipt(tmp_path):
    home = tmp_path / 'state'
    Runtime(home).initialize()
    barrier = Barrier(2, timeout=10)

    def submit():
        client = QueueStore(Runtime(home))
        barrier.wait()
        return client.submit(workflow_id='fixture', flow_id='flow_fixture', source='source', output='output',
                             overrides={}, offline=True, spec_hash='fixture_hash', idempotency_key='shared_request')

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(submit) for _ in range(2)]
        first, second = (request.result(timeout=15) for request in requests)
    assert first['execution_id'] == second['execution_id']
    assert first['receipt_id'] == second['receipt_id']
    with closing(Runtime(home).connect()) as db:
        assert db.execute('SELECT count(*) FROM execution_queue').fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM handoff_receipts WHERE status='committed'").fetchone()[0] == 1


def test_worker_claim_replay_and_requeue_keep_distinct_receipts(tmp_path):
    runtime = Runtime(tmp_path / 'state')
    store = QueueStore(runtime)
    execution_id = store.submit(workflow_id='fixture', flow_id='flow_fixture', source='source', output='output',
                                overrides={}, offline=True, spec_hash='spec')['execution_id']
    first = store.claim(execution_id, 'same-worker')['receipt_id']
    assert store.claim(execution_id, 'same-worker')['receipt_id'] == first
    store.requeue(execution_id, 'same-worker')
    second = store.claim(execution_id, 'same-worker')['receipt_id']
    assert first != second
    with closing(runtime.connect()) as db:
        successor = db.execute("SELECT parent_receipt_ids_json FROM handoff_receipts "
                               "WHERE stage='queue.claim' AND status='superseded'").fetchone()
        assert json.loads(successor[0]) == [first]


def test_queued_cancel_has_no_run_and_reclaim_dispatch_after_worker_crash(workspace):
    source = workspace / 'input.txt'
    source.write_text('second', encoding='utf-8')
    service = WorkflowService(workspace)
    first = service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
        output=workspace / 'cancelled')).execution_id
    cancelled = service.cancel_workflow(first)
    assert cancelled['status'] == 'cancelled' and cancelled['confirmed_stopped']
    assert cancelled['run_id'] is None
    second = service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
        output=workspace / 'reclaimed')).execution_id
    store = QueueStore(service.workspace.runtime)
    assert store.claim(second, 'crashed-worker')
    assert service.get_workflow_status(second)['status'] == 'dispatching'
    assert run_queue_worker(workspace, once=True, poll_interval=0.1)['processed'] == 1
    assert service.get_workflow_status(second)['status'] == 'succeeded'
    assert service.get_workflow_status(first)['status'] == 'cancelled'


def test_worker_reconnects_run_reserved_before_queue_link_is_saved(workspace):
    source = workspace / 'input.txt'
    source.write_text('reserved before crash', encoding='utf-8')
    output = workspace / 'result'
    service = WorkflowService(workspace)
    submitted = service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
                                                       output=output, offline=True))
    store = QueueStore(service.workspace.runtime)
    assert store.claim(submitted.execution_id, 'crashed-before-link')
    reserved = service.start_workflow(StartRequest(task='fixture_copy', source=source,
        output=output, offline=True, expected_spec_hash=submitted.execution_spec_hash,
        idempotency_key='execution:' + submitted.execution_id))
    assert store.get(submitted.execution_id)['run_id'] is None
    assert run_queue_worker(workspace, once=True, poll_interval=0.1)['processed'] == 1
    status = service.get_workflow_status(submitted.execution_id)
    assert status['status'] == 'succeeded' and status['run_id'] == reserved.run_id
    assert len([row for row in service.history() if row['run_id'] == reserved.run_id]) == 1
    worker_token = store.get(submitted.execution_id)['worker_token']
    link_receipt = store.mark_running(submitted.execution_id, worker_token, reserved.run_id)
    with closing(service.workspace.runtime.connect()) as database:
        links = {row['status']: row for row in database.execute(
            "SELECT * FROM handoff_receipts WHERE stage='queue.run_link' AND operation_key=?", (submitted.execution_id,))}
        assert set(links) == {'intent', 'committed'}
        assert links['committed']['receipt_id'] == link_receipt
        assert json.loads(links['committed']['evidence_json'])['run_id'] == reserved.run_id
        reserve = database.execute("SELECT receipt_id FROM handoff_receipts WHERE stage='run.reserve' AND status='committed'").fetchone()
        claim = queue_claim_receipt(database, submitted.execution_id, worker_token)
        assert json.loads(links['intent']['parent_receipt_ids_json']) == [reserve['receipt_id'], claim['receipt_id']]
        assert json.loads(links['committed']['parent_receipt_ids_json']) == [links['intent']['receipt_id']]
    with pytest.raises(FlowError) as changed:
        store.mark_running(submitted.execution_id, worker_token, 'run_' + 'e' * 32)
    assert changed.value.code == 'STATE_CONFLICT'
    efficiency = service.inspect_efficiency(reserved.run_id)
    observed = efficiency['queue_observation']
    assert observed['idempotent_run_link'] is True and len(observed['recovery_events']) == 1
    assert next(row for row in efficiency['assessment']['findings'] if row['rule_id'] == 'SCHED-08')['verdict'] == 'pass'


def test_cancel_during_dispatch_never_creates_run(workspace):
    source = workspace / 'input.txt'
    source.write_text('cancel during dispatch', encoding='utf-8')
    service = WorkflowService(workspace)
    submitted = service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
                                                       output=workspace / 'result'))
    store = QueueStore(service.workspace.runtime)
    assert store.claim(submitted.execution_id, 'crashed-worker')
    requested = service.cancel_workflow(submitted.execution_id)
    assert requested['status'] == 'cancel_requested' and not requested['confirmed_stopped']
    assert run_queue_worker(workspace, once=True, poll_interval=0.1)['processed'] == 1
    stopped = service.get_workflow_status(submitted.execution_id)
    assert stopped['status'] == 'cancelled' and stopped['run_id'] is None
    assert not service.history()


def test_two_independent_workers_never_duplicate_a_queued_run(workspace):
    source = workspace / 'input.txt'
    source.write_text('one writer', encoding='utf-8')
    service = WorkflowService(workspace)
    execution_id = service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
        output=workspace / 'result')).execution_id
    command = [sys.executable, '-m', 'flow_base', '--workspace', str(workspace),
               'queue-worker', '--idle-timeout', '2', '--poll-interval', '0.1']
    workers = [subprocess.Popen(command, stdin=subprocess.DEVNULL,
               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    queue = QueueStore(service.workspace.runtime)
    try:
        # Once one worker owns the run, both workers must complete the race and exit
        # within the original deadline. Interpreter startup precedes ownership.
        startup_deadline = time.monotonic() + 40
        while queue.get(execution_id)['run_id'] is None:
            assert any(worker.poll() is None for worker in workers), 'Neither worker claimed the run'
            assert time.monotonic() < startup_deadline, 'Worker startup did not produce a run ID'
            time.sleep(0.1)
        outputs = [worker.communicate(timeout=20) for worker in workers]
    finally:
        for worker in workers:
            if worker.poll() is None:
                worker.terminate()
                worker.communicate(timeout=5)
    assert sorted(worker.returncode for worker in workers) == [0, 2], outputs
    status = service.get_workflow_status(execution_id)
    assert status['status'] == 'succeeded'
    assert sum(row['run_id'] == status['run_id'] for row in service.history()) == 1


def test_input_changed_while_queued_fails_without_creating_run(workspace):
    source = workspace / 'input.txt'
    source.write_text('planned version', encoding='utf-8')
    service = WorkflowService(workspace)
    execution_id = service.submit_workflow(SubmitRequest(task='fixture_copy', source=source,
        output=workspace / 'result')).execution_id
    source.write_text('changed after submit', encoding='utf-8')
    assert run_queue_worker(workspace, once=True, poll_interval=0.1)['processed'] == 1
    status = service.get_workflow_status(execution_id)
    assert status['status'] == 'failed' and status['run_id'] is None
    assert status['error_code'] == 'RUN_SPEC_MISMATCH'
    assert not service.history()
    assert not (workspace / 'result').exists()
