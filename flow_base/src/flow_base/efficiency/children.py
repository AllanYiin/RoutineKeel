"""Usage from the trusted dispatch boundary, kept separate from admission counters."""

import re

from ..runtime import canonical, digest
from ..usage import number
from .evidence import TOKEN_UNITS, reported_token_units
from .metering import safe_metering
from .model_context import (
    safe_context,
    safe_context_limit,
    safe_duration,
    safe_finish,
    safe_token_budget,
    token_budget_issue,
)
from .tool_observation import received_tool, safe_observation, submitted_tool

MCP_USAGE_KEY = "routinekeel/usage"
_MAX_CHILD_REQUESTS = 256
_MAX_GRAPH_EVIDENCE_BYTES = 2_000_000
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


def provider_children(metadata, parent_key):
    """Project optional MCP result metadata without passing raw tool data into the ledger."""
    empty = {"coverage": "unknown", "provider_requests": None, "requests": []}
    report = metadata.get(MCP_USAGE_KEY) if isinstance(metadata, dict) else None
    if not isinstance(report, dict) or report.get("schema_version") != 1:
        return empty
    supplied = report.get("requests")
    if not isinstance(supplied, list):
        return empty
    events = {}
    complete = report.get("coverage") == "complete" and len(supplied) <= _MAX_CHILD_REQUESTS
    for entry in supplied[:_MAX_CHILD_REQUESTS]:
        row = _provider_row(entry, parent_key)
        if row is None:
            complete = False
            continue
        events.setdefault(row["request_key"], []).append(row)
    requests = []
    for history in events.values():
        row, coherent = _reconcile_request(history)
        complete &= coherent
        requests.append(row)
    return {
        "coverage": "reported" if complete else "partial",
        "provider_requests": len(requests) if complete else None,
        "known_provider_requests": len(requests),
        "requests": requests,
    }


def _provider_row(entry, parent_key):
    if not isinstance(entry, dict):
        return None
    ident = entry.get("request_id")
    if not isinstance(ident, str) or not 1 <= len(ident) <= 256:
        return None
    outcome = entry.get("settlement_state")
    if outcome not in ("pending", "final", "unknown"):
        return None
    sequence = entry.get("sequence")
    measure = entry.get("measurement", "cumulative")
    if (sequence is not None and (type(sequence) is not int or sequence < 1)) or (
        measure != "cumulative" and (measure != "delta" or sequence is None)
    ):
        return None
    metering = safe_metering(entry.get("metering")) if outcome == "final" else None
    return {
        "request_key": digest([parent_key, ident]),
        "parent_request_key": parent_key,
        "item_fingerprint": _ref(entry.get("item_id")),
        "provider_fingerprint": _ref(entry.get("provider")),
        "model_fingerprint": _ref(entry.get("model_version")),
        "settlement_state": outcome,
        "normalizer_version": 2 if metering is not None else 1,
        "sequence": sequence,
        "measurement": measure,
        "units": reported_token_units(entry.get("usage") if outcome == "final" or sequence is not None else None),
        **({"metering": metering} if metering is not None else {}),
        **({"metering_status": "unknown"} if metering is None and outcome == "final" and "metering" in entry else {}),
    }


def _reconcile_request(history):
    first = history[0]
    unknown = {key: value for key, value in first.items() if key != "metering"}
    unknown.update(settlement_state="unknown", normalizer_version=1, units=reported_token_units(None))
    if all(event["sequence"] is None for event in history):
        finals = [event for event in history if event["settlement_state"] == "final"]
        selected = finals[0] if finals else first
        return (selected, True) if all(event == selected for event in (finals or history)) else (unknown, False)
    sequence = {}
    for event in history:
        step = event["sequence"]
        if step is None or (step in sequence and sequence[step] != event):
            return unknown, False
        sequence[step] = event
    units = dict.fromkeys(TOKEN_UNITS, 0)
    latest, final, previous = None, None, 0
    for step, event in sorted(sequence.items()):
        if event["measurement"] == "cumulative":
            units = event["units"]
        elif step == previous + 1:
            units = {unit: units[unit] + value if units[unit] is not None and value is not None else None
                     for unit, value in event["units"].items()}
        else:
            units = reported_token_units(None)
        latest = {**event, "units": units}
        if event["settlement_state"] == "final":
            final = latest
        previous = step
    return final or latest, True


