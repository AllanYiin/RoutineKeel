"""Read the queue's durable Run linkage and recovery evidence."""

import sqlite3
import time
from contextlib import closing
from datetime import datetime

from ..core.queue import TERMINAL
from .log import retained_events

RECOVERED_DISPATCH = "queue.dispatch_recovered"


def _wait_ms(submitted, started):
    if not submitted or not started:
        return None
    try:
        duration = (datetime.fromisoformat(started) - datetime.fromisoformat(submitted)).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return None
    return round(duration * 1000) if duration >= 0 else None


def inspect_queue(runtime, folder, run_id):
    path = runtime.home / "state.sqlite3"
    if not path.is_file():
        return {"coverage": "unknown"}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            row = db.execute("""
                SELECT q.execution_id,q.status,q.submitted_at,q.started_at,q.lease_expires_at,
                       r.idempotency_key,r.execution_status
                  FROM execution_queue q LEFT JOIN run_executions r ON r.run_id=q.run_id
                 WHERE q.run_id=?
            """, (run_id,)).fetchone()
    except sqlite3.Error:
        return {"coverage": "unknown"}
    if row is None:
        return {"coverage": "not_applicable"}
    identity, status, submitted, started, lease, key, run_status = row
    events, partial = retained_events(folder, "flight", run_id, {RECOVERED_DISPATCH})
    recovery = [event["event_id"] for event in events
                if isinstance(event.get("event_id"), str) and isinstance(event.get("attributes"), dict)
                and event["attributes"].get("execution_id") == identity]
    expired = lease <= time.time() if type(lease) in (int, float) and status not in TERMINAL else None
    return {"coverage": "partial" if partial else "observed", "execution_id": identity,
            "queue_status": status, "run_status": run_status, "queue_wait_ms": _wait_ms(submitted, started),
            "lease_expired": expired, "idempotent_run_link": key == "execution:" + identity if key else None,
            "recovery_events": recovery}


def queue_finding(observed):
    scope = observed.get("coverage", "unknown")
    result = "needs_evidence"
    if scope == "not_applicable":
        result = "not_applicable"
    elif observed.get("lease_expired") or observed.get("run_status") == "interrupted":
        result = "warning"
    elif scope == "observed" and observed.get("idempotent_run_link") and (
        observed.get("queue_status") == observed.get("run_status") and observed["queue_status"] in TERMINAL
    ):
        result = "pass"
    return {"rule_id": "SCHED-08", "rule_version": 1, "scope": "queue_observation", "verdict": result,
            "evidence": observed}
