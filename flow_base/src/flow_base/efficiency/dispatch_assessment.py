"""Stage 2 findings from bounded dispatch and structure evidence."""

from collections import defaultdict
from itertools import combinations

from ..runtime import digest

_CONTEXT_BYTES = 65_536
_REPETITIONS = 3


def dispatch_findings(report):
    graph = report.get("graph") or {}
    operations = graph.get("external_operations") or []
    batches, polling, large, observed = _tool_findings(operations)
    batch_calls, overlapping, reuses, repeats = _observed_tool_work(operations)
    devices = report["worker_devices"]
    fallback = [row["event_id"] for row in devices if row.get("observed_device") == "cpu" and (
        row.get("fallback_reason") or row.get("selected_device") not in (None, "cpu")
    )]
    blocked_devices = [row["event_id"] for row in devices if row["device_verdict"] == "blocked"]
    stopped = [row for row in graph.get("nodes", []) if row.get("iteration_stop") in {
        "MAX_ITEMS", "MAX_ITERATIONS", "RESOURCE_LIMIT", "TIME_LIMIT",
    }]
    estimates = [row for row in graph.get("expansion_estimates", []) if row["exceeding"]]
    budget = report.get("dispatch_budget") or {}
    scopes = budget.get("scopes", [])
    pending = {row["request_key"] for scope in scopes for row in scope["pending"]
               if row["state"] in ("sent", "reconcile_required")}
    uncertain = sorted(pending | {row["request_key"] for row in operations if row["outcome"] == "unknown"})
    retried = sorted({row["node_path"] for row in operations if (row.get("attempt") or 0) > 1})
    overdrawn = [{"scope": scope["scope"], "unit": unit} for scope in scopes for unit, limit in scope["limits"].items()
                 if scope["committed"][unit] is not None and scope["committed"][unit] > limit]
    covered = bool(scopes) and all(value is not None for scope in scopes for value in scope["remaining"].values())
    return [
        _finding("DEV-03", "blocked" if blocked_devices else "warning" if fallback else
                 "pass" if any(row.get("observed_device") for row in devices) else "needs_evidence",
                 {"blocked_event_ids": blocked_devices, "fallback_event_ids": fallback}),
        _finding("TOOL-01", "warning" if batches else "pass" if observed else "needs_evidence",
                 {"patterns": batches}),
        _finding("TOOL-05", "warning" if polling else "pass" if observed else "needs_evidence",
                 {"patterns": polling}),
        _finding("TOOL-02", "warning" if any(row["pattern"] != "single_request" for row in batch_calls) else
                 "pass" if batch_calls else "needs_evidence", {"batches": batch_calls}),
        _finding("TOOL-06", "pass" if overlapping else "needs_evidence", {"overlapping_pairs": overlapping}),
        _finding("TOOL-07", "warning" if repeats else "pass" if reuses else "needs_evidence",
                 {"verified_reuses": reuses, "repeated_reads": repeats}),
        _finding("CTX-02", "warning" if large else "pass" if observed else "needs_evidence",
                 {"threshold_bytes": _CONTEXT_BYTES, "large_responses": large}),
        _finding("GRAPH-01", "blocked" if stopped else "warning" if estimates else
                 "pass" if graph.get("expansion_estimates") and all(
                     all(value is not None for value in row["projected"].values())
                     for row in graph["expansion_estimates"]
                 ) else "needs_evidence",
                 {"stopped": stopped, "static_suspicions": estimates}),
        _finding("RETRY-01", "warning" if retried and not covered else "pass" if operations and covered else
                 "needs_evidence", {"retried_nodes": retried, "shared_budget_observed": covered}),
        _finding("RETRY-03", "blocked" if uncertain else "pass" if operations else "needs_evidence",
                 {"requests_for_reconciliation": uncertain}),
        _finding("COST-06", "blocked" if overdrawn else "pass" if covered else "needs_evidence",
                 {"overdrawn_limits": overdrawn, "scope_count": len(scopes)}),
        _finding("COST-10", "warning" if pending else "pass" if covered else "needs_evidence",
                 {"requests_with_held_cost": sorted(pending)}),
    ]


def static_expansion_finding(estimates):
    findings = [row for row in estimates if row["exceeding"]]
    return _finding("GRAPH-01", "warning" if findings else "needs_evidence",
                    {"static_suspicions": findings}, scope="static")


