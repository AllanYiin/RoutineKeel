"""Exercise the new design lifecycle through the ordinary local entries."""

import asyncio
import copy
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from time import monotonic, sleep

import pytest
from flow_base.core.service import WorkflowService
from flow_base.runtime import FlowError
from test_graph_builder import data_graph
from test_mcp_stdio import call, client_for
from test_workspace import cli


def test_same_source_benchmark_rejects_noise_and_incomplete_pairs():
    from tools.benchmark_workflow_finalization import _same_source_noise

    fields = ("first_draft_seconds", "redraft_seconds", "qualification_and_install_seconds", "run_seconds")

    def samples(increase=0):
        return [{"sample": index, **dict.fromkeys(fields, 0.1 + (increase if index == 4 else 0))}
                for index in range(5)]

    rows = {"fixture/baseline_a": {"samples": samples()}, "fixture/baseline_b": {"samples": samples(0.03)}}
    report = _same_source_noise(rows)["fixture"]
    assert report["valid_pairs"] == 5
    assert report["dimensions"]["first_draft_seconds"]["status"] == "FAIL"
    rows["fixture/baseline_b"]["samples"][4] = {"sample": 4, "error": "timeout"}
    assert _same_source_noise(rows)["fixture"]["dimensions"]["redraft_seconds"]["status"] == "NOT_RUN"
    rows["fixture/baseline_b"]["samples"] = samples(0.001)
    assert _same_source_noise(rows)["fixture"]["dimensions"]["run_seconds"]["status"] == "PASS"
    rows["fixture/baseline_b"]["samples"][4]["sample"] = 6
    with pytest.raises(ValueError, match="pairing index"):
        _same_source_noise(rows)


@pytest.mark.parametrize(("method", "first_section"), [
    ("workflow_design", "design"), ("blueprint_completion", "delivery"),
])
def test_bundled_host_skill_reads_one_phase_without_work_state(tmp_path, monkeypatch, method, first_section):
    from flow_base.blueprints import host_skill

    engine = WorkflowService(tmp_path)
    original_read = host_skill._read
    reads = []

    def record_read(path, name=host_skill.NAME):
        reads.append((name, path))
        return original_read(path, name)

    loads = []

    def record_load(workspace, name, section, member):
        loads.append((workspace, name, section, member))
        return original_read(member, name).decode("utf-8")

    monkeypatch.setattr(host_skill, "_read", record_read)
    monkeypatch.setattr(host_skill, "_load", record_load)
    operate = getattr(engine, method)
    assert engine.list_workflows() == []
    assert reads == []
    before = list(tmp_path.rglob('*'))
    index = operate("host_contract")["host_skill"]
    assert index["name"] == "routinekeel-internal" and index["first_section"] == first_section
    assert set(index["sections"]) == {"design", "review", "delivery"}
    expected = [("routinekeel-internal", "SKILL.md")]
    if method == "workflow_design":
        expected.extend([("mermaid-diagram", "SKILL.md"), ("documa-evidence", "SKILL.md"),
                         ("documa-skill-loader", "SKILL.md")])
    assert reads == expected
    assert index["entry_sha256"] == hashlib.sha256(index["entry"].encode()).hexdigest()
    assert "工具綁定補強操作表" not in index["entry"]
    section = operate("skill_section", payload={"section": first_section})
    assert reads == expected
    assert loads == [(tmp_path, "routinekeel-internal", first_section, f"references/operations/{first_section}.md")]
    assert section["sha256"] == hashlib.sha256(section["content"].encode()).hexdigest()
    assert list(tmp_path.rglob('*')) == before
    with pytest.raises(FlowError, match="技能章節"):
        operate("skill_section", payload={"section": "../SKILL.md"})
    assert len(loads) == 1


def test_design_start_initializes_schema_without_recovering_other_runs(tmp_path, monkeypatch):
    from flow_base.core.lifecycle import RunStore
    from flow_base.storage import delivery

    calls = []
    monkeypatch.setattr(delivery, "recover_graph_previews", lambda runtime: calls.append("previews"))
    monkeypatch.setattr(RunStore, "reconcile", lambda store, matches: calls.append("runs"))
    service = WorkflowService(tmp_path)

    state = service.workflow_design("start", payload={
        "name": "本機流程", "task": "回傳文字", "request_id": "start-design",
    })

    assert state["status"] == "drafting"
    assert service.workflow_design("status", state["work_id"])["revision"] == 1
    assert calls == []

    service.workspace.initialize()
    assert calls == ["previews", "runs"]


def test_design_long_history_pages_are_read_only_and_pin_the_revision_range(tmp_path, monkeypatch, record_property):
    from flow_base.blueprints.completion_store import CompletionStore

    service = WorkflowService(tmp_path)
    state = service.workflow_design("start", payload={
        "name": "長期設計", "task": "依每版授權範圍回傳原文", "request_id": "long-history",
    })
    work_id = state["work_id"]
    store = CompletionStore(service.workspace.runtime)

    def save(revision):
        return store.save({**state, "revision": revision, "updated_at": state["updated_at"],
                           "answers": {"exception": {"user_text": f"例外答覆 {revision}"}},
                           "source_refs": [{"id": "POLICY-317", "version": revision}],
                           "notes": "已存原始訪談資料。" * 1200}, f"fixture-{revision}", str(revision))

    for revision in range(2, 41):
        save(revision)
    legacy = service.workflow_design("history", work_id)
    assert len(legacy) == 40
    with monkeypatch.context() as readonly:
        readonly.setattr(service.workspace.runtime, "initialize", lambda: pytest.fail("history initialized storage"))
        first = service.workflow_design("history", work_id, {"after_revision": 35, "limit": 2})
    assert first["through_revision"] == 40 and first["next_after_revision"] == 37
    assert [row["revision"] for row in first["revisions"]] == [36, 37]
    assert set(first["revisions"][0]) == {"revision", "status", "updated_at", "review_hash"}
    page_bytes = len(json.dumps(first, ensure_ascii=False).encode())
    history_bytes = len(json.dumps(legacy, ensure_ascii=False).encode())
    assert page_bytes * 100 < history_bytes
    record_property("legacy_history_bytes", history_bytes)
    record_property("paged_index_bytes", page_bytes)

    save(41)
    body = {"after_revision": first["next_after_revision"], "through_revision": first["through_revision"], "limit": 5}
    expected = service.workflow_design("history", work_id, body)
    assert [row["revision"] for row in expected["revisions"]] == [38, 39, 40]
    assert expected["next_after_revision"] is None
    retained = service.workflow_design("history", work_id, {"revision": 4})
    assert retained == legacy[3]
    assert retained["answers"]["exception"]["user_text"] == "例外答覆 4"
    assert retained["source_refs"] == [{"id": "POLICY-317", "version": 4}]
    assert service.workflow_design("status", work_id)["revision"] == 41

    request = tmp_path / "history.json"
    request.write_text(json.dumps(body), encoding="utf-8")
    assert cli(tmp_path, "workflow-design", "history", "--work-id", work_id, "--payload", request)["result"] == expected

    async def check_mcp():
        async with client_for(tmp_path) as client:
            reply = await call(client, "workflow_design", operation="history", work_id=work_id, payload=body)
            assert reply["result"] == expected

    asyncio.run(check_mcp())


@pytest.mark.parametrize("body", [
    {"limit": True}, {"limit": 0}, {"limit": 51}, {"revision": 2**64}, {"revision": 1, "limit": 1},
    {"through_revision": 2**64}, {"after_revision": 2, "through_revision": 1},
])
def test_design_history_rejects_invalid_cursors(tmp_path, body):
    service = WorkflowService(tmp_path)
    state = service.workflow_design("start", payload={
        "name": "歷史索引", "task": "回傳資料", "request_id": "cursor-design",
    })
    with pytest.raises(FlowError, match="查詢參數不符"):
        service.workflow_design("history", state["work_id"], body)


def test_diagram_pages_bind_cursor_to_the_displayed_revision(tmp_path):
    service = WorkflowService(tmp_path)
    start = service.workflow_design("start", payload={
        "name": "圖表校閱", "task": "回傳原文與大寫", "request_id": "start-diagram",
        "presentation": "conversation",
    })
    draft = _change(service, start, "prepare", graph=data_graph(), design={"rules": "保留原文"})
    work_id = draft["work_id"]
    first = service.workflow_design("review_diagram", work_id, {"limit": 2})
    assert first["projection_sha256"] == draft["proposal"]["diagram_projection"]["projection_sha256"]
    assert len(first["items"]) == 2
    cursor = first["next_cursor"]
    second = service.workflow_design("review_diagram", work_id, {"limit": 2, "cursor": cursor})
    assert second["offset"] == 2 and second["page_sha256"] != first["page_sha256"]

    _change(service, draft, "prepare", "revise-diagram", graph=data_graph(), design={"rules": "原文與大寫依序交付"})
    with pytest.raises(FlowError, match="游標不屬於"):
        service.workflow_design("review_diagram", work_id, {"limit": 2, "cursor": cursor})
    assert service.workflow_design("review_diagram", work_id, {
        "revision": draft["revision"], "limit": 2, "cursor": cursor,
    }) == second


def test_large_conversation_diagram_returns_summary_and_pinned_full_source_on_request(tmp_path):
    service = WorkflowService(tmp_path)
    start = service.workflow_design("start", payload={
        "name": "多步圖表", "task": "處理 200 個節點", "request_id": "large-diagram",
        "presentation": "conversation",
    })
    graph = data_graph()
    prototype = graph["nodes"][1]
    source = graph["outputs"]["original"]
    for index in range(198):
        node_id = f"copy_{index}"
        graph["nodes"].append({
            **prototype, "id": node_id,
            "inputs": {"source": {**prototype["inputs"]["source"], "source": source}},
        })
        source = f"artifact://{node_id}/result"
    graph["outputs"]["original"] = source
    draft = _change(service, start, "prepare", graph=graph, design={"rules": "保留原文"})
    proposal = draft["proposal"]
    assert proposal["diagram_projection"]["node_count"] == 202
    assert proposal["diagram_projection"]["paged_review"] and "mermaid_markdown" not in proposal
    projection = service.workflow_design("review_diagram", start["work_id"], {"revision": draft["revision"]})
    assert len(projection["items"]) == 20 and projection["next_cursor"]
    full = service.workflow_design("review_diagram", start["work_id"], {"revision": draft["revision"], "format": "mermaid"})
    assert full["diagram_sha256"] == proposal["draft_diagram_sha256"]
    assert full["mermaid_markdown"].startswith("```mermaid\nflowchart TD\n")


