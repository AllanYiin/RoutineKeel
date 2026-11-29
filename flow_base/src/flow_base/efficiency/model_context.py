"""Bounded model request measurements without retaining prompt contents."""

import re

from ..runtime import digest

_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_INLINE_MEDIA = re.compile(r"data:(?:image|audio|video)/[a-z0-9.+-]{1,64};base64,([A-Za-z0-9+/=_-]+)", re.IGNORECASE)
_COUNTS = (
    "request_bytes", "message_count", "tool_replies", "retained_tool_replies",
    "tool_content_utf8_bytes", "tool_definition_count",
)
_OPTIONAL_COUNTS = ("inline_media_encoded_bytes", "tool_definition_bytes", "duplicate_system_lines")


def measure_context(body, payload, retained):
    messages = body["messages"]
    outputs = [item["content"] for item in messages if item["role"] == "tool"]
    system = messages[0]["content"]
    lines = [line.strip() for line in system.splitlines() if line.strip()]
    media = sum(match.end(1) - match.start(1) for item in messages
                for match in _INLINE_MEDIA.finditer(item["content"]))
    tools = body.get("tools", ())
    return {"request_bytes": len(payload), "message_count": len(messages), "tool_replies": len(outputs),
            "retained_tool_replies": retained,
            "tool_content_utf8_bytes": sum(len(item.encode("utf-8")) for item in outputs),
            "tool_definition_count": len(tools), "tool_definition_bytes": _definition_size(tools),
            "inline_media_encoded_bytes": media, "duplicate_system_lines": len(lines) - len(set(lines)),
            "system_fingerprint": digest(system)}


def _definition_size(tools):
    from ..runtime import canonical

    return len(canonical(tools).encode("utf-8")) if tools else 0


def safe_context(value):
    if not isinstance(value, dict):
        return None
    if any(type(value.get(key)) is not int or not 0 <= value[key] <= 2**53 - 1 for key in _COUNTS):
        return None
    if value["retained_tool_replies"] > value["tool_replies"] or value["tool_replies"] > value["message_count"]:
        return None
    fingerprint = value.get("system_fingerprint")
    if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
        return None
    additional = {key: value[key] for key in _OPTIONAL_COUNTS
                  if type(value.get(key)) is int and 0 <= value[key] <= 2**53 - 1}
    if (first := safe_duration(value.get("first_delta_ms"))) is not None:
        additional["first_delta_ms"] = first
    if (budget := safe_token_budget(value.get("token_budget"))) and budget["request_bytes"] == value["request_bytes"]:
        additional["token_budget"] = budget
    if (projection := safe_tool_projection(value.get("tool_projection"))) and projection["replies"] <= value["tool_replies"]:
        additional["tool_projection"] = projection
    return {**{key: value[key] for key in _COUNTS}, **additional, "system_fingerprint": fingerprint}


def safe_tool_projection(value):
    keys = ("replies", "required_fields", "retained_fields", "diagnostic_fields_omitted", "diagnostic_bytes_omitted")
    if not isinstance(value, dict) or any(type(value.get(key)) is not int or not 0 <= value[key] <= 2**53 - 1 for key in keys):
        return None
    if not (0 < value["replies"] <= value["required_fields"] and value["retained_fields"] <= value["required_fields"]):
        return None
    if bool(value["diagnostic_fields_omitted"]) != bool(value["diagnostic_bytes_omitted"]):
        return None
    return {key: value[key] for key in keys}


def safe_duration(value):
    return value if type(value) in (int, float) and 0 <= value <= 86_400_000 else None


def safe_context_limit(value):
    if not isinstance(value, dict):
        return None
    size, limit = value.get("request_bytes"), value.get("limit_bytes")
    if type(size) is int and type(limit) is int and 1_024 <= limit <= 2 * 1024**2 and limit < size <= 2**53 - 1:
        return {"request_bytes": size, "limit_bytes": limit}
    return None


def safe_token_budget(value):
    keys = ("request_bytes", "template_reserve_tokens", "input_estimate_tokens", "output_reserve_tokens", "context_tokens")
    if not isinstance(value, dict) or value.get("method") != "utf8_with_template_reserve":
        return None
    if any(type(value.get(key)) is not int or not 0 <= value[key] <= 2**53 - 1 for key in keys):
        return None
    if (value["input_estimate_tokens"] != value["request_bytes"] + value["template_reserve_tokens"]
            or not 1 <= value["output_reserve_tokens"] <= 8192 or not 0 < value["context_tokens"] <= 2**31 - 1):
        return None
    return {"method": value["method"], **{key: value[key] for key in keys}}


def token_budget_issue(value):
    if not isinstance(value, dict):
        return None
    required, context, effective = (value.get(key) for key in (
        "required_tokens", "context_tokens", "effective_context_tokens"))
    if type(required) is not int or not 0 < required <= 2**53 - 1 or type(context) is not int or not 0 < context <= 2**31 - 1:
        return None
    if effective is not None and (type(effective) is not int or not 0 <= effective <= 2**31 - 1):
        return None
    if effective is not None and required <= min(context, effective):
        return None
    return {"required_tokens": required, "context_tokens": context, "effective_context_tokens": effective}


def safe_finish(value):
    if not isinstance(value, dict) or value.get("reason") not in ("stop", "length", "unknown"):
        return None
    limit = value.get("output_limit_tokens")
    if type(limit) is int and 1 <= limit <= 8192:
        return {"reason": value["reason"], "output_limit_tokens": limit}
    return None


