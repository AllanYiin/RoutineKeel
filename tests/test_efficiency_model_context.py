"""Scope prompt measurements to transport facts and validated model output."""

import json

from flow_base.efficiency.model_context import (
    context_findings,
    measure_context,
    safe_context,
)


def test_context_measurements_report_inline_media_large_schema_and_duplicate_instructions():
    body = {
        "messages": [{"role": "system", "content": "保留引文。\n保留引文。"},
                     {"role": "user", "content": "data:image/png;base64,abcd"}],
        "tools": [{"name": "a", "fields": "a" * 100}, {"name": "b", "fields": "b" * 100}],
    }
    encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
    context = measure_context(body, encoded, 0)
    assert context["request_bytes"] == len(encoded)
    assert context["inline_media_encoded_bytes"] == 4
    assert context["duplicate_system_lines"] == 1
    assert "保留引文" not in json.dumps(context, ensure_ascii=False)
    assert safe_context({**context, "prompt": "never retain raw content"}) == context

    report = {"graph": {"external_operations": [{"request_key": "a" * 64, "outcome": "succeeded",
        "local_model_rounds": [{"settlement_state": "final", "units": {"input_total": 64}, "context": context}]}]}}
    verdicts = {row["rule_id"]: row["verdict"] for row in context_findings(report)}
    assert [verdicts[rule] for rule in ("CTX-03", "CTX-04", "CTX-06")] == ["warning"] * 3
    assert verdicts["CTX-10"] == "needs_evidence"


def test_invalid_context_counts_cannot_create_a_retention_claim():
    body = {"messages": [{"role": "system", "content": "Keep references."}]}
    context = measure_context(body, b"{}", 0)
    assert safe_context({**context, "retained_tool_replies": 1}) is None
    assert safe_context({**context, "request_bytes": True}) is None


def test_projection_evidence_requires_a_matching_round_and_reports_missing_output():
    context = measure_context({"messages": [{"role": "system", "content": "Instructions"},
                                            {"role": "tool", "content": "{}"}]}, b"request", 0)
    projection = {"replies": 1, "required_fields": 2, "retained_fields": 2,
                  "diagnostic_fields_omitted": 1, "diagnostic_bytes_omitted": 300}
    context = safe_context({**context, "tool_projection": {**projection, "raw": "private"}})
    assert context["tool_projection"] == projection
    assert "tool_projection" not in safe_context({**context, "tool_projection": {**projection, "replies": 2}})
    operation = {"request_key": "a" * 64, "outcome": "failed", "context_rejection": "missing_required_output",
                 "local_model_rounds": [{"settlement_state": "final", "units": {}, "context": context}]}
    rules = {row["rule_id"]: row for row in context_findings({"graph": {"external_operations": [operation]}})}
    assert rules["CTX-08"]["verdict"] == "pass"
    assert rules["CTX-09"]["verdict"] == "blocked"
