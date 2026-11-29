"""Direct usage receipts retain Run ownership across inspection and replay."""

import asyncio
import json
import sys
import uuid
from pathlib import Path

import pytest
from flow_base.core.run_context import RunContext, activate
from flow_base.core.service import WorkflowService
from flow_base.presentation import Reporter
from flow_base.runtime import FlowError, atomic_json
from test_workspace import cli


@pytest.fixture
def assessment(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOW_BASE_OUTPUT", "quiet")
    for key in ("CODEX_THREAD_ID", "FLOW_BASE_CODEX_THREAD_ID", "FLOW_BASE_CODEX_SESSION_FILE"):
        monkeypatch.delenv(key, raising=False)
    service = WorkflowService(tmp_path)
    runtime = service.workspace.runtime
    flow_id = runtime.register_flow("receipt-fixture", "1", "fixture", "Receipt fixture")
    run_id = runtime.start_run(flow_id, tmp_path / "input", tmp_path / "output")
    logdir = runtime.logs / flow_id / run_id
    reporter = Reporter("Receipt fixture", flow_id, run_id, logdir, 1, runtime)
    reporter.step_id = "dispatch"
    attempt = "attempt_" + uuid.uuid4().hex
    context = RunContext(runtime, run_id, logdir, reporter, attempt_id=attempt)
    return service, context


def test_direct_receipts_replay_late_results_and_preserve_missing_usage(assessment):
    service, context = assessment
    receipt = {"input_tokens": 20, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 4},
               "output_tokens_details": {"reasoning_tokens": 3}, "prompt": "private fixture prompt"}
    with activate(context):
        context.reporter.token_receipt("fixture-private-id", pending=True)
        context.reporter.token_receipt("fixture-private-id", receipt)
        context.reporter.token_receipt("fixture-private-id", {**receipt, "input_tokens": 25})
        context.reporter.token_receipt("fixture-private-id", receipt)
        context.reporter.token_receipt("different-request", pending=True)

    log = context.logdir / "events.jsonl"
    written = log.read_bytes()
    assert b"private fixture prompt" not in written and b"fixture-private-id" not in written
    events = [json.loads(line)["efficiency_usage"] for line in written.splitlines()]
    assert {row["step_attempt_id"] for row in events} == {context.attempt_id}
    result = service.inspect_efficiency(context.run_id, attempt_id=context.attempt_id)
    summary = result["registered_workflow_api"]
    assert summary["coverage"] == "partial"
    assert summary["registered_requests"] == 2 and summary["pending_requests"] == 1
    assert summary["units"]["input_total"] == {"total": None, "known_subtotal": 25, "missing_receipts": 1}
    assert summary["units"]["output"]["known_subtotal"] == 10
    assert summary["units"]["reasoning_output"]["known_subtotal"] == 3
    findings = {row["rule_id"]: row["verdict"] for row in result["assessment"]["findings"]}
    assert findings["COST-03"] == "needs_evidence"
    assert findings["COST-04"] == findings["COST-05"] == "pass"
    assert service.inspect_efficiency(context.run_id, attempt_id=context.attempt_id) == result
    assert log.read_bytes() == written
    previous = result["assessment"]
    with activate(context):
        context.reporter.token_receipt("different-request", {"input_tokens": 1, "output_tokens": 1})
    latest = service.inspect_efficiency(context.run_id, attempt_id=context.attempt_id)["assessment"]
    assert previous["evidence_watermark"] != latest["evidence_watermark"]
    assert previous["subject"] == latest["subject"]
    assert not {row["finding_ref"] for row in previous["findings"]} & {
        row["finding_ref"] for row in latest["findings"]
    }


def test_absent_receipt_is_unknown_and_registered_zero_requires_coverage(assessment):
    service, context = assessment
    result = service.inspect_efficiency(context.run_id)["registered_workflow_api"]
    assert result["coverage"] == "unknown" and result["units"]["input_total"]["total"] is None
    context.reporter.end({"status": "complete"})
    result = service.inspect_efficiency(context.run_id)["registered_workflow_api"]
    assert result["coverage"] == "observed" and result["units"]["input_total"]["total"] == 0
    attempt = service.inspect_efficiency(context.run_id, attempt_id=context.attempt_id)
    assert attempt["registered_workflow_api"]["coverage"] == "unknown"