def test_ready_tool_preview_keeps_bindings_without_preparing_options(tmp_path, monkeypatch):
    from flow_base.blueprints import workflow_questions

    def unexpected_options(*_args):
        pytest.fail("a ready graph has no tool gaps to describe")

    monkeypatch.setattr(workflow_questions.binding_options, "describe", unexpected_options)
    binding = {"provider": "builtin", "tool": "text.upper", "version": "1.0.0"}
    readiness = {"gaps": [], "bindings": {"transform": binding}}
    assert workflow_questions.preview_tools(tmp_path, {}, readiness) == {
        "tool_selection": [], "research_required": [], "automatic_work": [],
        "available_bindings": {"transform": binding},
    }


def test_finalization_prioritizes_required_tools_and_reconciles_selections_together(monkeypatch):
    from flow_base.blueprints import binding_options, completion
    from flow_base.runtime import digest

    def gap(node, required):
        return {
            "id": node, "location": node, "required": required, "scope_hash": node + "-scope",
            "code": "BINDING_NEEDS_QUALIFICATION", "actions": [],
            "binding_options": {
                "handled_by": "tool_selection", "contract": {"capability": node},
                "options": [{"id": node + "-option", "title": node, "approach": "host_tool"}],
            },
        }

    required_nodes = ["speech", "animation", "dialogue", "mix", "subtitles", "cover", "timing", "review"]
    optional_nodes = ["ornament", "watermark"]
    required = [gap(node, True) for node in required_nodes]
    gaps = required + [gap(node, False) for node in optional_nodes]
    decisions = [{"node": node, "automatic_candidates": [node]} for node in optional_nodes]
    plan = binding_options.binding_plan(gaps, {}, decisions)
    assert [row["node"] for row in plan["tool_selection"]] == required_nodes
    assert not plan["automatic_work"]
    assert [row["node"] for row in plan["optional_review"]] == optional_nodes
    assert all(row["recommended_option_id"] is None for row in plan["optional_review"])

    checks = []
    monkeypatch.setattr(completion, "_preflight", lambda _, state: checks.append(state) or state)
    answers = []
    for row in required:
        info = row["binding_options"]
        [option] = info["options"]
        answers.append({
            "key": "tool:" + row["location"], "value": option["id"],
            "selection_hash": digest([info["contract"], option]), "title": option["title"],
            "user_text": "同意使用 " + option["title"],
        })
    state = completion._apply_workflow_choices(None, {"gaps": gaps, "binding_plan": plan},
                                               {"confirmed_choices": answers})
    assert checks == [state]
    assert {row["user_text"] for row in state["binding_selections"].values()} == {
        f"同意使用 {node}" for node in required_nodes
    }


def test_tool_plan_uses_one_observation_and_reloads_it_next_time(tmp_path, desktop_test_catalog, monkeypatch):
    from flow_base.graph import capabilities
    from test_graph_review_external import external_graph

    service = WorkflowService(tmp_path)
    graph = external_graph(desktop_test_catalog)
    start = service.workflow_design("start", payload={
        "name": "宿主工具預檢", "task": "送出測試文字", "request_id": "shared-tool-observation",
    })
    draft = _change(service, start, "prepare", graph=graph, design={"rules": "先確認後派送"})
    confirmed = _confirm_draft(service, draft)
    read = capabilities.read_host_inventory
    calls = []

    def observe(workspace, **kwargs):
        inventory = read(workspace, **kwargs)
        calls.append(inventory["tools"]["test-sink"]["allowed"])
        if len(calls) == 1:
            revoked = json.loads(desktop_test_catalog.read_text(encoding="utf-8"))
            revoked["tools"]["test-sink"]["allowed"] = False
            desktop_test_catalog.write_text(json.dumps(revoked), encoding="utf-8")
        return inventory

    monkeypatch.setattr(capabilities, "read_host_inventory", observe)
    plan = service.workflow_design("plan_tools", confirmed["work_id"])
    assert calls == [True]
    assert plan["configured_tools"][0]["allowed"]
    assert plan["build_preflight"]["tools"]["available_bindings"]["copy"]["tool"] == "test-sink"
    fresh = service.workflow_design("plan_tools", confirmed["work_id"])
    assert calls == [True, False]
    assert fresh["configured_tools"][0]["allowed"] is False
    assert fresh["build_preflight"]["capability_gaps"][0]["code"] == "PERMISSION_DENIED"


def test_completion_preflight_shares_snapshot_with_gap_diagnostics(tmp_path, desktop_test_catalog, monkeypatch):
    from flow_base.graph import capabilities
    from test_graph_builder import import_graph
    from test_graph_review_external import external_graph

    graph = external_graph(desktop_test_catalog)
    service, draft_id, _ = import_graph(tmp_path, graph)
    revoked = json.loads(desktop_test_catalog.read_text(encoding="utf-8"))
    revoked["tools"]["test-sink"]["allowed"] = False
    desktop_test_catalog.write_text(json.dumps(revoked), encoding="utf-8")
    read = capabilities.read_host_inventory
    calls = []

    def observe(workspace, **kwargs):
        calls.append(workspace)
        return read(workspace, **kwargs)

    monkeypatch.setattr(capabilities, "read_host_inventory", observe)
    result = service.blueprint_completion("start", payload={
        "draft_id": draft_id, "request_id": "unavailable-tool-single-observation",
    })
    assert calls == [service.workspace.root]
    assert result["status"] == "needs_input"
    assert any(gap["kind"] == "capability" and gap["code"] == "PERMISSION_DENIED" for gap in result["gaps"])


def test_local_binding_guides_ignore_the_legacy_workspace_directory(tmp_path, monkeypatch):
    from pathlib import Path

    from flow_base.blueprints.binding_options import _guide

    legacy = tmp_path / "blueprints"
    legacy.mkdir()
    local = tmp_path / "share_states" / "workflow_guides" / "fixture_graph.json"
    local.parent.mkdir(parents=True)
    capabilities = {"text.copy": {"options": [{"approach": "local_implementation"}]}}
    local.write_text(json.dumps({"version": 1, "workflow": "fixture_graph", "capabilities": capabilities}), encoding="utf-8")
    original_stat = Path.stat

    def guarded_stat(path, *args, **kwargs):
        assert not path.is_relative_to(legacy), f"Read retired workspace directory: {path}"
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", guarded_stat)
    guide = _guide(tmp_path, {"workflow": {"id": "fixture_graph"}})
    assert guide == capabilities


def _shown(proposal):
    return {key: section["sha256"] for key, section in proposal["review_sections"].items()}


def _confirm_draft(service, state):
    proposal = state["proposal"]
    return _change(service, state, "confirm_draft", f"confirm-draft-{state['revision']}",
                   proposal_id=proposal["proposal_id"], shown_diagram_sha256=proposal["draft_diagram_sha256"],
                   shown_sections=_shown(proposal), user_text="確認這一版流程")


def _draft(service, workflow_design_review, intent=None, *, graph=None, failing_case=False, combined=False):
    state = service.workflow_design("start", payload={
        "name": "本機流程", "task": "保留原文與大寫", "request_id": "new-work",
        **({"intent": intent} if intent is not None else {}),
    })
    graph = graph or data_graph()
    graph["quality_contract"]["success_criteria"] = ["保留原文及產生大寫"]
    if failing_case:
        graph["quality_contract"]["golden_cases"][0]["expected"]["upper"] = "WRONG"
    questions = service.workflow_design("questions", state["work_id"], {"domains": ["goal"]})
    goal = questions["questions"][0]
    assert goal["domain"] == "goal" and goal["kind"] == "text"
    state = service.workflow_design("reply", state["work_id"], {
        "expected_revision": questions["revision"], "request_id": "goal-text",
        "user_text": graph["workflow"]["goal"],
        "replies": [{"domain": "goal", "question_id": goal["question_id"]}],
    })
    state = service.workflow_design("prepare", state["work_id"], {
        "graph": graph, "design": {"rules": "保留原文"},
        "expected_revision": state["revision"], "request_id": "prepare",
    })
    assert "初稿可進入定稿" not in state["proposal"]["display_text"]
    if combined:
        preview = service.workflow_design("plan_tools", state["work_id"], {
            "revision": state["revision"], "preview_only": True,
        })
        assert preview["revision"] == state["revision"] and "build_preflight" in preview
    else:
        state = _confirm_draft(service, state)
    return service.workflow_design("review", state["work_id"], {
        "review": workflow_design_review(state["proposal"]),
        "expected_revision": state["revision"], "request_id": "review",
        **({"combined_confirmation": True} if combined else {}),
    })


def _approval(state):
    proposal = state["proposal"]
    answers = [{
        "question_id": item["question_id"], "scope_hash": item["scope_hash"],
        "value": "synthetic_trial", "user_text": "先用合成案例試做再安裝",
    } for item in state["questions"] if item["key"] == "case_strategy"]
    return {
        "decision": "approve", "user_text": "是，送交工作流定稿",
        "shown_sections": _shown(proposal), "proposal_id": proposal["proposal_id"],
        "review_hash": proposal["review_hash"], "request_id": "confirm",
        "shown_diagram_sha256": proposal["final_diagram_sha256"],
        "expected_revision": state["revision"],
        "answers": answers,
    }


def test_workflow_design_argument_mapping_applies_only_the_current_typed_choices(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review)
    work_id = state["work_id"]
    shown = service.workflow_design("plan_tools", work_id, {
        "revision": state["revision"], "preview_only": True, "argument_mapping": {"step": "upper"},
    })["argument_mapping"]
    assert shown["tool"] == "text.upper"
    row = shown["inputs"]["source"]
    assert row["status"] == "bound" and row["current"] == "artifact://copy/result"
    assert {item["source"] for item in row["candidates"]} == {"artifact://copy/result", "input://text"}
    choices = {"step": "upper", "scope_hash": shown["scope_hash"], "choices": {"source": "input://text"}}
    preview = service.workflow_design("plan_tools", work_id, {
        "preview_only": True, "argument_mapping": choices,
    })["argument_mapping"]
    assert preview["status"] == "proposed" and preview["proposed_inputs"]["source"]["source"] == "input://text"
    assert service.workflow_design("status", work_id)["revision"] == state["revision"]
    updated = service.workflow_design("prepare", work_id, {
        "expected_revision": state["revision"], "request_id": "map-upper-source",
        "design": {"rules": "確認大寫步驟讀取原輸入"}, "argument_mapping": choices,
    })
    upper = next(node for node in updated["proposal"]["graph"]["nodes"] if node["id"] == "upper")
    assert upper["inputs"]["source"]["source"] == "input://text"
    assert updated["status"] == "drafting"
    with pytest.raises(FlowError, match="對映範圍已失效"):
        service.workflow_design("plan_tools", work_id, {"preview_only": True, "argument_mapping": choices})


