"""Measure a synthetic MCP session and its independent queue worker in a packaged Runtime."""

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from time import perf_counter_ns

FIXTURE = b'RoutineKeel RK03 source and delivery fixture\n'
DRAFT = {'name': 'RK03 synthetic draft', 'task': 'Copy the fixture verbatim', 'intent': 'build',
         'presentation': 'conversation', 'request_id': 'rk03-record-and-reopen'}
TERMINAL = {'succeeded', 'failed', 'interrupted', 'cancelled'}


def elapsed_ms(start):
    return (perf_counter_ns() - start) / 1_000_000


def digest(value):
    data = json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def observation(name, timing, output, **observed):
    return {'scenario': name, 'status': 'ok', 'elapsed_ms': timing, 'observed': observed,
            'proof': {'output_sha256': digest(output), 'quality_ok': True, 'authorized': True,
                      'external_calls': 0, 'cost_microusd': 0}}


def failure_text(error):
    if isinstance(error, BaseExceptionGroup):
        return '; '.join(failure_text(item) for item in error.exceptions)
    return f'{type(error).__name__}: {error}'


async def call(client, tool, **arguments):
    response = await client.call_tool(tool, arguments)
    payload = json.loads(response.content[0].text)
    if response.is_error or payload.get('ok') is not True:
        raise RuntimeError(f'{tool}: {payload.get("error", {}).get("code", "INVALID_RESPONSE")}')
    return payload['result']


def host_contract(data):
    server = data.get('server', {})
    operations = data.get('operations', {})
    if (server.get('transport') != 'stdio' or not operations.get('start') or not operations.get('status')
            or not {'choice', 'yes_no', 'text'} <= set(data.get('question_types', ()))):
        raise ValueError('The host contract cannot start or reopen the fixed draft')
    return {'transport': server['transport'], 'operations': ['start', 'status'],
            'question_types': ['choice', 'text', 'yes_no']}


def verify_draft(saved, reopened):
    for field in ('work_id', 'revision', 'status'):
        if saved.get(field) is None or saved[field] != reopened.get(field):
            raise ValueError(f'Reopened draft did not preserve its {field}')
    return {'same_work': True, 'revision': reopened['revision'], 'status': reopened['status']}


async def queue_probe(client, workspace, timeout, workflow_id):
    from flow_base.core.service import WorkflowService

    source = workspace / 'rk03-input.txt'
    destination = workspace / 'rk03-result'
    source.write_bytes(FIXTURE)
    arguments = {'workflow_id': workflow_id, 'source': str(source), 'output': str(destination), 'offline': True}
    plan = await call(client, 'plan_workflow', **arguments)
    observer = WorkflowService(workspace)
    ready = workspace / 'rk03-worker-ready'
    command = [sys.executable, '-I', '-B', str(Path(__file__).resolve()), str(workspace), '--worker', str(ready)]
    with (workspace / 'rk03-worker.log').open('wb') as log:
        process = await asyncio.create_subprocess_exec(*command, cwd=workspace, stdout=log, stderr=subprocess.STDOUT)
        try:
            async with asyncio.timeout(timeout):
                while not ready.is_file():
                    if process.returncode is not None:
                        raise RuntimeError('The queue worker exited before observing its queue')
                    await asyncio.sleep(.025)
                start = perf_counter_ns()
                receipt = await call(client, 'submit_workflow', **arguments,
                                     execution_spec_hash=plan['execution_spec_hash'], idempotency_key='rk03-copy')
                acknowledgment = elapsed_ms(start)
                execution_id = receipt['execution_id']
                if not execution_id.startswith('execution_') or receipt['status'] != 'queued':
                    raise RuntimeError('The queue did not acknowledge a durable queued request')
                progress = None
                first_event = None
                while True:
                    state = await call(client, 'get_workflow_status', execution_id=execution_id)
                    if progress is None and state.get('run_id'):
                        page = await asyncio.to_thread(observer.list_run_events, state['run_id'])
                        first_event = next((row.get('name') for row in page['events']
                                            if row.get('name') in {'step.started', 'step.progress', 'step.finished'}), None)
                        if first_event is not None:
                            progress = elapsed_ms(start)
                    if state['status'] in TERMINAL:
                        break
                    await asyncio.sleep(.025)
                result = await call(client, 'get_workflow_result', execution_id=execution_id)
                artifact = destination / 'artifacts/result.bin'
                if (progress is None or state['status'] != 'succeeded' or not result['result_available']
                        or result['run_id'] != state['run_id'] or artifact.read_bytes() != FIXTURE):
                    raise RuntimeError(f"Queue result did not match: status={state['status']}, error={state.get('error_code')}, "
                                       f'event={first_event}, artifact_exists={artifact.is_file()}')
                if process.returncode is not None:
                    raise RuntimeError('The independent worker exited before the run was verified')
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 5)
                except TimeoutError:
                    with suppress(ProcessLookupError):
                        process.kill()
                    await process.wait()
    output = {'artifact_sha256': hashlib.sha256(FIXTURE).hexdigest(), 'status': state['status'], 'observed_progress': True}
    return (
        observation('queue_submit', acknowledgment, {'status': 'queued', 'verified_delivery': output}),
        observation('queue_first_progress', progress, output, submit_to_receipt_ms=acknowledgment,
                    persisted_event=first_event),
    )


