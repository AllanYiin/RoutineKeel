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


def test_ledger_reservation_and_estimate_keep_provider_charge_unknown(assessment):
    from flow_base.contracts import LLM
    from flow_base.llm import Ledger

    service, context = assessment
    settings = LLM(enabled=True, model="fixture", pricing_verified=True, pricing_note="fixture rates",
                   input_usd_per_million=1, output_usd_per_million=2, budget_usd=1, max_calls=2)
    with activate(context):
        ledger = Ledger(context.runtime, "fixture", settings)
        request = ledger.reserve("case", 20)
        state = service.inspect_efficiency(context.run_id)["registered_workflow_api"]["cost_estimates"]
        assert state["pending_reservations"]["total"] == 20 + settings.max_output_tokens * 2
        assert state["settled_estimates"]["total"] is None
        ledger.settle(request, {"usage": {"prompt_tokens": 10, "completion_tokens": 5}})
        state = service.inspect_efficiency(context.run_id)["registered_workflow_api"]["cost_estimates"]
        assert state["pending_reservations"]["known_subtotal"] == 0
        assert state["settled_estimates"]["total"] == 20
        assert state["provider_charge"] is None
        changed = Ledger(context.runtime, "fixture", settings.model_copy(update={"output_usd_per_million": 3}))
        second = changed.reserve("case-new-price", 20)
        changed.settle(second, {"usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    estimated = service.inspect_efficiency(context.run_id)["cost_accounting"]["registered_api"]
    prices = estimated["pricing_observations"]
    assert len({row["pricing_fingerprint"] for row in prices}) == 2
    assert sorted(row["settled_estimates"]["total"] for row in prices) == [20, 25]
    assert all(row["units"]["input_total"]["total"] == 10 and row["currency"] == "USD" for row in prices)
    assert estimated["cost_estimates"]["provider_charge"] is None


def test_host_thread_delta_is_preserved_without_assigning_it_to_the_run(assessment):
    service, context = assessment
    context.reporter.emit("workflow_finished", token_usage={
        "scope": "registered_workflow_api", "registered_requests": 0,
        "host_agent_usage": {"scope": "codex_thread", "delta_status": "observed",
                             "run_delta": {"input_tokens": 100, "output_tokens": 20,
                                           "reasoning_output_tokens": 5}},
    })
    result = service.inspect_efficiency(context.run_id)
    assert result["registered_workflow_api"]["units"]["input_total"]["total"] == 0
    assert result["host_thread"]["coverage"] == "observed_thread"
    assert result["host_thread"]["observed_delta"]["input_tokens"] == 100
    assert result["host_thread"]["observed_delta"]["reasoning_output_tokens"] == 5
    assert result["host_thread"]["run_attribution"] == "unknown"
    assert result["unregistered_external_calls"]["provider_requests"] is None


def test_graph_counter_scopes_preserve_independent_units_and_exact_run_owner(assessment):
    service, context = assessment
    state_path = (context.runtime.home / "blueprint_jobs"
                  / ("job_" + context.run_id.removeprefix("run_")) / "state.json")
    state = {"run_id": context.run_id, "nodes": {
        "delegate": {
            "attempt": 1, "usage": {"model_calls": 2, "tool_calls": 1, "cost_micro_usd": 0},
            "measurement": {"elapsed_ms": 30, "model_calls": 2, "batches": [
                {"index": 1, "elapsed_ms": 10, "outcome": "succeeded", "private": "not projected"},
                {"index": 2, "elapsed_ms": 15, "outcome": "failed"},
            ]},
        },
        "opaque": {"attempt": 1},
    }}
    atomic_json(state_path, state)
    result = service.inspect_efficiency(context.run_id)["graph"]
    assert result["coverage"] == "observed_nodes"
    measured, unknown = result["nodes"]
    assert measured["units"]["model_calls"] == 2 and measured["units"]["tool_calls"] == 1
    assert measured["measured_batches"] == 2 and "private" not in json.dumps(result)
    assert unknown["units"]["model_calls"] is None
    atomic_json(state_path, {**state, "run_id": "run_" + "0" * 32})
    assert service.inspect_efficiency(context.run_id)["graph"]["coverage"] == "unknown"


def test_graph_portable_execution_links_worker_and_api_receipts_to_node_attempt(assessment, monkeypatch):
    from flow_base.efficiency.device import record_device
    from flow_base.graph import qualification
    from flow_base.graph.session import GraphSession

    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    runtime = context.runtime
    session = GraphSession(runtime, "job_" + context.run_id.removeprefix("run_"))
    node = {"id": "compute", "kind": "task", "capability": "fixture.compute",
            "inputs": {"source": {"source": "input://text", "port": {"type": "string"}}},
            "outputs": {"result": {"type": "string"}}}
    state = {"run_id": context.run_id, "efficiency_step_attempt": context.attempt_id,
             "plan": {"graph": {"quality_contract": {}}}, "audit": [], "history": [],
             "nodes": {"compute": {"attempt": 0}}, "inputs": {"text": "sample"},
             "bindings": {"compute": {"provider": "portable_local", "qualification_receipt": "fixture"}}}

    def execute(_binding, _node, values, _parameters, **_scope):
        record_device(runtime, {"action": "fixture_inference", "requested_device": "auto", "device": "cpu"},
                      {"observed": "cpu", "executed": 1, "cached": 0}, context, elapsed_ms=1)
        context.reporter.token_receipt("fixture-graph-request", {"input_tokens": 2, "output_tokens": 1})
        return {"result": values["source"].upper()}

    monkeypatch.setattr(qualification, "execute_local", execute)
    with activate(context):
        session.execute(state, node)
        context.reporter.token_receipt("unrelated-request", {"input_tokens": 99, "output_tokens": 9})
    result = service.inspect_efficiency(context.run_id, node_path="compute", attempt_id=context.attempt_id)
    observed, = result["worker_devices"]
    assert observed["graph_node_id"] == "compute" and observed["graph_attempt"] == 1
    assert observed["graph_session_id"] == session.id and observed["parent_span_id"] == context.span_id
    assert observed["selected_device"] == observed["observed_device"] == "cpu"
    assert result["registered_workflow_api"]["units"]["input_total"]["total"] == 2
    assert state["nodes"]["compute"]["outputs"] == {"result": "SAMPLE"}


def test_device_evidence_separates_worker_actions_and_cache_only_responses(assessment):
    from flow_base.efficiency.device import record_device

    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    with activate(context):
        record_device(context.runtime, {"action": "prepare_audio"},
                      {"observed": "cpu", "executed": 1, "cached": 0}, context, elapsed_ms=35)
        record_device(context.runtime, {"action": "transcribe", "device": "cuda"},
                      {"observed": "cpu", "executed": 1, "cached": 1}, context, elapsed_ms=12)
        record_device(context.runtime, {"action": "transcribe", "device": "cuda"},
                      {"observed": "cpu", "executed": 0, "cached": 2}, context, elapsed_ms=4)
    result = service.inspect_efficiency(context.run_id, attempt_id=context.attempt_id)
    separator, transcription, reused = result["worker_devices"]
    assert separator["worker_action"] == "prepare_audio" and separator["duration_ms"] == 35
    assert separator["observed_device"] == "cpu"
    assert transcription["device_verdict"] == "device_mismatch" and transcription["cached_items"] == 1
    assert reused["device_verdict"] == "not_applicable" and reused["observed_device"] is None
    assert result["assessment"]["findings"][0]["verdict"] == "warning"


def test_worker_performance_uses_the_actual_child_process_and_keeps_a_failed_child(assessment, monkeypatch, tmp_path):
    service, context = assessment
    runtime = context.runtime
    context.event_sink = context.reporter.event_recorder
    child = tmp_path / "performance_worker.py"
    child.write_text(
        """import json, os, sys, time
from pathlib import Path
request = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
assert request['collect_performance'] is True
if request.get('fail'):
    raise SystemExit(73)
samples = []
for size in [64] * 22 + [4096] * 2:
    started = time.monotonic_ns()
    sample = bytearray(size)
    prepared = time.monotonic_ns()
    sum(sample)
    completed = time.monotonic_ns()
    samples.append({'size': size, 'prepare_ms': (prepared - started) / 1e6,
                    'inference_ms': (completed - prepared) / 1e6})
Path(request['response_path']).write_text(json.dumps({
    'worker_process': {'pid': os.getpid(), 'parent_pid': os.getppid()},
    'execution_device': {'observed': 'cpu', 'executed': len(samples), 'cached': 0},
    'execution_performance': {
        'schema_version': 1, 'unit': 'bytes', 'timing_basis': 'blocking_completion',
        'completed_items': len(samples), 'cached_items': 0, 'model_loads': 1,
        'batches': len(samples), 'single_item_batches': len(samples), 'item_samples': samples,
        'prompt': 'not recorded',
    },
}), encoding='utf-8')
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(runtime, "environment", lambda _: (tmp_path / ("a" * 24), Path(sys.executable)))
    runtime.workers["fixture"] = str(child)
    request = {"action": "fixture_compute", "device": "cpu"}
    with activate(context):
        result = runtime.worker("fixture", request)
        with pytest.raises(FlowError) as error:
            runtime.worker("fixture", {**request, "fail": True})
    assert error.value.code == "PROCESS_FAILED"
    report = service.inspect_efficiency(context.run_id, attempt_id=context.attempt_id)
    good, lost = report["worker_performance"]["workers"]
    assert good["worker_process"]["pid"] == result["worker_process"]["pid"]
    assert len(good["worker_process"]["identity"]) == 64
    assert len(good["profile_fingerprint"]) == 64
    assert good["worker_process"]["token"] != lost["worker_process"]["token"]
    assert report["worker_performance"]["coverage"] == "observed"
    assert good["execution"]["sample_coverage"] == "complete"
    assert good["execution"]["counts"]["model_loads"] == 1
    assert good["execution"]["item_samples"][-1]["size"] == 4096
    assert lost["worker_process"]["failure_code"] == "PROCESS_FAILED" and lost["execution"] is None
    assert lost["worker_process"]["pid"] is None and lost["worker_process"]["launcher_pid"]
    assert "not recorded" not in json.dumps(report)
    rules = {row["rule_id"]: row for row in report["assessment"]["findings"]}
    assert rules["QA-03"]["verdict"] == "needs_evidence"
    assert rules["QA-03"]["evidence"]["observations"][0]["p95_ms"] is not None
    assert service.inspect_efficiency(context.run_id, attempt_id="attempt_" + "0" * 32)["worker_performance"]["workers"] == []


def test_retained_logs_bound_scope_and_deduplicate_events(assessment):
    service, context = assessment
    event = context.reporter.event_recorder.record("step.finished", step_attempt_id=context.attempt_id,
                                                   attributes={"step_id": "copy", "device_applicability": "not_applicable",
                                                               "prompt": "never log this raw value"})
    context.reporter.event_recorder.append(event)
    assert b"never log" not in (context.logdir / "flight.jsonl").read_bytes()
    result = service.inspect_efficiency(context.run_id)
    assert len(result["worker_devices"]) == 1
    assert result["assessment"]["findings"][0]["verdict"] == "not_applicable"
    atomic_json(context.logdir / "flight_manifest.json", {"truncated": True})
    partial = service.inspect_efficiency(context.run_id)
    assert partial["device_coverage"] == "partial"
    assert partial["assessment"]["findings"][-1]["verdict"] == "warning"


def test_worker_time_share_requires_observed_devices_and_nonoverlapping_clock(assessment):
    from flow_base.efficiency.assessment import assess_run

    service, context = assessment
    report = service.inspect_efficiency(context.run_id)
    cpu = {"scope": "worker_execution", "worker_action": "separate", "device_verdict": "observed",
           "observed_device": "cpu", "executed_items": 1, "elapsed_ms": 1100, "duration_ms": 100,
           "process_id": 17}
    gpu = {"scope": "worker_execution", "worker_action": "infer", "device_verdict": "observed",
           "observed_device": "cuda", "executed_items": 8, "elapsed_ms": 1150, "duration_ms": 50,
           "process_id": 17}
    report.update(worker_devices=[cpu, gpu], device_coverage="observed")
    hot = assess_run(report)["findings"][1]
    assert hot["verdict"] == "warning" and hot["evidence"]["cpu_share_percent"] == 66.67
    gpu["duration_ms"] = 60
    overlap = assess_run(report)["findings"][1]
    assert overlap["verdict"] == "needs_evidence" and overlap["evidence"]["total_ms"] is None


def test_provider_cumulative_receipt_overrides_deltas_across_replay():
    from flow_base.efficiency.children import provider_children

    first = {"request_id": "request", "sequence": 1, "measurement": "delta",
             "settlement_state": "pending", "usage": {"input_tokens": 20, "output_tokens": 2}}
    second = {**first, "sequence": 2, "usage": {"input_tokens": 3, "output_tokens": 1}}
    final = {**first, "sequence": 3, "measurement": "cumulative", "settlement_state": "final",
             "usage": {"input_tokens": 23, "output_tokens": 3}}
    corrected = {**final, "sequence": 4, "usage": {"input_tokens": 24, "output_tokens": 3}}
    metadata = {"routinekeel/usage": {"schema_version": 1, "coverage": "complete",
                                     "requests": [first, second, final, corrected, first, final]}}
    result = provider_children(metadata, "a" * 64)
    assert result["provider_requests"] == 1
    usage, = result["requests"]
    assert usage["sequence"] == 4 and usage["units"]["input_total"] == 24
    assert usage["units"]["output"] == 3
    conflict = {**corrected, "usage": {"input_tokens": 25, "output_tokens": 3}}
    metadata["routinekeel/usage"]["requests"].append(conflict)
    result = provider_children(metadata, "a" * 64)
    assert result["coverage"] == "partial" and result["provider_requests"] is None
    assert result["requests"][0]["units"]["input_total"] is None


def test_metering_corrections_remain_exact_and_conflicts_clear_the_amount():
    from flow_base.efficiency.children import observed_children, provider_children

    pending = {"request_id": "private-request", "provider": "private-provider", "sequence": 1,
               "settlement_state": "pending", "metering": {"quantities": {"image": 300}}}
    first = {**pending, "sequence": 2, "settlement_state": "final",
             "metering": {"service": "private-images", "pricing_version": "private-price", "outcome": "cancelled",
                          "quantities": {"image": 3},
                          "charge": {"amount": "0.300", "currency": "TWD", "basis": "provider_reported"}}}
    corrected = {**first, "sequence": 3, "metering": {**first["metering"], "quantities": {"image": 1},
                                                     "charge": {**first["metering"]["charge"], "amount": "0.100"}}}
    report = {"schema_version": 1, "coverage": "complete", "requests": [pending, first, corrected, first]}
    meta = {"routinekeel/usage": report}
    settled = observed_children({"provider": provider_children(meta, "a" * 64)})["provider"]
    receipt, = settled["requests"]
    assert receipt["metering"]["charge"]["amount"] == "0.1"
    assert receipt["metering"]["quantities"] == {"image": "1"} and receipt["metering"]["outcome"] == "cancelled"
    assert receipt["units"]["input_total"] is None and "private-" not in json.dumps(settled)
    report["requests"].append({**corrected, "metering": first["metering"]})
    conflict = provider_children(meta, "a" * 64)
    assert conflict["coverage"] == "partial" and "metering" not in conflict["requests"][0]


def test_metering_subtotals_deduplicate_and_keep_non_token_and_currency_separate(assessment):
    from flow_base.efficiency.children import provider_children
    from flow_base.efficiency.cost_accounting import cost_accounting

    service, context = assessment
    report = service.inspect_efficiency(context.run_id)
    provider = provider_children({"routinekeel/usage": {"schema_version": 1, "coverage": "complete", "requests": [
        {"request_id": "image", "settlement_state": "final", "provider": "external",
         "metering": {"service": "image", "quantities": {"image": 4},
                      "charge": {"amount": "10.25", "currency": "TWD", "basis": "provider_reported"}}},
        {"request_id": "audio", "settlement_state": "final", "provider": "external",
         "metering": {"service": "audio", "quantities": {"second": "1.75"},
                      "charge": {"amount": "0.01", "currency": "USD", "basis": "estimated"}}},
    ]}}, "a" * 64)
    operation = {"provider": provider, "tool_submissions": [], "outcome": "succeeded", "local_model_rounds": []}
    report["graph"] = {"coverage": "observed_nodes", "external_operations": [operation, operation]}
    result = cost_accounting(report, {"state": "review_required", "qualified_deliveries": 0})
    observed = result["tool_providers"]
    assert observed["known_requests"] == 2 and observed["deduplicated_requests"] == 2
    assert {row["unit"]: row["known_quantity"] for row in observed["provider_quantities"]} == {"image": "4", "second": "1.75"}
    assert {row["currency"]: row["known_amount"] for row in observed["provider_charges"]} == {"TWD": "10.25", "USD": "0.01"}
    assert result["provider_charges_per_qualified_delivery"] is None


def test_child_receipts_share_retention_budget_across_one_dispatch():
    from flow_base.efficiency.children import observed_children, provider_children

    def report(prefix, size, parent):
        return provider_children({"routinekeel/usage": {"schema_version": 1, "coverage": "complete", "requests": [
            {"request_id": f"{prefix}-{index}", "settlement_state": "final", "usage": {"input_tokens": 1}}
            for index in range(size)
        ]}}, parent)

    outer, inner = "a" * 64, "b" * 64
    result = observed_children({"provider": report("direct", 200, outer), "tool_submissions": [
        {"request_key": inner, "parent_request_key": outer, "outcome": "succeeded", "provider": report("inner", 100, inner)},
    ]})
    assert result["provider"]["provider_requests"] == 200
    provider = result["tool_submissions"][0]["provider"]
    assert provider["provider_requests"] is None and provider["coverage"] == "partial"
    assert len(provider["requests"]) == 56


def test_cli_and_mcp_return_the_same_registered_receipt_summary(assessment):
    mcp = pytest.importorskip("mcp")
    service, context = assessment
    with activate(context):
        context.reporter.token_receipt("fixture", {"input_tokens": 10, "output_tokens": 2})
    root = service.workspace.root
    cli_result = cli(root, "efficiency", "inspect", "--run", context.run_id, "--attempt", context.attempt_id)

    async def check():
        server = mcp.StdioServerParameters(command=sys.executable,
            args=["-m", "flow_base", "--workspace", str(root), "mcp-stdio"])
        async with mcp.Client(server) as client:
            response = await client.call_tool("efficiency_inspect", {
                "run_id": context.run_id, "attempt_id": context.attempt_id,
            })
            assert not response.is_error
            assert json.loads(response.content[0].text) == cli_result

    asyncio.run(check())


@pytest.mark.parametrize("kind", ["design", "completion"])
def test_work_query_projects_qualification_without_attributing_it_to_runs(assessment, kind):
    from flow_base.blueprints.completion_store import CompletionStore

    service, context = assessment
    work_id = kind + "_" + uuid.uuid4().hex
    state = {
        "work_id": work_id, "revision": 1, "updated_at": "2026-11-29T00:00:00Z", "status": "qualifying",
        "qualification": {"transcribe": {"report": {
            "verdict": "NOT_RUN", "environment_fingerprint": "a" * 64, "case_hash": "b" * 64,
            "conformance": {"cases": [
                {"id": "case", "status": "NOT_RUN", "elapsed_ms": 10, "inputs": "private sample"},
            ]},
        }}},
    }
    store = CompletionStore(context.runtime)
    store.save(state, "work-fixture", "fixture-hash")
    accepted = store.observe(work_id)
    result = cli(service.workspace.root, "efficiency", "inspect", "--work", work_id)["result"]
    assert result["revision"] == 1 and result["coverage"] == "qualification"
    observed, = result["qualifications"]
    assert observed["scope"] == "target_qualification"
    assert observed["cases"] == [{"case_id": "case", "status": "NOT_RUN", "elapsed_ms": 10}]
    assert observed["environment_fingerprint"] == "a" * 64 and "run_id" not in result
    assert store.observe(work_id) == accepted
