"""Bounded model request measurements without retaining prompt contents."""

import re

from ..runtime import digest

_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_INLINE_MEDIA = re.compile(r"data:(?:image|audio|video)/[a-z0-9.+-]{1,64};base64,([A-Za-z0-9+/=_-]+)", re.I)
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
    return {**{key: value[key] for key in _COUNTS}, **additional, "system_fingerprint": fingerprint}


def safe_duration(value):
    return value if type(value) in (int, float) and 0 <= value <= 86_400_000 else None


def safe_context_limit(value):
    if not isinstance(value, dict):
        return None
    size, limit = value.get("request_bytes"), value.get("limit_bytes")
    if type(size) is int and type(limit) is int and 1_024 <= limit <= 2 * 1024**2 and limit < size <= 2**53 - 1:
        return {"request_bytes": size, "limit_bytes": limit}
    return None


def context_findings(report):
    operations = (report.get("graph") or {}).get("external_operations", [])
    scopes, changed, stable, reused, limited, counted = [], [], [], [], [], []
    media, tool_definitions, duplicates, repaired = [], [], [], []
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
        if limit := operation.get("context_limit"):
            limited.append({"request_key": key, "outcome": operation["outcome"], **limit})
        if operation.get("response_repair") == "json_fence" and operation["outcome"] == "succeeded":
            repaired.append(key)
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
        _finding("CTX-10", "blocked" if limited else "needs_evidence",
                 {"byte_limit_refusals": limited, "provider_counts": counted}),
        _finding("LLM-07", "pass" if repaired else "needs_evidence",
                 {"validated_json_fence_repairs": repaired}),
    ]


def _verdict(rows, warning):
    return "warning" if warning else "pass" if rows else "needs_evidence"


def _finding(rule, verdict, evidence):
    return {"rule_id": rule, "rule_version": 1, "scope": "local_host_model_context",
            "verdict": verdict, "evidence": evidence}
