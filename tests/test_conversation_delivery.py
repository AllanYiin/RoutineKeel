import json
from pathlib import Path

import pytest
from flow_base.adapters.codex_delivery_events import formal_result_event
from flow_base.core.conversation_cases import UserTurn
from flow_base.core.conversation_delivery import resolve_download
from flow_base.core.service import WorkflowService
from flow_base.execution.queue_worker import run_queue_worker
from flow_base.runtime import FlowError, atomic_json, sha256
from flow_base.storage.delivery import (
    delivery_root,
    verify_version,
    write_version_manifest,
)
from test_graph_builder import import_graph
from test_quality_feedback import quality_graph


def test_formal_conversation_publishes_only_verified_same_run_artifact(tmp_path):
    legacy, key, resolution = import_graph(tmp_path, quality_graph())
    build = legacy.install_workflow(draft_id=key, resolution=resolution)
    legacy.install_workflow(draft_id=key, build_id=build["build_id"], install_hash=build["install_hash"])
    turn = UserTurn("thread", "turn-1", "製作")
    service = WorkflowService(tmp_path, user_turn_source=lambda: turn)
    source = tmp_path / "approved.json"
    source.write_text(json.dumps({"inputs": {"text": "ok"}}), encoding="utf-8")
    target = tmp_path / "approved-output"
    assert any(flow["id"] == "graph_copy" for flow in service.list_workflows())
    case = service.agent_workflow(case_action="open", workflow_id="graph_copy")
    request = {"task": "graph_copy", "source": source, "output": target, "case_id": case["case_id"]}
    planned = service.plan_workflow(request)
    assert planned.execution_spec_hash, planned.plan
    queued = service.submit_workflow({**request, "expected_spec_hash": planned.execution_spec_hash})
    pending = service.get_workflow_result(queued.execution_id)
    assert pending["conversation_delivery"]["status"] == "in_progress"
    assert not pending["result_available"] and pending["artifacts"] == []

    run_queue_worker(tmp_path, once=True, poll_interval=0.01)
    published = service.get_workflow_result(queued.execution_id)
    delivery = published["conversation_delivery"]
    assert published["result_available"] and delivery["status"] == "published"
    assert published["result_status"] == "accepted"
    assert delivery["case_id"] == case["case_id"] and delivery["run_id"] == published["run_id"]
    artifact, = delivery["artifacts"]
    assert artifact["path"] == "artifacts/results.json"
    assert artifact["reference"] == f"routinekeel://deliveries/{delivery['delivery_id']}/artifacts/results.json"
    assert legacy.get_workflow_result(queued.execution_id)["conversation_delivery"] == delivery
    link = artifact["reference"]
    assert resolve_download(service, queued.execution_id, link).is_file()
    with pytest.raises(FlowError, match="下載引用"):
        resolve_download(service, queued.execution_id, link + "/../report.json")

    def host_event(item, *, thread="thread"):
        return {"method": "item/completed", "params": {"threadId": thread, "turnId": "turn-1", "item": item}}

    spoof = host_event({"type": "agentMessage", "text": "已完成 " + link})
    effect = {"type": "mcpToolCall", "status": "completed", "server": "routinekeel", "tool": "get_workflow_result",
              "arguments": {"execution_id": queued.execution_id}, "result": {"structuredContent": {"artifacts": ["fake"]}}}
    connection = {"thread_id": "thread", "turn_id": "turn-1", "server_id": "routinekeel"}
    assert formal_result_event(service, spoof, **connection) is None
    assert formal_result_event(service, host_event(effect, thread="foreign"), **connection) is None
    unregistered = {**effect, "arguments": {"execution_id": "execution_" + "0" * 32}}
    assert formal_result_event(service, host_event(unregistered), **connection) is None
    assert formal_result_event(service, host_event(effect), **connection)["artifacts"] == [artifact]

    # Change the checked file and rewrite both on-disk manifests to match the new bytes.
    version = delivery_root(target) / "versions" / delivery["run_id"]
    output = version / artifact["path"]
    output.write_text('{"original":"ok","upper":"REPLACED"}', encoding="utf-8")
    index_path = version / "deliverables.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    changed = next(item for item in index["files"] if item["path"] == artifact["path"])
    changed.update(size_bytes=output.stat().st_size, sha256=sha256(output))
    atomic_json(index_path, index)
    write_version_manifest(version, delivery["run_id"])
    assert verify_version(version)
    rejected = service.get_workflow_result(queued.execution_id)
    assert not rejected["result_available"] and rejected["artifacts"] == []
    assert rejected["conversation_delivery"]["code"] == "DELIVERY_INVALID"
    assert "artifacts" not in formal_result_event(service, host_event(effect), **connection)
    with pytest.raises(FlowError, match="目前沒有可下載"):
        resolve_download(service, queued.execution_id, link)


