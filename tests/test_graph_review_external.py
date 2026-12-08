import json

import pytest
from flow_base.graph.external import record_observation
from flow_base.graph.session import GraphSession
from flow_base.runtime import FlowError, atomic_json, digest, read_json
from test_graph_builder import data_graph
from test_graph_scheduler import setup


def external_graph(catalog, *, parameters=None, schema=None, required_tool=None, required_version="1"):
    graph = data_graph()
    send = graph["nodes"][1]
    send.update(capability="test-sink", side_effect="external", permissions=["send"])
    if parameters is not None:
        send["parameters"] = parameters
    if required_tool:
        graph["outputs"] = {"receipt": "artifact://upper/result"}
        graph["quality_contract"]["production_provenance"] = {
            "version": 1, "providers": {"copy": {"tool": required_tool, "tool_version": required_version}},
            "consumers": {"upper": {"source": "artifact://copy/result"}},
            "released_outputs": {"receipt": "artifact://upper/result"},
        }
    else:
        graph.update(nodes=[send], outputs={"receipt": "artifact://copy/result"})
    data = json.loads(catalog.read_bytes())
    port = {"type": "string", "required": True}
    data["tools"]["test-sink"].update(
        inputs={"source": port},
        outputs={"result": port},
        side_effect="external",
        permissions=["send"],
        resources={"cost_micro_usd": 0},
    )
    if schema is not None:
        data["tools"]["test-sink"]["parameters_schema"] = schema
    catalog.write_text(json.dumps(data))
    return graph


def external_job(root, catalog, **options):
    graph = external_graph(catalog, **options)
    rt, plan, bindings = setup(root, graph)
    view = GraphSession.begin(rt, plan, {"inputs": {"text": "fixture only"}}, root, bindings)
    return GraphSession(rt, view["session_id"]), view


def approval(view):
    task = view["pending"]
    return {
        "task_id": task["id"],
        "revision": view["revision"],
        "scope_hash": task["scope_hash"],
        "payload_hash": task["payload_hash"],
        "user_text": "同意將這份測試內容交給指定工具",
        "request_id": "approve-one",
    }


def test_external_batch_approval_binds_all_current_payloads_and_replays_without_dispatch(tmp_path, desktop_test_catalog):
    graph = external_graph(desktop_test_catalog)
    graph["nodes"].append({**graph["nodes"][0], "id": "second"})
    graph["outputs"]["second"] = "artifact://second/result"
    runtime, plan, bindings = setup(tmp_path, graph)
    view = GraphSession.begin(runtime, plan, {"inputs": {"text": "fixture only"}}, tmp_path, bindings)
    session = GraphSession(runtime, view["session_id"])
    preview = session.interact("preview_authorizations", {})
    assert len(preview["tasks"]) == 2 and preview["revision"] == view["revision"]
    request = {"revision": preview["revision"], "scope_hash": preview["scope_hash"],
               "request_id": "approve-batch", "user_text": "同意這批兩項指定工具使用列出的測試資料"}
    with pytest.raises(FlowError, match="實際對話核准"):
        session.interact("authorize_batch", {**request, "scope_hash": "wrong"})
    assert session.interact("status", {})["revision"] == view["revision"]
    approved = session.interact("authorize_batch", request)
    assert all(item["kind"] == "external" and not item["claimed"] for item in approved["pending_tasks"])
    for node in ("copy", "second"):
        assert approved["nodes"][node]["decision"]["batch_scope_hash"] == preview["scope_hash"]
    assert session.interact("authorize_batch", request)["revision"] == approved["revision"]


