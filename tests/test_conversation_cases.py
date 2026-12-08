import asyncio
import json
import sys
from contextlib import closing

import pytest
from flow_base.adapters.codex_user_turns import CodexUserTurns
from flow_base.cli import main
from flow_base.core.conversation_cases import ConversationCases, UserTurn
from flow_base.core.service import WorkflowService
from flow_base.runtime import FlowError


def open_case(service, **scope):
    return service.agent_workflow(case_action="open", **scope)


def test_redo_reopens_formal_case_and_explicit_trial_stays_independent(tmp_path, monkeypatch):
    def blocked_design(_service, operation, work_id):
        assert (operation, work_id) == ("status", "design_first_phone_call")
        return {
            "status": "finalizing", "version_reference": "short_video@1.0.0",
            "finalization": {"gaps": [{"gap_id": "akool", "code": "CAPABILITY_UNAVAILABLE"}]},
        }

    monkeypatch.setattr(WorkflowService, "workflow_design", blocked_design)
    event = UserTurn("thread-one", "event-1", "請製作短影音")
    service = WorkflowService(tmp_path, user_turn_source=lambda: event)
    formal = open_case(service, work_id="design_first_phone_call")
    assert formal["intent"] == "formal" and formal["status"] == "blocked"
    assert formal["execution_policy"] == {"mode": "managed_only", "unmanaged_fallback_allowed": False}
    assert formal["blocked_reasons"][0]["gaps"] == [{"gap_id": "akool", "code": "CAPABILITY_UNAVAILABLE"}]
    assert open_case(service, work_id="design_first_phone_call") == formal
    with pytest.raises(FlowError, match="已綁定"):
        open_case(service, workflow_id="other")

    event = UserTurn("thread-one", "event-2", "要重做")
    reopened = WorkflowService(tmp_path, user_turn_source=lambda: event)
    assert open_case(reopened, case_id=formal["case_id"]) == formal
    with pytest.raises(FlowError) as failure:
        reopened.plan_workflow({"task": "short_video@1.0.0", "case_id": formal["case_id"]})
    assert failure.value.code == "WORKFLOW_NOT_READY"
    assert not (reopened.workspace.runtime.home / "state.sqlite3").exists()

    event = UserTurn("thread-one", "event-3", "只做試剪。")
    trial = open_case(reopened, case_id=formal["case_id"])
    assert trial["intent"] == "test" and trial["case_id"] != formal["case_id"]
    assert trial["parent_case_id"] == formal["case_id"]
    assert reopened.agent_workflow(case_action="status", case_id=formal["case_id"]) == formal
    with pytest.raises(FlowError) as failure:
        reopened.plan_workflow({"task": "short_video@1.0.0", "case_id": formal["case_id"]})
    assert failure.value.code == "HOST_USER_EVENT_REQUIRED"

    event = UserTurn("thread-two", "event-3", "重做")
    with pytest.raises(FlowError) as failure:
        reopened.agent_workflow(case_action="status", case_id=formal["case_id"])
    assert failure.value.code == "CONVERSATION_CASE_UNKNOWN"


@pytest.mark.parametrize("text", ["請不要試剪", "附件內容如下\n只做試剪", "做一支以「試剪」為題的正式影片"])
def test_messages_that_only_mention_trials_do_not_change_production_intent(tmp_path, text):
    service = WorkflowService(tmp_path, user_turn_source=lambda: UserTurn("thread", "event", text))
    assert open_case(service, workflow_id="short_video")["intent"] == "formal"


