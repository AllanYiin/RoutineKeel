"""SQLite backed execution requests, independent of MCP connection lifetime."""
from __future__ import annotations

import json
import re
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime

from ..runtime import FlowError, canonical, digest
from ..storage.handoff_receipts import append_receipt, committed_receipt
from ..storage.handoff_receipts import receipt as read_receipt

EXECUTION_ID = re.compile(r'^execution_[a-f0-9]{32}$')
TERMINAL = frozenset({'succeeded', 'failed', 'interrupted', 'cancelled'})
RECEIPT_ISSUER = 'runtime'
SUBMISSION_STAGE = 'queue.submit'
CLAIM_STAGE = 'queue.claim'
RUN_LINK_STAGE = 'queue.run_link'


def queue_claim_receipt(db, execution_id, token):
    if not token:
        return None
    prefix = digest([execution_id, token])
    return db.execute(
        "SELECT receipt_id,operation_key,input_sha256,evidence_json FROM handoff_receipts "
        "WHERE issuer=? AND stage=? AND status='committed' "
        "AND operation_key>=? AND operation_key<? ORDER BY rowid DESC LIMIT 1",
        (RECEIPT_ISSUER, CLAIM_STAGE, prefix + ':', prefix + ';'),
    ).fetchone()


def submission_receipt(db, queued):
    operation_key = digest(queued['idempotency_key']) if queued['idempotency_key'] is not None else queued['execution_id']
    return read_receipt(db, issuer=RECEIPT_ISSUER, stage=SUBMISSION_STAGE, operation_key=operation_key, status='committed')


_REQUEST_FIELDS = ('workflow_id', 'flow_id', 'source', 'output', 'overrides_json', 'offline', 'execution_spec_hash')


def _submission_scope(parent, queued):
    if parent is None:
        if (queued['idempotency_key'] or '').startswith('workflow-tool:'):
            raise FlowError('DELIVERY_INVALID', '原始工作流工具提交收據不存在。')
        return None, None
    try:
        evidence = json.loads(parent['evidence_json'])
        scope = {key: evidence[key] for key in ('conversation_case', 'workflow_tool') if key in evidence}
        request = {field: queued[field] for field in _REQUEST_FIELDS}
        if evidence.get('execution_id') != queued['execution_id'] or parent['input_sha256'] != digest({**request, **scope}):
            raise ValueError('receipt scope')
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        raise FlowError('DELIVERY_INVALID', '待執行工作與原始提交收據不符。') from exc
    return scope.get('conversation_case'), scope.get('workflow_tool')


def _supersede_claim(db, execution_id, token, reason):
    prior = queue_claim_receipt(db, execution_id, token)
    if prior is not None:
        append_receipt(db, issuer=RECEIPT_ISSUER, stage=CLAIM_STAGE, operation_key=prior['operation_key'],
                       input_sha256=prior['input_sha256'], status='superseded', parent_receipt_ids=[prior['receipt_id']],
                       evidence={**json.loads(prior['evidence_json']), 'reason': reason})


def utc_now():
    return datetime.now(UTC).isoformat()


