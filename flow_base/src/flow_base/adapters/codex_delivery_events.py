"""Project the controlled conversation result from Codex App Server notifications."""
from __future__ import annotations

from ..runtime import FlowError


def formal_result_event(service, event, *, thread_id, turn_id, server_id):
    """Use the owning connection and re-read authority instead of trusting streamed text."""
    if not isinstance(event, dict) or event.get("method") != "item/completed":
        return None
    params = event.get("params")
    if not isinstance(params, dict) or params.get("threadId") != thread_id or params.get("turnId") != turn_id:
        return None
    item = params.get("item")
    if not isinstance(item, dict) or (
        item.get("type"), item.get("status"), item.get("server"), item.get("tool")
    ) != ("mcpToolCall", "completed", server_id, "get_workflow_result"):
        return None
    arguments = item.get("arguments")
    execution_id = arguments.get("execution_id") if isinstance(arguments, dict) else None
    if not isinstance(execution_id, str):
        return None
    try:
        result = service.get_workflow_result(execution_id)
    except FlowError as exc:
        if exc.code not in {"EXECUTION_UNKNOWN", "CONVERSATION_CASE_UNKNOWN", "HOST_USER_EVENT_REQUIRED", "DELIVERY_INVALID"}:
            raise
        return None
    presentation = result.get("conversation_delivery")
    if presentation is None:
        return None
    return {"thread_id": thread_id, "turn_id": turn_id, "execution_id": execution_id, **presentation}