def test_scoped_chat_approval_claim_disconnect_and_independent_receipt(
    tmp_path, desktop_test_catalog
):
    session, view = external_job(tmp_path, desktop_test_catalog)
    assert (
        view["pending"]["kind"] == "authorize_external"
        and view["pending"]["scope"]["tool"] == "test-sink"
    )
    assert view["step_progress"]["active_steps"] == [{"step": "copy", "status": "waiting"}]
    assert view["feedback_events"][0]["event"] == "running"
    params = approval(view)
    with pytest.raises(FlowError):
        session.interact("authorize", {**params, "user_text": "", "actor": "approved"})
    with pytest.raises(FlowError):
        session.interact("authorize", {**params, "scope_hash": "different"})
    approved = session.interact("authorize", params)
    assert approved["pending"]["kind"] == "external"
    claim = {
        "task_id": approved["pending"]["id"],
        "revision": approved["revision"],
        "request_id": "claim-one",
    }
    claimed = session.interact("claim", claim)
    assert claimed["dispatch"]["arguments"] == {"source": "fixture only"}
    assert "dispatch" not in session.interact("claim", claim)
    resumed = GraphSession(session.runtime, session.id).interact("status", {})
    assert resumed["code"] == "RECONCILE_REQUIRED"
    task = resumed["pending"]
    cmd = {"task_id": task["id"], "revision": resumed["revision"], "request_id": "reconcile-one"}
    unknown = session.interact("reconcile", {**cmd, "evidence": {"receipt": "unverified"}})
    assert unknown["code"] == "RECONCILE_REQUIRED" and "outputs" not in unknown
    with pytest.raises(FlowError):
        session.interact(
            "revise", {"step": "copy", "reason": "重做", "revision": resumed["revision"]}
        )
    record_observation(
        tmp_path,
        task["idempotency_key"],
        task["scope_hash"],
        "fixture-provider-observation",
        "succeeded",
        {"result": "sent"},
    )
    completed = session.interact("reconcile", cmd)
    assert completed["outputs"] == {"receipt": "sent"}
    assert completed["step_progress"]["completed"] == 1
    assert [(row["step"], row["event"]) for row in completed["feedback_events"]] == [
        ("copy", "running"), ("copy", "succeeded"),
    ]
    assert session.interact("reconcile", cmd) == completed
    with pytest.raises(FlowError):
        session.interact(
            "revise", {"step": "copy", "reason": "重送", "revision": completed["revision"]}
        )


def test_decline_never_dispatches_and_stale_reply_cannot_reverse_it(tmp_path, desktop_test_catalog):
    session, view = external_job(tmp_path, desktop_test_catalog)
    refused = session.interact("decline", {**approval(view), "user_text": "這次不傳送"})
    assert (
        refused["status"] == "failed" and not refused["pending_tasks"] and "dispatch" not in refused
    )
    assert refused["feedback_events"][-1]["event"] == "failed"
    assert refused["feedback_events"][-1]["step"] == "copy"
    with pytest.raises(FlowError):
        session.interact("authorize", approval(view))


def test_production_checks_bind_external_receipt_consumed_input_and_final_output(
    tmp_path, desktop_test_catalog,
):
    from flow_base.quality import feedback, preview

    session, view = external_job(tmp_path, desktop_test_catalog, required_tool="test-sink")
    authorized = session.interact("authorize", approval(view))
    claimed = session.interact("claim", {
        "task_id": authorized["pending"]["id"], "revision": authorized["revision"], "request_id": "claim",
    })
    pending = claimed["pending"]
    record_observation(tmp_path, pending["idempotency_key"], pending["scope_hash"],
                       "test-provider-evidence", "succeeded", {"result": "received"})
    final = session.interact("reconcile", {
        "task_id": pending["id"], "revision": claimed["revision"], "request_id": "reconcile",
    })
    assert final["result_status"] == "accepted"
    before = preview(session.runtime, final["assessment_id"])
    assert before["outputs"]["receipt"] == "RECEIVED"
    assert {row["id"] for row in before["checks"]} >= {
        "production/provider/copy", "production/consumer/upper", "production/output/receipt",
    }
    event = feedback(session.runtime, final["assessment_id"], expected_revision=before["revision"],
                     request_id="replace-final", preview_id=before["preview_id"], decision="correct",
                     reason="測試替換成品", user_text="請更正成品", outputs={"receipt": "REPLACED"})
    assert event["after"]["result_status"] == "rejected"