def test_formal_conversation_withholds_rejected_preview_and_unrelated_legacy_artifacts(tmp_path):
    legacy, key, resolution = import_graph(tmp_path, quality_graph())
    build = legacy.install_workflow(draft_id=key, resolution=resolution)
    legacy.install_workflow(draft_id=key, build_id=build["build_id"], install_hash=build["install_hash"])
    source = tmp_path / "rejected.json"
    source.write_text(json.dumps({"inputs": {"text": "bad"}}), encoding="utf-8")
    service = WorkflowService(tmp_path, user_turn_source=lambda: UserTurn("thread", "turn-1", "重做"))
    assert any(flow["id"] == "graph_copy" for flow in service.list_workflows())
    case_id = service.agent_workflow(case_action="open", workflow_id="graph_copy")["case_id"]
    target = tmp_path / "rejected-output"
    request = {"task": "graph_copy", "source": source, "output": target, "case_id": case_id}
    plan = service.plan_workflow(request)
    assert plan.execution_spec_hash, plan.plan
    queued = service.submit_workflow({**request, "expected_spec_hash": plan.execution_spec_hash})
    run_queue_worker(tmp_path, once=True, poll_interval=0.01)
    found = service.get_workflow_result(queued.execution_id)
    assert found["status"] == "succeeded" and found["result_status"] == "rejected"
    assert found["conversation_delivery"]["code"] == "QUALITY_REJECTED" and found["artifacts"] == []
    assert not (delivery_root(target) / "current.json").exists()

    source.write_text(json.dumps({"inputs": {"text": "ok"}}), encoding="utf-8")
    old = legacy.submit_workflow({"task": "graph_copy", "source": source, "output": Path(tmp_path / "old-output")})
    run_queue_worker(tmp_path, once=True, poll_interval=0.01)
    assert legacy.get_workflow_result(old.execution_id)["artifacts"]
    absent = service.get_workflow_result(old.execution_id)
    assert absent["conversation_delivery"]["code"] == "FORMAL_CASE_RECEIPT_REQUIRED" and absent["artifacts"] == []


def test_same_conversation_follows_reviewed_delivery_run(tmp_path):
    legacy, key, resolution = import_graph(tmp_path, quality_graph(human=True))
    build = legacy.install_workflow(draft_id=key, resolution=resolution)
    legacy.install_workflow(draft_id=key, build_id=build["build_id"], install_hash=build["install_hash"])
    source = tmp_path / "approved.json"
    source.write_text(json.dumps({"inputs": {"text": "ok"}}), encoding="utf-8")
    turn = UserTurn("original-thread", "start", "製作")
    service = WorkflowService(tmp_path, user_turn_source=lambda: turn)
    case_id = service.agent_workflow(case_action="open", workflow_id="graph_copy")["case_id"]
    request = {"task": "graph_copy", "source": source, "output": tmp_path / "reviewed", "case_id": case_id}
    assert any(flow["id"] == "graph_copy" for flow in service.list_workflows())
    plan = service.plan_workflow(request)
    assert plan.execution_spec_hash, plan.plan
    queued = service.submit_workflow({**request, "expected_spec_hash": plan.execution_spec_hash})
    run_queue_worker(tmp_path, once=True, poll_interval=0.01)
    pending = service.get_workflow_result(queued.execution_id)
    assert pending["conversation_delivery"]["status"] == "review_pending" and pending["artifacts"] == [], pending
    session_id = pending["blueprint_session_id"]
    preview = service.workflow_quality(session_id)
    reply = {"expected_revision": preview["revision"], "preview_id": preview["preview_id"],
             "request_id": "review-one", "decision": "accept", "reason": "實際逐項驗收", "user_text": "驗收通過"}
    turn = UserTurn("elsewhere", "review", "驗收通過")
    with pytest.raises(FlowError) as failure:
        service.workflow_quality(session_id, "feedback", reply)
    assert failure.value.code == "CONVERSATION_CASE_UNKNOWN"
    turn = UserTurn("original-thread", "review", "驗收通過")
    feedback = service.workflow_quality(session_id, "feedback", reply)
    assert feedback["host_review"]["user_event_id"] == "review"
    completed = service.blueprint_task(session_id, "next")
    final = service.get_workflow_result(queued.execution_id)
    assert final["conversation_delivery"]["status"] == "published"
    assert final["root_run_id"] == pending["run_id"] and final["run_id"] == completed["run_id"]
    assert final["run_id"] != pending["run_id"] and final["result_available"]