def test_collection_advice_uses_qualified_bindings_without_editing_draft(tmp_path, workflow_design_review):
    from flow_base.graph.collection_policy import collection_advice
    from test_graph_iterations import loop_graph

    service = WorkflowService(tmp_path)
    graph = loop_graph()
    state = _draft(service, workflow_design_review, graph=graph)
    report = service.workflow_design("plan_tools", state["work_id"], {
        "preview_only": True, "collection_advice": True, "revision": state["revision"],
    })
    candidate, = report["collection_advice"]
    assert candidate["status"] == "trial_available" and candidate["node"] == "loop"
    assert candidate["candidate"]["execution"]["max_in_flight"] == 2
    assert set(candidate["binding_fingerprints"]) == {"loop/work"}
    assert service.workflow_design("status", state["work_id"])["revision"] == state["revision"]
    blocked, = list(collection_advice(graph, {}))
    assert blocked["status"] == "keep_sequential" and "candidate" not in blocked


def _wait(service, work_id, *, recover_worker=False):
    # An isolated candidate may use the full 300-second verifier window.
    deadline = monotonic() + 330
    attempt = 0
    while monotonic() < deadline:
        state = service.workflow_design("status", work_id)
        if state["status"] == "finalized" or state["finalization"]["status"] == "needs_input":
            return state
        if recover_worker and state.get("next_action") == "advance":
            attempt += 1
            _change(service, state, "advance", f"recover-worker-{attempt}")
        sleep(0.1)
    pytest.fail(f"定稿未進入結束狀態：{state}")


def _change(service, state, operation, request_id=None, **payload):
    return service.workflow_design(operation, state["work_id"], {
        "request_id": request_id or operation, "expected_revision": state["revision"], **payload,
    })


def test_pending_build_continues_first_install_with_original_work_and_deferred_cases(
    tmp_path, workflow_design_review, monkeypatch,
):
    from flow_base.blueprints import workflow_design
    from flow_base.blueprints.completion_store import CompletionStore
    from flow_base.studio import design_preflight

    graph = data_graph()
    graph["quality_contract"]["golden_cases"] = [
        {"name": "記住原文", "expected": "保留首份輸出原文。"},
        {"name": "轉大寫", "expected": "第二份輸出為大寫。"},
    ]
    preview = {"graph": graph, "workflow_submission": True, "delivery_intent": "install", "display_text": ""}
    design_preflight(preview, tmp_path)
    assert preview["build_preflight"]["status"] == "ready"
    assert preview["build_preflight"]["build_gaps"] == []
    assert len(preview["build_preflight"]["synthetic_trial_case_gaps"]) == 2
    service = WorkflowService(tmp_path)
    reviewed = _draft(service, workflow_design_review, "build", graph=graph)
    work_id = reviewed["work_id"]
    accepted = service.workflow_design("submit_for_finalization", work_id, _approval(reviewed))
    assert accepted["intent"] == "build" and not service.list_workflows()
    assert [gap["code"] for gap in accepted["finalization"]["gaps"]] == ["TRIAL_CASE_NOT_EXECUTABLE"] * 2
    store = CompletionStore(service.workspace.runtime)
    before = store.observe(work_id)
    with pytest.raises(FlowError, match="原工作取得安裝核准"):
        service.blueprint_completion("submit", before["completion_id"], {
            "action": "continue_as_install", "request_id": "unauthorized-direct",
            "expected_revision": accepted["finalization"]["revision"],
        })
    preview = service.workflow_design("preview_install", work_id)
    assert preview["mode"] == "first_install_intent" and preview["installed"] is None
    with pytest.raises(FlowError, match="安裝範圍已變更"):
        _change(service, accepted, "install", "stale-scope", scope_hash="stale", user_text="請完成安裝")
    with pytest.raises(FlowError, match="明確同意"):
        _change(service, accepted, "install", "wrong-work", scope_hash=preview["scope_hash"],
                user_text="請將另一份流程完成安裝")

    def interrupted(*args):
        raise ConnectionError("test interrupted following durable approval")

    approval = {"request_id": "promote-to-install", "scope_hash": preview["scope_hash"],
                "expected_revision": accepted["revision"], "user_text": "幫我把本機流那隻安裝完畢"}
    with monkeypatch.context() as crash:
        crash.setattr(workflow_design, "_continue_install_intent", interrupted)
        with pytest.raises(ConnectionError, match="durable approval"):
            service.workflow_design("install", work_id, approval)
    pending = service.workflow_design("status", work_id)
    assert pending["intent"] == "install" and pending["next_action"] == "advance"
    assert pending["installation_intent_approval"]["user_text"] == approval["user_text"]
    service.workflow_design("install", work_id, approval)
    finished = _wait(WorkflowService(tmp_path), work_id)
    assert finished["design_stage"] == "ready_to_run", finished
    assert finished["finalization"]["case_strategy"]["mode"] == "observe_runtime"
    assert finished["finalization"]["installation"]["case_acceptance"]["status"] == "pending_real_runs"
    assert service.workspace.discover(read_only=True)["graph_copy"].manifest.version == "1.0.0"
    timing = service.workflow_timeline(work_id=work_id, limit=1)["summary"]["installation_timing"]
    assert len(timing) == 1
    measured = {period["stage"]: period for period in timing[0]["periods"]}
    assert set(measured) == {"build_and_verification", "installation", "recorded_install_request_to_receipt"}
    assert measured["recorded_install_request_to_receipt"]["seconds"] >= measured["installation"]["seconds"] >= 0
    after = store.observe(work_id)
    assert before["completion_id"] == after["completion_id"]
    assert before["approval_receipts"]["finalization"] == after["approval_receipts"]["finalization"]
    assert service.workflow_design("install", work_id, approval)["finalized"] == finished["finalized"]


def test_n8n_original_design_reaches_reviewed_install_and_run(tmp_path, workflow_design_review):
    from pathlib import Path

    source = tmp_path / "n8n.json"
    source.write_bytes((Path(__file__).parent / "fixtures/n8n/single-item-if.json").read_bytes())
    service = WorkflowService(tmp_path)
    preview = service.workflow_design("preview_import_source", payload={
        "format": "n8n", "path": source.name, "request_id": "import-preview",
    })
    opened = service.workflow_design("apply_import_source", payload={
        "import_id": preview["import_id"], "report_sha256": preview["report_sha256"],
        "expected_revision": preview["revision"], "request_id": "import-open",
    })
    work_id = opened["work_id"]
    state = service.workflow_design("prepare_imported_source", work_id, {
        "expected_revision": opened["design_revision"], "request_id": "n8n-prepare", "report_sha256": preview["report_sha256"],
        "workflow_id": "n8n_reviewed", "design": {"rules": "保留原來源單筆條件與兩條出口"},
        "success_criteria": ["輸出符合條件的具名 score"],
        "golden_cases": [{"inputs": {}, "expected": {"result": {"score": 7}}}],
    })
    assert state["source_import"]["mapping_status"] == "exact" and state["source_import"]["mapped_graph_sha256"]
    approved_draft = _confirm_draft(service, state)
    tools = service.workflow_design("plan_tools", work_id)
    assert tools["build_preflight"]["status"] == "ready"
    review = workflow_design_review(approved_draft["proposal"])
    critical, = review["policy"]["critical_steps"]
    del review["variables"][f"check/{critical}/format/min"]
    accepted = preview["redacted_preview"]["nodes"][3]["target_node_id"]
    review["step_decisions"][critical]["critical"] = False
    review["step_decisions"][accepted]["critical"] = True
    review["policy"]["critical_steps"] = {accepted: {"machine": [
        {"id": "fixture", "output": "item", "evaluator": "equals", "expected": {"score": 7}},
    ]}}
    final = _change(service, approved_draft, "review", review=review)
    assert "classDef baseStep" in final["proposal"]["final_diagram"]
    assert service.list_workflows() == []
    service.workflow_design("submit_for_finalization", work_id, _approval(final))
    built = _wait(service, work_id)
    assert built["status"] == "finalized", built
    scope = service.workflow_design("preview_install", work_id)
    installed = _change(service, built, "install", scope_hash=scope["scope_hash"], user_text="是")
    assert installed["finalization"]["installation"]["status"] == "installed"
    request = tmp_path / "input.json"
    request.write_text('{"inputs": {}}', encoding="utf-8")
    run = service.run_workflow_sync({"task": "n8n_reviewed", "source": request})
    assert run["blueprint"]["outputs"] == {"result": {"score": 7}}


def test_import_source_two_hosts_open_one_original_draft(tmp_path):
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures/n8n/single-item-if.json"
    (tmp_path / "source.json").write_bytes(fixture.read_bytes())
    service = WorkflowService(tmp_path)
    preview = service.workflow_design("preview_import_source", payload={
        "format": "n8n", "path": "source.json", "request_id": "shared-preview",
    })
    payload = {"import_id": preview["import_id"], "expected_revision": preview["revision"],
               "report_sha256": preview["report_sha256"], "request_id": "open-once"}

    def apply():
        return WorkflowService(tmp_path).workflow_design("apply_import_source", payload=payload)

    with ThreadPoolExecutor(max_workers=2) as hosts:
        first, second = (hosts.submit(apply) for _ in range(2))
        assert first.result() == second.result()
    original = first.result()
    with pytest.raises(FlowError) as other:
        service.workflow_design("apply_import_source", payload={**payload, "request_id": "separate-open"})
    assert other.value.code == "REVISION_CONFLICT" and other.value.details["work_id"] == original["work_id"]
    assert original["design_revision"] == 1 and original["executable"] is False


