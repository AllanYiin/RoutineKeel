"""SQLite backed execution requests, independent of MCP connection lifetime."""
from __future__ import annotations

import json
import re
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime

from ..runtime import FlowError, canonical, digest
from ..storage.handoff_receipts import append_receipt, committed_receipt, receipt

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
    return committed_receipt(db, issuer=RECEIPT_ISSUER, stage=SUBMISSION_STAGE, operation_key=operation_key)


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
               offline, spec_hash, idempotency_key=None, conversation_case=None):
        self.runtime.initialize()
        inputs = {'workflow_id': workflow_id, 'flow_id': flow_id, 'source': str(source), 'output': str(output),
                  'overrides_json': canonical(overrides), 'offline': int(offline), 'execution_spec_hash': spec_hash}
        input_sha256 = digest(inputs if conversation_case is None else {**inputs, "conversation_case": conversation_case})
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
                    receipt = committed_receipt(db, issuer=RECEIPT_ISSUER, stage=SUBMISSION_STAGE,
                                                operation_key=operation_key)
                    if conversation_case is not None and (receipt is None or receipt['input_sha256'] != input_sha256):
                        db.rollback()
                        raise FlowError('IDEMPOTENCY_CONFLICT', '相同提交鍵已綁定不同案件或使用者事件')
                    if receipt is not None and receipt['input_sha256'] != input_sha256:
                        raise FlowError('SCHEMA_MISMATCH', '待執行工作與原提交收據指紋不同')
                    db.commit()
                    return {**dict(previous), 'receipt_id': receipt['receipt_id'] if receipt else None}
            execution_id = 'execution_' + uuid.uuid4().hex
            receipt_scope = {'issuer': RECEIPT_ISSUER, 'stage': SUBMISSION_STAGE,
                             'operation_key': operation_key or execution_id, 'input_sha256': input_sha256,
                             'evidence': {'execution_id': execution_id, 'workflow_id': workflow_id, 'flow_id': flow_id,
                                          **({'conversation_case': conversation_case} if conversation_case else {})}}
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
        key = digest(row['idempotency_key']) if row['idempotency_key'] is not None else execution_id
        with closing(self.runtime.connect()) as db:
            stored = receipt(db, issuer=RECEIPT_ISSUER, stage=SUBMISSION_STAGE, operation_key=key, status='committed')
        if stored is None:
            return None
        try:
            evidence = json.loads(stored["evidence_json"])
            if not isinstance(evidence, dict):
                raise TypeError("invalid receipt")
        except (ValueError, TypeError) as exc:
            raise FlowError("DELIVERY_INVALID", "原始提交收據無法讀取") from exc
        case = evidence.get("conversation_case")
        if case is None:
            return None
        inputs = {
            field: row[field] for field in (
                "workflow_id", "flow_id", "source", "output", "overrides_json", "offline", "execution_spec_hash",
            )
        }
        if (
            not isinstance(case, dict)
            or evidence.get("execution_id") != execution_id
            or not isinstance(case.get("case_id"), str)
            or case.get("intent") != "formal"
            or stored["input_sha256"] != digest({**inputs, "conversation_case": case})
        ):
            raise FlowError("DELIVERY_INVALID", "交付案件與原始提交收據不符")
        return case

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