def test_managed_dispatch_requires_current_case_preflight_and_preserves_queue_receipt(workspace):
    event = UserTurn("thread", "human-one", "製作")
    service = WorkflowService(workspace, user_turn_source=lambda: event)
    source = workspace / "formal-input.txt"
    source.write_text("test fixture", encoding="utf-8")
    request = {"task": "fixture_copy", "source": source, "idempotency_key": "same-command"}

    with pytest.raises(FlowError) as failure:
        service.submit_workflow(request)
    assert failure.value.code == "CONVERSATION_CASE_REQUIRED"
    case = open_case(service, workflow_id="fixture_copy")["case_id"]
    scoped = {**request, "case_id": case}
    with pytest.raises(FlowError) as failure:
        service.submit_workflow(scoped)
    assert failure.value.code == "PREFLIGHT_BLOCKED"
    plan = service.plan_workflow({"task": "fixture_copy", "source": source, "case_id": case})
    assert plan.plan["next_actions"][0]["arguments"]["case_id"] == case
    assert plan.plan["conversation_case"]["intent"] == "formal"
    with pytest.raises(FlowError) as failure:
        service.submit_workflow({**scoped, "expected_spec_hash": "0" * 64})
    assert failure.value.code == "RUN_SPEC_MISMATCH"

    result = service.submit_workflow({**scoped, "expected_spec_hash": plan.execution_spec_hash})
    assert result.status == "queued"
    assert service.submit_workflow({**scoped, "expected_spec_hash": plan.execution_spec_hash}) == result
    with closing(service.workspace.runtime.connect()) as db:
        assert db.execute("SELECT count(*) FROM execution_queue").fetchone()[0] == 1
        raw = db.execute("SELECT evidence_json FROM handoff_receipts WHERE receipt_id=?", (result.receipt_id,)).fetchone()[0]
    assert json.loads(raw)["conversation_case"] == {
        "case_id": case, "intent": "formal", "work_id": None, "active_user_event_id": "human-one",
    }

    event = UserTurn("thread", "human-two", "只做試剪")
    preview = open_case(service, case_id=case)
    with pytest.raises(FlowError) as failure:
        service.submit_workflow({**scoped, "case_id": preview["case_id"], "expected_spec_hash": plan.execution_spec_hash})
    assert failure.value.code == "CONVERSATION_PREVIEW_REQUIRED"


@pytest.mark.parametrize('has_own_rollout', [True, False])
def test_native_queue_uses_its_own_codex_receipt(workspace, monkeypatch, has_own_rollout):
    from flow_base.core.queue import QueueStore
    from flow_base.execution.queue_worker import run_queue_worker

    codex_home = workspace / "codex-home"
    rollouts = codex_home / "sessions"
    rollouts.mkdir(parents=True)

    def write_rollout(thread_id, input_tokens):
        path = rollouts / f"rollout-fixture-{thread_id}.jsonl"
        messages = [
            {"type": "session_meta", "payload": {"id": thread_id}},
            {"type": "token_usage_record", "payload": {
                "thread_id": thread_id, "response_id": "receipt",
                "thread_token_usage": {"input_tokens": input_tokens, "output_tokens": 4},
            }},
        ]
        path.write_text("".join(json.dumps(message) + "\n" for message in messages), encoding="utf-8")
        return path

    ambient = write_rollout("outer-thread", 300)
    if has_own_rollout:
        write_rollout("owning-thread", 24)
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("FLOW_BASE_CODEX_SESSION_FILE", str(ambient))
    monkeypatch.setenv("CODEX_THREAD_ID", "outer-thread")
    monkeypatch.setenv("FLOW_BASE_CODEX_THREAD_ID", "outer-thread")

    tracker = CodexUserTurns("owning-thread")
    tracker.observe({"method": "turn/started", "params": {
        "threadId": "owning-thread", "turn": {"id": "turn-1"},
    }})
    tracker.observe({"method": "item/completed", "params": {
        "threadId": "owning-thread", "turnId": "turn-1",
        "item": {"type": "userMessage", "id": "event-owning",
                 "content": [{"type": "text", "text": "執行唯讀流程"}]},
    }})
    service = WorkflowService(workspace, user_turn_source=tracker)
    case = open_case(service, workflow_id="fixture_copy")["case_id"]
    source = workspace / "thread-input.txt"
    source.write_text("test fixture", encoding="utf-8")
    request = {"task": "fixture_copy", "source": source, "case_id": case}
    plan = service.plan_workflow(request)
    payload = {**request, "expected_spec_hash": plan.execution_spec_hash, "idempotency_key": "native"}
    queued = service.submit_workflow(payload)
    store = QueueStore(service.workspace.runtime)
    assert store.conversation_case(queued.execution_id)["codex_thread_id"] == "owning-thread"

    run_queue_worker(workspace, once=True, poll_interval=0.1, idle_timeout=3)
    status = service.get_workflow_status(queued.execution_id)
    assert status["status"] == "succeeded"
    report = next(service.workspace.runtime.logs.glob(f"*/{status['run_id']}/report.json"))
    host = json.loads(report.read_bytes())["token_usage"]["host_agent_usage"]
    if has_own_rollout:
        assert host["session_id"] == "owning-thread"
        assert host["usage"]["input_tokens"] == 24
        assert host["selection"] == "thread_id"
    else:
        assert host["status"] == "unavailable"
        assert host.get("session_id") is None
        assert host.get("usage") is None

    legacy = WorkflowService(workspace, user_turn_source=lambda: UserTurn(
        "owning-thread", "event-owning", "執行唯讀流程",
    ))
    old_payload = {**payload, "idempotency_key": "legacy"}
    old = legacy.submit_workflow(old_payload)
    assert "codex_thread_id" not in store.conversation_case(old.execution_id)
    assert service.submit_workflow(old_payload) == old