def test_draft_mermaid_gates_tool_lookup_and_reopens_after_process_change(tmp_path, monkeypatch):
    from flow_base.graph import builder, capabilities

    service = WorkflowService(tmp_path)
    observed = []
    preflights = []
    original_preflight = builder.preflight_graph

    def track_preflight(*args, **kwargs):
        preflights.append(True)
        return original_preflight(*args, **kwargs)

    def observe(_workspace):
        observed.append(True)
        return {}, {"status": "test"}

    monkeypatch.setattr(builder, "preflight_graph", track_preflight)
    monkeypatch.setattr(capabilities, "capability_observation", observe)
    assert "configured_tools" not in service.workflow_design("host_contract")
    start = service.workflow_design("start", payload={
        "name": "文字流程", "task": "產生兩種文字", "presentation": "conversation", "request_id": "start",
    })
    graph = data_graph()
    draft = _change(service, start, "prepare", graph=graph, design={"rules": "保留原文"})
    proposal = draft["proposal"]
    assert draft["design_stage"] == "draft_review_required"
    original = service.workflow_design("review_diagram", draft["work_id"], {"limit": 60})
    assert proposal["mermaid_markdown"].startswith("```mermaid\nflowchart")
    assert set(proposal["review_sections"]) == {"scope", "process", "acceptance"}
    assert "build_preflight" not in proposal and not preflights and not observed
    with pytest.raises(FlowError, match="Mermaid"):
        service.workflow_design("plan_tools", draft["work_id"])
    with pytest.raises(FlowError, match="Mermaid"):
        _change(service, draft, "review", review={})
    with pytest.raises(FlowError, match="明確同意"):
        _change(service, draft, "confirm_draft", proposal_id=proposal["proposal_id"],
                shown_diagram_sha256=proposal["draft_diagram_sha256"], shown_sections=_shown(proposal),
                user_text="請再加一個步驟")
    proof = {
        "proposal_id": proposal["proposal_id"],
        "shown_diagram_sha256": proposal["draft_diagram_sha256"],
        "shown_sections": _shown(proposal),
    }
    with pytest.raises(FlowError, match="明確同意"):
        _change(service, draft, "confirm_draft", "confirm-wrong-revision", **proof,
                user_text=f"確認 Studio 第 {draft['revision'] - 1} 版草稿")
    reply = f"確認 Studio 第 {draft['revision']} 版草稿"
    approved = _change(service, draft, "confirm_draft", "confirm-current-revision", **proof, user_text=reply)
    assert approved["draft_confirmation"]["user_text"] == reply
    assert not preflights and not observed

    tool_plan = service.workflow_design("plan_tools", draft["work_id"], {"revision": approved["revision"]})
    assert tool_plan["work_id"] == draft["work_id"] and preflights and observed
    assert "copy" in tool_plan["build_preflight"]["tools"]["available_bindings"]

    prep = copy.deepcopy(graph["nodes"][1])
    prep["id"] = "prepare_text"
    graph["nodes"][1]["inputs"]["source"]["source"] = "artifact://prepare_text/result"
    graph["nodes"].append(prep)
    graph["workflow"]["revision"] += 1
    revised = _change(
        service, approved, "prepare", "revise-flow", graph=graph, design={"rules": "保留原文"},
        diagram_labels={"steps": {"prepare_text": "準備文字"}, "ports": {"result": "處理結果"}},
    )
    assert revised["work_id"] == draft["work_id"] and revised["design_stage"] == "draft_review_required"
    assert revised["draft_confirmation"] is None and "準備文字" in revised["proposal"]["mermaid_markdown"]
    assert revised["proposal"]["draft_diagram_sha256"] != proposal["draft_diagram_sha256"]
    expanded = service.workflow_design("review_diagram", revised["work_id"], {"limit": 60})
    original_nodes = [row["item"] for row in original["items"] if row["type"] == "node"]
    expanded_nodes = [row["item"] for row in expanded["items"] if row["type"] == "node"]
    assert expanded_nodes[:-1] == original_nodes
    assert expanded_nodes[-1]["node_path"] == "prepare_text"
    original_edges = [row["item"] for row in original["items"] if row["type"] == "edge"]
    expanded_ids = [row["item"]["id"] for row in expanded["items"] if row["type"] == "edge"]
    input_id = next(row["id"] for row in original_nodes if row["role"] == "input")
    copy_id = next(row["id"] for row in original_nodes if row["node_path"] == "copy")
    replaced = [
        row for row in original_edges if (row["from"], row["to"]) == (input_id, copy_id)
    ]
    assert {row["kind"] for row in replaced} == {"control", "data"}
    assert not {row["id"] for row in replaced}.intersection(expanded_ids)
    remaining = [row["id"] for row in original_edges if row not in replaced]
    assert expanded_ids[: len(remaining)] == remaining
    with pytest.raises(FlowError, match="校閱範圍已更新"):
        _change(service, revised, "confirm_draft", proposal_id=proposal["proposal_id"],
                shown_diagram_sha256=proposal["draft_diagram_sha256"], shown_sections=_shown(proposal),
                user_text="確認舊版流程")
    with pytest.raises(FlowError, match="Mermaid"):
        service.workflow_design("plan_tools", revised["work_id"])
    current = _confirm_draft(service, revised)
    assert service.workflow_design("plan_tools", current["work_id"])["revision"] == current["revision"]
    same_flow = _change(service, current, "prepare", "same-flow", graph=graph, design={"rules": "保留原文"})
    assert same_flow["proposal"]["mermaid_markdown"] == revised["proposal"]["mermaid_markdown"]
    with pytest.raises(FlowError, match="不存在的步驟、資料埠或判斷欄位"):
        _change(service, same_flow, "prepare", "invalid-labels", graph=graph,
                diagram_labels={"ports": {"typo": "誤植"}})
    cleared = _change(service, same_flow, "prepare", "clear-labels", graph=graph,
                      design={"rules": "保留原文"}, diagram_labels={})
    assert "準備文字" not in cleared["proposal"]["mermaid_markdown"]
    assert "處理結果" not in cleared["proposal"]["mermaid_markdown"]
    assert cleared["draft_confirmation"] is None


def test_design_review_section_can_be_read_from_the_original_revision(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    reviewed = _draft(service, workflow_design_review, "build")
    work_id = reviewed["work_id"]
    initial = service.workflow_design("review_section", work_id, {"section": "acceptance"})
    graph = data_graph()
    graph["quality_contract"]["success_criteria"] = ["保留原文及產生大寫"]
    draft = _change(service, reviewed, "prepare", "revised-draft", graph=graph, design={"rules": "保留原文"})
    assert draft["draft_confirmation"] == reviewed["draft_confirmation"]
    review = workflow_design_review(draft["proposal"], workspace=tmp_path)
    review["policy"]["scope"] = "僅院外的例外情境需要另取核准。"
    latest = _change(service, draft, "review", "scope-revision", review=review)
    updated = service.workflow_design("review_section", work_id, {"section": "acceptance"})
    pinned = service.workflow_design("review_section", work_id, {
        "section": "acceptance", "revision": initial["revision"],
    })
    assert pinned == initial and updated["revision"] == latest["revision"]
    assert updated["sha256"] != pinned["sha256"]
    assert "院外的例外情境" in updated["text"]
    saved = service.workflow_design("history", work_id, {"revision": initial["revision"]})
    assert saved["questions"] == reviewed["questions"]
    assert saved["proposal"]["review_sections"]["acceptance"]["sha256"] == pinned["sha256"]
    submission = _approval(latest)
    submission["shown_sections"]["acceptance"] = pinned["sha256"]
    with pytest.raises(FlowError, match="本版所有預填內容"):
        service.workflow_design("submit_for_finalization", work_id, submission)
    assert service.workflow_design("status", work_id)["revision"] == latest["revision"]


def test_user_suggestion_reopens_draft_even_with_same_diagram_and_scope(tmp_path):
    from flow_base.core.conversation_cases import UserTurn

    turn = UserTurn("managed-thread", "not-approval", "請再等等")
    service = WorkflowService(tmp_path, user_turn_source=lambda: turn)
    started = service.workflow_design("start", payload={
        "name": "文字流程", "task": "產生兩種文字", "presentation": "conversation", "request_id": "start",
    })
    graph = data_graph()
    draft = _change(service, started, "prepare", graph=graph)
    with pytest.raises(FlowError) as forged:
        _confirm_draft(service, draft)
    assert forged.value.code == "HOST_USER_EVENT_REQUIRED"
    turn = UserTurn("managed-thread", "first-approval", "確認這一版流程")
    approved = _confirm_draft(service, draft)
    assert approved["draft_confirmation"]["host_approval"]["user_event_id"] == "first-approval"
    work_id = approved["work_id"]

    with pytest.raises(FlowError, match="布林值"):
        _change(service, approved, "prepare", "invalid-feedback", graph=graph, reopen_draft="true")
    assert service.workflow_design("status", work_id)["draft_confirmation"] == approved["draft_confirmation"]

    revised = _change(service, approved, "prepare", "user-feedback", graph=graph, reopen_draft=True)
    assert revised["work_id"] == work_id
    assert revised["design_stage"] == "draft_review_required" and revised["draft_confirmation"] is None
    before, after = draft["proposal"], revised["proposal"]
    assert after["mermaid_markdown"] == before["mermaid_markdown"]
    assert after["draft_diagram_sha256"] == before["draft_diagram_sha256"]
    assert after["proposal_id"] != before["proposal_id"] and _shown(after) != _shown(before)
    with pytest.raises(FlowError, match="Mermaid"):
        service.workflow_design("plan_tools", work_id)
    with pytest.raises(FlowError, match="校閱範圍已更新"):
        _change(service, revised, "confirm_draft", "old-presentation", proposal_id=before["proposal_id"],
                shown_diagram_sha256=before["draft_diagram_sha256"], shown_sections=_shown(before),
                user_text="確認流程")
    with pytest.raises(FlowError) as reused:
        _confirm_draft(service, revised)
    assert reused.value.code == "CONVERSATION_CASE_EVENT_CONFLICT"
    turn = UserTurn("managed-thread", "revised-approval", "確認這一版流程")
    confirmed = _confirm_draft(service, revised)
    assert confirmed["draft_confirmation"]["scope_hash"] == approved["draft_confirmation"]["scope_hash"]
    assert confirmed["design_stage"] == "tool_selection"


@pytest.mark.parametrize("intent", ["build", "install"])
def test_design_submission_delivers_runnable_version(tmp_path, workflow_design_review, intent):
    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, intent)
    work_id = state["work_id"]
    assert "送交工作流定稿" in state["proposal"]["display_text"]
    expected_delivery = "安裝於目前工作區" if intent == "install" else "交付已驗證的候選版本"
    assert expected_delivery in state["proposal"]["review_sections"]["scope"]["display_text"]
    assert state["proposal"]["build_preflight_guidance"]["completion_tool"] == "workflow_design"
    with pytest.raises(FlowError, match="缺少"):
        service.workflow_design("submit_for_finalization", work_id, {**_approval(state), "shown_sections": {}})
    accepted = service.workflow_design("submit_for_finalization", work_id, _approval(state))
    assert accepted["work_id"] == work_id
    assert accepted["status"] == "finalizing"
    finished = _wait(WorkflowService(tmp_path), work_id)
    assert finished["status"] == "finalized", finished["finalization"]
    assert finished["finalized"]["reference"] == "graph_copy@1.0.0"
    version_task = service.workspace.task(finished["finalized"]["reference"], read_only=True)
    assert {file.name for file in version_task.package_folder.iterdir()} == {version_task.manifest.package}
    if intent == "install":
        assert finished["finalization"]["case_strategy"]["mode"] == "synthetic_trial"
    assert not (tmp_path / "blueprints").exists()
    assert bool(service.list_workflows()) is (intent == "install")
    assert finished["design_stage"] == ("ready_to_run" if intent == "install" else "candidate_verified")
    source = tmp_path / "input.json"
    source.write_text(json.dumps({"inputs": {"text": "reply"}}), encoding="utf-8")
    argv = ("workflow-design", "status", "--work-id", work_id)
    assert cli(tmp_path, *argv)["result"]["finalized"] == finished["finalized"]
    run = service.run_workflow_sync({"task": finished["finalized"]["reference"], "source": source})
    assert run["blueprint"]["outputs"] == {"original": "reply", "upper": "REPLY"}
    assert service.get_run_status(run["run_id"])["execution_status"] == "succeeded"
    node_events = {(row["step"], row["event"]) for row in run["blueprint"]["feedback_events"]}
    assert {("copy", "running"), ("copy", "succeeded"), ("upper", "running"), ("upper", "succeeded")} <= node_events
    console = service.workspace.runtime.logs / run["flow_id"] / run["run_id"] / "console.log"
    text = console.read_text(encoding="utf-8")
    assert "節點開始】 copy" in text and "節點完成】 upper" in text
    work_timeline = service.workflow_timeline(work_id=work_id, limit=200)
    assert run["run_id"] in work_timeline["scope"]["run_ids"]
    assert {"studio.handoff", "runtime.handoff", "runtime.events", "runtime.artifacts"}.issubset(
        {event["source"] for event in work_timeline["events"]}
    )
    assert any(event["kind"] == "blueprint.build" and event["parent_refs"] for event in work_timeline["events"])
    timing = work_timeline["summary"]["installation_timing"]
    if intent == "install":
        assert len(timing) == 1 and timing[0]["build_id"] == finished["finalized"]["build_id"]
        assert {period["stage"] for period in timing[0]["periods"]} == {"build_and_verification", "installation"}
    else:
        assert timing == []
    by_run = service.workflow_timeline(run_id=run["run_id"], limit=200)
    assert work_id in by_run["scope"]["work_ids"]
    assert by_run["summary"]["runs"][0]["execution_status"] == "succeeded"
    assert by_run["summary"]["runs"][0]["delivery_status"] == "published"
    selected = service.workflow_timeline(work_id=work_id, version_reference="graph_copy@1.0.0", limit=200)
    assert selected["scope"]["version_references"] == ["graph_copy@1.0.0"]
    assert run["run_id"] in selected["scope"]["run_ids"]
    absent = service.workflow_timeline(work_id=work_id, version_reference="graph_copy@9.0.0", limit=200)
    assert absent["status"] == "unknown" and not absent["events"]
    assert service.workflow_design("submit_for_finalization", work_id, _approval(state)) == finished

    if intent == "build":
        async def queue_from_host():
            async with client_for(tmp_path) as client:
                read = await call(client, "workflow_design", operation="status", work_id=work_id)
                assert read["result"]["finalized"] == finished["finalized"]
                preview = await call(client, "plan_workflow", workflow_id="graph_copy@1.0.0",
                                     source=str(source))
                assert preview["ok"], preview
                plan = preview["result"]["plan"]
                next_action = plan["next_actions"][0]
                call_args = next_action["arguments"]
                assert call_args["workflow_id"] == "graph_copy@1.0.0"
                submission = await call(client, next_action["tool"], **call_args)
                assert submission["ok"], submission
                return submission["result"]["execution_id"]

        execution = asyncio.run(queue_from_host())
        cli(tmp_path, "queue-worker", "--once")
        assert service.get_workflow_status(execution)["status"] == "succeeded"
        assert not service.list_workflows()

    wheel = version_task.package_folder / version_task.manifest.package
    with wheel.open("ab") as output:
        output.write(b"modified runtime wheel")
    with pytest.raises(FlowError, match="檔案已變更"):
        service.workspace.task(finished["finalized"]["reference"], read_only=True)


