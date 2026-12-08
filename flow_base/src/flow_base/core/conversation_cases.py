"""Bind a persisted production case to a user event observed by the host."""
from __future__ import annotations

import re
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from ..runtime import FlowError, atomic_json, digest, read_json

CASE_ID = re.compile(r"case_[0-9a-f]{32}")
IDENTITY = re.compile(r"[A-Za-z0-9_-]{1,128}")
WORKFLOW = re.compile(r"[A-Za-z0-9_.@-]{1,180}")
TEST_REQUESTS = frozenset({
    "只做試剪", "請只做試剪", "先做試剪", "先試剪", "試剪", "只做預覽", "請只做預覽", "只要預覽",
    "只做測試", "請只做測試", "只跑測試", "試做", "只做概念驗證", "請只做概念驗證",
    "test only", "preview only", "proof of concept only",
})


@dataclass(frozen=True)
class UserTurn:
    """Delivered by the host integration, never decoded from model tool arguments."""

    session_id: str
    user_event_id: str
    text: str
    codex_thread_id: str | None = None

    def __post_init__(self):
        if any(
            not isinstance(value, str) or not IDENTITY.fullmatch(value)
            for value in (self.session_id, self.user_event_id)
        ) or not isinstance(self.text, str) or not self.text.strip() or (
            self.codex_thread_id is not None and self.codex_thread_id != self.session_id
        ):
            raise FlowError("HOST_USER_EVENT_REQUIRED", "宿主未提供可核對的使用者事件")

    @property
    def requests_test(self):
        first_line = self.text.strip().splitlines()[0].strip().casefold()
        return first_line.rstrip("。！.!").strip() in TEST_REQUESTS


class ConversationCases:
    def __init__(self, runtime, turn: UserTurn):
        session = digest(turn.session_id)
        self.path: Path = runtime.home / "conversation_cases" / (session + ".json")
        self.lock = "conversation-case-" + session
        self.runtime = runtime
        self.turn = turn

    def _read(self):
        if not self.path.is_file():
            return {"cases": {}, "events": {}}
        try:
            state = read_json(self.path)
            cases = state["cases"]
            events = state["events"]
            if not isinstance(cases, dict) or not isinstance(events, dict):
                raise TypeError("invalid conversation case store")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise FlowError("CONVERSATION_CASE_STATE_INVALID", "無法核對原對話工作的記錄") from exc
        return state

    @staticmethod
    def _known(state, case_id):
        row = state["cases"].get(case_id) if isinstance(case_id, str) and CASE_ID.fullmatch(case_id) else None
        if row is None:
            raise FlowError("CONVERSATION_CASE_UNKNOWN", "在目前對話找不到指定案件")
        return row

    def status(self, case_id):
        return self._known(self._read(), case_id)

    def current_case(self, case_id):
        state = self._read()
        case = self._known(state, case_id)
        turn = state["events"].get(self.turn.user_event_id)
        if turn is None or turn["case_id"] != case_id:
            raise FlowError("HOST_USER_EVENT_REQUIRED", "請以目前的使用者事件接續此案件後再執行")
        return case

    def attest(self, action, target, payload, text, *, affirmative=False):
        actual = self.turn.text.strip()
        if not isinstance(text, str) or text.strip() != actual:
            raise FlowError("HOST_USER_EVENT_REQUIRED", "請使用這次由宿主取得的實際使用者回覆")
        if affirmative:
            first_line = actual.splitlines()[0].strip().rstrip("。！.!").casefold()
            explicit = first_line in {
                "是", "同意", "核准", "通過", "驗收通過", "同意這次操作", "確認本次驗收",
                "yes", "approve", "accept", "approved",
            } or first_line.startswith(("同意將", "同意使用", "同意執行", "同意付費", "核准本次", "驗收通過："))
            if not explicit:
                raise FlowError("HOST_USER_EVENT_REQUIRED", "這次使用者回覆尚未明確核准此操作")
        if self.turn.requests_test:
            raise FlowError("CONVERSATION_PREVIEW_REQUIRED", "試剪請求不能核准正式操作")
        scope = digest([action, target, payload])
        event_id = self.turn.user_event_id
        with self.runtime.state_lock(self.lock, timeout=10):
            state = self._read()
            replies = state.setdefault("replies", {})
            if event_id in replies and replies[event_id] != scope:
                raise FlowError("CONVERSATION_CASE_EVENT_CONFLICT", "這次使用者回覆已綁定其他操作")
            if event_id not in replies:
                replies[event_id] = scope
                atomic_json(self.path, state)
        return {"session_id": self.turn.session_id, "user_event_id": event_id, "scope_sha256": scope}

    def open(self, *, work_id=None, workflow_id=None, case_id=None):
        for value, pattern in ((work_id, IDENTITY), (workflow_id, WORKFLOW)):
            if value is not None and (not isinstance(value, str) or not pattern.fullmatch(value)):
                raise FlowError("CONVERSATION_CASE_SCOPE_INVALID", "工作識別或工作流版本格式不符")
        if not (case_id or work_id or workflow_id):
            raise FlowError("CONVERSATION_CASE_SCOPE_INVALID", "請提供原案件、設計工作或已安裝工作流")

        event_id = self.turn.user_event_id
        proposal = {"work_id": work_id, "workflow_id": workflow_id, "parent_case_id": case_id}
        fingerprint = digest([proposal, digest(self.turn.text)])
        with self.runtime.state_lock(self.lock, timeout=10):
            state = self._read()
            previous = state["events"].get(event_id)
            if previous is not None:
                if previous["scope"] != fingerprint:
                    raise FlowError("CONVERSATION_CASE_EVENT_CONFLICT", "同一使用者事件已綁定其他案件範圍")
                return self._known(state, previous["case_id"])

            parent = self._known(state, case_id) if case_id else None
            if parent:
                if any(
                    value is not None and value != parent[field]
                    for field, value in (("work_id", work_id), ("workflow_id", workflow_id))
                ):
                    raise FlowError("CONVERSATION_CASE_SCOPE_INVALID", "續作範圍與原案件不符")
                work_id, workflow_id = parent["work_id"], parent["workflow_id"]

            intent = "test" if self.turn.requests_test else "formal"
            if parent and intent == "formal" and parent["intent"] == "test":
                raise FlowError("CONVERSATION_CASE_SCOPE_INVALID", "請指定原正式案件，或由新的正式請求建立案件")
            if parent and intent == "formal":
                key = parent["case_id"]
            else:
                identity = work_id if intent == "formal" and work_id else event_id
                key = "case_" + digest([self.turn.session_id, intent, identity])[:32]

            case = state["cases"].setdefault(key, {
                "case_id": key,
                "intent": intent,
                "user_event_id": event_id,
                "work_id": work_id,
                "workflow_id": workflow_id,
                "parent_case_id": case_id,
            })
            if (case["work_id"], case["workflow_id"]) != (work_id, workflow_id):
                raise FlowError("CONVERSATION_CASE_SCOPE_INVALID", "案件已綁定其他工作或版本")
            state["events"][event_id] = {"scope": fingerprint, "case_id": key}
            atomic_json(self.path, state)
            return case


