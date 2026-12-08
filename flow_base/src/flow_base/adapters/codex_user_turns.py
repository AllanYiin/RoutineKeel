"""Read user turns from an owning Codex App Server connection."""
from __future__ import annotations

from threading import Lock

from ..core.conversation_cases import UserTurn
from ..runtime import FlowError


class CodexUserTurns:
    """Receive notifications from the host connection, outside model tool inputs."""

    def __init__(self, thread_id):
        self.thread_id = thread_id
        self._turn_id = None
        self._user_turn = None
        self._seen_user_events = set()
        self._lock = Lock()

    def __call__(self):
        with self._lock:
            return self._user_turn

    def owns_active_turn(self, thread_id, turn_id):
        with self._lock:
            return (thread_id == self.thread_id and turn_id == self._turn_id
                    and self._user_turn is not None)

    def observe(self, notification):
        method = notification.get("method")
        params = notification.get("params")
        if not isinstance(params, dict) or params.get("threadId") != self.thread_id:
            return
        with self._lock:
            if method in {"turn/started", "turn/completed"}:
                turn = params.get("turn")
                turn_id = turn.get("id") if isinstance(turn, dict) else None
                if isinstance(turn_id, str) and (method == "turn/started" or turn_id == self._turn_id):
                    if method == "turn/started" and turn_id == self._turn_id:
                        return
                    self._turn_id = turn_id if method == "turn/started" else None
                    self._user_turn = None
                    self._seen_user_events.clear()
                return
            if method not in {"item/started", "item/completed"} or self._turn_id is None:
                return
            if params.get("turnId") != self._turn_id:
                return
            item = params.get("item")
            if not isinstance(item, dict) or item.get("type") != "userMessage":
                return
            content = item.get("content")
            if not isinstance(content, list):
                return
            text = "\n".join(part["text"] for part in content if isinstance(part, dict)
                             and part.get("type") == "text" and isinstance(part.get("text"), str))
            try:
                user_turn = UserTurn(self.thread_id, item.get("id"), text,
                                     codex_thread_id=self.thread_id)
            except FlowError:
                return
            if user_turn.user_event_id not in self._seen_user_events:
                self._seen_user_events.add(user_turn.user_event_id)
                self._user_turn = user_turn