def test_failed_finalization_keeps_the_same_work_without_a_version(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, "install", failing_case=True)
    work_id = state["work_id"]
    service.workflow_design("submit_for_finalization", work_id, _approval(state))
    outcome = _wait(service, work_id)
    assert outcome["work_id"] == work_id
    assert outcome["finalization"]["status"] == "needs_input"
    assert outcome["finalization"]["gaps"]
    assert "finalized" not in outcome and not service.list_workflows()
    with pytest.raises(FlowError) as exc:
        service.workspace.task("graph_copy@1.0.0")
    assert exc.value.code == "TASK_UNKNOWN"


def test_environment_recheck_keeps_the_confirmed_work_and_honors_gap_scope(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    graph = data_graph()
    copy_step = next(node for node in graph["nodes"] if node["id"] == "copy")
    copy_step["capability"] = "fixture.unavailable"
    draft = _draft(service, workflow_design_review, "build", graph=graph)
    service.workflow_design("submit_for_finalization", draft["work_id"], _approval(draft))
    blocked = _wait(service, draft["work_id"])
    gap = next(row for row in blocked["finalization"]["gaps"] if row["location"] == "copy")
    payload = {"action": "refresh_environment", "finalization_revision": blocked["finalization"]["revision"],
               "gap_id": gap["id"], "scope_hash": gap["scope_hash"]}
    with pytest.raises(FlowError) as exc:
        _change(service, blocked, "resolve", **{**payload, "scope_hash": "stale"})
    assert exc.value.code == "REVISION_CONFLICT"
    refreshed = _change(service, blocked, "resolve", **payload)
    assert refreshed["work_id"] == draft["work_id"] and refreshed["status"] == "finalizing"
    assert refreshed["finalization"]["revision"] > payload["finalization_revision"]
    assert _change(service, blocked, "resolve", **payload) == refreshed


def test_local_write_qualification_requires_a_selected_offline_write_scope():
    from flow_base.graph.portable import automatic_probe

    candidate = {"allowed": True, "locus": "local_runtime", "cost_micro_usd": 0,
                 "permission_scope": ["output.write"]}
    binding = {"network": False, "side_effect": "local_write"}
    assert not automatic_probe(candidate, binding)
    assert automatic_probe(candidate, binding, allow_local_write=True)
    assert not automatic_probe(candidate, {**binding, "network": True}, allow_local_write=True)
    assert not automatic_probe(candidate, {**binding, "side_effect": "external"}, allow_local_write=True)


def test_local_write_probe_supplies_runtime_checkpoint_in_an_isolated_workspace(tmp_path, monkeypatch):
    from flow_base.blueprints.sessions import Assets
    from flow_base.graph import adapter_probe
    from flow_base.workspace import Workspace

    original = Workspace(tmp_path)
    source = tmp_path / "fixture.txt"
    source.write_text("isolated fixture", encoding="utf-8")
    token = Assets(original.runtime).store(source)
    probes = []

    def adapter(_binding, _node, inputs, _parameters, *, workspace, checkpoint_dir):
        trial = Workspace(workspace)
        session = checkpoint_dir.parent.parent
        assert session.parent == trial.runtime.home / "blueprint_jobs"
        assert json.loads((session / "state.json").read_bytes())["run_id"].startswith("run_")
        assert Assets(trial.runtime).resolve(inputs["asset"]).read_text() == "isolated fixture"
        checkpoint_dir.mkdir(parents=True)
        (checkpoint_dir / "log.txt").write_text("fixture delivery")
        probes.append(trial.root)
        return {"written": True}

    monkeypatch.setattr(adapter_probe, "execute_local", adapter)
    observation = adapter_probe.measure_local({"workspace": str(tmp_path), "binding": {"side_effect": "local_write"},
        "node": {"parameters": {}}, "cases": [{"id": "log", "inputs": {"asset": token},
        "expected_error": None, "expected": {"written": True}}]})
    assert observation["behavior"]["status"] == "PASS"
    qualified, = probes
    assert qualified != tmp_path and not qualified.exists()
    assert not (original.runtime.home / "blueprint_jobs").exists()


def test_case_strategy_and_confirmation_accept_partial_native_replies(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, "install")
    work_id = state["work_id"]
    questions = service.workflow_design("questions", work_id)["questions"]
    choice, confirmation = questions
    assert (choice["kind"], confirmation["kind"]) == ("choice", "yes_no")
    assert choice["recommended_id"] == "observe_runtime" and choice["cases"]
    no_choice = {**_approval(state), "answers": []}
    with pytest.raises(FlowError, match="本版工具及驗收方式"):
        service.workflow_design("submit_for_finalization", work_id, no_choice)
    selected = {
        "question_id": choice["question_id"], "scope_hash": choice["scope_hash"],
        "value": "observe_runtime", "user_text": "先安裝，於實際執行時驗收",
    }
    params = {"request_id": "accept-strategy", "expected_revision": state["revision"]}
    with pytest.raises(FlowError, match="範圍已變更"):
        service.workflow_design("answer", work_id, {**params, "answers": [{**selected, "scope_hash": "stale"}]})
    state = service.workflow_design("answer", work_id, {**params, "answers": [selected]})
    assert list(state["answers"]) == ["case_strategy"]
    no = {
        "question_id": confirmation["question_id"], "scope_hash": confirmation["scope_hash"],
        "value": False, "user_text": "否",
    }
    with pytest.raises(FlowError, match="已保存的回覆不同"):
        service.workflow_design("submit_for_finalization", work_id, {**_approval(state), "answers": [no]})
    yes = {**no, "value": True, "user_text": "是"}
    service.workflow_design("submit_for_finalization", work_id, {**_approval(state), "answers": [yes]})
    finished = _wait(service, work_id)
    assert finished["status"] == "finalized"
    assert finished["finalization"]["installation"]["case_acceptance"]["status"] == "pending_real_runs"


def test_negative_reply_keeps_draft_and_does_not_start_a_candidate(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, "build")
    (question,) = state["questions"]
    result = service.workflow_design("submit_for_finalization", state["work_id"], {
        **_approval(state), "decision": "decline", "user_text": "否", "answers": [{
            "question_id": question["question_id"], "scope_hash": question["scope_hash"],
            "value": False, "user_text": "否", "message_ref": "host/decline",
        }],
    })
    assert result["project_id"] == state["project_id"] and result["work_id"] == state["work_id"]
    assert result["status"] == "drafting" and "finalization" not in result
    assert result["answers"]["submit_for_finalization"]["message_ref"] == "host/decline"
    assert not (tmp_path / "share_states" / "blueprint_drafts").exists()
    assert not (tmp_path / "share_states" / "workflow_sources").exists()


def test_host_contract_example_and_paginated_review_use_the_same_scope(tmp_path):
    service = WorkflowService(tmp_path)
    contract = service.workflow_design("host_contract")
    assert contract["question_types"] == ["choice", "yes_no", "text"]
    assert contract["server"]["args"][-1] == "mcp-stdio"
    draft_input = contract["prepare_example"]
    start = service.workflow_design("start", payload={
        "name": "範例", "task": "回傳輸入文字", "presentation": "conversation", "request_id": "host-contract",
    })
    draft = service.workflow_design("prepare", start["work_id"], draft_input)
    assert "graph" not in draft["proposal"] and len(json.dumps(draft).encode()) < 16000
    assert "保留原文" in draft["proposal"]["mermaid_markdown"]
    initial_diagram_sha256 = draft["proposal"]["draft_diagram_sha256"]
    draft = _confirm_draft(service, draft)
    review = contract["review_fields"]
    review["glossary"] = {"原文": "輸入的文字"}
    review["variables"] = {
        key: {"kind": value["suggested_kind"]}
        for key, value in draft["proposal"]["draft_design"]["variables"].items()
    }
    reviewed = service.workflow_design("review", start["work_id"], {
        "expected_revision": draft["revision"], "request_id": "test-contract-review", "review": review,
    })
    diagram = reviewed["proposal"]["mermaid_markdown"]
    for label in ("保留原文", "檢核輸入", "檢核輸出", "整理交付結果", "檢核未通過"):
        assert label in diagram
    for name, section in reviewed["proposal"]["review_sections"].items():
        page = service.workflow_design("review_section", start["work_id"], {"section": name})
        assert page["sha256"] == section["sha256"]
        assert page["text"] and page["revision"] == reviewed["revision"]
        if name == "implementation":
            assert "輸入的文字" in page["text"] and "工具配置及權限" in page["text"]

    submission = contract["submit_for_finalization_example"]
    submission["work_id"] = start["work_id"]
    question = next(row for row in reviewed["questions"] if row["key"] == "submit_for_finalization")
    payload = submission["payload"]
    payload.update(
        expected_revision=reviewed["revision"], proposal_id=reviewed["proposal"]["proposal_id"],
        review_hash=reviewed["proposal"]["review_hash"], shown_sections=_shown(reviewed["proposal"]),
        shown_diagram_sha256=reviewed["proposal"]["final_diagram_sha256"],
        decision="decline", user_text="否",
    )
    payload["answers"][0].update(question_id=question["question_id"], scope_hash=question["scope_hash"],
                                 value=False, user_text="否")

    async def check_submission_contract():
        async with client_for(tmp_path) as client:
            for changes, message in (({"question_id": question["question_id"]}, "須放在 answers"),
                                     ({"decision": "yes"}, "須為 approve 或 decline")):
                rejected = await call(client, "workflow_design", **{**submission, "payload": {**payload, **changes}})
                assert rejected["error"]["code"] == "INVALID_CONFIGURATION"
                assert message in rejected["error"]["message"]
                status = await call(client, "workflow_design", operation="status", work_id=start["work_id"])
                assert status["result"]["revision"] == reviewed["revision"]
                assert status["result"]["answers"] == {}
            wrong_diagram = await call(client, "workflow_design", **{
                **submission, "payload": {**payload, "shown_diagram_sha256": initial_diagram_sha256},
            })
            assert wrong_diagram["error"]["code"] == "REVISION_CONFLICT"
            assert "Mermaid" in wrong_diagram["error"]["message"]
            result = await call(client, "workflow_design", **submission)
            assert result["ok"], result
            assert result["result"]["status"] == "drafting"
            assert result["result"]["answers"]["submit_for_finalization"]["user_text"] == "否"

    asyncio.run(check_submission_contract())


def test_plain_text_cli_design_runs_and_exports_the_finalized_workflow(tmp_path, workflow_design_review):
    from itertools import count
    from types import SimpleNamespace

    payload_ids = count()

    def design(operation, work_id=None, payload=None):
        args = ["workflow-design", operation]
        if work_id:
            args.extend(("--work-id", work_id))
        if payload is not None:
            path = tmp_path / f"request-{next(payload_ids)}.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            args.extend(("--payload", path))
        return cli(tmp_path, *args)["result"]

    assert design("host_contract")["fallback"] == "chat_text"
    state = _draft(SimpleNamespace(workflow_design=design), workflow_design_review, combined=True)
    assert state["intent"] == "install"
    assert state["design_stage"] == "final_review_required" and not state.get("draft_confirmation")
    assert state["proposal"]["combined_confirmation"] is True
    assert "安裝於目前工作區" in state["proposal"]["review_sections"]["scope"]["display_text"]
    selected = _approval(state)
    selected["answers"] = []
    yes = next(question for question in state["questions"] if question["kind"] == "yes_no")
    selected["answers"].append({"question_id": yes["question_id"], "scope_hash": yes["scope_hash"],
                                "value": True, "user_text": "是，送交工作流定稿"})
    work_id = state["work_id"]
    design("submit_for_finalization", work_id, selected)
    deadline = monotonic() + 330
    while monotonic() < deadline:
        state = design("status", work_id)
        if state["status"] == "finalized" or state["finalization"]["status"] == "needs_input":
            break
        sleep(0.2)
    assert state["status"] == "finalized", state
    assert state["design_stage"] == "ready_to_run"
    assert state["finalization"]["status"] == "installed"
    assert state["finalization"]["installation"]["version"] == state["finalized"]["version"]
    assert state["finalization"]["case_strategy"]["mode"] == "observe_runtime"
    assert state["finalization"]["installation"]["basic_verification"]["environment"]["status"] == "ready"
    assert state["answers"]["submit_for_finalization"]["user_text"] == "是，送交工作流定稿"

    source = tmp_path / "text.json"
    source.write_text(json.dumps({"inputs": {"text": "plain text"}}), encoding="utf-8")
    workflow_id = state["finalized"]["workflow_id"]
    assert not cli(tmp_path, "plan", "--task", workflow_id, "--input", source)["result"]["blocked"]
    # A cold Windows invocation includes the supervised worker and publication.
    run = cli(tmp_path, "run", "--task", workflow_id, "--input", source, timeout=120)["result"]
    assert run["blueprint"]["outputs"] == {"original": "plain text", "upper": "PLAIN TEXT"}
    assert run["blueprint"]["capability_acceptance"]["status"] == "fully_verified"
    assert design("status", work_id)["finalization"]["capability_acceptance"]["status"] == "fully_verified"
    assert not (tmp_path / "blueprints").exists()

    preview = design("preview_share", work_id, {"destination": "shares/workflow.zip"})
    receipt = design("export_share", work_id, {"destination": "shares/workflow.zip", "scope_hash": preview["scope_hash"],
                     "expected_revision": state["revision"], "request_id": "share-from-cli", "user_text": "確認匯出分享",
                     "approved_skills": []})
    assert receipt["status"] == "exported" and (tmp_path / "shares/workflow.zip").is_file()


def test_share_round_trip_revalidates_in_receiving_workspace(tmp_path, workflow_design_review):
    from zipfile import ZipFile

    sender = tmp_path / "sender"
    receiver = tmp_path / "receiver"
    sender.mkdir()
    receiver.mkdir()
    service = WorkflowService(sender)
    def make_review(proposal):
        return workflow_design_review(proposal, workspace=sender)

    draft = _draft(service, make_review, "build")
    request = {"destination": "shares/workflow.zip"}
    with pytest.raises(FlowError, match="定稿通過"):
        service.workflow_design("preview_share", draft["work_id"], request)
    accepted = service.workflow_design("submit_for_finalization", draft["work_id"], _approval(draft))
    state = _wait(service, accepted["work_id"])
    assert state["status"] == "finalized"
    with pytest.raises(FlowError):
        service.workflow_design("preview_share", state["work_id"], {"destination": "../other.zip"})
    with pytest.raises(FlowError):
        service.workflow_design("preview_share", state["work_id"], {"destination": "share_states/workflow.zip"})

    shown = service.workflow_design("preview_share", state["work_id"], request)
    assert {member["name"] for member in shown["members"]} == {"portable-workflow.json", "source.blueprint"}
    assert not (sender / "shares").exists()
    approval = {**request, "scope_hash": shown["scope_hash"], "approved_skills": [], "user_text": "確認匯出分享"}
    with pytest.raises(FlowError, match="明確同意"):
        _change(service, state, "export_share", "decline-share", **{**approval, "user_text": "不要匯出"})
    with pytest.raises(FlowError, match="重新預覽"):
        _change(service, state, "export_share", "bad-share", **{**approval, "scope_hash": "stale"})
    receipt = _change(service, state, "export_share", "export-one", **approval)
    assert receipt["status"] == "exported" and receipt["archive_sha256"] == shown["archive_sha256"]
    assert _change(service, state, "export_share", "export-one", **approval) == receipt
    with pytest.raises(FlowError, match="已有檔案"):
        _change(service, state, "export_share", "export-two", **approval)

    path = receiver / "workflow.zip"
    path.write_bytes((sender / request["destination"]).read_bytes())
    from io import BytesIO

    with ZipFile(path) as package, ZipFile(receiver / "unsafe.zip", "w") as altered:
        with ZipFile(BytesIO(package.read("source.blueprint"))) as source:
            graph = json.loads(source.read("design/blueprint.json"))
        assert not {"project_id", "proposal_id", "interview_revision"} & graph["provenance"].keys()
        for name in package.namelist():
            body = b'{"api_key":"fixture"}' if name == "portable-workflow.json" else package.read(name)
            altered.writestr(name, body)
    target = WorkflowService(receiver)
    with pytest.raises(FlowError) as exc:
        target.workflow_design("import_share", payload={"archive": "unsafe.zip", "request_id": "unsafe"})
    assert exc.value.code == "WORKFLOW_SHARE_BLOCKED"

    async def receive():
        async with client_for(receiver) as host:
            response = await call(host, "workflow_design", operation="import_share", payload={
                "archive": "workflow.zip", "archive_sha256": receipt["archive_sha256"], "request_id": "receive",
            })
            assert response["ok"], response
            imported = response["result"]
            assert imported["status"] == "needs_binding_confirmation"
            assert "finalization" not in imported
            binding = await call(host, "workflow_design", operation="preview_import_bindings",
                                 work_id=imported["work_id"])
            assert binding["ok"], binding
            confirmed = await call(host, "workflow_design", operation="confirm_import_bindings",
                                   work_id=imported["work_id"], payload={
                "expected_revision": imported["revision"], "request_id": "local-binding-confirmation",
                "scope_hash": binding["result"]["scope_hash"], "user_text": "確認接收端工具綁定",
            })
            assert confirmed["ok"], confirmed
            return confirmed["result"]

    submitted = asyncio.run(receive())
    incoming = _wait(target, submitted["work_id"], recover_worker=True)
    assert incoming["status"] == "finalized"
    assert incoming["finalized"]["reference"] == shown["workflow"]
    assert incoming["imported_archive_sha256"] == receipt["archive_sha256"]
    assert not target.list_workflows()
    source = receiver / "input.json"
    source.write_text('{"inputs":{"text":"移轉 sample"}}', encoding="utf-8")
    result = target.run_workflow_sync({"task": shown["workflow"], "source": source})
    assert result["blueprint"]["outputs"] == {"original": "移轉 sample", "upper": "移轉 SAMPLE"}


@pytest.mark.parametrize(("member", "data"), [
    ("parameters.json", b'{"api_key":"fixture"}'),
    ("report.md", b"Contact: private@example.invalid"),
    ("notes.txt", b"Read /home/person/data"),
    ("assets/model.dat", b"\x00opaque"),
])
def test_share_rejects_private_or_opaque_members(member, data):
    from flow_base.blueprints.workflow_share import _audit

    with pytest.raises(FlowError) as exc:
        _audit(member, data)
    assert exc.value.code == "WORKFLOW_SHARE_BLOCKED"


@pytest.mark.parametrize("private", [False, True])
def test_share_checks_declared_content_inside_skill_archive(private):
    import hashlib
    import io
    from zipfile import ZipFile

    from flow_base.blueprints.workflow_share import _source_members, _zip_source

    skill = b"# Review notes\nCheck the output."
    blob = io.BytesIO()
    with ZipFile(blob, "w") as archive:
        archive.writestr("SKILL.md", skill)
        archive.writestr("notes.md", b"Use x@example.invalid" if private else b"Use public fixture notes.")
    files = {"skills/notes/SKILL.md": skill, "skills/notes/bundle.zip": blob.getvalue()}
    graph = data_graph()
    graph["provenance"]["skill_files"] = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    source = _zip_source({**files, "blueprint.json": json.dumps(graph).encode()})
    if private:
        with pytest.raises(FlowError) as exc:
            _source_members(source, remove_history=False)
        assert exc.value.code == "WORKFLOW_SHARE_BLOCKED"
        assert exc.value.details["member"] == "skills/notes/notes.md"
    else:
        _, allowed = _source_members(source, remove_history=False)
        assert sorted(item["member"] for item in allowed["notes"]) == sorted(files)

def test_workflow_design_reopens_after_archive_and_rejects_stale_work(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, "build")
    paused = _change(service, state, "pause")
    assert _change(WorkflowService(tmp_path), state, "pause") == paused
    with pytest.raises(FlowError) as exc:
        _change(service, state, "cancel")
    assert exc.value.code == "REVISION_CONFLICT"
    archived = _change(service, paused, "archive")
    assert not service.workflow_design("find", payload={"workflow_id": "graph_copy"})["works"]
    result = service.workflow_design("find", payload={"workflow_id": "graph_copy", "include_archived": True})
    assert result["works"][0]["status"] == "archived"
    restored = _change(service, archived, "restore")
    resumed = _change(service, restored, "resume")
    assert resumed["status"] == "needs_review" and resumed["proposal"] == state["proposal"]
    assert resumed["work_id"] == state["work_id"]
    history = service.workflow_design("history", state["work_id"])
    assert [item["revision"] for item in history] == list(range(1, len(history) + 1))


def test_revision_after_trial_failure_reuses_the_design_job(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, "build", failing_case=True)
    service.workflow_design("submit_for_finalization", state["work_id"], _approval(state))
    blocked = _wait(service, state["work_id"])
    assert blocked["finalization"]["status"] == "needs_input"

    graph = data_graph()
    graph["workflow"]["revision"] = 2
    graph["quality_contract"]["success_criteria"] = ["保留原文及產生大寫"]
    draft = _change(service, blocked, "revise", graph=graph, design={"rules": "保留原文"})
    assert "quality_contract" in draft["revision_changes"]
    draft = _confirm_draft(service, draft)
    review = _change(service, draft, "review", "review-v2", review=workflow_design_review(draft["proposal"]))
    ready = service.workflow_design("submit_for_finalization", state["work_id"], {
        **_approval(review), "request_id": "confirm-v2",
    })
    finished = _wait(service, ready["work_id"])
    assert finished["status"] == "finalized" and ready["work_id"] == state["work_id"]
    assert finished["finalized"]["reference"] == "graph_copy@1.0.0"
    assert not service.list_workflows()


def test_confirmation_resumes_when_client_exits_before_worker_start(tmp_path, workflow_design_review, monkeypatch):
    from flow_base.blueprints import workflow_design

    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, "build")
    work_id = state["work_id"]
    submit = _approval(state)

    def interrupt(*_args):
        raise RuntimeError("client exited after durable confirmation")

    with monkeypatch.context() as scope:
        scope.setattr(workflow_design, "_start_completion", interrupt)
        with pytest.raises(RuntimeError, match="after durable confirmation"):
            service.workflow_design("submit_for_finalization", work_id, submit)

    reopened = WorkflowService(tmp_path)
    waiting = reopened.workflow_design("submit_for_finalization", work_id, submit)
    assert waiting["status"] == "finalizing" and waiting["next_action"] == "advance"
    with monkeypatch.context() as scope:
        scope.setattr(reopened.workspace.runtime, "initialize", interrupt)
        assert reopened.workflow_design("status", work_id) == waiting
    queued = _change(reopened, waiting, "advance")
    finished = _wait(reopened, queued["work_id"])
    assert finished["status"] == "finalized" and finished["work_id"] == work_id
    same = _change(reopened, finished, "advance", "repeat-advance")
    assert same["finalized"] == finished["finalized"]