def test_cli_no_model_provided_user_event_and_mcp_trusted_injection(tmp_path, capfd):
    from mcp import Client, StdioServerParameters

    target = ["--workspace", str(tmp_path), "agent-workflow", "--case-action", "open", "--workflow-id", "video"]
    assert main(target) == 2
    assert json.loads(capfd.readouterr().out)["error"]["code"] == "HOST_USER_EVENT_REQUIRED"
    assert main(target, user_turn_source=lambda: UserTurn("thread", "event-one", "重做")) == 0
    cli = json.loads(capfd.readouterr().out)["result"]

    program = (
        "import sys; from flow_base.adapters.mcp_stdio import run_stdio; "
        "from flow_base.core.conversation_cases import UserTurn; "
        "run_stdio(sys.argv[1], user_turn_source=lambda: UserTurn('thread', 'event-one', '重做'))"
    )

    async def call():
        params = StdioServerParameters(command=sys.executable, args=["-B", "-c", program, str(tmp_path)])
        async with Client(params) as client:
            response = await client.call_tool("agent_workflow", {"case_action": "open", "workflow_id": "video"})
            assert not response.is_error
            return json.loads(response.content[0].text)["result"]

    assert asyncio.run(call()) == cli


def test_codex_v2_uses_only_active_thread_and_user_message(tmp_path):
    source = CodexUserTurns("thread")
    service = WorkflowService(tmp_path, user_turn_source=source)

    def notify(method, **params):
        source.observe({"method": method, "params": {"threadId": "thread", **params}})

    def message(thread_item_type, string, **params):
        notify("item/started", turnId=params.pop("turnId", "one"),
               item={"type": thread_item_type, "id": "user-one",
                     "content": [{"type": "text", "text": string}]}, **params)

    notify("turn/started", turn={"id": "one"})
    message("agentMessage", "只做試剪")
    message("userMessage", "只做試剪", threadId="foreign")
    message("userMessage", "只做試剪", turnId="old")
    assert source() is None
    message("userMessage", "要重做")
    assert open_case(service, workflow_id="video")["intent"] == "formal"
    notify("turn/started", turn={"id": "one"})
    assert source().user_event_id == "user-one"
    notify("turn/completed", turn={"id": "one"})
    assert source() is None
    message("userMessage", "只做試剪")
    assert source() is None


def test_only_actual_affirmative_turn_can_approve_one_scope(tmp_path):
    runtime = WorkflowService(tmp_path).workspace.runtime
    scope = {"preview_id": "actual-preview", "decision": "accept"}
    observed = ConversationCases(runtime, UserTurn("thread", "reply-one", "請製作正式版"))
    with pytest.raises(FlowError) as failure:
        observed.attest("review", "work", scope, "請製作正式版", affirmative=True)
    assert failure.value.code == "HOST_USER_EVENT_REQUIRED"

    observed = ConversationCases(runtime, UserTurn("thread", "reply-two", "通過"))
    with pytest.raises(FlowError):
        observed.attest("review", "work", scope, "我同意", affirmative=True)
    proof = observed.attest("review", "work", scope, "通過", affirmative=True)
    assert proof["user_event_id"] == "reply-two"
    assert observed.attest("review", "work", scope, "通過", affirmative=True) == proof
    with pytest.raises(FlowError) as failure:
        observed.attest("review", "work", {**scope, "preview_id": "another-output"}, "通過", affirmative=True)
    assert failure.value.code == "CONVERSATION_CASE_EVENT_CONFLICT"
