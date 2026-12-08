"""Project the controlled conversation result from Codex App Server notifications."""
from __future__ import annotations

from pathlib import Path

from ..blueprints.sessions import Assets
from ..outputs import reject_links
from ..runtime import FlowError, digest


def generated_png(service, event, *, thread_id, turn_id, item_id, generated_directory):
    """Import a PNG saved by the specific image item of the owning Codex turn."""
    if not isinstance(event, dict) or event.get("method") != "item/completed":
        return None
    params = event.get("params")
    if not isinstance(params, dict) or params.get("threadId") != thread_id or params.get("turnId") != turn_id:
        return None
    item = params.get("item")
    if not isinstance(item, dict) or (item.get("type"), item.get("id")) != ("imageGeneration", item_id):
        return None
    saved = item.get("savedPath")
    if item.get("status") != "completed" or not isinstance(saved, str):
        raise FlowError("DELIVERY_INVALID", "Codex 圖片任務未回傳已儲存的成品。")
    path = Path(saved)
    try:
        reject_links(path)
        directory = Path(generated_directory)
        reject_links(directory)
        root = directory.resolve()
        if (not path.is_absolute() or path.suffix.lower() != ".png" or not root.is_dir()
                or not path.resolve().is_relative_to(root) or not path.is_file()):
            raise FlowError("DELIVERY_INVALID", "Codex 圖片不在指定的輸出目錄或格式不符。")
        with path.open("rb") as image:
            if image.read(8) != b"\x89PNG\r\n\x1a\n":
                raise FlowError("DELIVERY_INVALID", "Codex 圖片內容不是 PNG。")
        asset = Assets(service.workspace.runtime).store(path)
    except OSError as exc:
        raise FlowError("DELIVERY_INVALID", "無法讀取 Codex 已儲存的圖片。") from exc
    return {"asset": asset, "receipt_id": digest([thread_id, turn_id, item_id, asset])}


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