def test_confirmed_studio_archive_replays_after_the_internal_handoff_stops(tmp_path, workflow_design_review, monkeypatch):
    from flow_base.blueprints import installer
    from flow_base.runtime import digest

    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, "build")
    work_id = state["work_id"]
    approval = _approval(state)

    def interrupt(*_args, **_kwargs):
        raise RuntimeError("Studio committed before the internal handoff stopped")

    with monkeypatch.context() as scope:
        scope.setattr(installer, "recover_embedded_draft", interrupt)
        with pytest.raises(RuntimeError, match="Studio committed"):
            service.workflow_design("submit_for_finalization", work_id, approval)

    operation_key = digest([work_id, approval["request_id"]])
    studio_path = tmp_path / "share_states" / "workflow_studio" / "studio.sqlite3"
    with closing(sqlite3.connect(studio_path)) as db:
        studio_receipt, intent = db.execute(
            "SELECT receipt_id,parent_receipt_id FROM studio_handoff_receipts WHERE operation_key=?", (operation_key,),
        ).fetchone()
    with closing(service.workspace.runtime.connect()) as db:
        assert db.execute("SELECT status,receipt_id FROM handoff_receipts WHERE operation_key=?",
                          (operation_key,)).fetchone()[:] == ("intent", intent)

    reopened = WorkflowService(tmp_path)
    assert reopened.workflow_design("status", work_id)["revision"] == state["revision"]
    reopened.workflow_design("submit_for_finalization", work_id, approval)
    finished = _wait(reopened, work_id)
    assert finished["finalized"]["reference"] == "graph_copy@1.0.0"
    assert not (tmp_path / "blueprints").exists()
    assert reopened.workflow_design("submit_for_finalization", work_id, approval)["finalized"] == finished["finalized"]
    with closing(service.workspace.runtime.connect()) as db:
        committed, = db.execute("SELECT parent_receipt_ids_json FROM handoff_receipts WHERE operation_key=? "
                                "AND status='committed'", (operation_key,)).fetchone()
        assert json.loads(committed) == [intent, studio_receipt]
    with closing(sqlite3.connect(studio_path)) as db:
        assert db.execute("SELECT receipt_id FROM studio_handoff_receipts WHERE operation_key=?",
                          (operation_key,)).fetchall() == [(studio_receipt,)]