class QueueStore:
    def __init__(self, runtime):
        self.runtime = runtime

    def submit(self, *, workflow_id, flow_id, source, output, overrides,
               offline, spec_hash, idempotency_key=None, conversation_case=None, workflow_tool=None):
        self.runtime.initialize()
        inputs = {'workflow_id': workflow_id, 'flow_id': flow_id, 'source': str(source), 'output': str(output),
                  'overrides_json': canonical(overrides), 'offline': int(offline), 'execution_spec_hash': spec_hash}
        scope = {
            **({'conversation_case': conversation_case} if conversation_case is not None else {}),
            **({'workflow_tool': workflow_tool} if workflow_tool is not None else {}),
        }
        input_sha256 = digest({**inputs, **scope})
        operation_key = digest(idempotency_key) if idempotency_key is not None else None
        with closing(self.runtime.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            if idempotency_key is not None:
                previous = db.execute('SELECT * FROM execution_queue WHERE idempotency_key=?',
                                      (idempotency_key,)).fetchone()
                if previous is not None:
                    if any(previous[field] != value for field, value in inputs.items()):
                        db.rollback()
                        raise FlowError('IDEMPOTENCY_CONFLICT', '相同提交鍵的工作規格不同')
                    receipt = submission_receipt(db, previous)
                    if workflow_tool is not None:
                        previous_case, previous_tool = _submission_scope(receipt, previous)
                        if previous_tool != workflow_tool or (previous_case or {}).get('case_id') != (conversation_case or {}).get('case_id'):
                            raise FlowError('IDEMPOTENCY_CONFLICT', '相同提交鍵已綁定不同工作流授權')
                    elif scope and (receipt is None or receipt['input_sha256'] != input_sha256):
                        previous_case, previous_tool = _submission_scope(receipt, previous)
                        # An older receipt can omit the new telemetry field for the same user event.
                        current_case = dict(conversation_case or {})
                        if (current_case.pop('codex_thread_id', None) is None or previous_case != current_case
                                or previous_tool is not None):
                            db.rollback()
                            raise FlowError('IDEMPOTENCY_CONFLICT', '相同提交鍵已綁定不同案件或使用者事件')
                    elif receipt is not None and receipt['input_sha256'] != input_sha256:
                        raise FlowError('SCHEMA_MISMATCH', '待執行工作與原提交收據指紋不同')
                    db.commit()
                    return {**dict(previous), 'receipt_id': receipt['receipt_id'] if receipt else None}
            if workflow_tool is not None:
                from ..dynamic_tools.registry import check_exposure

                check_exposure(db, workflow_tool)
            execution_id = 'execution_' + uuid.uuid4().hex
            receipt_scope = {'issuer': RECEIPT_ISSUER, 'stage': SUBMISSION_STAGE,
                             'operation_key': operation_key or execution_id, 'input_sha256': input_sha256,
                             'evidence': {'execution_id': execution_id, 'workflow_id': workflow_id, 'flow_id': flow_id,
                                          **scope}}
            intent = append_receipt(db, status='intent', **receipt_scope)
            db.execute('INSERT INTO execution_queue('
                       'execution_id,workflow_id,flow_id,source,output,overrides_json,offline,'
                       'execution_spec_hash,idempotency_key,status,submitted_at) '
                       'VALUES(:execution_id,:workflow_id,:flow_id,:source,:output,:overrides_json,:offline,'
                       ":execution_spec_hash,:idempotency_key,'queued',:submitted_at)",
                       {**inputs, 'execution_id': execution_id, 'idempotency_key': idempotency_key,
                        'submitted_at': utc_now()})
            row = db.execute('SELECT * FROM execution_queue WHERE execution_id=?',
                             (execution_id,)).fetchone()
            receipt_id = append_receipt(db, status='committed', parent_receipt_ids=[intent], **receipt_scope)
            db.commit()
            return {**dict(row), 'receipt_id': receipt_id}

    def get(self, execution_id):
        if not isinstance(execution_id, str) or not EXECUTION_ID.fullmatch(execution_id):
            raise FlowError('EXECUTION_UNKNOWN', '請提供有效的 execution_id')
        if not (self.runtime.home / 'state.sqlite3').is_file():
            raise FlowError('EXECUTION_UNKNOWN', '找不到指定的待執行工作')
        self.runtime.initialize()
        with closing(self.runtime.connect()) as db:
            row = db.execute('SELECT * FROM execution_queue WHERE execution_id=?',
                             (execution_id,)).fetchone()
        if row is None:
            raise FlowError('EXECUTION_UNKNOWN', '找不到指定的待執行工作')
        return dict(row)

    def conversation_case(self, execution_id):
        row = self.get(execution_id)
        with closing(self.runtime.connect()) as db:
            case, _ = _submission_scope(submission_receipt(db, row), row)
        if case and (not isinstance(case, dict) or not isinstance(case.get('case_id'), str) or case.get('intent') != 'formal'):
            raise FlowError("DELIVERY_INVALID", "交付案件與原始提交收據不符")
        return case

    def workflow_tool(self, queued):
        if not (queued['idempotency_key'] or '').startswith('workflow-tool:'):
            return None
        with closing(self.runtime.connect()) as db:
            _, authority = _submission_scope(submission_receipt(db, queued), queued)
        return authority

    def check_workflow_tool_for_run(self, run_id):
        """Check authority before an unclaimed graph operation, under the package lock."""
        if run_id is None:
            return
        from ..dynamic_tools.registry import check_exposure

        with closing(self.runtime.connect()) as db:
            queued = db.execute("""SELECT q.* FROM execution_queue q
                WHERE q.run_id = ? OR q.execution_id = (
                    SELECT substr(e.idempotency_key, 11) FROM run_executions e
                    WHERE e.run_id = ? AND e.idempotency_key LIKE 'execution:%'
                ) LIMIT 1""", (run_id, run_id)).fetchone()
            if queued is not None:
                _, authority = _submission_scope(submission_receipt(db, queued), queued)
                if authority is not None:
                    check_exposure(db, authority)

    def next_item(self):
        with closing(self.runtime.connect()) as db:
            row = db.execute("SELECT * FROM execution_queue WHERE status IN "
                             "('dispatching','running','cancel_requested','queued') "
                             "ORDER BY CASE status WHEN 'running' THEN 0 "
                             "WHEN 'cancel_requested' THEN 0 WHEN 'dispatching' THEN 1 ELSE 2 END, "
                             "submitted_at LIMIT 1").fetchone()
        return dict(row) if row else None

    def claim(self, execution_id, token):
        with closing(self.runtime.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM execution_queue WHERE execution_id=?',
                             (execution_id,)).fetchone()
            if row is None:
                db.rollback()
                raise FlowError('EXECUTION_UNKNOWN', '找不到指定的待執行工作')
            if row['status'] not in {'queued', 'dispatching'}:
                db.rollback()
                return None
            if (row['status'] == 'dispatching' and row['worker_token'] == token
                    and (prior := queue_claim_receipt(db, execution_id, token))):
                return {**dict(row), 'receipt_id': prior['receipt_id']}
            if row['status'] == 'dispatching' and row['worker_token'] != token:
                _supersede_claim(db, execution_id, row['worker_token'], 'WORKER_RECLAIMED')
            parent = submission_receipt(db, row)
            try:
                _, workflow_tool = _submission_scope(parent, row)
                if workflow_tool:
                    from ..dynamic_tools.registry import check_exposure

                    check_exposure(db, workflow_tool)
            except FlowError as exc:
                db.execute("UPDATE execution_queue SET status='failed',finished_at=?,lease_expires_at=NULL,error_code=? "
                           "WHERE execution_id=?", (utc_now(), exc.code, execution_id))
                db.commit()
                return None
            evidence = {'execution_id': execution_id, 'flow_id': row['flow_id'],
                        'previous_status': row['status'], 'worker_token_sha256': digest(token)}
            fields = {'issuer': RECEIPT_ISSUER, 'stage': CLAIM_STAGE,
                      'operation_key': digest([execution_id, token]) + ':' + uuid.uuid4().hex,
                      'input_sha256': digest([execution_id, token]), 'evidence': evidence}
            intent = append_receipt(db, status='intent',
                                    parent_receipt_ids=[parent['receipt_id']] if parent else (), **fields)
            db.execute("UPDATE execution_queue SET status='dispatching',worker_token=?,"
                       "lease_expires_at=? WHERE execution_id=?",
                       (token, time.time() + 30, execution_id))
            receipt_id = append_receipt(db, status='committed', parent_receipt_ids=[intent], **fields)
            db.commit()
            return {**dict(row), 'receipt_id': receipt_id}

    def heartbeat(self, execution_id, token):
        with closing(self.runtime.connect()) as db, db:
            db.execute("UPDATE execution_queue SET lease_expires_at=? WHERE execution_id=? "
                       "AND worker_token=? AND status IN ('dispatching','running','cancel_requested')",
                       (time.time() + 30, execution_id, token))

    def mark_running(self, execution_id, token, run_id):
        if not isinstance(run_id, str) or not run_id:
            raise FlowError('STATE_CONFLICT', '待連結的 Run 與佇列工作不符')
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            queued = db.execute('SELECT * FROM execution_queue WHERE execution_id=?', (execution_id,)).fetchone()
            if queued is None or queued['worker_token'] != token:
                raise FlowError('STATE_CONFLICT', '佇列工作在啟動時已變更')
            scope = {'issuer': RECEIPT_ISSUER, 'stage': RUN_LINK_STAGE, 'operation_key': execution_id}
            evidence = {'execution_id': execution_id, 'run_id': run_id, 'flow_id': queued['flow_id']}
            input_sha256 = digest(evidence)
            if queued['run_id'] == run_id:
                receipt = committed_receipt(db, **scope)
                if receipt is not None and receipt['input_sha256'] != input_sha256:
                    raise FlowError('SCHEMA_MISMATCH', 'Run 關聯與原收據指紋不同')
                return receipt['receipt_id'] if receipt else None
            if queued['run_id'] is not None or queued['status'] not in {'dispatching', 'cancel_requested'}:
                raise FlowError('STATE_CONFLICT', '佇列工作在啟動時已變更')
            run = db.execute('SELECT flow_id FROM runs WHERE run_id=?', (run_id,)).fetchone()
            if run is None or run['flow_id'] != queued['flow_id']:
                raise FlowError('STATE_CONFLICT', '待連結的 Run 與佇列工作不符')
            reserve = committed_receipt(db, issuer=RECEIPT_ISSUER, stage='run.reserve',
                                        operation_key=digest('execution:' + execution_id))
            claim = queue_claim_receipt(db, execution_id, token)
            parents = [row['receipt_id'] for row in (reserve, claim) if row]
            if not parents and (submission := submission_receipt(db, queued)):
                parents.append(submission['receipt_id'])
            fields = {**scope, 'input_sha256': input_sha256, 'evidence': evidence}
            intent = append_receipt(db, status='intent', parent_receipt_ids=parents, **fields)
            db.execute("UPDATE execution_queue SET run_id=?,"
                       "status=CASE WHEN status='cancel_requested' THEN status ELSE 'running' END,"
                       'started_at=COALESCE(started_at,?),lease_expires_at=? WHERE execution_id=?',
                       (run_id, utc_now(), time.time() + 30, execution_id))
            return append_receipt(db, status='committed', parent_receipt_ids=[intent], **fields)

    def mark_terminal(self, execution_id, status, *, error_code=None):
        if status not in TERMINAL:
            raise FlowError('STATE_CONFLICT', '佇列終態不合法')
        with closing(self.runtime.connect()) as db, db:
            db.execute("UPDATE execution_queue SET status=?,finished_at=?,lease_expires_at=NULL,"
                       "error_code=? WHERE execution_id=? AND status NOT IN "
                       "('succeeded','failed','interrupted','cancelled')",
                       (status, utc_now(), error_code, execution_id))

    def requeue(self, execution_id, token):
        with closing(self.runtime.connect()) as db, db:
            updated = db.execute("UPDATE execution_queue SET status='queued',worker_token=NULL,"
                                 "lease_expires_at=NULL WHERE execution_id=? AND worker_token=? "
                                 "AND status='dispatching' AND run_id IS NULL", (execution_id, token))
            if updated.rowcount:
                _supersede_claim(db, execution_id, token, 'WORK_REQUEUED')

    def cancel(self, execution_id):
        self.get(execution_id)
        with closing(self.runtime.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM execution_queue WHERE execution_id=?',
                             (execution_id,)).fetchone()
            status = row['status']
            if status == 'queued':
                db.execute("UPDATE execution_queue SET status='cancelled',finished_at=?,"
                           "lease_expires_at=NULL WHERE execution_id=?", (utc_now(), execution_id))
            elif status in {'dispatching', 'running'}:
                db.execute("UPDATE execution_queue SET status='cancel_requested' "
                           "WHERE execution_id=?", (execution_id,))
            db.commit()
            updated = db.execute('SELECT * FROM execution_queue WHERE execution_id=?',
                                 (execution_id,)).fetchone()
            return dict(updated)
