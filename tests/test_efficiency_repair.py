"""Safety and provenance checks for the named Stage 3 changes."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from flow_base.efficiency.deterministic import (
    deterministic_options,
    recorded_comparison,
    without_model_replies,
)
from flow_base.efficiency.repair_recipe import (
    BATCH_ADAPTER,
    batch_uppercase,
    requalify_device,
)
from flow_base.runtime import FlowError, digest
from routinekeel_contracts.graph_validator import validate_blueprint
from test_graph_iterations import loop_graph


def test_deterministic_replacement_requires_a_pure_model_and_required_compatible_ports():
    port = {"type": "string"}
    node = {"kind": "task", "side_effect": "none", "inputs": {"source": {"port": port}}, "outputs": {"result": port}}
    binding = {"provider": "desktop_host", "side_effect": "none", "network": False,
               "model_profile": {"provider": "ollama"}, "resources": {"model_calls": 1, "cost_micro_usd": 0}}
    assert "replace_text_copy" in deterministic_options(node, binding)
    assert deterministic_options({**node, "outputs": {"result": {"type": "string", "required": False}}}, binding) == []
    assert deterministic_options(node, {**binding, "network": True}) == []
    assert deterministic_options(node, {**binding, "permissions": ["publish"]}) == []


def test_deterministic_trial_removes_only_the_replaced_model_fixture():
    case = {"inputs": {}, "expected": {}, "replies": [
        {"step": "model", "kind": "authorize_external"}, {"step": "model", "kind": "external"},
    ]}
    assert without_model_replies([case], "model") == [{"inputs": {}, "expected": {}}]
    assert len(case["replies"]) == 2
    with pytest.raises(FlowError, match="指定模型"):
        without_model_replies([case], "other")


def test_deterministic_equivalence_requires_complete_candidate_output():
    expected = {"result": {"title": "ALPHA317"}}
    cases = [{"inputs": {"text": "ALPHA317"}, "expected": expected}]
    baseline = {"baseline_quality_passed": True}
    candidate = {"passed": True, "model_calls": 0, "output_hashes": [digest(expected)]}
    assert recorded_comparison(baseline, cases, candidate)["status"] == "observed"
    extra_fields = {"result": {"title": "ALPHA317", "note": "extra output"}}
    candidate["output_hashes"] = [digest(extra_fields)]
    assert recorded_comparison(baseline, cases, candidate)["status"] == "quality_mismatch"


def test_batch_repair_preserves_graph_outputs_limits_and_original_source():
    graph = loop_graph(limit=100)
    graph["nodes"][0]["limits"]["max_work"] = 100
    original = deepcopy(graph)
    candidate, selected = batch_uppercase(
        graph, "loop", {"loop/work": {"provider": "builtin", "tool": "text.upper"}},
    )
    validate_blueprint(candidate)
    assert selected == BATCH_ADAPTER
    assert graph == original
    assert candidate["outputs"] == graph["outputs"]
    assert candidate["quality_contract"] == graph["quality_contract"]
    assert candidate["nodes"][0]["parameters"] == {"max_items": 100, "timeout_seconds": 120}


@pytest.mark.parametrize("control", ["external", "models", "approval", "dependent", "bounds"])
def test_batch_recipe_rejects_effects_decisions_opaque_bindings_and_tighter_limits(control):
    graph = loop_graph(limit=4)
    loop = graph["nodes"][0]
    step = loop["body"]["nodes"][0]
    bindings = {"loop/work": {"provider": "builtin", "tool": "text.upper"}}
    if control == "external":
        step["side_effect"] = "external"
    elif control == "models":
        bindings["loop/work"] = {"provider": "desktop_host", "tool": "text.upper"}
    elif control == "approval":
        step["permissions"] = ["approval"]
    elif control == "dependent":
        loop["items"] = "artifact://previous/result"
    else:
        loop["limits"]["max_work"] = 2
    with pytest.raises(FlowError):
        batch_uppercase(graph, "loop", bindings)


def test_requalification_keeps_explicit_device_and_refuses_new_binding_or_auto_selection():
    from test_graph_builder import data_graph

    graph = data_graph()
    node = graph["nodes"][1]
    binding = "routinekeel.device_fixture@1.0.0"
    node["parameters"] = {"device": "cuda"}
    node["capability_requirement"] = {
        "pinned_adapter": binding,
        "execution_loci": ["local_runtime"],
    }
    changed, selected = requalify_device(graph, "copy", binding)
    assert changed == graph and changed is not graph and selected == binding
    with pytest.raises(FlowError):
        requalify_device(graph, "copy", "routinekeel.different@1.0.0")
    node["parameters"]["device"] = "auto"
    with pytest.raises(FlowError):
        requalify_device(graph, "copy", binding)


def test_device_proof_rejects_an_optional_assertion_or_empty_array():
    from flow_base.efficiency.repair import _case_checks_device

    row = {"type": "object", "properties": {"actual_device": {"const": "cuda"}}}
    assert not _case_checks_device({"expected_schema": {"segments": {"type": "array", "contains": row}}}, "cuda")
    row["required"] = ["actual_device"]
    assert not _case_checks_device({"expected_schema": {"segments": {"type": "array", "items": row}}}, "cuda")
    assert not _case_checks_device(
        {"expected_schema": {"segments": {"type": "array", "contains": row, "minContains": 0}}}, "cuda",
    )
    assert _case_checks_device({"expected_schema": {"segments": {"type": "array", "contains": row}}}, "cuda")
    assert _case_checks_device({"expected": {"segments": [{"actual_device": "cuda"}]}}, "cuda")


def test_waiver_expires_and_does_not_follow_new_evidence_or_override_a_hard_gate(tmp_path, monkeypatch):
    from flow_base.core.service import WorkflowService
    from flow_base.efficiency import waivers
    from flow_base.efficiency.assessment import assessment_result

    work = "completion_" + "a" * 32
    subject = {"work_id": work, "revision": 1}
    findings = [
        {"rule_id": "DEV-02", "rule_version": 1, "scope": "target_qualification", "verdict": "needs_evidence"},
        {"rule_id": "DEV-03", "rule_version": 1, "scope": "target_qualification", "verdict": "blocked"},
    ]
    service = WorkflowService(tmp_path)
    assessment = assessment_result(subject, "d" * 64, findings)
    monkeypatch.setattr(service, "inspect_efficiency", lambda **_: {"assessment": assessment})
    now = datetime(2026, 11, 29, tzinfo=UTC)
    monkeypatch.setattr(waivers, "datetime", SimpleNamespace(fromisoformat=datetime.fromisoformat, now=lambda _: now))
    form = {"action": "grant", "reason": "等待已指定裝置", "owner": "驗收人", "user_text": "確認本次暫緩",
            "expires_at": (now + timedelta(seconds=1)).isoformat()}
    with pytest.raises(FlowError, match="待取證"):
        service.workflow_evolution(work, "efficiency_waiver", {**form, "finding_ref": assessment["findings"][1]["finding_ref"]})
    record = service.workflow_evolution(work, "efficiency_waiver", {
        **form, "finding_ref": assessment["findings"][0]["finding_ref"],
    })
    runtime = service.workspace.runtime
    waivers.annotate(runtime, assessment)
    assert assessment["findings"][0]["waiver"]["status"] == "active"
    assert "waiver" not in assessment["findings"][1]
    changed = assessment_result(subject, "e" * 64, findings)
    waivers.annotate(runtime, changed)
    assert "waiver" not in changed["findings"][0]
    now += timedelta(seconds=1)
    waivers.annotate(runtime, assessment)
    assert assessment["findings"][0]["waiver"]["status"] == "expired"
    assert service.workflow_evolution(work, "efficiency_waiver", {
        "action": "history", "work_revision": 1, "finding_ref": record["finding_ref"],
    }) == [record]


@pytest.mark.parametrize("overrides", [
    {"provider": "desktop_host"}, {"network": True}, {"side_effect": "external"},
    {"permission_scope": ["review"]}, {"resources": {"model_calls": 1}},
])
def test_automatic_comparison_refuses_unisolated_bindings_before_replaying(tmp_path, monkeypatch, overrides):
    from flow_base.blueprints import installer
    from flow_base.core.service import WorkflowService
    from flow_base.evolution.comparison import replay

    service = WorkflowService(tmp_path)
    binding = {"provider": "portable_local", "network": False, "side_effect": "none", **overrides}
    monkeypatch.setattr(service, "resolve_blueprint_capabilities",
                        lambda key, *, offline: {"status": "ready", "bindings": {"step": binding}})
    monkeypatch.setattr(installer, "verify", lambda *args, **kwargs: pytest.fail("comparison tried to replay"))
    report = replay(service, "a" * 64, [{}], offline=True)
    assert not report["passed"] and report["measurement"] == "not_available"
