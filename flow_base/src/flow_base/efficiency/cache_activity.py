"""Read cache decisions separately from execution and provider receipts."""

import re
from collections import Counter
from statistics import median

from .io_activity import finding
from .log import retained_events

_KEY = re.compile(r"[0-9a-f]{64}")
_POLICY = {"none", "local_write", "external"}
_DECISIONS = {"hit", "miss", "bypass", "invalid_artifact", "invalid_result", "invalid_scope"}
_STABLE = {"run_id", "free_vram", "path"}


def inspect_cache_activity(folder, run_id, *, attempt_id=None):
    events, partial = retained_events(folder, "flight", run_id, {"step.cache_hit", "step.finished"})
    rows = []
    for event in events:
        if attempt_id is not None and attempt_id != event.get("step_attempt_id"):
            continue
        attributes = event.get("attributes")
        if not isinstance(attributes, dict):
            continue
        decision = attributes.get("cache_decision")
        if decision is None and event["event"] == "step.cache_hit":
            decision = "hit"
        key = attributes.get("cache_key")
        if not isinstance(decision, str) or decision not in _DECISIONS or not isinstance(key, str) or not _KEY.fullmatch(key):
            continue
        policy = attributes.get("cache_policy")
        row = {"event_id": event.get("event_id"), "step_attempt_id": event.get("step_attempt_id"), "key": key,
               "decision": decision, "policy": policy if isinstance(policy, str) and policy in _POLICY else None,
               "key_version": 2 if attributes.get("cache_key_version") == 2 else None}
        for name in ("cache_wait_ms", "cache_read_ms", "cache_compute_ms"):
            value = attributes.get(name)
            row[name] = value if type(value) in (int, float) and 0 <= value <= 86_400_000 else None
        size = attributes.get("cache_primary_bytes")
        row["cache_primary_bytes"] = size if type(size) is int and size >= 0 else None
        rows.append(row)
    return {"coverage": "partial" if partial else "observed" if rows else "unknown", "steps": rows}


def cache_findings(report):
    activity = report.get("cache_activity") or {}
    rows = activity.get("steps", [])
    complete = activity.get("coverage") == "observed"
    operational = report.get("operation_activity") or {}
    measurements = operational.get("measurements", [])
    measured = operational.get("coverage") == "observed"
    hits = [row for row in rows if row["decision"] == "hit"]
    misses = Counter(row["key"] for row in rows if row["decision"] == "miss")
    duplicate_misses = [key for key, count in misses.items() if count > 1]
    bypass = [row for row in rows if row["decision"] == "bypass"]
    invalid = [row["event_id"] for row in rows if row["decision"] in {"invalid_artifact", "invalid_result"}]
    out_of_scope = [row["event_id"] for row in rows if row["decision"] == "invalid_scope"]
    external_hits = [row["event_id"] for row in hits if row["policy"] == "external"]
    executions = {attempt for row in report.get("worker_devices", [])
                  if row.get("scope") == "worker_execution" and row.get("executed_items", 0)
                  and isinstance(attempt := row.get("step_attempt_id"), str)}
    conflicting = [row["event_id"] for row in hits if row["step_attempt_id"] in executions]
    hit_ids = [row["event_id"] for row in hits]
    scoped_hits = [row["event_id"] for row in hits if row["key_version"] == 2]
    keys = [row for row in measurements if row["kind"] == "keys"]
    changed, stable = [], []
    for row in keys:
        metrics = row["metrics"]
        same_input, same_key = metrics.get("same_semantics"), metrics.get("same_key")
        if same_input is None or same_key is None:
            continue
        if metrics.get("factor") in _STABLE and same_input:
            stable.append((row, "pass" if same_key else "warning"))
        elif metrics.get("factor") is not None and metrics["factor"] not in _STABLE and not same_input:
            changed.append((row, "warning" if same_key else "pass"))
    retention = _retention(rows, hits, measurements)
    return [
        _finding("CACHE-01", "warning" if duplicate_misses else _observed(complete, hits),
                 {"hit_events": hit_ids, "repeated_misses": duplicate_misses}),
        finding("CACHE-02", "cache_comparison", measured, changed),
        finding("CACHE-03", "cache_comparison", measured, stable),
        _finding("CACHE-04", "warning" if out_of_scope else _observed(complete, hits and len(hits) == len(scoped_hits)),
                 {"scoped_hit_events": scoped_hits, "invalid_scope_events": out_of_scope,
                  "unclassified_hit_count": len(hits) - len(scoped_hits)}),
        _finding("CACHE-05", "warning" if external_hits else _observed(complete, bypass),
                 {"external_hit_events": external_hits, "bypass_events": [row["event_id"] for row in bypass]}),
        _finding("CACHE-06", "warning" if invalid else _observed(complete, any(row["key"] in misses for row in hits)),
                 {"invalid_result_events": invalid, "hit_events": hit_ids, "repeated_misses": duplicate_misses}),
        finding("CACHE-07", "cache_cost_observation", complete or measured, retention),
        _finding("CACHE-08", "warning" if conflicting else _observed(complete, hits),
                 {"hit_events": hit_ids, "overlapping_execution_events": conflicting}),
    ]


def _retention(rows, hits, measurements):
    found = []
    for row in measurements:
        if row["kind"] != "retention":
            continue
        used, limit = (row["metrics"].get(key) for key in ("retained_bytes", "limit_bytes"))
        if used is not None and limit is not None:
            found.append((row, "warning" if used > limit else "pass"))
    measured = {}
    for row in rows:
        if row.get("cache_compute_ms") is not None and row["decision"] == "miss":
            measured.setdefault(row["key"], []).append(row["cache_compute_ms"])
    for hit in hits:
        if hit["key"] not in measured or hit["cache_read_ms"] is None:
            continue
        typical = median(measured[hit["key"]])
        view = {"event_id": hit["event_id"], "metrics": {"key": hit["key"], "read_ms": hit["cache_read_ms"],
                                                         "compute_ms": typical}}
        found.append((view, "warning" if hit["cache_read_ms"] > typical else "pass"))
    return found


def _observed(complete, evidence):
    return "pass" if complete and evidence else "needs_evidence"


def _finding(rule, verdict, evidence):
    return {"rule_id": rule, "rule_version": 1, "verdict": verdict,
            "scope": "step_cache_observation", "evidence": evidence}
