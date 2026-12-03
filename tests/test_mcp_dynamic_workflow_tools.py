"""Real MCP SDK transports see and invoke named workflow projections."""

import asyncio
import json
import sys

import pytest
from flow_base.adapters.mcp_stdio import create_server
from flow_base.runtime import FlowError
from mcp import Client, StdioServerParameters
from test_workflow_tool_invocation import MANAGED_ENTRY, managed_tool_case
from test_workflow_tool_registry import _install_test_graph
from test_workspace import cli


def test_initial_database_unavailability_establishes_fallback_list_for_refresh(
    workspace, monkeypatch
):
    server = create_server(workspace, named_workflow_tools=True)

    async def unavailable():
        raise FlowError("DB_BUSY", "Synthetic contention while opening catalog")

    monkeypatch.setattr(server, "_catalog", unavailable)
    initial = asyncio.run(server.list_tools())
    assert any(tool.name == "search_workflow_tools" for tool in initial)
    assert server.catalog_fingerprint == ()


def _profile(workspace):
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-B",
            "-c",
            MANAGED_ENTRY,
            "--workspace",
            str(workspace),
            "mcp-stdio",
            "--named-workflow-tools",
        ],
    )


def _preview(workspace):
    _, manifest = _install_test_graph(workspace)
    reference = f"graph_alpha@{manifest['version']}"
    return reference, cli(workspace, "workflow-tools", "preview", reference)["result"]


async def _enable(workspace, reference, preview):
    reply = await asyncio.to_thread(
        cli,
        workspace,
        "workflow-tools",
        "enable",
        reference,
        "--contract-sha256",
        preview["contract_sha256"],
        "--record-version",
        preview["record_version"],
    )
    return reply["result"]


async def _tools(client):
    return [item.name for item in (await client.list_tools(cache_mode="refresh")).tools]


async def _call(client, name, arguments):
    result = await client.call_tool(name, arguments)
    return json.loads(result.content[0].text)


def test_modern_named_catalog_evidence_workflow_and_missed_subscription(workspace):
    reference, preview = _preview(workspace)
    tool_ref = preview["tool_ref"]
    _, case = managed_tool_case(workspace, reference.split("@", 1)[0])
    (workspace / "named.json").write_text(
        json.dumps({"inputs": {"text": "named tool fixture"}}), encoding="utf-8"
    )

    async def run():
        async with Client(_profile(workspace), mode="auto") as client:
            assert client.protocol_version == "2026-07-28"
            assert client.server_capabilities.tools.list_changed
            core = await _tools(client)
            assert tool_ref not in core
            async with client.listen(tools_list_changed=True) as events:
                enabled = await _enable(workspace, reference, preview)
                event = await asyncio.wait_for(anext(events), 8)
                assert type(event).__name__ == "ToolsListChanged"
                assert await _tools(client) == [*core, tool_ref]
                arguments = {"source": "named.json", "output": "named-output"}
                plan_request = {
                    "tool_ref": tool_ref,
                    "contract_sha256": preview["contract_sha256"],
                    "arguments": arguments,
                    "case_id": case,
                }
                envelope = await _call(client, "plan_workflow_tool", plan_request)
                assert envelope["ok"], envelope
                planned = envelope["result"]
                call = {
                    "execution_spec_hash": planned["execution_spec_hash"],
                    "scope_sha256": planned["scope_sha256"],
                    "arguments": arguments,
                    "case_id": case,
                }
                named = await _call(client, tool_ref, call)
                generic = await _call(
                    client, "submit_workflow_tool", {**plan_request, **call}
                )
                assert named["ok"] and named == generic, (named, generic)
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(anext(events), 0.9)
            await asyncio.to_thread(
                cli,
                workspace,
                "workflow-tools",
                "disable",
                tool_ref,
                "--record-version",
                enabled["record_version"],
            )
            assert await _tools(client) == core
            assert (await _call(client, tool_ref, call))["error"][
                "code"
            ] == "TOOL_NOT_FOUND"
            return named["result"]["execution_id"]

    execution_id = asyncio.run(run())
    assert (
        cli(workspace, "execution-status", execution_id)["result"]["status"] == "queued"
    )


def test_legacy_named_catalog_uses_connection_change_notifications(workspace):
    reference, preview = _preview(workspace)

    async def run():
        changed = asyncio.Event()

        async def notification(message):
            if getattr(message, "method", None) == "notifications/tools/list_changed":
                changed.set()

        async with Client(
            _profile(workspace), mode="legacy", message_handler=notification
        ) as client:
            assert client.protocol_version == "2025-11-25"
            assert client.server_capabilities.tools.list_changed
            core = await _tools(client)
            await _enable(workspace, reference, preview)
            await asyncio.wait_for(changed.wait(), 8)
            assert await _tools(client) == [*core, preview["tool_ref"]]

    asyncio.run(run())
