from copy import deepcopy

import pytest
from flow_base.graph.external import record_observation
from flow_base.graph.production_provenance import (
    production_binding_gaps,
    production_checks,
    validate_production_review,
)
from flow_base.runtime import FlowError, digest
from flow_base.workspace import Workspace


def execution_state(runtime, *, supporting):
    def succeeded(outputs, **evidence):
        return {"status": "succeeded", "outputs": outputs, "outputs_hash": digest(outputs), "attempt": 1, **evidence}

    def consumed(node, port, value):
        return {"source": f"artifact://{node}/{port}", "sha256": digest(value)}

    approved = {
        "dialogue": succeeded({"has_supporting": supporting}),
        "branch": succeeded({}, selected_route=str(supporting).lower(),
                            condition_source="artifact://dialogue/has_supporting", condition_hash=digest(supporting)),
    }
    providers = {
        "lead": {"tool": "ElevenLabs", "tool_version": "v1", "approval_required": True},
        "other": {"tool": "ElevenLabs", "tool_version": "v1", "approval_required": True,
                  "when": {"switch": "branch", "route": "true"}},
    }
    history, bindings = [], {}
    for node in ("lead", "other") if supporting else ("lead",):
        outputs = {"audio": [node]}
        key, scope = digest(["key", node]), digest(["scope", node])
        record_observation(runtime.workspace_root, key, scope, node + "-receipt", "succeeded", outputs)
        approved[node] = succeeded(outputs, decision={"host_approval": {"user_event_id": node + "-reply"}})
        bindings[node] = {"provider": "desktop_host", "tool": "ElevenLabs", "version": "v1"}
        history.append({"step": node, "attempt": 1, "evidence": {
            "kind": "host_receipt", "receipt": node + "-receipt", "observation_key": key, "scope_hash": scope,
        }})
    approved["empty"] = succeeded({"audio": []})
    selected = "other" if supporting else "empty"
    selected_audio = approved[selected]["outputs"]["audio"]
    approved["join"] = succeeded({"audio": selected_audio}, consumed_inputs={"audio": consumed(selected, "audio", selected_audio)})
    history.append({"step": "join", "attempt": 1, "evidence": {"kind": "join", "policy": "selected_branch"}})
    approved["mix"] = succeeded({"video": "final"}, consumed_inputs={
        "lead": consumed("lead", "audio", ["lead"]), "other": consumed("join", "audio", selected_audio),
    })
    history.append({"step": "mix", "attempt": 1, "evidence": {"kind": "local_execution"}})
    policy = {
        "version": 1, "providers": providers,
        "consumers": {"join": {"audio": {"switch": "branch", "routes": {
            "true": "artifact://other/audio", "false": "artifact://empty/audio",
        }}}, "mix": {"lead": "artifact://lead/audio", "other": "artifact://join/audio"}},
        "released_outputs": {"video": "artifact://mix/video"},
        "review_checks": ["對嘴", "台詞"],
    }
    contract = {"production_provenance": policy, "review_policy": {"required": True}}
    return {"nodes": approved, "bindings": bindings, "history": history,
            "plan": {"graph": {"quality_contract": contract}}}


@pytest.mark.parametrize("supporting", [True, False])
def test_branch_provenance_holds_when_inputs_or_final_bytes_differ(tmp_path, supporting, desktop_test_catalog):
    runtime = Workspace(tmp_path).runtime
    state = execution_state(runtime, supporting=supporting)
    original = {"video": "final"}
    checks = production_checks(runtime, state, original)
    assert all(check["status"] == "pass" for check in checks)
    assert any(check["id"] == "production/provider/other" for check in checks) is supporting
    assert {check["id"] for check in production_checks(runtime, state, {"video": "replaced"})
            if check["status"] == "fail"} == {"production/output/video"}

    damaged = deepcopy(state)
    damaged["nodes"]["mix"]["consumed_inputs"]["lead"]["sha256"] = digest(["replaced"])
    assert {check["id"] for check in production_checks(runtime, damaged, original)
            if check["status"] == "fail"} == {"production/consumer/mix"}
    damaged = deepcopy(state)
    damaged["nodes"]["lead"]["decision"].clear()
    assert {check["id"] for check in production_checks(runtime, damaged, original)
            if check["status"] == "not_run"} == {"production/provider/lead"}
    damaged = deepcopy(state)
    damaged["nodes"]["branch"]["condition_hash"] = digest(not supporting)
    assert production_checks(runtime, damaged, original)[0]["status"] == "not_run"


@pytest.mark.parametrize("provider, version", [("desktop_host", "pending-qualification"), ("portable_local", "v1")])
def test_matching_labels_do_not_qualify_a_placeholder_or_local_provider(tmp_path, desktop_test_catalog, provider, version):
    runtime = Workspace(tmp_path).runtime
    state = execution_state(runtime, supporting=True)
    graph = state["plan"]["graph"]
    graph["quality_contract"]["production_provenance"]["providers"]["lead"]["tool_version"] = version
    state["bindings"]["lead"].update(provider=provider, version=version)

    gaps = production_binding_gaps(graph, state["bindings"])
    assert [(gap["node"], gap["code"]) for gap in gaps] == [("lead", "PRODUCTION_PROVIDER_BINDING_REQUIRED")]
    checks = production_checks(runtime, state, {"video": "final"})
    assert {check["id"] for check in checks if check["status"] == "fail"} == {"production/provider/lead"}


def test_short_video_review_requires_every_check_from_observed_user_turn(tmp_path, desktop_test_catalog):
    runtime = Workspace(tmp_path).runtime
    contract = execution_state(runtime, supporting=True)["plan"]["graph"]["quality_contract"]
    evidence = {"user_event_id": "human-review"}
    with pytest.raises(FlowError) as failure:
        validate_production_review(contract, "通過\n對嘴：通過\n台詞：通過", None)
    assert failure.value.code == "HOST_USER_EVENT_REQUIRED"
    for rejected in ("通過", "通過\n對嘴：通過\n台詞：未通過", "通過\n對嘴：通過\n對嘴：未通過\n台詞：通過"):
        with pytest.raises(FlowError) as failure:
            validate_production_review(contract, rejected, evidence)
        assert failure.value.code == "QUALITY_PENDING"
    assert validate_production_review(contract, "通過\n對嘴：通過\n台詞：通過", evidence) == ("對嘴", "台詞")


def test_production_provider_requires_exact_source_and_actual_tool(tmp_path, desktop_test_catalog):
    runtime = Workspace(tmp_path).runtime
    state = execution_state(runtime, supporting=False)
    graph = state["plan"]["graph"]
    graph["quality_contract"]["production_provenance"]["providers"].pop("other")
    lead = graph["quality_contract"]["production_provenance"]["providers"]["lead"]
    approved = {"source_id": "voice-provider-approved", "provider_tool": "synthesize_dialogue"}
    lead.update(approved)
    binding = state["bindings"]["lead"]
    binding.update(approved)
    assert not production_binding_gaps(graph, state["bindings"])
    binding["provider_tool"] = "speak_preview"
    assert [gap["node"] for gap in production_binding_gaps(graph, state["bindings"])] == ["lead"]
    binding.update(approved)
    binding["source_id"] = "browser-output"
    assert [gap["node"] for gap in production_binding_gaps(graph, state["bindings"])] == ["lead"]