@pytest.mark.parametrize("required_tool, version", [
    ("another-sink", "1"), ("test-sink", "2"), ("test-sink", "pending-qualification"),
])
def test_production_preflight_stops_an_unqualified_provider_even_if_tool_resolves(
    tmp_path, desktop_test_catalog, required_tool, version,
):
    from flow_base.graph.builder import preflight_graph

    graph = external_graph(desktop_test_catalog, required_tool=required_tool, required_version=version)
    report = preflight_graph(graph, tmp_path)
    assert report["status"] == "ready" and report["build_status"] == "blocked"
    assert report["bindings"]["copy"]["tool"] == "test-sink"
    assert {gap["node"] for gap in report["build_gaps"]
            if gap["code"] == "PRODUCTION_PROVIDER_BINDING_REQUIRED"} == {"copy"}
    with pytest.raises(FlowError) as failure:
        setup(tmp_path, graph)
    assert failure.value.code == "PRODUCTION_PROVIDER_BINDING_REQUIRED"
    assert failure.value.details["node"] == "copy"


@pytest.mark.parametrize("operation", ["authorize", "claim"])
@pytest.mark.parametrize("provider_policy", [
    {"tool_version": "pending-qualification"},
    {"source_id": "approved-speech", "provider_tool": "synthesize_dialogue"},
])
def test_existing_production_session_cannot_authorize_or_claim_an_unqualified_provider(
    tmp_path, desktop_test_catalog, operation, provider_policy,
):
    session, view = external_job(tmp_path, desktop_test_catalog, required_tool="test-sink")
    if operation == "claim":
        session.interact("authorize", approval(view))
    state = read_json(session.path)
    graph = state["plan"]["graph"]
    graph["quality_contract"]["production_provenance"]["providers"]["copy"].update(provider_policy)
    state["plan"]["graph_hash"] = digest(graph)
    state["plan_hash"] = digest(state["plan"])
    atomic_json(session.path, state)
    view = session.interact("status", {})
    payload = approval(view) if operation == "authorize" else {
        "task_id": view["pending"]["id"], "revision": view["revision"],
    }
    with pytest.raises(FlowError) as failure:
        session.interact(operation, payload)
    assert failure.value.code == "PRODUCTION_PROVIDER_BINDING_REQUIRED"
    assert read_json(session.path) == state


def test_receipt_from_a_different_scope_keeps_the_original_operation_waiting(tmp_path, desktop_test_catalog):
    session, initial = external_job(tmp_path, desktop_test_catalog)
    authorized = session.interact("authorize", approval(initial))
    claimed = session.interact("claim", {"revision": authorized["revision"], "task_id": authorized["pending"]["id"]})
    task = claimed["pending"]
    record_observation(tmp_path, task["idempotency_key"], "f" * 64, "wrong-scope", "succeeded", {"result": "other"})
    with pytest.raises(FlowError, match="與本次操作不符"):
        session.interact("reconcile", {"revision": claimed["revision"], "task_id": task["id"]})
    unchanged = session.interact("status", {})
    assert unchanged["code"] == "RECONCILE_REQUIRED" and unchanged["pending"]["id"] == task["id"]
    assert "outputs" not in unchanged and "dispatch" not in unchanged


def test_tool_parameters_are_validated_and_bound_to_authorization_and_dispatch(
    tmp_path, desktop_test_catalog
):
    params = {"keep_timeline": True}
    schema = {
        "type": "object", "properties": {"keep_timeline": {"type": "boolean"}},
        "required": ["keep_timeline"], "additionalProperties": False,
    }
    session, view = external_job(tmp_path, desktop_test_catalog, parameters=params, schema=schema)
    assert view["pending"]["scope"]["parameters"] == params
    with pytest.raises(FlowError):
        session.interact("authorize", {**approval(view), "payload_hash": "changed"})
    approved = session.interact("authorize", approval(view))
    result = session.interact("claim", {
        "task_id": approved["pending"]["id"],
        "revision": approved["revision"],
        "request_id": "claim",
    })
    assert result["dispatch"]["arguments"] == {"source": "fixture only"}
    assert result["dispatch"]["parameters"] == params