def _ref(value):
    return digest(value) if isinstance(value, str) and 1 <= len(value) <= 256 else None


def tool_round_usage(state, parent_key):
    """Project the local host round journal, including requests awaiting reconciliation."""
    models, tools = state.get("model_requests"), state.get("tool_requests")
    if not isinstance(models, list) or not isinstance(tools, dict) or len(models) > 3 or len(tools) > 12:
        return {}
    rounds = [
        {"request_key": digest([parent_key, index]), "parent_request_key": parent_key,
         "settlement_state": "final" if model.get("outcome") == "observed" else "unknown",
         "units": reported_token_units(model.get("usage") if model.get("outcome") == "observed" else None),
         **_round_details(model)}
        for index, model in enumerate(models) if isinstance(model, dict)
    ]
    submissions, reuses = [], []
    for tool in tools.values():
        if not isinstance(tool, dict) or not _is_hash(tool.get("operation_key")):
            continue
        if tool.get("outcome") not in ("succeeded", "failed", "unknown"):
            continue
        row = {"request_key": tool["operation_key"], "parent_request_key": parent_key, "outcome": tool["outcome"]}
        if "reused_from" in tool:
            reuses.append({**row, "reused_from": tool["reused_from"]})
        else:
            submissions.append({**row, "provider": _reported_provider(tool.get("provider_usage")),
                                **_tool_details(tool)})
    return {"local_model_rounds": rounds, "tool_submissions": submissions,
            **({"tool_reuses": reuses} if reuses else {}),
            **_context_limits(state)}


def observed_children(value):
    """The view exposes only bounded identifiers, unit counts and settlement states."""
    value = value if isinstance(value, dict) else {}
    provider = _reported_provider(value.get("provider"))
    remaining = _MAX_CHILD_REQUESTS - len(provider["requests"])
    submissions = []
    for row in _rows(value.get("tool_submissions"), 12):
        inner = _reported_provider(row.get("provider"), remaining)
        remaining -= len(inner["requests"])
        outcome = row.get("outcome")
        submissions.append({
            "request_key": row["request_key"], "parent_request_key": row["parent_request_key"],
            "outcome": outcome if outcome in ("succeeded", "failed", "unknown") else "unknown",
            "provider": inner,
            **_tool_details(row),
        })
    sources = {(row["parent_request_key"], row["request_key"]): row["outcome"] for row in submissions}
    reuses = [
        {key: row[key] for key in ("request_key", "parent_request_key", "outcome", "reused_from")}
        for row in _rows(value.get("tool_reuses"), 12 - len(submissions))
        if _is_hash(row.get("reused_from")) and row["request_key"] != row["reused_from"]
        and (row["parent_request_key"], row["request_key"]) not in sources
        and row.get("outcome") is not None
        and sources.get((row["parent_request_key"], row["reused_from"])) == row["outcome"]
    ]
    usable_at = safe_duration(value.get("usable_result_ms"))
    return {
        "provider": provider,
        "local_model_rounds": [
            {**_project_request(row), **_round_details(row)}
            for row in _rows(value.get("local_model_rounds"), 3)
        ],
        "tool_submissions": submissions,
        **({"tool_reuses": reuses} if reuses else {}),
        **_context_limits(value),
        **({"response_repair": "json_fence"} if value.get("response_repair") == "json_fence" else {}),
        **({"usable_result_ms": usable_at} if usable_at is not None else {}),
    }


def _tool_details(row):
    details = {}
    if observed := safe_observation(row.get("tool_observation")):
        details["tool_observation"] = observed
    window = row.get("dispatch_window")
    if isinstance(window, dict):
        index, start, end = (number(window.get(key)) for key in ("round", "start_ns", "end_ns"))
        if index in (1, 2, 3) and start is not None and end is not None and 0 <= start < end <= 86_400_000_000_000:
            details["dispatch_window"] = {"round": index, "start_ns": start, "end_ns": end}
    return details


