"""Atomic Run state changes over SQLite; independent of CLI and workflow adapters."""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from flow_base.observability.recovery import SecondaryOperation

from ..runtime import FlowError, digest
from ..storage.handoff_receipts import append_receipt, committed_receipt, receipt

TERMINAL = frozenset({'succeeded', 'failed', 'cancelled', 'interrupted'})
ACTIVE = frozenset({'created', 'queued', 'preparing', 'running', 'publishing', 'cancelling'})
DELIVERY_STAGE = 'delivery.publish'
RUN_RESERVE_STAGE = 'run.reserve'
TRANSITIONS = {
    'created': frozenset({'queued', 'failed', 'interrupted'}),
    'queued': frozenset({'preparing', 'cancelling', 'failed', 'interrupted'}),
    'preparing': frozenset({'running', 'cancelling', 'failed', 'interrupted'}),
    'running': frozenset({'publishing', 'cancelling', 'failed', 'interrupted'}),
    'publishing': frozenset({'succeeded', 'cancelling', 'failed', 'interrupted'}),
    'cancelling': frozenset({'cancelled', 'interrupted', 'failed'}),
    'succeeded': frozenset(),
    'failed': frozenset(),
    'cancelled': frozenset(),
    'interrupted': frozenset(),
}
ATTEMPT_TRANSITIONS = {
    'pending': frozenset({'running', 'cached', 'failed', 'cancelled', 'interrupted'}),
    'running': frozenset({'succeeded', 'failed', 'cancelled', 'interrupted'}),
    'cached': frozenset(),
    'succeeded': frozenset(),
    'failed': frozenset(),
    'cancelled': frozenset(),
    'interrupted': frozenset(),
}


def utc_now():
    return datetime.now(UTC).isoformat()


def manifest_reference(runtime, path):
    path = Path(path).resolve()
    reference = {'path': str(path)}  # retained for old diagnostic readers
    try:
        reference['workspace_relative'] = path.relative_to(runtime.workspace_root).as_posix()
    except ValueError:
        pass
    return reference


def resolve_manifest_reference(runtime, value):
    reference = json.loads(value) if isinstance(value, str) else value
    relative = reference.get('workspace_relative')
    if relative:
        parts = PurePosixPath(relative)
        if parts.is_absolute() or '..' in parts.parts or '\\' in relative or ':' in relative:
            raise FlowError('DELIVERY_PATH', 'Manifest 相對位置不安全')
        root = runtime.workspace_root
        path = root.joinpath(*parts.parts).resolve()
        if not path.is_relative_to(root):
            raise FlowError('DELIVERY_PATH', 'Manifest 越出工作區')
        return path
    return Path(reference['path']).resolve()


