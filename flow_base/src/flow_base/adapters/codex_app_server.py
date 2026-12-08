"""Connect a local integration to the owning Codex App Server over stdio."""

from __future__ import annotations

import asyncio
import json
from itertools import count

from ..runtime import FlowError


class CodexAppServer:
    """Correlate RPC replies while delivering native events to the local host."""

    def __init__(self, command, *, cwd, observe, handle_request=None, stderr=None):
        self.command = tuple(command)
        self.cwd = cwd
        self.observe = observe
        self.handle_request = handle_request
        self.stderr = stderr
        self.process = None
        self.reader = None
        self.sequence = count(1)
        self.pending = {}
        self.handlers = set()

    async def __aenter__(self):
        self.process = await asyncio.create_subprocess_exec(
            *self.command,
            cwd=self.cwd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=self.stderr,
            limit=8 * 1024 * 1024,
        )
        self.reader = asyncio.create_task(self._read())
        try:
            params = {"clientInfo": {"name": "routinekeel", "version": "1"}}
            if self.handle_request is not None:
                params["capabilities"] = {"experimentalApi": True}
            await self.request("initialize", params)
            await self._send({"method": "initialized"})
        except BaseException:
            await self.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, *_):
        for handler in self.handlers:
            handler.cancel()
        await asyncio.gather(*self.handlers, return_exceptions=True)
        process = self.process
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=3)
        except TimeoutError:
            if process.returncode is None:
                process.kill()
            await process.wait()
        finally:
            if not self.reader.done():
                self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)

    async def _send(self, packet):
        payload = (json.dumps(packet, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self.process.stdin.write(payload)
            await self.process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise ConnectionError("Codex App Server input closed") from exc

    async def request(self, method, params, *, timeout=45):
        if self.process is None or self.reader.done():
            raise ConnectionError("Codex App Server is unavailable")
        identifier = next(self.sequence)
        future = asyncio.get_running_loop().create_future()
        self.pending[identifier] = future
        try:
            async with asyncio.timeout(timeout):
                await self._send({"id": identifier, "method": method, "params": params})
                return await future
        finally:
            self.pending.pop(identifier, None)
            if not future.done():
                future.cancel()

    async def call_mcp(self, thread_id, server, tool, arguments, *, timeout=45):
        result = await self.request(
            "mcpServer/tool/call",
            {
                "threadId": thread_id,
                "server": server,
                "tool": tool,
                "arguments": arguments,
            },
            timeout=timeout,
        )
        if not isinstance(result, dict):
            raise FlowError(
                "CODEX_HOST_CONNECTION_REQUIRED", "Codex 宿主未回傳 MCP 結果物件。"
            )
        return result

    async def call_structured_mcp(
        self, thread_id, server, tool, arguments, *, timeout=45
    ):
        result = await self.call_mcp(
            thread_id, server, tool, arguments, timeout=timeout
        )
        if not result.get("isError", False):
            payload = result.get("structuredContent")
            if isinstance(payload, dict):
                return payload
            content = result.get("content")
            if (
                isinstance(content, list)
                and len(content) == 1
                and isinstance(content[0], dict)
                and content[0].get("type") == "text"
            ):
                try:
                    payload = json.loads(content[0].get("text", ""))
                except (TypeError, ValueError):
                    payload = None
                if isinstance(payload, dict):
                    return payload
        raise FlowError("DELIVERY_INVALID", "Codex 宿主未回傳可核對的工具結果。")

    async def list_mcp_tools(self, thread_id, server):
        cursor = None
        seen = set()
        while True:
            params = {"threadId": thread_id, "limit": 100, "detail": "toolsAndAuthOnly"}
            if cursor is not None:
                params["cursor"] = cursor
            page = await self.request("mcpServerStatus/list", params)
            if not isinstance(page, dict) or not isinstance(page.get("data"), list):
                break
            for entry in page["data"]:
                if isinstance(entry, dict) and entry.get("name") == server and isinstance(entry.get("tools"), dict):
                    return entry["tools"]
            cursor = page.get("nextCursor")
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                break
            seen.add(cursor)
        raise FlowError("CODEX_HOST_CONNECTION_REQUIRED", "Codex 未列出指定的宿主工具清冊。")

    async def _respond(self, packet):
        response = {"id": packet["id"]}
        try:
            result = await self.handle_request(
                packet["method"], packet.get("params", {})
            )
        except Exception:  # noqa: BLE001 -- JSON-RPC 邊界需將未預期錯誤轉為標準錯誤回應
            response["error"] = {
                "code": -32603,
                "message": "RoutineKeel request failed",
            }
        else:
            if result is None:
                response["error"] = {
                    "code": -32601,
                    "message": "Unsupported host request",
                }
            else:
                response["result"] = result
        await self._send(response)

    async def _read(self):
        try:
            while line := await self.process.stdout.readline():
                data = json.loads(line)
                if "method" in data:
                    if "id" in data:
                        if self.handle_request is not None:
                            handler = asyncio.create_task(self._respond(data))
                            self.handlers.add(handler)
                            handler.add_done_callback(self._discard_handler)
                        else:
                            await self._send(
                                {
                                    "id": data["id"],
                                    "error": {
                                        "code": -32601,
                                        "message": "Interactive requests require the owning Codex client",
                                    },
                                }
                            )
                    else:
                        self.observe(data)
                elif (
                    future := self.pending.get(data.get("id"))
                ) is not None and not future.done():
                    if "error" in data:
                        error = data["error"]
                        future.set_exception(
                            FlowError(
                                "CODEX_HOST_CONNECTION_REQUIRED",
                                "Codex 宿主拒絕或無法處理本次呼叫。",
                                rpc_code=error.get("code")
                                if isinstance(error, dict)
                                else None,
                            )
                        )
                    else:
                        future.set_result(data.get("result"))
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(
                        ConnectionError("Codex App Server response stream closed")
                    )

    def _discard_handler(self, handler):
        self.handlers.discard(handler)
        if not handler.cancelled():
            handler.exception()