def _round_details(row):
    return {key: safe for key, clean in (("context", safe_context), ("finish", safe_finish))
            if (safe := clean(row.get(key))) is not None}


def _context_limits(value):
    projected = {}
    if limit := safe_context_limit(value.get("context_limit")):
        projected["context_limit"] = limit
    if (budget := safe_token_budget(value.get("token_budget_refusal"))) and (
        budget["input_estimate_tokens"] + budget["output_reserve_tokens"] > budget["context_tokens"]
    ):
        projected["token_budget_refusal"] = budget
    if shortfall := token_budget_issue(value.get("token_budget_shortfall")):
        projected["token_budget_shortfall"] = shortfall
    if value.get("context_rejection") == "missing_required_output":
        projected["context_rejection"] = "missing_required_output"
    return projected


def retain_host_receipt(state, session_id, task, attempt, receipt):
    scope = task["scope"]
    binding = state["bindings"][task["step"]]
    observed = submitted_tool(binding, scope["arguments"])
    if receipt["outcome"] == "succeeded" and not scope.get("model_profile"):
        observed = received_tool(observed, receipt["outputs"], receipt["outputs_hash"])
    entry = {
        "request_key": task["idempotency_key"],
        "graph_session_id": session_id,
        "node": task["step"],
        "attempt": attempt,
        "outcome": receipt["outcome"],
        "receipt_fingerprint": digest(receipt["provider_receipt"]),
        "usage": observed_children(receipt.get("efficiency_usage")),
        "tool_observation": observed,
    }
    entries = state.setdefault("efficiency_external", [])
    retained = number(state.get("efficiency_external_bytes"))
    if retained is None:
        retained = sum(_encoded_size(row) for row in entries)
    entries.append(entry)
    retained += _encoded_size(entry)
    while entries and (len(entries) > 128 or retained > _MAX_GRAPH_EVIDENCE_BYTES):
        retained -= _encoded_size(entries.pop(0))
        state["efficiency_external_truncated"] = True
    state["efficiency_external_bytes"] = retained if entries else 0


def _encoded_size(entry):
    return len(canonical(entry).encode("utf-8"))


def _reported_provider(value, limit=_MAX_CHILD_REQUESTS):
    rows = value.get("requests") if isinstance(value, dict) else None
    if not isinstance(rows, list):
        return {"coverage": "unknown", "provider_requests": None, "requests": []}
    requests = [_project_request(row) for row in _rows(rows, limit)]
    coverage = value.get("coverage")
    complete = (coverage in ("reported", "observed_local") and len(requests) == len(rows)
                and number(value.get("provider_requests")) == len(requests))
    if not complete:
        coverage = "unknown" if coverage == "unknown" and not requests else "partial"
    return {"coverage": coverage, "provider_requests": len(requests) if complete else None,
            "known_provider_requests": len(requests), "requests": requests}


def _rows(value, limit):
    if isinstance(value, list):
        return [row for row in value[:limit] if isinstance(row, dict)
                and _is_hash(row.get("request_key")) and _is_hash(row.get("parent_request_key"))]
    return []


def _is_hash(value):
    return isinstance(value, str) and _FINGERPRINT.fullmatch(value) is not None


def _project_request(row):
    units = row.get("units")
    state = row.get("settlement_state")
    metering = safe_metering(row.get("metering"), projected=True) if state == "final" else None
    return {
        "request_key": row["request_key"],
        "parent_request_key": row["parent_request_key"],
        **{field: row[field] for field in ("item_fingerprint", "provider_fingerprint", "model_fingerprint")
           if _is_hash(row.get(field))},
        "normalizer_version": 2 if metering is not None else 1,
        "sequence": number(row.get("sequence")),
        "settlement_state": state if state in ("pending", "final", "unknown") else "unknown",
        "units": {field: number(units.get(field)) if state == "final" and isinstance(units, dict) else None
                  for field in TOKEN_UNITS},
        **({"metering": metering} if metering is not None else {}),
        **({"metering_status": "unknown"} if metering is None and state == "final"
           and ("metering" in row or row.get("metering_status") == "unknown") else {}),
    }