def _tool_findings(operations):
    batches, polling, large = [], [], []
    groups = defaultdict(list)
    observed = False
    for operation in operations:
        external = operation.get("tool_observation")
        if external and operation["outcome"] == "succeeded":
            observed |= _measure(large, external, operation["request_key"])
            groups[("node", operation["node_path"])].append(
                (operation.get("attempt"), operation["request_key"], external)
            )
        for tool in operation["tool_submissions"]:
            observation = tool.get("tool_observation")
            if observation and tool["outcome"] == "succeeded":
                observed |= _measure(large, observation, tool["request_key"])
                groups[("operation", operation["request_key"])].append(
                    (observation["ordinal"], tool["request_key"], observation)
                )
    for (kind, scope), group in groups.items():
        ordered = sorted((row for row in group if row[0] is not None), key=lambda row: row[0])
        for start in range(len(ordered) - _REPETITIONS + 1):
            window = ordered[start:start + _REPETITIONS]
            if any(row[0] != window[0][0] + offset for offset, row in enumerate(window)):
                continue
            values = [row[2] for row in window]
            if not all(row["read_only"] for row in values) or not _equal(values, "tool_fingerprint"):
                continue
            evidence = {"scope": kind, "subject": scope, "request_keys": [row[1] for row in window]}
            if (_equal(values, "same_item_context") and all(row.get("item_fingerprint") for row in values)
                    and len({row["item_fingerprint"] for row in values}) == len(values)):
                batches.append(evidence)
            if _equal(values, "arguments_fingerprint") and _equal(values, "output_fingerprint"):
                polling.append(evidence)
    return batches, polling, large, observed


def _observed_tool_work(operations):
    batches, overlap, reuses, repeats = [], [], [], []
    for operation in operations:
        tools = [row for row in operation["tool_submissions"] if row["outcome"] == "succeeded"]
        for row in (operation, *tools):
            if row["outcome"] == "succeeded" and (batch := _batch_evidence(row)):
                batches.append(batch)
        for left, right in combinations(tools, 2):
            first, second = left.get("dispatch_window"), right.get("dispatch_window")
            evidence = {"request_keys": [left["request_key"], right["request_key"]],
                        "parent_request_key": operation["request_key"]}
            if first and second and first["round"] == second["round"]:
                shared_ns = min(first["end_ns"], second["end_ns"]) - max(first["start_ns"], second["start_ns"])
                if shared_ns > 0:
                    overlap.append({**evidence, "round": first["round"], "overlap_ns": shared_ns})
            observations = [row.get("tool_observation") or {} for row in (left, right)]
            if all(row.get("read_only") for row in observations) and all(
                _equal(observations, field)
                for field in ("tool_fingerprint", "arguments_fingerprint", "output_fingerprint")
            ):
                repeats.append(evidence)
        reuses.extend(row for row in operation.get("tool_reuses", []) if row["outcome"] == "succeeded")
    return batches, overlap, reuses, repeats


def _batch_evidence(row):
    observation = row.get("tool_observation") or {}
    provider = row.get("provider") or {}
    items, requests = observation.get("batch_input_items", 0), provider.get("provider_requests")
    children = provider.get("requests", [])
    if (not observation.get("read_only") or items < 2 or requests is None or not requests
            or any(child["settlement_state"] != "final" for child in children)):
        return None
    mapped = (items == observation.get("batch_output_items") and
              observation["batch_input_order"] == observation.get("batch_output_order"))
    identities = sorted({child["item_fingerprint"] for child in children if child.get("item_fingerprint")})
    if not mapped:
        pattern = "mapping_unverified"
    elif requests == 1:
        pattern = "single_request"
    elif len(identities) == items and digest(identities) == observation.get("batch_input_membership"):
        pattern = "per_item_requests"
    else:
        return None
    return {"request_key": row["request_key"], "pattern": pattern, "input_items": items,
            "provider_requests": requests, "output_bytes": observation.get("output_bytes"),
            "ordered_mapping_verified": mapped}


def _equal(rows, key):
    first = rows[0].get(key)
    return first is not None and all(row.get(key) == first for row in rows)


def _measure(large, values, request_key):
    size = values.get("output_bytes")
    if size is None:
        return False
    if size > _CONTEXT_BYTES:
        large.append({"request_key": request_key, "output_bytes": size,
                      "output_fingerprint": values.get("output_fingerprint")})
    return True


def _finding(rule, verdict, evidence, *, scope="run_observation"):
    return {"rule_id": rule, "rule_version": 1, "verdict": verdict, "scope": scope, "evidence": evidence}
