"""Check the installed CLI and MCP paths before activating a product environment."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

from .studio import studio_python


def command(workspace):
    return [sys.executable, "-I", "-X", "utf8", "-m", "flow_base", "--workspace", str(workspace)]


def design(workspace, *args):
    result = subprocess.run(
        [*command(workspace), "workflow-design", *args],
        capture_output=True, text=True, encoding="utf-8", timeout=75, check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    response = json.loads(result.stdout)
    if response["ok"] is not True:
        raise RuntimeError(response["error"]["message"])
    return response["result"]


async def verify_mcp(workspace, work):
    entry, *args = command(workspace)
    server = StdioServerParameters(command=entry, args=[*args, "mcp-stdio"])
    async with Client(server) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        if "workflow_design" not in names:
            raise RuntimeError("MCP is missing workflow_design")
        response = await client.call_tool(
            "workflow_design", {"operation": "status", "work_id": work["work_id"]},
        )
        if response.is_error:
            raise RuntimeError("MCP could not reopen the test workflow")
        data = json.loads(response.content[0].text)
        if not data["ok"] or data["result"]["revision"] != work["revision"]:
            raise RuntimeError("MCP did not read the CLI workflow revision")


def main():
    workspace = Path(sys.argv[1]).resolve()
    if studio_python() != Path(sys.executable):
        raise RuntimeError("Studio is not using the product interpreter")
    contract = design(workspace, "host_contract")
    if not contract["host_skill"]["entry"]:
        raise RuntimeError("The product host contract is missing its embedded skill")
    payload = workspace / "setup-check.json"
    payload.write_text(json.dumps({
        "name": "RoutineKeel setup check",
        "task": "Check local draft creation",
        "intent": "build",
        "presentation": "conversation",
        "request_id": "product-setup-check",
    }), encoding="utf-8")
    created = design(workspace, "start", "--payload", str(payload))
    reopened = design(workspace, "status", "--work-id", created["work_id"])
    if reopened["work_id"] != created["work_id"] or reopened["revision"] != created["revision"]:
        raise RuntimeError("CLI did not reopen the original test draft")
    asyncio.run(verify_mcp(workspace, reopened))


if __name__ == "__main__":
    main()