def context_findings(report):
    operations = (report.get("graph") or {}).get("external_operations", [])
    scopes, changed, stable, reused, limited, counted = [], [], [], [], [], []
    media, tool_definitions, duplicates, repaired = [], [], [], []
    refused_tokens, shortfalls, calibrated, finishes = [], [], [], []
    projections, missing_outputs = [], []
    for operation in operations:
        key = operation["request_key"]
        rounds = [row for row in operation.get("local_model_rounds", [])
                  if row.get("settlement_state") == "final" and row.get("context")]
        if rounds:
            observations = [row["context"] for row in rounds]
            retained = sum(row["retained_tool_replies"] for row in observations)
            scopes.append({"request_key": key, "measured_rounds": len(rounds),
                           "retained_tool_replies": retained,
                           "total_request_bytes": sum(row["request_bytes"] for row in observations)})
            if retained:
                reused.append(key)
            if len(rounds) > 1:
                targets = changed if len({row["system_fingerprint"] for row in observations}) > 1 else stable
                targets.append(key)
            counted.append({"request_key": key, "reported_prompt_tokens_by_round": [
                row["units"].get("input_total") for row in rounds
            ]})
            for entry in observations:
                if "inline_media_encoded_bytes" in entry:
                    media.append({"request_key": key, "encoded_bytes": entry["inline_media_encoded_bytes"]})
                if "tool_definition_bytes" in entry:
                    tool_definitions.append({"request_key": key, "schema_bytes": entry["tool_definition_bytes"],
                                             "request_bytes": entry["request_bytes"],
                                             "tool_count": entry["tool_definition_count"]})
                if "duplicate_system_lines" in entry:
                    duplicates.append({"request_key": key, "duplicate_lines": entry["duplicate_system_lines"]})
                if projection := entry.get("tool_projection"):
                    projections.append({"request_key": key, **projection})
        if operation.get("context_rejection") == "missing_required_output":
            missing_outputs.append(key)
        if limit := operation.get("context_limit"):
            limited.append({"request_key": key, "outcome": operation["outcome"], **limit})
        if refusal := operation.get("token_budget_refusal"):
            refused_tokens.append({"request_key": key, "outcome": operation["outcome"], **refusal})
        if shortfall := operation.get("token_budget_shortfall"):
            shortfalls.append({"request_key": key, **shortfall})
        for row in operation.get("local_model_rounds", []):
            if row.get("settlement_state") != "final":
                continue
            units = row["units"]
            if (budget := (row.get("context") or {}).get("token_budget")) and units.get("input_total") is not None:
                calibrated.append({"request_key": key, "estimated_input_tokens": budget["input_estimate_tokens"],
                                   "reported_input_tokens": units["input_total"]})
            if finish := row.get("finish"):
                finishes.append({"request_key": key, "outcome": operation["outcome"],
                                 "reported_output_tokens": units.get("output"), **finish})
        if operation.get("response_repair") == "json_fence" and operation["outcome"] == "succeeded":
            repaired.append(key)
    truncated = any(row["reason"] == "length" for row in finishes)
    exceeded = any(row["reported_output_tokens"] is not None
                   and row["reported_output_tokens"] > row["output_limit_tokens"] for row in finishes)
    validated = any(row["reason"] == "stop" and row["outcome"] == "succeeded" for row in finishes)
    drift = any(row["reported_input_tokens"] > row["estimated_input_tokens"] for row in calibrated)
    suppressed = [row for row in projections if row["diagnostic_fields_omitted"]]
    missing = any(row["retained_fields"] < row["required_fields"] for row in projections)
    return [
        _finding("CTX-01", "warning" if reused else "pass" if scopes else "needs_evidence",
                 {"operations": scopes, "retained_result_requests": reused}),
        _finding("CTX-03", _verdict(media, any(row["encoded_bytes"] for row in media)),
                 {"data_uri_media": media}),
        _finding("CTX-04", _verdict(tool_definitions, any(
            row["tool_count"] >= 2 and row["schema_bytes"] * 2 >= row["request_bytes"]
            for row in tool_definitions
        )), {"schema_measurements": tool_definitions}),
        _finding("CTX-05", "warning" if changed else "needs_evidence",
                 {"changed_prefix_requests": changed, "stable_prefix_requests": stable}),
        _finding("CTX-06", _verdict(duplicates, any(row["duplicate_lines"] for row in duplicates)),
                 {"system_instruction_observations": duplicates}),
        _finding("CTX-07", "warning" if truncated else "pass" if validated else "needs_evidence",
                 {"structured_output_rounds": finishes}),
        _finding("CTX-08", "pass" if suppressed else "needs_evidence",
                 {"diagnostic_output_omissions": suppressed}),
        _finding("CTX-09", "blocked" if missing or missing_outputs else "pass" if projections else "needs_evidence",
                 {"protected_tool_replies": projections, "required_output_refusals": missing_outputs}),
        _finding("CTX-10", "blocked" if limited or refused_tokens or shortfalls else
                 "warning" if drift else "pass" if calibrated else "needs_evidence",
                 {"byte_limit_refusals": limited, "provider_counts": counted, "token_estimates": calibrated,
                  "token_budget_refusals": refused_tokens, "observed_token_shortfalls": shortfalls}),
        _finding("LLM-04", "blocked" if exceeded else "warning" if truncated else "pass" if validated else "needs_evidence",
                 {"output_budget_rounds": finishes}),
        _finding("LLM-07", "pass" if repaired else "needs_evidence",
                 {"validated_json_fence_repairs": repaired}),
    ]


def _verdict(rows, warning):
    return "warning" if warning else "pass" if rows else "needs_evidence"


def _finding(rule, verdict, evidence):
    return {"rule_id": rule, "rule_version": 1, "scope": "local_host_model_context",
            "verdict": verdict, "evidence": evidence}
