"""Opt-in named workflow tools and protocol-aware MCP catalog notifications."""

import json
import logging

import anyio
from mcp.server import MCPServer, NotificationOptions
from mcp.server.stdio import stdio_server
from mcp.server.subscriptions import InMemorySubscriptionBus, ToolsListChanged
from mcp.types import CallToolResult, TextContent, Tool
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from ..dynamic_tools.contracts import TOOL_REFERENCE
from ..dynamic_tools.invocation import NamedInvocation, named_input_schema
from ..runtime import FlowError

LOG = logging.getLogger(__name__)


class NamedWorkflowServer(MCPServer):
    """All transport calls use the same WorkflowService as the fixed profile."""

    def __init__(self, *args, service, envelope, **kwargs):
        self.service = service
        self.envelope = envelope
        self.bus = InMemorySubscriptionBus()
        self.legacy_connection = None
        self.catalog_fingerprint = None
        self.catalog_contracts = []
        super().__init__(*args, subscriptions=self.bus, **kwargs)

    async def run_stdio_async(self):
        # MCPServer 2.3.0 uses the same runner without legacy NotificationOptions.
        async with stdio_server() as (read_stream, write_stream):
            handler = self._lowlevel_server
            options = handler.create_initialization_options(
                NotificationOptions(tools_changed=True)
            )
            await handler.run(read_stream, write_stream, options)

    async def _handle_list_tools(self, ctx, params):
        if ctx.session.protocol_version not in MODERN_PROTOCOL_VERSIONS:
            self.legacy_connection = ctx.session
        return await super()._handle_list_tools(ctx, params)

    async def _catalog(self):
        _, _, contracts = await anyio.to_thread.run_sync(
            self.service.workflow_tools.visible_contracts
        )
        return contracts, tuple(row["tool_ref"] for row in contracts)

    async def list_tools(self):
        core = await super().list_tools()
        try:
            contracts, fingerprint = await self._catalog()
            self.catalog_contracts = contracts
            if self.catalog_fingerprint is None:
                self.catalog_fingerprint = fingerprint
        except FlowError as error:
            LOG.debug("Workflow tool list refresh unavailable: %s", error.code)
            contracts = self.catalog_contracts
            if self.catalog_fingerprint is None:
                # The peer observed the fallback list. Recovery must invalidate it.
                self.catalog_fingerprint = tuple(row["tool_ref"] for row in contracts)
        result = []
        for contract in contracts:
            schema = named_input_schema(contract)
            result.append(
                Tool(
                    name=contract["tool_ref"],
                    title=contract["display_name"],
                    input_schema=schema,
                    description=contract["description"]
                    + " First use plan_workflow_tool to get its plan scope.",
                )
            )
        return [*core, *result]

    async def call_tool(self, name, arguments, context=None):
        if not TOOL_REFERENCE.fullmatch(name):
            return await super().call_tool(name, arguments, context)

        def submit():
            request = NamedInvocation.model_validate(arguments)
            selected = self.service.workflow_tools.describe(name)
            return self.service.submit_workflow_tool(
                name,
                selected["contract_sha256"],
                request.execution_spec_hash,
                request.scope_sha256,
                request.arguments,
                case_id=request.case_id,
                repeat=request.repeat,
            )

        result = await anyio.to_thread.run_sync(lambda: self.envelope(submit))
        return CallToolResult(
            content=[
                TextContent(type="text", text=json.dumps(result, ensure_ascii=False))
            ],
            structured_content=result,
            is_error=not result["ok"],
        )

    async def watch_catalog(self):
        while True:
            try:
                contracts, current = await self._catalog()
                self.catalog_contracts = contracts
                if (
                    self.catalog_fingerprint is not None
                    and self.catalog_fingerprint != current
                ):
                    await self.bus.publish(ToolsListChanged())
                    if self.legacy_connection is not None:
                        try:
                            await self.legacy_connection.send_tool_list_changed()
                        except (anyio.BrokenResourceError, anyio.ClosedResourceError):
                            self.legacy_connection = None
                self.catalog_fingerprint = current
            except FlowError as error:
                LOG.debug("Workflow tool list refresh unavailable: %s", error.code)
            await anyio.sleep(0.5)