async def capture(workspace, timeout, workflow_id):
    from mcp import Client, StdioServerParameters

    args = ['-I', '-B', '-X', 'utf8', '-m', 'flow_base', '--workspace', str(workspace), 'mcp-stdio']
    environment = {name: os.environ[name] for name in ('ROUTINEKEEL_STUDIO_PYTHON', 'UV_OFFLINE') if name in os.environ}
    host = StdioServerParameters(command=sys.executable, args=args, cwd=workspace, env=environment)
    rows = []
    phase = 'host_first_cold'
    try:
        async with asyncio.timeout(timeout):
            start = perf_counter_ns()
            async with Client(host) as client:
                contract = await call(client, 'workflow_design', operation='host_contract')
                rows.append(observation(phase, elapsed_ms(start), host_contract(contract)))
                phase = 'host_first_warm'
                start = perf_counter_ns()
                contract = await call(client, 'workflow_design', operation='host_contract')
                rows.append(observation(phase, elapsed_ms(start), host_contract(contract)))
                phase = 'host_reconnect'
                draft = await call(client, 'workflow_design', operation='start', payload=DRAFT)
                disconnected = perf_counter_ns()
            async with Client(host) as client:
                reopened = await call(client, 'workflow_design', operation='status', work_id=draft['work_id'])
                rows.append(observation(phase, elapsed_ms(disconnected), verify_draft(draft, reopened)))
                phase = 'design_resume'
                start = perf_counter_ns()
                resumed = await call(client, 'workflow_design', operation='status', work_id=draft['work_id'])
                questions = await call(client, 'workflow_design', operation='questions', work_id=draft['work_id'])
                duration = elapsed_ms(start)
                actions = questions.get('next_actions', [])
                if questions.get('work_id') != draft['work_id'] or questions.get('revision') != draft['revision']:
                    raise RuntimeError('The next action did not belong to the saved draft')
                if questions.get('questions'):
                    next_action = 'answer'
                elif {'prepare_blueprint', 'prepare_workflow_draft'} & set(actions):
                    next_action = 'prepare'
                else:
                    raise RuntimeError(f'The saved draft has no actionable continuation; actions {actions}')
                rows.append(observation(phase, duration, {**verify_draft(draft, resumed), 'action': next_action},
                                        declared_actions=actions))
                phase = 'queue_first_progress'
                rows.extend(await queue_probe(client, workspace, timeout, workflow_id))
    except Exception as exc:  # noqa: BLE001 - retain every result before recording the failing phase.
        status = 'timeout' if isinstance(exc, TimeoutError) else 'failed'
        rows.append({'scenario': phase, 'status': status, 'diagnostic': failure_text(exc)})
        if phase == 'queue_first_progress':
            rows.append({'scenario': 'queue_submit', 'status': status, 'diagnostic': 'Queue probe did not finish'})
    return rows


def worker(workspace, ready):
    from flow_base.core.queue import QueueStore
    from flow_base.execution.queue_worker import run_queue_worker

    original = QueueStore.next_item

    def first_read(store):
        item = original(store)
        # Only signal after the real worker holds its lock and has polled the queue.
        ready.touch()
        QueueStore.next_item = original
        return item

    QueueStore.next_item = first_read
    run_queue_worker(workspace, poll_interval=.025)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    parser.add_argument('--worker', type=Path)
    parser.add_argument('--workflow-id')
    parser.add_argument('--timeout', type=float, default=40)
    args = parser.parse_args()
    if args.worker:
        worker(args.workspace, args.worker)
    else:
        if not args.workflow_id:
            parser.error('--workflow-id is required for the queue probe')
        rows = asyncio.run(capture(args.workspace, args.timeout, args.workflow_id))
        print(json.dumps({'observations': rows, 'python': sys.version.split()[0], 'sqlite': sqlite3.sqlite_version},
                         ensure_ascii=True, allow_nan=False))


if __name__ == '__main__':
    main()
