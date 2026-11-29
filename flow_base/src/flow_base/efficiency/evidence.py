"""Versioned, content-free evidence captured at workflow receipt boundaries."""

import re

from ..runtime import digest
from ..usage import FIELDS, normalize_usage, number
from .log import retained_events

TOKEN_UNITS = (*FIELDS, "cache_creation_input", "reasoning_output")
DIRECT_API_SCOPE = "registered_workflow_api"
_REQUEST_KEY = re.compile(r"[0-9a-f]{64}")
_PRICE_FIELDS = ("provider_fingerprint", "model_fingerprint", "pricing_fingerprint")
_HOST_THREAD_UNITS = ("input_tokens", "cached_input_tokens", "uncached_input_tokens",
                      "output_tokens", "reasoning_output_tokens")


def registered_usage_receipt(request_id, reported_usage, *, pending, step_id, attempt_id,
                             reserve_micro_usd=None, estimate_micro_usd=None, graph_node=None, pricing=None):
    """Normalize only provider numbers that belong to this registered request."""
    units = reported_token_units(None if pending else reported_usage)
    return {
        "schema_version": 1,
        "source_scope": DIRECT_API_SCOPE,
        "request_key": digest([DIRECT_API_SCOPE, str(request_id)]),
        "settlement_state": "pending" if pending else "final",
        "step_id": step_id,
        "step_attempt_id": attempt_id,
        **({"graph_session_id": graph_node[0], "graph_node_id": graph_node[1],
            "graph_attempt": graph_node[2]} if graph_node else {}),
        "units": units,
        "reserve_micro_usd": number(reserve_micro_usd) if pending else None,
        "estimate_micro_usd": number(estimate_micro_usd) if not pending else None,
        **({"pricing": dict(zip(_PRICE_FIELDS, price, strict=True))} if (price := _pricing_key(pricing)) else {}),
    }


def reported_token_units(reported_usage):
    usage = reported_usage if isinstance(reported_usage, dict) else {}
    units = normalize_usage(usage)
    details = usage.get("output_tokens_details", usage.get("completion_tokens_details"))
    reasoning = number(details.get("reasoning_tokens")) if isinstance(details, dict) else None
    if reasoning is not None and units["output"] is not None and reasoning > units["output"]:
        reasoning = None
    units.update(cache_creation_input=number(usage.get("cache_creation_input_tokens")),
                 reasoning_output=reasoning)
    return units


def replay_registered_usage(receipts):
    """Recompute totals from the latest final receipt for each direct API request."""
    requests = {}
    seen = set()
    duplicates = 0
    for receipt in receipts:
        if not isinstance(receipt, dict) or receipt.get("schema_version") != 1:
            continue
        if receipt.get("source_scope") != DIRECT_API_SCOPE:
            continue
        key = receipt.get("request_key")
        state = receipt.get("settlement_state")
        units = receipt.get("units")
        if not isinstance(key, str) or not _REQUEST_KEY.fullmatch(key):
            continue
        if state not in ("pending", "final") or not isinstance(units, dict):
            continue
        units = {unit: number(units.get(unit)) if state == "final" else None for unit in TOKEN_UNITS}
        reserve = number(receipt.get("reserve_micro_usd")) if state == "pending" else None
        estimate = number(receipt.get("estimate_micro_usd")) if state == "final" else None
        price = _pricing_key(receipt.get("pricing"))
        identity = key, state, tuple(units.values()), reserve, estimate, price
        if identity in seen:
            duplicates += 1
            continue
        seen.add(identity)
        previous = requests.get(key)
        if previous is None or state == "final":
            requests[key] = state, units, reserve, estimate, price

    price_groups = {}
    for state, units, reserve, estimate, price in requests.values():
        if price is not None:
            group = price_groups.setdefault(price, {"pending_reservations": [], "settled_estimates": [],
                                                    "units": {unit: [] for unit in TOKEN_UNITS}})
            key = "pending_reservations" if state == "pending" else "settled_estimates"
            group[key].append(reserve if state == "pending" else estimate)
            for unit, value in units.items():
                group["units"][unit].append(value)
    return {
        "source_scope": DIRECT_API_SCOPE,
        "registered_requests": len(requests),
        "pending_requests": sum(state == "pending" for state, _, _, _, _ in requests.values()),
        "normalized_receipts": sum(state == "final" and units["input_total"] is not None
                                   for state, units, _, _, _ in requests.values()),
        "deduplicated_receipts": duplicates,
        "units": {
            unit: _unit_totals([units[unit] for _, units, _, _, _ in requests.values()])
            for unit in TOKEN_UNITS
        },
        "cost_estimates": {
            "unit": "micro_usd",
            "basis": "configured_rates",
            "pending_reservations": _unit_totals([
                reserve for state, _, reserve, _, _ in requests.values() if state == "pending"
            ]),
            "settled_estimates": _unit_totals([
                estimate for state, _, _, estimate, _ in requests.values() if state == "final"
            ]),
            "provider_charge": None,
        },
        **({"pricing_observations": [
            {**dict(zip(_PRICE_FIELDS, price, strict=True)), "currency": "USD", "unit": "micro_usd",
             "units": {key: _unit_totals(values) for key, values in group["units"].items()},
             **{key: _unit_totals(group[key]) for key in ("pending_reservations", "settled_estimates")}}
            for price, group in sorted(price_groups.items())
        ], "requests_without_pricing_id": sum(price is None for _, _, _, _, price in requests.values())}
           if price_groups else {}),
    }


