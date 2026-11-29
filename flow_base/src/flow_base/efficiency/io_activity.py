"""Interpret measured I/O windows without imputing unavailable costs."""

from collections import Counter


def io_findings(report):
    activity = report.get("operation_activity") or {}
    measurements = activity.get("measurements", [])
    complete = activity.get("coverage") == "observed"
    result = []
    for code, kind, evaluate in _RULES:
        rows = [(row, evaluate(row["metrics"])) for row in measurements if row["kind"] == kind]
        observed = complete
        if code == "IO-04":
            rows.extend(_worker_write_windows(report))
            observed |= (report.get("worker_performance") or {}).get("coverage") == "observed"
        if code == "IO-05":
            repeated = Counter(row["metrics"].get("resource_fingerprint") for row, _ in rows
                               if row["metrics"].get("verified_bytes", 0) > 0)
            rows = [(row, "warning" if row["metrics"].get("resource_fingerprint") is not None
                     and repeated[row["metrics"]["resource_fingerprint"]] > 1 else status) for row, status in rows]
        result.append(finding(code, "io_observation", observed, rows))
    return result


def finding(code, scope, complete, rows):
    statuses = {status for _, status in rows}
    verdict = next((status for status in ("blocked", "warning") if status in statuses), "needs_evidence")
    if verdict == "needs_evidence" and complete and statuses == {"pass"}:
        verdict = "pass"
    return {"rule_id": code, "rule_version": 1, "scope": scope, "verdict": verdict,
            "evidence": {"observations": [{"event_id": row["event_id"], "metrics": row["metrics"], "verdict": status}
                                          for row, status in rows]}}


def _worker_write_windows(report):
    for worker in (report.get("worker_performance") or {}).get("workers", []):
        execution = worker.get("execution") or {}
        counts, phases = execution.get("counts", {}), execution.get("phases_ms", {})
        size, writes = counts.get("progress_bytes"), counts.get("progress_writes")
        if size is None or writes is None:
            continue
        metrics = {"progress_bytes": size, "progress_writes": writes,
                   "progress_ms": phases.get("progress"), "worker_ms": worker["worker_process"].get("duration_ms")}
        yield {"event_id": worker["event_id"], "metrics": metrics}, _write_cost(metrics)


def _memory(data):
    size, large, small_peak, large_peak = (data.get(key) for key in (
        "small_input_bytes", "large_input_bytes", "small_peak_bytes", "large_peak_bytes",
    ))
    if data.get("matched_workload") is not True or None in (size, large, small_peak, large_peak) or large <= size:
        return "needs_evidence"
    return "warning" if (large_peak - small_peak) * 4 >= (large - size) * 3 else "pass"


def _progress_scale(data):
    n, larger, written, large_bytes = (data.get(key) for key in (
        "small_regions", "large_regions", "small_progress_bytes", "large_progress_bytes",
    ))
    if data.get("matched_workload") is not True or not n or larger != 2 * n or not written or large_bytes is None:
        return "needs_evidence"
    return "warning" if large_bytes >= 3 * written else "pass"


def _database(data):
    statements, items, scans = (data.get(key) for key in ("statements", "items", "scans"))
    if statements is None or items is None or scans is None or not items:
        return "needs_evidence"
    if scans >= 2 or data.get("same_statement") is True and items >= 3 and statements >= items:
        return "warning"
    return "pass" if scans == 0 and statements < items else "needs_evidence"


def _write_cost(data):
    spent, wall = data.get("progress_ms"), data.get("worker_ms")
    if spent is None or not wall or spent > wall or data.get("progress_writes") is None:
        return "needs_evidence"
    return "warning" if spent * 2 >= wall else "pass"


def _resource(data):
    read, fetched = data.get("verified_bytes"), data.get("downloaded_bytes")
    return "pass" if read is not None and fetched == 0 and read > 0 else "needs_evidence"


def _space(data):
    needed, free = data.get("required_bytes"), data.get("available_bytes")
    if needed is None or free is None:
        return "needs_evidence"
    return "blocked" if needed > free else "pass"


def _network(data):
    requests, connections, network, setup = (data.get(key) for key in (
        "requests", "connections", "network_ms", "setup_ms",
    ))
    if data.get("integrity_checked") is not True or None in (requests, connections, network, setup):
        return "needs_evidence"
    if not requests or not network or connections > requests or setup > network:
        return "needs_evidence"
    if requests >= 3 and connections == requests and setup * 2 >= network:
        return "warning"
    return "pass" if data.get("reused_connection") is True and connections < requests else "needs_evidence"


def _handles(data):
    rounds, start, end, allowance = (data.get(key) for key in ("rounds", "before", "after", "released_tolerance"))
    if rounds is None or rounds < 3 or None in (start, end, allowance):
        return "needs_evidence"
    return "warning" if end > start + allowance else "pass"


_RULES = (
    ("IO-01", "memory", _memory), ("IO-02", "progress_pair", _progress_scale),
    ("IO-03", "database", _database), ("IO-04", "progress", _write_cost),
    ("IO-05", "resource", _resource), ("IO-06", "space", _space),
    ("IO-07", "network", _network), ("IO-08", "handles", _handles),
)
