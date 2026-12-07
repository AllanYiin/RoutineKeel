"""Expose the existing RoutineKeel MCP tools to one owning Codex conversation."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path

from ..runtime import FlowError
from .codex_app_server import CodexAppServer
from .codex_user_turns import CodexUserTurns
from .mcp_stdio import create_server


class CodexWorkspaceTools:
    """Register workspace tools and feed only the owning conversation's native user events."""

    def __init__(self, workspace, *, codex_host_tools=None, exposed=None):
        self.turns = None
        self.exposed = frozenset(exposed) if exposed is not None else None
        self.server = create_server(
            workspace,
            user_turn_source=self._user_turn,
            codex_host_tools=codex_host_tools,
        )
        self.names = frozenset()

    def _user_turn(self):
        return self.turns() if self.turns is not None else None

    def bind(self, thread_id):
        if not isinstance(thread_id, str) or not thread_id or self.turns is not None:
            raise FlowError(
                "INVALID_CONFIGURATION",
                "一個 RoutineKeel 工具連線只可綁定一個 Codex 對話。",
            )
        self.turns = CodexUserTurns(thread_id)

    def observe(self, notification):
        if self.turns is not None:
            self.turns.observe(notification)

    async def dynamic_tools(self):
        tools = await self.server.list_tools()
        self.names = frozenset(
            tool.name
            for tool in tools
            if self.exposed is None or tool.name in self.exposed
        )
        if self.exposed is not None and self.names != self.exposed:
            raise FlowError(
                "INVALID_CONFIGURATION",
                "有指定的 RoutineKeel 工具尚未在目前工作區開放。",
            )
        return [
            {
                "name": tool.name,
                "description": tool.description or tool.name,
                "inputSchema": tool.input_schema,
            }
            for tool in tools
            if tool.name in self.names
        ]

    async def handle_request(self, method, params):
        if method != "item/tool/call" or not isinstance(params, dict):
            return None
        name = params.get("tool")
        if not isinstance(name, str) or name not in self.names:
            return None
        if self.turns is None or not self.turns.owns_active_turn(
            params.get("threadId"), params.get("turnId")
        ):
            return _failure(
                "HOST_USER_EVENT_REQUIRED",
                "請在原 Codex 對話用當前使用者回合執行此工作。",
            )
        arguments = params.get("arguments")
        if not isinstance(arguments, dict):
            return _failure(
                "INVALID_CONFIGURATION", "RoutineKeel 工具參數須為 JSON 物件。"
            )
        try:
            result = await self.server.call_tool(name, arguments)
        except FlowError as error:
            return _failure(error.code, str(error))
        data = result.model_dump(mode="json", by_alias=True, exclude_none=True)
        items = [
            {"type": "inputText", "text": item["text"]}
            for item in data.get("content", [])
            if item.get("type") == "text"
        ]
        structured = data.get("structuredContent")
        if structured is not None:
            items = [
                {
                    "type": "inputText",
                    "text": json.dumps(structured, ensure_ascii=False),
                }
            ]
        success = not data.get("isError", False)
        return {"success": success, "contentItems": items}


def _failure(code, message):
    output = json.dumps(
        {"ok": False, "error": {"code": code, "message": message}}, ensure_ascii=False
    )
    return {"success": False, "contentItems": [{"type": "inputText", "text": output}]}


@asynccontextmanager
async def open_codex_workspace(
    workspace, command, *, codex_host_tools=None, exposed=None, thread_options=None
):
    """Start an owning App Server conversation with RoutineKeel's real tool definitions."""
    owner = CodexWorkspaceTools(
        workspace, codex_host_tools=codex_host_tools, exposed=exposed
    )
    directory = Path(workspace).resolve()
    definitions = await owner.dynamic_tools()
    async with CodexAppServer(
        command,
        cwd=directory,
        observe=owner.observe,
        handle_request=owner.handle_request,
    ) as client:
        params = {
            **(thread_options or {}),
            "cwd": str(directory),
            "dynamicTools": definitions,
        }
        started = await client.request("thread/start", params)
        thread = started.get("thread") if isinstance(started, dict) else None
        if not isinstance(thread, dict) or not thread.get("id"):
            raise FlowError(
                "CODEX_HOST_CONNECTION_REQUIRED", "Codex 未回傳可綁定的對話。"
            )
        owner.bind(thread["id"])
        yield client, thread["id"]
