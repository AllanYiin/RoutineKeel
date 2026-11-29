"""Use dispatch, process and checkpoint receipts to explain retry behavior."""

from .io_activity import finding

_PERMANENT = {"API_KEY_MISSING", "INVALID_CONFIGURATION", "WORKFLOW_NOT_FOUND",
              "TASK_UNKNOWN", "BUDGET_EXHAUSTED", "PATH_OUTSIDE_WORKSPACE"}
_DEADLINE = {"PROCESS_TIMEOUT", "TIME_LIMIT", "DISPATCH_DEADLINE"}


def retry_findings(report):
    activity = report.get("operation_activity") or {}
    measured, lifecycle = activity.get("measurements", []), activity.get("lifecycle", [])
    complete = activity.get("coverage") == "observed"
    classified = [(row, _retry(row["metrics"])) for row in measured if row["kind"] == "retry"]
    resume = [row for row in measured if row["kind"] == "resume"]
    terminal = [row for row in lifecycle if row["event"] == "run.failed"]
    if complete and len(terminal) == 1:
        code = terminal[0].get("code")
        category = "permanent" if code in _PERMANENT else "deadline" if code in _DEADLINE else None
        if category:
            classified.append((_life(terminal[0], {"failure_class": category, "terminal": True}), "pass"))
    workers = [row for row in report.get("worker_devices", []) if row.get("scope") == "worker_execution"]
    partial_resume = [
        (_life(row, {"cached_items": row["cached_items"], "executed_items": row["executed_items"]}), "pass")
        for row in workers if row.get("cached_items", 0) and row.get("executed_items", 0)
    ]
    deadlines = [(row, _deadline(row["metrics"])) for row in measured if row["kind"] == "deadline"]
    return [
        finding("RETRY-02", "retry_observation", complete, classified),
        finding("RETRY-04", "retry_observation", complete or report.get("device_coverage") == "observed",
                [*[(row, _repeated(row["metrics"])) for row in resume], *partial_resume]),
        finding("RETRY-05", "retry_observation", complete, [(row, _stale(row["metrics"])) for row in resume]),
        finding("RETRY-06", "retry_observation", complete, _cancelled(report, lifecycle)),
        finding("RETRY-07", "retry_observation", complete, deadlines),
    ]


def _retry(metrics):
    category, retried = metrics.get("failure_class"), metrics.get("retried")
    if category in {"permanent", "deadline"}:
        return "warning" if retried is True else "pass" if retried is False else "needs_evidence"
    if category == "rate_limit" and retried is True:
        required, elapsed = metrics.get("retry_after_ms"), metrics.get("elapsed_before_retry_ms")
        if required is not None and elapsed is not None:
            return "warning" if elapsed < required else "pass"
    if category == "transient":
        attempts, limit = metrics.get("attempts"), metrics.get("max_attempts")
        if attempts is None or not limit or retried is None:
            return "needs_evidence"
        if attempts > limit:
            return "warning"
        if retried:
            required, elapsed = metrics.get("backoff_ms"), metrics.get("elapsed_before_retry_ms")
            if required is None or elapsed is None:
                return "needs_evidence"
            return "warning" if elapsed < required else "pass"
        return "pass"
    return "needs_evidence"


def _repeated(metrics):
    count = metrics.get("repeated_items")
    if count:
        return "warning"
    if count == 0 and metrics.get("complete") is True and metrics.get("confirmed_items", 0) > 0:
        return "pass"
    return "needs_evidence"


def _stale(metrics):
    count = metrics.get("stale_items_used")
    if count:
        return "warning"
    if count == 0 and metrics.get("checkpoint_validated") is True and metrics.get("complete") is True:
        return "pass"
    return "needs_evidence"


def _cancelled(report, lifecycle):
    ended = [row for row in lifecycle if row["event"] == "run.cancelled"]
    stopped = [row for row in lifecycle if row["event"] == "process.exited"
               and row["status"] in ("cancelled", "timeout")]
    if not ended and not stopped:
        return []
    uncertain = [row["request_key"] for row in (report.get("graph") or {}).get("external_operations", [])
                 if row["outcome"] == "unknown"]
    uncertain.extend(row["request_key"] for scope in (report.get("dispatch_budget") or {}).get("scopes", [])
                     for row in scope["pending"] if row["state"] in ("sent", "reconcile_required"))
    metrics = {"unconfirmed_requests": sorted(set(uncertain))}
    if uncertain:
        return [(_life(row, metrics), "warning") for row in ended or stopped]
    return [(_life(row, {"terminal_status": row["status"]}), "pass") for row in stopped]


def _deadline(metrics):
    left, limit, began = (metrics.get(key) for key in ("remaining_ms", "operation_limit_ms", "operation_started"))
    if left is None or began is None:
        return "needs_evidence"
    if left <= 0:
        return "warning" if began else "pass"
    if began and limit is not None:
        return "warning" if limit > left else "pass"
    return "needs_evidence"


def _life(row, metrics):
    return {"event_id": row["event_id"], "metrics": metrics}