@pytest.mark.parametrize("schema", [None, {"type": "object", "maxProperties": 0},
                                  {"type": "object", "$ref": "https://example.invalid/schema"}])
def test_parameters_need_a_matching_local_schema(tmp_path, desktop_test_catalog, schema):
    from flow_base.graph.capabilities import resolve_graph

    graph = data_graph()
    node = graph["nodes"][1]
    node.update(capability="test-sink", side_effect="external", permissions=["send"],
                parameters={"keep_timeline": True})
    record = json.loads(desktop_test_catalog.read_bytes())
    port = {"type": "string", "required": True}
    record["tools"]["test-sink"].update(
        inputs={"source": port}, outputs={"result": port}, parameters_schema=schema
    )
    desktop_test_catalog.write_text(json.dumps(record))
    resolved = resolve_graph(graph, tmp_path, offline=True)
    assert resolved["status"] == "blocked"
    assert resolved["gaps"][0]["code"] == "CAPABILITY_UNAVAILABLE"


def test_v1_actor_field_alone_cannot_grant_a_later_external_action(tmp_path, desktop_test_catalog):
    from test_blueprint_install import apply, candidate

    service, draft, built = candidate(tmp_path)
    apply(service, draft, built)
    path = tmp_path / "job.json"
    path.write_text(json.dumps({"inputs": {"text": "local fixture"}}))
    view = service.run_workflow_sync({"task": "example_flow", "source": path})["blueprint"]
    with pytest.raises(FlowError):
        service.blueprint_task(
            view["session_id"],
            "complete",
            {
                "task_id": view["pending"]["id"],
                "revision": view["revision"],
                "evidence": {"actor": "approved", "decision": "approved"},
            },
        )
    assert (
        service.blueprint_task(view["session_id"], "status")["pending"]["id"]
        == view["pending"]["id"]
    )


def test_trial_external_receipts_remain_inside_test_environment(tmp_path, desktop_test_catalog):
    from test_graph_builder import import_graph

    graph = data_graph()
    node = graph["nodes"][1]
    node.update(
        capability="test-sink", side_effect="external", permissions=["send"],
        parameters={"keep_timeline": True},
    )
    graph.update(nodes=[node], outputs={"receipt": "artifact://copy/result"})
    graph["quality_contract"]["golden_cases"] = [
        {
            "inputs": {"text": "example"},
            "expected": {"receipt": "ok"},
            "replies": [
                {"step": "copy", "kind": "authorize_external"},
                {"step": "copy", "kind": "external", "outputs": {"result": "ok"}},
            ],
        }
    ]
    catalog = json.loads(desktop_test_catalog.read_bytes())
    port = {"type": "string", "required": True}
    catalog["tools"]["test-sink"].update(
        inputs={"source": port}, outputs={"result": port}, network=True,
        parameters_schema={
            "type": "object", "properties": {"keep_timeline": {"const": True}},
            "required": ["keep_timeline"], "additionalProperties": False,
        },
    )
    desktop_test_catalog.write_text(json.dumps(catalog))
    service, key, resolution = import_graph(tmp_path, graph)
    record = service.install_workflow(draft_id=key, resolution=resolution)
    assert record["status"] == "verified" and record["evidence"]["provider_calls"] == 0
    installed = service.install_workflow(
        draft_id=key, build_id=record["build_id"], install_hash=record["install_hash"]
    )
    assert installed["status"] == "installed"
    assert not (desktop_test_catalog.parent / "receipts").exists()