def test_two_hosts_cannot_write_the_same_design_revision(tmp_path, workflow_design_review):
    original = WorkflowService(tmp_path)
    state = _draft(original, workflow_design_review, "build")

    def pause(request_id):
        try:
            return _change(WorkflowService(tmp_path), state, "pause", request_id)["status"]
        except FlowError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(pause, ("codex-pause", "claude-pause")))
    assert sorted(outcomes) == ["REVISION_CONFLICT", "paused"]
    current = original.workflow_design("status", state["work_id"])
    assert current["revision"] == state["revision"] + 1


def test_version_reservation_cannot_be_released_by_another_work(tmp_path):
    from flow_base.blueprints.finalized_versions import (
        get_version,
        release_reservation,
        reserve,
    )

    workspace = WorkflowService(tmp_path).workspace
    reference = "graph_copy@1.0.0"
    reserve(workspace, reference, "first")
    reserve(workspace, reference, "first")
    release_reservation(workspace, reference, "second")
    assert get_version(workspace, reference) is None
    with pytest.raises(FlowError) as exc:
        reserve(workspace, reference, "second")
    assert exc.value.code == "REVISION_CONFLICT"
    release_reservation(workspace, reference, "first")
    reserve(workspace, reference, "second")


def test_installed_version_revision_compares_adopts_and_rolls_back(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    original = _draft(service, workflow_design_review, "install")
    service.workflow_design("submit_for_finalization", original["work_id"], _approval(original))
    assert _wait(service, original["work_id"])["status"] == "finalized"
    start = service.workflow_design("start", payload={
        "from_version": "graph_copy@1.0.0", "intent": "install", "request_id": "open-revision",
    })
    graph = copy.deepcopy(start["base_version"]["graph"])
    graph["workflow"].update(version="1.1.0", revision=2)
    draft = _change(service, start, "prepare", graph=graph, design={"rules": "保留原文"})
    draft = _confirm_draft(service, draft)
    review = _change(service, draft, "review", review=workflow_design_review(draft["proposal"]))
    submitted = service.workflow_design("submit_for_finalization", review["work_id"], _approval(review))
    candidate = _wait(service, submitted["work_id"])
    assert candidate["finalized"]["reference"] == "graph_copy@1.1.0"
    assert candidate["design_stage"] == "update_pending"
    assert service.describe_workflow("graph_copy")["version"] == "1.0.0"

    def case(text):
        return {"inputs": {"text": text}, "expected": {"original": text, "upper": text.upper()}}

    holdout = tmp_path / "held.json"
    holdout.write_text(json.dumps([case("independent")]), encoding="utf-8")
    update = candidate["finalization"]["update"]
    assert update["action"] == "compare_update" and update["design_work_id"] == submitted["work_id"]
    compared = _change(service, candidate, "resolve", "compare-new-workflow", action="compare_update",
                       scope_hash=update["scope_hash"], finalization_revision=candidate["finalization"]["revision"],
                       comparison={"change_cases": [case("revised")], "holdout_file": str(holdout),
                                   "holdout_origin": "獨立測試案例", "unseen_by_proposer": True})
    assert compared["finalization"]["update"]["action"] == "activate_update"
    assert service.describe_workflow("graph_copy")["version"] == "1.0.0"
    updated = _change(service, compared, "resolve", "approve-new-workflow", action="activate_update",
                      scope_hash=compared["finalization"]["update"]["scope_hash"],
                      finalization_revision=compared["finalization"]["revision"],
                      user_text="採用已比較的正式版本")
    assert updated["finalization"]["installation"]["status"] == "updated"
    assert updated["design_stage"] == "ready_to_run"
    assert service.workflow_design("status", original["work_id"])["design_stage"] == "installation_inactive"
    assert service.describe_workflow("graph_copy")["version"] == "1.1.0"
    rolled_back = _change(service, updated, "rollback_update",
                         scope_hash=updated["finalization"]["update"]["scope_hash"], user_text="回退此版本")
    assert rolled_back["finalization"]["status"] == "rolled_back"
    assert rolled_back["design_stage"] == "installation_inactive"
    assert service.describe_workflow("graph_copy")["version"] == "1.0.0"


@pytest.mark.parametrize("change", ["unchanged", "expanded", "removed", "changed_plan"])
def test_preflight_tool_choice_survives_single_submission(tmp_path, workflow_design_review, change):
    service = WorkflowService(tmp_path)
    graph = data_graph()
    graph["nodes"][0]["capability"] = "equipment.prepare-mail"
    guide = tmp_path / "share_states" / "workflow_guides" / "graph_copy.json"
    guide.parent.mkdir(parents=True)
    guidance = {
        "workflow": "graph_copy", "version": 1, "capabilities": {"equipment.prepare-mail": {"options": [
            {"title": "本機郵件實作", "approach": "local_implementation", "plan": "建立 HTML 通知內容"},
            {"title": "Outlook 外掛", "approach": "host_tool", "plan": "HTML 草稿，純文字直寄"},
        ]}},
    }
    guide.write_text(json.dumps(guidance, ensure_ascii=False), encoding="utf-8")
    state = _draft(service, workflow_design_review, "build", graph=graph)
    work_id = state["work_id"]
    pick, last = state["questions"]
    assert pick["key"] == "tool:upper" and last["kind"] == "yes_no"
    option = next(row for row in pick["options"] if row["title"] == "Outlook 外掛")
    assert option["plan"] == "HTML 草稿，純文字直寄"
    options = guidance["capabilities"]["equipment.prepare-mail"]["options"]
    if change == "expanded":
        options.append({"title": "第二種本機方案", "approach": "local_implementation", "plan": "輸出文字"})
    elif change == "removed":
        options.pop()
    elif change == "changed_plan":
        options[-1]["plan"] = "草稿及直寄皆使用純文字"
    guide.write_text(json.dumps(guidance, ensure_ascii=False), encoding="utf-8")
    answers = [
        {"question_id": pick["question_id"], "scope_hash": pick["scope_hash"],
         "value": option["id"], "user_text": "採用 Outlook 外掛，草稿保留 HTML，直寄用純文字"},
        {"question_id": last["question_id"], "scope_hash": last["scope_hash"], "value": True,
         "user_text": "送交工作流定稿"},
    ]
    result = service.workflow_design("submit_for_finalization", work_id, {
        **_approval(state), "answers": answers,
    })
    if change in {"removed", "changed_plan"}:
        gap = next(gap for gap in result["finalization"]["gaps"] if gap["code"] == "WORKFLOW_REVIEW_CHANGED")
        assert gap["previous"] == "Outlook 外掛"
        assert gap["location"] == pick["key"]
        assert gap["actions"] == ["select_bindings"]
        plan = result["finalization"]["binding_plan"]
        if change == "removed":
            (alternate,) = plan["automatic_work"]
            assert gap["available"] == ["本機郵件實作"]
            replacement = next(row for row in alternate["options"] if row["title"] == "本機郵件實作")
            reply = "改採本機郵件實作"
        else:
            (alternate,) = plan["tool_selection"]
            assert alternate["selection"] is None
            replacement = next(row for row in alternate["options"] if row["title"] == option["title"])
            assert replacement["id"] != option["id"]
            assert replacement["plan"] == "草稿及直寄皆使用純文字"
            assert option["title"] in gap["available"]
            reply = "同意 Outlook 草稿及直寄皆使用純文字"
        resumed = service.workflow_design("resolve", work_id, {
            "action": "select_bindings", "request_id": "choose-after-drift",
            "expected_revision": result["revision"], "finalization_revision": result["finalization"]["revision"],
            "user_text": reply,
            "selections": [{
                "gap_id": alternate["gap_id"], "scope_hash": alternate["scope_hash"],
                "option_id": replacement["id"],
            }],
        })
        assert resumed["work_id"] == work_id
        assert all(item["code"] != "WORKFLOW_REVIEW_CHANGED" for item in resumed["finalization"]["gaps"])
    else:
        (next_work,) = result["finalization"]["binding_plan"]["automatic_work"]
        assert next_work["selection"]["option_id"] == option["id"]
        assert next_work["selection"]["next_action"] == "observe_host_tool"
    assert result["work_id"] == work_id and result["finalization"]["status"] == "needs_input"
    assert not list((tmp_path / "blueprints").glob("**/*.zip"))
def test_blocked_install_keeps_the_verified_version_runnable(tmp_path, workflow_design_review):
    service = WorkflowService(tmp_path)
    graph = data_graph()
    graph["workflow"]["id"] = "graph-copy_v2"
    state = _draft(service, workflow_design_review, "install", graph=graph)
    occupied = tmp_path / graph["workflow"]["id"]
    occupied.mkdir()
    service.workflow_design("submit_for_finalization", state["work_id"], _approval(state))
    blocked = _wait(service, state["work_id"])
    assert blocked["status"] == "finalized"
    assert blocked["design_stage"] == "installation_blocked"
    assert blocked["finalization"]["installation"]["status"] == "blocked"
    assert blocked["next_action"] == "advance"
    assert not service.list_workflows()

    source = tmp_path / "input.json"
    source.write_text(json.dumps({"inputs": {"text": "ready"}}), encoding="utf-8")
    version = blocked["finalized"]
    assert version["reference"] == "graph-copy_v2@1.0.0"
    proof, = service.workspace.runtime.home.glob(f"workflow_sources/*/builds/{version['build_id']}/verification.json")
    evidence = json.loads(proof.read_bytes())["evidence"]
    assert evidence["plan_execution"] == "isolated_trial" and evidence["artifact_archive"]
    results = proof.parent / evidence["cases"][0]["artifacts"] / "results.json"
    observed = results.read_bytes()
    results.unlink()
    service.workspace.task(version["reference"], read_only=True)
    assert not results.exists()
    run = service.run_workflow_sync({"task": version["reference"], "source": source})
    assert run["blueprint"]["outputs"] == {"original": "ready", "upper": "READY"}

    occupied.rmdir()
    installed = _change(WorkflowService(tmp_path), blocked, "advance", "retry-install")
    assert results.read_bytes() == observed
    assert installed["finalized"] == version
    assert installed["finalization"]["installation"]["build_id"] == version["build_id"]
    assert installed["finalization"]["status"] == "installed"
    assert installed["design_stage"] == "ready_to_run"
    assert len(service.list_workflows()) == 1


def test_finalized_workflow_can_install_later_with_current_scope(tmp_path, workflow_design_review, monkeypatch):
    from flow_base.blueprints import completion_delivery

    service = WorkflowService(tmp_path)
    state = _draft(service, workflow_design_review, "build")
    work_id = state["work_id"]
    service.workflow_design("submit_for_finalization", work_id, _approval(state))
    finalized = _wait(service, work_id)
    assert finalized["finalization"]["installation"]["status"] == "not_requested"
    assert finalized["design_stage"] == "candidate_verified"
    preview = cli(tmp_path, "workflow-design", "preview_install", "--work-id", work_id)["result"]
    assert preview["reference"] == finalized["finalized"]["reference"]
    with pytest.raises(FlowError, match="明確同意"):
        _change(service, finalized, "install", scope_hash=preview["scope_hash"], user_text="否")
    with pytest.raises(FlowError, match="範圍已變更"):
        _change(service, finalized, "install", scope_hash="stale", user_text="是")
    assert not service.list_workflows()

    def interrupt(*_args):
        raise RuntimeError("client exited after installation approval")

    approval = {"scope_hash": preview["scope_hash"], "user_text": "是"}
    with monkeypatch.context() as scope:
        scope.setattr(completion_delivery, "install_workflow_design", interrupt)
        with pytest.raises(RuntimeError, match="after installation approval"):
            _change(service, finalized, "install", **approval)

    reopened = WorkflowService(tmp_path)
    pending = _change(reopened, finalized, "install", **approval)
    assert pending["next_action"] == "advance"
    assert pending["design_stage"] == "installation_pending"
    assert pending["finalization"]["installation"]["status"] == "pending"
    installed = _change(reopened, pending, "advance")
    assert installed["finalized"] == finalized["finalized"]
    assert installed["finalization"]["installation"]["status"] == "installed"
    assert _change(reopened, finalized, "install", **approval) == installed
    assert len(service.list_workflows()) == 1
    handoff = installed["finalization"]["installation"]["handoff_receipt"]
    assert handoff["work_id"] == work_id
    intent_path, = service.workspace.runtime.home.glob(f"workflow_sources/*/builds/{handoff['build_id']}/installation-intent.json")
    intent = json.loads(intent_path.read_text(encoding="utf-8"))
    assert handoff["parent_receipt_ids"] == [intent["receipt_id"]]
    with closing(service.workspace.runtime.connect()) as db:
        row = db.execute("SELECT receipt_id,evidence_json FROM handoff_receipts WHERE work_id=? "
                         "AND stage='design.installation_approval' AND status='committed'", (work_id,)).fetchone()
    assert intent["parent_receipt_ids"][0] == row["receipt_id"]
    with closing(service.workspace.runtime.connect()) as db:
        build = db.execute("SELECT receipt_id,evidence_json FROM handoff_receipts WHERE stage='blueprint.build' "
                           "AND operation_key=? AND status='committed'", (handoff["build_id"],)).fetchone()
    assert intent["parent_receipt_ids"][1:] == [build["receipt_id"]]
    assert json.loads(build["evidence_json"])["package_sha256"] == handoff["package_sha256"]
    assert json.loads(row["evidence_json"])["scope_hash"] == approval["scope_hash"]