class RunStore:
    def __init__(self, runtime):
        self.runtime = runtime

    def get(self, run_id):
        with closing(self.runtime.connect()) as db:
            row = db.execute('SELECT * FROM run_executions WHERE run_id=?', (run_id,)).fetchone()
            return dict(row) if row else None

    def create_attempt(self, run_id, step_id, attempt_no=1):
        attempt_id = 'attempt_' + uuid.uuid4().hex
        with closing(self.runtime.connect()) as db, db:
            db.execute('INSERT INTO step_attempts(attempt_id,run_id,step_id,attempt_no,status) VALUES(?,?,?,?,?)',
                       (attempt_id, run_id, step_id, attempt_no, 'pending'))
        return attempt_id

    def set_attempt_cache_key(self, attempt_id, cache_key):
        with closing(self.runtime.connect()) as db, db:
            updated = db.execute("UPDATE step_attempts SET cache_key=? WHERE attempt_id=? AND status='pending'",
                                 (cache_key, attempt_id))
            if updated.rowcount != 1:
                raise FlowError('STATE_CONFLICT', 'Step Attempt 已離開 pending', attempt_id=attempt_id)

    def transition_attempt(self, attempt_id, expected, target, *, error_id=None):
        if target not in ATTEMPT_TRANSITIONS.get(expected, ()):
            raise FlowError('STATE_CONFLICT', 'Step Attempt 狀態轉移不合法', expected=expected, target=target)
        with closing(self.runtime.connect()) as db, db:
            updated = db.execute('UPDATE step_attempts SET status=?,started_at=CASE WHEN ?=? THEN ? ELSE started_at END,ended_at=CASE WHEN ? THEN ? ELSE ended_at END,error_id=COALESCE(?,error_id) WHERE attempt_id=? AND status=?',
                                 (target, target, 'running', utc_now(), target in {'cached','succeeded','failed','cancelled','interrupted'},
                                  utc_now(), error_id, attempt_id, expected))
            if updated.rowcount != 1:
                raise FlowError('STATE_CONFLICT', 'Step Attempt 已被其他程序更新', attempt_id=attempt_id)

    def finish_attempt_failure(self, attempt_id, *, interrupted=False, cancelled=False, error_id=None):
        if not attempt_id:
            return
        with closing(self.runtime.connect()) as db:
            row = db.execute('SELECT status FROM step_attempts WHERE attempt_id=?', (attempt_id,)).fetchone()
        if row is None or row['status'] not in {'pending', 'running'}:
            return
        target = 'cancelled' if cancelled else ('interrupted' if interrupted else 'failed')
        self.transition_attempt(attempt_id, row['status'], target, error_id=error_id)

    def create(self, *, job_id, revision_id, spec_hash, idempotency_key=None, run_id=None,
               flow_id=None, source=None, output=None, revision_fingerprint=None, revision_version=None):
        """One writer per workspace; same idempotency key and spec returns same Run."""
        if not job_id or not revision_id or not spec_hash:
            raise FlowError('RUN_SPEC_INVALID', 'Run 需要工作、流程版本與執行規格指紋')
        self.runtime.initialize()
        inputs = {'job_id': job_id, 'revision_id': revision_id, 'execution_spec_hash': spec_hash,
                  'flow_id': flow_id, 'source': str(source), 'output': str(output),
                  'revision_fingerprint': revision_fingerprint, 'revision_version': revision_version}
        input_sha256 = digest(inputs)
        operation_key = digest(idempotency_key) if idempotency_key is not None else None
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if idempotency_key is not None:
                prior = db.execute('SELECT run_id,job_id,execution_spec_hash FROM run_executions WHERE idempotency_key=?',
                                   (idempotency_key,)).fetchall()
                if prior:
                    if len(prior) == 1 and prior[0]['job_id'] == job_id and prior[0]['execution_spec_hash'] == spec_hash:
                        committed = committed_receipt(db, issuer='runtime', stage=RUN_RESERVE_STAGE,
                                                      operation_key=operation_key)
                        if committed is not None and committed['input_sha256'] != input_sha256:
                            raise FlowError('IDEMPOTENCY_CONFLICT', '同一請求識別碼的 Run 輸入已改變', job_id=job_id)
                        return prior[0]['run_id']
                    raise FlowError('IDEMPOTENCY_CONFLICT', '同一工作區的請求識別碼對應不同工作或規格', job_id=job_id)
            busy = db.execute("SELECT run_id FROM run_executions WHERE execution_status IN ('created','queued','preparing','running','publishing','cancelling') LIMIT 1").fetchone()
            if busy:
                raise FlowError('BUSY', '此工作區已有寫入型 Run', run_id=busy['run_id'])
            run_id = run_id or 'run_' + uuid.uuid4().hex
            evidence = {'run_id': run_id, 'job_id': job_id, 'flow_id': flow_id,
                        'revision_id': revision_id, 'execution_spec_hash': spec_hash}
            parents = []
            if idempotency_key and idempotency_key.startswith('execution:'):
                from .queue import queue_claim_receipt, submission_receipt

                execution_id = idempotency_key.removeprefix('execution:')
                queued = db.execute('SELECT * FROM execution_queue WHERE execution_id=?', (execution_id,)).fetchone()
                if queued:
                    evidence['execution_id'] = execution_id
                    parent = queue_claim_receipt(db, execution_id, queued['worker_token']) or submission_receipt(db, queued)
                    if parent:
                        parents.append(parent['receipt_id'])
            fields = {'issuer': 'runtime', 'stage': RUN_RESERVE_STAGE, 'operation_key': operation_key or run_id,
                      'input_sha256': input_sha256, 'evidence': evidence}
            intent = append_receipt(db, status='intent', parent_receipt_ids=parents, **fields)
            if flow_id is not None:
                now = utc_now()
                db.execute('INSERT OR IGNORE INTO workflow_revisions VALUES(?,?,?,?,?,?)',
                           (revision_id, flow_id, revision_fingerprint or spec_hash,
                            revision_fingerprint or spec_hash, revision_version or '0.2', now))
                db.execute('INSERT OR IGNORE INTO jobs VALUES(?,?,?,?,?,?,?)',
                           (job_id, flow_id, str(source or '工作'), '{}', None, now, now))
                db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)',
                           (run_id, flow_id, job_id, 'starting', str(source), str(output), time.time(), None, None))
            db.execute('INSERT INTO run_executions(run_id,job_id,revision_id,execution_spec_hash,execution_status,started_at,idempotency_key) VALUES(?,?,?,?,?,?,?)',
                       (run_id, job_id, revision_id, spec_hash, 'created', utc_now(), idempotency_key))
            append_receipt(db, status='committed', parent_receipt_ids=[intent], **fields)
            return run_id

    def transition(self, run_id, expected, target, *, version=None, result_status=None, delivery_status=None, error_id=None):
        if target not in TRANSITIONS.get(expected, ()):
            raise FlowError('STATE_CONFLICT', 'Run 狀態轉移不合法', expected=expected, target=target)
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT execution_status,state_version FROM run_executions WHERE run_id=?', (run_id,)).fetchone()
            if row is None or row['execution_status'] != expected or (version is not None and row['state_version'] != version):
                raise FlowError('STATE_CONFLICT', 'Run 狀態已變更', run_id=run_id, expected=expected)
            if target == 'succeeded':
                delivery = db.execute("SELECT d.delivery_id,a.manifest_json,a.manifest_sha256 FROM deliveries d JOIN artifact_sets a ON a.artifact_set_id=d.artifact_set_id WHERE d.run_id=? AND d.status='published' LIMIT 1", (run_id,)).fetchone()
                if delivery is None:
                    raise FlowError('DELIVERY_REQUIRED', 'Run 成功前必須有可驗證交付', run_id=run_id)
                manifest = resolve_manifest_reference(self.runtime, delivery['manifest_json'])
                if not manifest.is_file() or hashlib.sha256(manifest.read_bytes()).hexdigest() != delivery['manifest_sha256']:
                    raise FlowError('DELIVERY_INVALID', '正式交付清單遺失或內容已變更', run_id=run_id)
            ended = utc_now() if target in TERMINAL else None
            updated = db.execute('UPDATE run_executions SET execution_status=?,state_version=state_version+1, result_status=COALESCE(?,result_status),delivery_status=COALESCE(?,delivery_status),error_id=COALESCE(?,error_id),ended_at=COALESCE(?,ended_at) WHERE run_id=? AND execution_status=? AND state_version=?',
                                 (target, result_status, delivery_status, error_id, ended, run_id, expected, row['state_version']))
            if updated.rowcount != 1:
                raise FlowError('STATE_CONFLICT', 'Run 狀態更新競爭失敗', run_id=run_id)
            if target in TERMINAL:
                legacy_status = 'complete' if target == 'succeeded' else target
                db.execute('UPDATE runs SET status=?,finished=?,error=COALESCE(?,error) WHERE run_id=?',
                           (legacy_status, time.time(), error_id, run_id))
            return row['state_version'] + 1

    def record_delivery(self, run_id, manifest_path):
        """Register an already-written result; Stage 7 will make file publication atomic."""
        path = manifest_path.resolve()
        content = path.read_bytes()
        artifact_set_id = 'artset_' + uuid.uuid4().hex
        delivery_id = 'delivery_' + uuid.uuid4().hex
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT job_id,execution_status FROM run_executions WHERE run_id=?', (run_id,)).fetchone()
            if row is None or row['execution_status'] != 'publishing':
                raise FlowError('STATE_CONFLICT', '只能在發布階段登記交付', run_id=run_id)
            db.execute('INSERT INTO artifact_sets(artifact_set_id,run_id,manifest_json,manifest_sha256,created_at) VALUES(?,?,?,?,?)',
                       (artifact_set_id, run_id, json.dumps(manifest_reference(self.runtime, path), ensure_ascii=False),
                        hashlib.sha256(content).hexdigest(), utc_now()))
            db.execute('INSERT INTO deliveries VALUES(?,?,?,?,?,?,?)',
                       (delivery_id, row['job_id'], run_id, artifact_set_id, 'published', utc_now(), None))
        return delivery_id

    def record_step_artifact_set(self, run_id, attempt_id, cache_key, manifest_path):
        path = manifest_path.resolve()
        content = path.read_bytes()
        identifier = 'artset_' + uuid.uuid4().hex
        with closing(self.runtime.connect()) as db, db:
            db.execute('INSERT INTO artifact_sets(artifact_set_id,run_id,manifest_json,manifest_sha256,created_at,step_attempt_id,cache_key) VALUES(?,?,?,?,?,?,?)',
                       (identifier, run_id, json.dumps(manifest_reference(self.runtime, path), ensure_ascii=False),
                        hashlib.sha256(content).hexdigest(), utc_now(), attempt_id, cache_key))
        return identifier

    def begin_delivery(self, run_id, output, checksum):
        evidence = {'run_id': run_id, 'output': str(Path(output).resolve()), 'manifest_sha256': checksum}
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            run = db.execute('SELECT execution_status FROM run_executions WHERE run_id=?', (run_id,)).fetchone()
            if not run or run['execution_status'] != 'publishing':
                raise FlowError('STATE_CONFLICT', '只有 publishing 狀態可準備交付', run_id=run_id)
            if receipt(db, issuer='runtime', stage=DELIVERY_STAGE, operation_key=run_id, status='superseded'):
                raise FlowError('DELIVERY_RECOVERY_REQUIRED', '原交付已回復，請查閱原 Run 收據', run_id=run_id)
            staged = committed_receipt(db, issuer='runtime', stage='delivery.prepare', operation_key=run_id)
            return append_receipt(db, issuer='runtime', stage=DELIVERY_STAGE, operation_key=run_id,
                                  input_sha256=digest(evidence), status='intent', evidence=evidence,
                                  parent_receipt_ids=[staged['receipt_id']] if staged else ())

    def receipt_delivery_staging(self, run_id, evidence, *, intent_id=None):
        fields = {'issuer': 'runtime', 'stage': 'delivery.prepare', 'operation_key': run_id,
                  'input_sha256': digest(evidence), 'evidence': evidence}
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if intent_id:
                return append_receipt(db, **fields, status='committed', parent_receipt_ids=[intent_id])
            return append_receipt(db, **fields, status='intent')

    def delivery_receipt(self, run_id, status):
        with closing(self.runtime.connect()) as db:
            row = receipt(db, issuer='runtime', stage=DELIVERY_STAGE, operation_key=run_id, status=status)
        return {**json.loads(row['evidence_json']), 'receipt_id': row['receipt_id']} if row else None

    @staticmethod
    def _promotion_intent(db, run_id):
        return receipt(db, issuer='runtime', stage=DELIVERY_STAGE, operation_key=run_id, status='intent')

    def stage_delivery(self, run_id, manifest_path):
        path = manifest_path.resolve()
        content = path.read_bytes()
        checksum = hashlib.sha256(content).hexdigest()
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            run = db.execute('SELECT job_id,execution_status FROM run_executions WHERE run_id=?', (run_id,)).fetchone()
            if run is None or run['execution_status'] != 'publishing':
                raise FlowError('RUN_CANCEL_REQUESTED' if run and run['execution_status'] == 'cancelling' else 'STATE_CONFLICT',
                                '只能在 publishing 狀態建立 Delivery', run_id=run_id)
            prior = db.execute("SELECT d.delivery_id,a.manifest_sha256 FROM deliveries d JOIN artifact_sets a ON a.artifact_set_id=d.artifact_set_id WHERE d.run_id=? AND d.status='staged'", (run_id,)).fetchone()
            if prior:
                if prior['manifest_sha256'] == checksum:
                    return prior['delivery_id']
                raise FlowError('DELIVERY_CONFLICT', '同一 Run 的 staging manifest 已變更', run_id=run_id)
            artifact_set_id = 'artset_' + uuid.uuid4().hex
            delivery_id = 'delivery_' + uuid.uuid4().hex
            db.execute('INSERT INTO artifact_sets(artifact_set_id,run_id,manifest_json,manifest_sha256,created_at) VALUES(?,?,?,?,?)',
                       (artifact_set_id, run_id, json.dumps(manifest_reference(self.runtime, path), ensure_ascii=False), checksum, utc_now()))
            db.execute('INSERT INTO deliveries(delivery_id,job_id,run_id,artifact_set_id,status,published_at,superseded_by) VALUES(?,?,?,?,?,?,?)',
                       (delivery_id, run['job_id'], run_id, artifact_set_id, 'staged', None, None))
            intent = self._promotion_intent(db, run_id)
            if intent is not None:
                scope = json.loads(intent['evidence_json'])
                if scope['manifest_sha256'] != checksum:
                    raise FlowError('DELIVERY_CONFLICT', '交付 staging 與原意圖指紋不符', run_id=run_id)
                append_receipt(db, issuer='runtime', stage='delivery.stage', operation_key=run_id,
                               input_sha256=intent['input_sha256'], status='committed',
                               parent_receipt_ids=[intent['receipt_id']],
                               evidence={**scope, 'delivery_id': delivery_id, 'artifact_set_id': artifact_set_id})
            return delivery_id

    def publish_delivery(self, delivery_id, *, complete_run=False, result_status=None,quality=None):
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT d.job_id,d.run_id,d.status,a.manifest_json,a.manifest_sha256,x.execution_status FROM deliveries d JOIN artifact_sets a ON a.artifact_set_id=d.artifact_set_id JOIN run_executions x ON x.run_id=d.run_id WHERE d.delivery_id=?', (delivery_id,)).fetchone()
            if quality is not None and row is not None:
                from ..quality import latest
                current=latest(db,quality["assessment_id"])
                if (current["result_status"]!="accepted" or current["revision"]!=quality["quality_revision"]
                        or digest(current["outputs"])!=digest(quality["outputs"])):
                    raise FlowError("STATE_CONFLICT","品質決定已變更，正式交付未切換")
                db.execute("INSERT OR IGNORE INTO graph_published VALUES (?,?,?,?)",
                           (row["run_id"],quality["assessment_id"],current["revision"],digest(current["outputs"])))
            if row is None or row['status'] != 'staged':
                raise FlowError('STATE_CONFLICT', '只有 staged Delivery 可發布', delivery_id=delivery_id)
            if row['execution_status'] != 'publishing':
                raise FlowError('RUN_CANCEL_REQUESTED' if row['execution_status'] == 'cancelling' else 'STATE_CONFLICT',
                                'Run 已離開 publishing，拒絕發布交付', run_id=row['run_id'])
            manifest = resolve_manifest_reference(self.runtime, row['manifest_json'])
            if not manifest.is_file() or hashlib.sha256(manifest.read_bytes()).hexdigest() != row['manifest_sha256']:
                raise FlowError('DELIVERY_INVALID', '交付清單已遺失或變更', delivery_id=delivery_id)
            db.execute("UPDATE deliveries SET status='superseded',superseded_by=? WHERE job_id=? AND status='published'",
                       (delivery_id, row['job_id']))
            db.execute("UPDATE deliveries SET status='published',published_at=? WHERE delivery_id=? AND status='staged'",
                       (utc_now(), delivery_id))
            if complete_run:
                updated = db.execute("UPDATE run_executions SET execution_status='succeeded',state_version=state_version+1,result_status=?,delivery_status='published',ended_at=? WHERE run_id=? AND execution_status='publishing'",
                                     (result_status or 'unknown', utc_now(), row['run_id']))
                if updated.rowcount != 1:
                    raise FlowError('STATE_CONFLICT', 'Run 終態更新競爭失敗', run_id=row['run_id'])
                db.execute("UPDATE runs SET status='complete',finished=? WHERE run_id=?", (time.time(), row['run_id']))
            intent = self._promotion_intent(db, row['run_id'])
            if intent is not None:
                staged = receipt(db, issuer='runtime', stage='delivery.stage', operation_key=row['run_id'], status='committed')
                scope = json.loads(intent['evidence_json'])
                if (not staged or staged['input_sha256'] != intent['input_sha256']
                        or json.loads(staged['evidence_json'])['delivery_id'] != delivery_id
                        or scope['manifest_sha256'] != row['manifest_sha256']):
                    raise FlowError('DELIVERY_CONFLICT', '正式交付與原 staging 收據不符', run_id=row['run_id'])
                append_receipt(db, issuer='runtime', stage=DELIVERY_STAGE, operation_key=row['run_id'],
                               input_sha256=intent['input_sha256'], status='committed',
                               parent_receipt_ids=[intent['receipt_id'], staged['receipt_id']],
                               evidence={**scope, 'delivery_id': delivery_id})
            return row['run_id']

    def abort_delivery(self, delivery_id):
        with closing(self.runtime.connect()) as db, db:
            db.execute("UPDATE deliveries SET status='aborted' WHERE delivery_id=? AND status='staged'",
                       (delivery_id,))
            row = db.execute("SELECT run_id FROM deliveries WHERE delivery_id=? AND status='aborted'",
                             (delivery_id,)).fetchone()
            if row is not None:
                self._supersede_promotion(db, row['run_id'])

    def recover_delivery_intents(self, output):
        """Close undispatched versions after the old mirror is known to be intact."""
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute(
                """SELECT h.operation_key FROM handoff_receipts h
                   JOIN run_executions x ON x.run_id=h.operation_key
                   WHERE h.issuer='runtime' AND h.stage=? AND h.status='intent'
                     AND json_extract(h.evidence_json,'$.output')=?
                     AND x.execution_status NOT IN ('created','queued','preparing','running','publishing','cancelling')
                     AND NOT EXISTS(SELECT 1 FROM handoff_receipts terminal WHERE terminal.issuer=h.issuer
                                    AND terminal.stage=h.stage AND terminal.operation_key=h.operation_key
                                    AND terminal.status IN ('committed','superseded'))""",
                (DELIVERY_STAGE, str(Path(output).resolve())),
            ).fetchall()
            for (run_id,) in rows:
                db.execute("UPDATE deliveries SET status='aborted' WHERE run_id=? AND status='staged'", (run_id,))
                self._supersede_promotion(db, run_id)
        return [row[0] for row in rows]

    def _supersede_promotion(self, db, run_id):
        intent = self._promotion_intent(db, run_id)
        if intent is None or committed_receipt(db, issuer='runtime', stage=DELIVERY_STAGE, operation_key=run_id):
            return
        append_receipt(db, issuer='runtime', stage=DELIVERY_STAGE, operation_key=run_id,
                       input_sha256=intent['input_sha256'], status='superseded', parent_receipt_ids=[intent['receipt_id']],
                       evidence={**json.loads(intent['evidence_json']), 'reason': 'DELIVERY_ABORTED'})

    def relocate_published_manifests(self, job_id, output, snapshot):
        """Keep pre-Stage7 DB delivery hashes valid when legacy root becomes a mirror."""
        output, snapshot = Path(output).resolve(), Path(snapshot).resolve()
        moved = 0
        with closing(self.runtime.connect()) as db, db:
            rows = db.execute("SELECT a.artifact_set_id,a.manifest_json,a.manifest_sha256 FROM deliveries d JOIN artifact_sets a ON a.artifact_set_id=d.artifact_set_id WHERE d.job_id=? AND d.status='published'", (job_id,)).fetchall()
            for row in rows:
                original = resolve_manifest_reference(self.runtime, row['manifest_json'])
                if not original.is_relative_to(output):
                    continue
                replacement = snapshot / original.relative_to(output)
                if replacement.is_file() and hashlib.sha256(replacement.read_bytes()).hexdigest() == row['manifest_sha256']:
                    db.execute('UPDATE artifact_sets SET manifest_json=? WHERE artifact_set_id=?',
                               (json.dumps(manifest_reference(self.runtime, replacement), ensure_ascii=False), row['artifact_set_id']))
                    moved += 1
        return moved

    def finish_failure(self, run_id, *, interrupted=False, cancelled=False, error_id=None):
        row = self.get(run_id)
        if not row or row['execution_status'] in TERMINAL:
            return
        target = 'cancelled' if cancelled and row['execution_status'] == 'cancelling' else ('interrupted' if interrupted else 'failed')
        if row['execution_status'] == 'cancelling' and not (interrupted or cancelled):
            target = 'interrupted'
        self.transition(run_id, row['execution_status'], target, version=row['state_version'], error_id=error_id)

    def record_spawn(self, run_id, pid, started_at):
        """Protect a live detached child while its interpreter is still starting."""
        if not started_at:
            return
        with closing(self.runtime.connect()) as db, db:
            db.execute("""UPDATE run_executions SET supervisor_pid=?,supervisor_started_at=?,supervisor_token=?
                          WHERE run_id=? AND execution_status IN ('created','queued') AND supervisor_token IS NULL""",
                       (pid,started_at,'spawn:'+run_id,run_id))

    def claim(self, run_id, *, token, pid, started_at, lease_seconds=20):
        if not token or not pid or started_at is None:
            raise FlowError('SUPERVISOR_IDENTITY', '認領需要 token、PID 與程序起始時間')
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT execution_status,state_version,idempotency_key,supervisor_token FROM run_executions WHERE run_id=?', (run_id,)).fetchone()
            scope = {'issuer': 'runtime', 'stage': 'run.claim', 'operation_key': digest([run_id, token])}
            evidence = {'run_id': run_id, 'pid': pid, 'process_started_at': str(started_at), 'lease_seconds': lease_seconds}
            input_sha256 = digest(evidence)
            if row and row['execution_status'] == 'preparing' and row['supervisor_token'] == token:
                recorded = receipt(db, **scope, status='committed')
                if recorded:
                    if recorded['input_sha256'] != input_sha256:
                        raise FlowError('IDEMPOTENCY_CONFLICT', '同一 Run 認領的程序身分已改變', run_id=run_id)
                    return json.loads(recorded['evidence_json'])['state_version']
            if row is None or row['execution_status'] != 'queued':
                raise FlowError('STATE_CONFLICT', '只有 queued Run 可被認領', run_id=run_id)
            operation_key = digest(row['idempotency_key']) if row['idempotency_key'] is not None else run_id
            parent = committed_receipt(db, issuer='runtime', stage=RUN_RESERVE_STAGE, operation_key=operation_key)
            intent = append_receipt(db, **scope, input_sha256=input_sha256, status='intent', evidence=evidence,
                                    parent_receipt_ids=[parent['receipt_id']] if parent else ())
            updated = db.execute("UPDATE run_executions SET execution_status='preparing',state_version=state_version+1,supervisor_token=?,supervisor_pid=?,supervisor_started_at=?,heartbeat_at=?,lease_expires_at=? WHERE run_id=? AND execution_status='queued' AND state_version=?",
                                 (token, pid, str(started_at), utc_now(), str(time.time()+lease_seconds), run_id, row['state_version']))
            if updated.rowcount != 1:
                raise FlowError('STATE_CONFLICT', 'Run 已被其他程序認領', run_id=run_id)
            version = row['state_version'] + 1
            append_receipt(db, **scope, input_sha256=input_sha256, status='committed',
                           evidence={**evidence, 'state_version': version}, parent_receipt_ids=[intent])
            return version

    def heartbeat(self, run_id, token, *, lease_seconds=20):
        with closing(self.runtime.connect()) as db, db:
            updated = db.execute("UPDATE run_executions SET heartbeat_at=?,lease_expires_at=? WHERE run_id=? AND supervisor_token=? AND execution_status IN ('preparing','running','publishing','cancelling')",
                                 (utc_now(), str(time.time()+lease_seconds), run_id, token))
            if updated.rowcount != 1:
                raise FlowError('STATE_CONFLICT', 'Supervisor lease 已失效', run_id=run_id)

    def request_cancel(self, run_id):
        with closing(self.runtime.connect()) as lookup:
            legacy = lookup.execute('SELECT flow_id FROM runs WHERE run_id=?', (run_id,)).fetchone()
        if legacy:
            from ..observability.events import EventRecorder
            recorder = EventRecorder(self.runtime, run_id, self.runtime.logs / legacy['flow_id'] / run_id)
            recorder.record('run.cancel_requested')
        else:
            recorder = None
        queued_cancelled = False
        with closing(self.runtime.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT execution_status,state_version FROM run_executions WHERE run_id=?', (run_id,)).fetchone()
            if row is None or 'cancelling' not in TRANSITIONS.get(row['execution_status'], ()):
                raise FlowError('STATE_CONFLICT', 'Run 目前不可取消', run_id=run_id)
            db.execute("UPDATE run_executions SET execution_status='cancelling',state_version=state_version+1 WHERE run_id=? AND state_version=?",
                       (run_id, row['state_version']))
            if row['execution_status'] == 'queued':
                db.execute("UPDATE run_executions SET execution_status='cancelled',state_version=state_version+1,ended_at=? WHERE run_id=? AND execution_status='cancelling'",
                           (utc_now(), run_id))
                db.execute("UPDATE runs SET status='cancelled',finished=? WHERE run_id=?", (time.time(), run_id))
                queued_cancelled = True
                next_version = row['state_version'] + 2
            else:
                next_version = row['state_version'] + 1
        if queued_cancelled and recorder:
            with SecondaryOperation('recorder.record'):
                recorder.record('run.cancelled')
        return next_version

    def reconcile(self, identity_matches, *, now=None):
        """Only a verified process identity can keep an expired lease active."""
        now = time.time() if now is None else now
        changed = []
        with closing(self.runtime.connect()) as db:
            cutoff = datetime.fromtimestamp(now - 20, UTC).isoformat()
            pending = db.execute("SELECT 1 FROM run_executions WHERE (execution_status IN ('preparing','running','publishing','cancelling') AND CAST(lease_expires_at AS REAL) < ?) OR (execution_status IN ('created','queued') AND started_at < ?) LIMIT 1", (now, cutoff)).fetchone()
            if pending is None:
                return changed
            with db:
                db.execute('BEGIN IMMEDIATE')
                rows = db.execute("SELECT * FROM run_executions WHERE execution_status IN ('preparing','running','publishing','cancelling') AND CAST(lease_expires_at AS REAL) < ?", (now,)).fetchall()
                # A process may die between creating/queueing a Run and claiming
                # its supervisor. Do not leave that workspace BUSY forever.
                rows += db.execute("SELECT * FROM run_executions WHERE execution_status IN ('created','queued') AND started_at < ?", (cutoff,)).fetchall()
                for row in rows:
                    if row['supervisor_pid'] and row['supervisor_token'] and identity_matches(
                            row['supervisor_pid'], row['supervisor_started_at'], row['supervisor_token']):
                        continue
                    updated = db.execute("UPDATE run_executions SET execution_status='interrupted',state_version=state_version+1,ended_at=? WHERE run_id=? AND state_version=?",
                                         (utc_now(), row['run_id'], row['state_version']))
                    if updated.rowcount == 1:
                        db.execute("UPDATE runs SET status='interrupted',finished=? WHERE run_id=?", (time.time(), row['run_id']))
                        changed.append(row['run_id'])
        for lost_run in changed:
            with closing(self.runtime.connect()) as lookup:
                legacy = lookup.execute('SELECT flow_id FROM runs WHERE run_id=?', (lost_run,)).fetchone()
            if legacy:
                with SecondaryOperation('record interrupted run event'):
                    from ..observability.events import EventRecorder
                    EventRecorder(self.runtime, lost_run, self.runtime.logs / legacy['flow_id'] / lost_run).record('run.interrupted', severity='ERROR', attributes={'reason': 'lease_expired'})
        return changed