def cases_for(service):
    turn = service.user_turn_source() if service.user_turn_source is not None else None
    if not isinstance(turn, UserTurn):
        raise FlowError("HOST_USER_EVENT_REQUIRED", "宿主未提供可核對的使用者事件")
    return ConversationCases(service.workspace.runtime, turn)


def require_session_case(service, state):
    from .queue import QueueStore

    root = (state.get("lineage") or {}).get("root_run_id") or state.get("run_id")
    if root is not None:
        with closing(service.workspace.runtime.connect()) as db:
            row = db.execute("SELECT execution_id FROM execution_queue WHERE run_id=?", (root,)).fetchone()
        if row is not None:
            case = QueueStore(service.workspace.runtime).conversation_case(row[0])
            if case is not None:
                cases_for(service).status(case["case_id"])
                return case
    raise FlowError("FORMAL_CASE_RECEIPT_REQUIRED", "工作與目前對話沒有已查驗的正式案件提交收據")


def case_target(service, case):
    work_id = case["work_id"]
    selected = case["workflow_id"]
    if work_id is None:
        return selected, None
    status = service.workflow_design("status", work_id)
    finalization = status.get("finalization") or {}
    version = status.get("version_reference")
    installation = finalization.get("installation") or {}
    if (
        status.get("status") != "finalized"
        or installation.get("status") not in {"installed", "already_installed", "updated"}
        or not version
    ):
        return None, {
            "code": "WORKFLOW_NOT_READY",
            "message": "原工作尚未具備可執行版本，請沿原工作處理缺項。",
            "work_id": work_id,
            "next_action": {"tool": "workflow_design", "arguments": {"operation": "status", "work_id": work_id}},
            "gaps": [{key: row[key] for key in ("gap_id", "code", "capability") if key in row}
                     for row in (finalization.get("gaps") or []) if isinstance(row, dict)],
        }
    if selected and selected not in {status.get("workflow_id"), version}:
        raise FlowError("CONVERSATION_CASE_SCOPE_INVALID", "指定版本與原工作安裝收據不符")
    return version, None


def case_view(service, operation, *, case_id=None, work_id=None, workflow_id=None):
    store = cases_for(service)
    if operation == "open":
        case = store.open(work_id=work_id, workflow_id=workflow_id, case_id=case_id)
    elif operation == "status" and not (work_id or workflow_id):
        case = store.status(case_id)
    else:
        raise FlowError("CONVERSATION_CASE_SCOPE_INVALID", "請以原案件識別查詢，或使用 open 開啟")
    target, blocker = case_target(service, case)
    return {
        **case, "status": "blocked" if blocker else "pending_plan",
        "workflow_reference": target, "blocked_reasons": [blocker] if blocker else [],
        "execution_policy": (
            {"mode": "managed_only", "unmanaged_fallback_allowed": False}
            if case["intent"] == "formal" else {"mode": "isolated_trial"}
        ),
        "next_action": blocker["next_action"] if blocker else {
            "tool": "plan_workflow", "arguments": {"workflow_id": target, "case_id": case["case_id"]},
        },
    }


def check_request_case(service, request, *, dispatch=False):
    if request.case_id is None and service.user_turn_source is None:
        return None
    if request.case_id is None:
        raise FlowError("CONVERSATION_CASE_REQUIRED", "請先用目前的使用者事件開啟工作案件")
    store = cases_for(service)
    case = {**store.current_case(request.case_id), "active_user_event_id": store.turn.user_event_id}
    if store.turn.codex_thread_id is not None:
        case["codex_thread_id"] = store.turn.codex_thread_id
    target, blocker = case_target(service, case)
    if blocker:
        raise FlowError(blocker["code"], blocker["message"], case_id=case["case_id"],
                        work_id=blocker["work_id"], gaps=blocker["gaps"], next_action=blocker["next_action"])
    if request.task != target:
        raise FlowError("CONVERSATION_CASE_SCOPE_INVALID", "執行須使用該案件的已核對工作流版本")
    if dispatch and case["intent"] == "test":
        raise FlowError("CONVERSATION_PREVIEW_REQUIRED", "試剪案件須使用隔離試做入口")
    if dispatch and not request.expected_spec_hash:
        raise FlowError("PREFLIGHT_BLOCKED", "請先取得這次正式案件的計畫指紋")
    return case