def _pricing_key(value):
    if not isinstance(value, dict):
        return None
    parts = tuple(value.get(field) for field in _PRICE_FIELDS)
    return parts if all(isinstance(item, str) and _REQUEST_KEY.fullmatch(item) for item in parts) else None


def inspect_usage(folder, run_id, *, attempt_id=None, graph_node=None):
    """Read bounded lifecycle logs without initializing or changing the workspace."""
    retained = []
    known_empty = False
    host_usage = None
    events, truncated = retained_events(folder, "events", run_id, {"workflow_finished", "token_usage_updated"})
    for event in events:
        usage = event.get("token_usage")
        if isinstance(usage, dict):
            host_usage = usage.get("host_agent_usage")
            if attempt_id is None and graph_node is None and event["event"] == "workflow_finished":
                known_empty = (usage.get("scope") == DIRECT_API_SCOPE
                               and number(usage.get("registered_requests")) == 0)
        receipt = event.get("efficiency_usage")
        if (isinstance(receipt, dict) and (attempt_id is None or receipt.get("step_attempt_id") == attempt_id)
                and (graph_node is None or graph_node == (receipt.get("graph_session_id"), receipt.get("graph_node_id")))):
            retained.append(receipt)

    summary = replay_registered_usage(retained)
    observed = summary["registered_requests"] > 0
    partial = summary["pending_requests"] > 0 or any(
        summary["units"][unit]["missing_receipts"] for unit in ("input_total", "output")
    )
    totals = [*summary["units"].values(), summary["cost_estimates"]["pending_reservations"],
              summary["cost_estimates"]["settled_estimates"]]
    totals.extend(row[field] for row in summary.get("pricing_observations", [])
                  for field in ("pending_reservations", "settled_estimates"))
    totals.extend(total for row in summary.get("pricing_observations", []) for total in row["units"].values())
    if truncated:
        for unit in totals:
            unit["total"] = None
    elif known_empty and not observed:
        for unit in totals:
            unit["total"] = 0
    if truncated or partial:
        summary["coverage"] = "partial"
    else:
        summary["coverage"] = "observed" if observed or known_empty else "unknown"
    summary["evidence_watermark"] = digest([retained, known_empty, truncated]) if retained or known_empty else None
    return {
        DIRECT_API_SCOPE: summary,
        "host_thread": _host_observation(host_usage),
        "unregistered_external_calls": {"coverage": "unknown", "provider_requests": None},
    }


def _host_observation(usage):
    result = {"coverage": "unknown", "run_attribution": "unknown", "observed_delta": None}
    if not isinstance(usage, dict) or usage.get("scope") != "codex_thread":
        return result
    delta = usage.get("run_delta")
    if usage.get("delta_status") == "observed" and isinstance(delta, dict):
        result["coverage"] = "observed_thread"
        result["observed_delta"] = {unit: number(delta.get(unit)) for unit in _HOST_THREAD_UNITS}
    return result


def _unit_totals(values):
    known = [value for value in values if value is not None]
    subtotal = sum(known)
    return {
        "total": subtotal if values and len(known) == len(values) else None,
        "known_subtotal": subtotal,
        "missing_receipts": len(values) - len(known),
    }
