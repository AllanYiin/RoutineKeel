"""Persistent, scoped operations for blueprint binding workers."""

import json
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from ..diagnostics import redact
from ..runtime import FlowError, canonical, digest
from ..storage.handoff_receipts import append_receipt, receipt


@dataclass(frozen=True)
class BindingOperation:
    kind: str
    scope_hash: str
    dependencies: tuple[str, ...] = ()
    resource_key: str | None = None
    replay_safe: bool = True

    @property
    def id(self):
        return digest([self.kind, self.scope_hash, self.dependencies, self.resource_key, self.replay_safe])


@dataclass(frozen=True)
class BindingLease:
    operation_id: str
    generation: int


class BindingOperations:
    def __init__(self, runtime, work_id, *, foreach=False):
        self.runtime = runtime
        self.work_id = work_id
        self.foreach = foreach

    @classmethod
    def for_work(cls, runtime, state):
        return cls(runtime, state["work_id"], foreach=bool((state.get("origin") or {}).get("foreach_binding")))

    def register(self, operations):
        self.runtime.initialize()
        with closing(self.runtime.connect()) as db, db:
            db.executemany(
                """INSERT INTO binding_operations
                   (work_id, operation_id, scope_hash, kind, dependencies, resource_key, replay_safe, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending') ON CONFLICT(work_id, operation_id) DO NOTHING""",
                [
                    (self.work_id, item.id, item.scope_hash, item.kind, canonical(item.dependencies),
                     item.resource_key, int(item.replay_safe))
                    for item in operations
                ],
            )

    def _expire(self, db, now):
        db.execute(
            """UPDATE binding_operations
               SET status = CASE WHEN replay_safe = 1 THEN 'pending' ELSE 'reconcile_required' END,
                   lease_expires = NULL
               WHERE status = 'claimed' AND lease_expires <= ?""",
            (now,),
        )

    def _work_stopped(self, db):
        state = db.execute(
            """SELECT json_extract(body, '$.status'), json_extract(body, '$.origin.workflow_design_id'),
                      json_extract(body, '$.draft_id') FROM blueprint_completion_revisions
               WHERE work_id = ? ORDER BY revision DESC LIMIT 1""",
            (self.work_id,),
        ).fetchone()
        if not state:
            return False
        if state[0] in {"paused", "cancelled", "archived"}:
            return True
        if self.foreach and state[1]:
            design = db.execute(
                """SELECT json_extract(body, '$.status'), json_extract(body, '$.source_id')
                   FROM blueprint_completion_revisions WHERE work_id = ? ORDER BY revision DESC LIMIT 1""",
                (state[1],),
            ).fetchone()
            return not design or design[0] not in {"finalizing", "finalized"} or design[1] != state[2]
        return False

    def _receipt_scope(self, operation_id, generation, row):
        evidence = {"operation_id": operation_id, "generation": generation, "scope_hash": row["scope_hash"]}
        return {"issuer": "runtime", "stage": "binding." + row["kind"], "work_id": self.work_id,
                "operation_key": digest([self.work_id, operation_id, generation]), "input_sha256": digest(evidence)}

    def work_stopped(self):
        with closing(self.runtime.connect()) as db:
            return self._work_stopped(db)

    def reclaim_interrupted(self):
        """The exclusive completion drive has been reacquired after an incomplete request."""
        with closing(self.runtime.connect()) as db, db:
            db.execute(
                """UPDATE binding_operations
                   SET status=CASE WHEN replay_safe=1 THEN 'pending' ELSE 'reconcile_required' END, lease_expires=NULL
                   WHERE work_id=? AND status='claimed'""",
                (self.work_id,),
            )

    def claim(self, operation_id, *, slots=4, lease_seconds=180, retry_failed=False):
        now = time.time()
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._expire(db, now)
            if self._work_stopped(db):
                return None
            row = db.execute(
                "SELECT * FROM binding_operations WHERE work_id = ? AND operation_id = ?",
                (self.work_id, operation_id),
            ).fetchone()
            if row is None or (
                row["status"] != "pending" and not (
                    retry_failed and row["status"] == "failed" and row["replay_safe"]
                )
            ):
                return None
            dependencies = json.loads(row["dependencies"])
            if any(
                not db.execute(
                    """SELECT 1 FROM binding_operations
                       WHERE work_id = ? AND operation_id = ? AND status = 'succeeded'""",
                    (self.work_id, dependency),
                ).fetchone()
                for dependency in dependencies
            ):
                return None
            active = db.execute(
                "SELECT COUNT(*) FROM binding_operations WHERE work_id = ? AND status = 'claimed'",
                (self.work_id,),
            ).fetchone()[0]
            resource = row["resource_key"]
            if active >= slots or (resource and db.execute(
                """SELECT 1 FROM binding_operations
                   WHERE resource_key = ? AND status IN ('claimed', 'reconcile_required') LIMIT 1""",
                (resource,),
            ).fetchone()):
                return None
            if self.foreach:
                workspace_load, preparations = db.execute(
                    "SELECT COUNT(*),COUNT(CASE WHEN kind='prepare' THEN 1 END) "
                    "FROM binding_operations WHERE status='claimed'"
                ).fetchone()
                if workspace_load >= 4 or (row["kind"] == "prepare" and preparations >= 2):
                    return None
                if resource and resource.startswith(("binding-gpu:", "binding-model-")) and db.execute(
                    "SELECT 1 FROM execution_queue WHERE status IN ('queued','dispatching','running') LIMIT 1"
                ).fetchone():
                    return None
            generation = row["generation"] + 1
            scope = self._receipt_scope(operation_id, generation, row)
            approval = db.execute(
                """SELECT json_extract(body,'$.origin.finalization_receipt_id')
                   FROM blueprint_completion_revisions WHERE work_id=? ORDER BY revision DESC LIMIT 1""",
                (self.work_id,),
            ).fetchone()
            append_receipt(db, **scope, status="intent",
                           parent_receipt_ids=[approval[0]] if approval and approval[0] else (),
                           evidence={"operation_id": operation_id, "generation": generation, "scope_hash": row["scope_hash"]})
            db.execute(
                """UPDATE binding_operations SET status = 'claimed', generation = ?, lease_expires = ?, result = NULL
                   WHERE work_id = ? AND operation_id = ?""",
                (generation, now + lease_seconds, self.work_id, operation_id),
            )
            return BindingLease(operation_id, generation)

    def finish(self, lease, *, succeeded, result, duration_ms=None):
        with closing(self.runtime.connect()) as db, db:
            updated = db.execute(
                """UPDATE binding_operations SET status = ?, result = ?, lease_expires = NULL
                   WHERE work_id = ? AND operation_id = ? AND generation = ?
                     AND status = 'claimed' AND lease_expires > ?""",
                ("succeeded" if succeeded else "failed", canonical(result), self.work_id,
                 lease.operation_id, lease.generation, time.time()),
            )
            if updated.rowcount != 1:
                raise FlowError("REVISION_CONFLICT", "綁定子工作認領已過期或變更，結果未被採用。")
            row = db.execute("SELECT kind,scope_hash FROM binding_operations WHERE work_id=? AND operation_id=?",
                             (self.work_id, lease.operation_id)).fetchone()
            scope = self._receipt_scope(lease.operation_id, lease.generation, row)
            intent = receipt(db, status="intent", **{key: scope[key] for key in ("issuer", "stage", "operation_key")})
            append_receipt(db, **scope, status="committed", parent_receipt_ids=[intent["receipt_id"]] if intent else (),
                           evidence={"operation_id": lease.operation_id, "generation": lease.generation,
                                     "scope_hash": row["scope_hash"], "result_sha256": digest(result),
                                     **({"duration_ms": duration_ms} if duration_ms is not None else {}),
                                     "result_status": "succeeded" if succeeded else "failed"})

    def results(self, *, limit=None):
        with closing(self.runtime.connect()) as db:
            rows = db.execute(
                """SELECT operation_id, kind, status, scope_hash, generation, result
                   FROM binding_operations WHERE work_id = ? ORDER BY kind, operation_id LIMIT ?""",
                (self.work_id, -1 if limit is None else limit),
            ).fetchall()
        return [
            {**dict(row), "result": json.loads(row["result"]) if row["result"] else None}
            for row in rows
        ]

    def invalidate(self, operation_id):
        """A previously validated local artifact is no longer present."""
        with closing(self.runtime.connect()) as db, db:
            db.execute(
                """UPDATE binding_operations SET status = 'pending', result = NULL
                   WHERE work_id = ? AND operation_id = ? AND status = 'succeeded' AND replay_safe = 1""",
                (self.work_id, operation_id),
            )

    def run(self, jobs, *, slots=None, retry_failed=False):
        """Run a bounded batch and return available results in registration order."""
        from ..graph.portable import (
            binding_batch_enabled,
            binding_batch_rollback,
            binding_slots,
        )

        if not jobs:
            return {}
        if slots is None:
            slots = binding_slots()
        if self.foreach and binding_batch_rollback():
            slots = 1
        if type(slots) is not int or not 1 <= slots <= 4:
            raise FlowError("INVALID_CONFIGURATION", "綁定作業槽須為 1 到 4。")
        if self.foreach:
            try:
                TopologicalSorter({operation.id: operation.dependencies for operation, _, _ in jobs}).prepare()
            except CycleError as exc:
                raise FlowError("INVALID_CONFIGURATION", "能力補強作業的相依關係有循環。") from exc
        self.register([operation for operation, _action, _check in jobs])

        def execute_once(job, retry_operation):
            operation, action, succeeded = job
            lease_seconds = (930 if operation.kind == "prepare" else 330) if self.foreach else 300
            lease = self.claim(operation.id, slots=slots, retry_failed=retry_operation, lease_seconds=lease_seconds)
            if lease is None:
                return None
            started = time.perf_counter_ns()
            try:
                result = action()
            except FlowError as exc:
                self.finish(lease, succeeded=False, result={"operation_error": exc.as_dict()["error"]},
                            duration_ms=(time.perf_counter_ns() - started) / 1_000_000)
                return exc.code
            except (OSError, ValueError) as exc:
                error = FlowError(
                    "TOOLCHAIN_PREPARATION_BLOCKED", "無法安全完成綁定子工作。",
                    reason=redact(str(exc)), kind=operation.kind,
                )
                self.finish(lease, succeeded=False, result={"operation_error": error.as_dict()["error"]},
                            duration_ms=(time.perf_counter_ns() - started) / 1_000_000)
                return error.code
            self.finish(lease, succeeded=succeeded(result), result=result,
                        duration_ms=(time.perf_counter_ns() - started) / 1_000_000)
            return ((result.get("conformance") or {}).get("code") if isinstance(result, dict) else None) or "COMPLETED"

        def execute(job):
            result = execute_once(job, retry_failed)
            if self.foreach and result in {"BUSY", "ADAPTER_PROBE_UNAVAILABLE"}:
                execute_once(job, True)
            return result is not None

        if self.foreach or binding_batch_enabled():
            self._run_ready(jobs, execute, slots)
        else:
            remaining = list(jobs)
            while remaining:
                parallel = [] if binding_batch_rollback() else [
                    job for job in remaining if job[0].resource_key is None
                ]
                if parallel:
                    with ThreadPoolExecutor(max_workers=min(slots, len(parallel))) as pool:
                        claimed = dict(zip((job[0].id for job in parallel), pool.map(execute, parallel), strict=True))
                else:
                    claimed = {}
                deferred = []
                for job in remaining:
                    identifier = job[0].id
                    ran = claimed[identifier] if identifier in claimed else execute(job)
                    if not ran:
                        deferred.append(job)
                if len(deferred) == len(remaining):
                    break
                remaining = deferred
        requested = {operation.id for operation, _action, _check in jobs}
        return {row["operation_id"]: row["result"] for row in self.results()
                if row["operation_id"] in requested and row["result"] is not None}

    @staticmethod
    def _run_ready(jobs, execute, slots):
        waiting, deferred = list(jobs), []
        active = {}
        resources = set()
        with ThreadPoolExecutor(max_workers=slots) as pool:
            while waiting or active:
                blocked = []
                for job in waiting:
                    resource = job[0].resource_key
                    if len(active) == slots or resource in resources:
                        blocked.append(job)
                        continue
                    active[pool.submit(execute, job)] = job
                    if resource is not None:
                        resources.add(resource)
                waiting = blocked
                if not active:
                    break
                completed, _ = wait(active, return_when=FIRST_COMPLETED)
                progressed = False
                for future in completed:
                    job = active.pop(future)
                    resources.discard(job[0].resource_key)
                    if future.result():
                        progressed = True
                    else:
                        deferred.append(job)
                # A finished operation can unblock dependencies or release a
                # slot held by another runner. Failed claims alone do not spin.
                if progressed:
                    waiting.extend(deferred)
                    deferred.clear()
