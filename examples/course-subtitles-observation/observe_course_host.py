"""Observe the dedicated copyediting tool over a real local MCP connection."""

import argparse
import asyncio
import hashlib
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.request import ProxyHandler, build_opener

from flow_base.adapters.host_model import NoRedirect
from flow_base.graph.external import record_observation
from flow_base.graph.model_budget import batch_ids_match, usage_evidence
from flow_base.graph.session import GraphSession
from flow_base.runtime import digest, read_json
from flow_base.workspace import Workspace
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from routinekeel_contracts.domain_assets import content_hash

DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
DEFAULT_MODEL = "gemma4:e2b"
urlopen = build_opener(ProxyHandler({}), NoRedirect()).open


@asynccontextmanager
async def connect(journal, *, batch_size=4, endpoint=DEFAULT_ENDPOINT, model=DEFAULT_MODEL, cancellation=None):
    provider = Path(__file__).with_name("course_subtitles_host.py")
    args = ["-I", "-B", "-X", "utf8", str(provider), "--journal-dir", str(journal),
            "--batch-size", str(batch_size), "--ollama-endpoint", endpoint, "--model", model]
    if cancellation is not None:
        args.extend(["--cancel-file", str(cancellation)])
    command = StdioServerParameters(command=sys.executable, args=args)
    async with stdio_client(command) as (reader, writer), ClientSession(reader, writer) as session:
        connection = await session.initialize()
        yield session, connection, provider


async def dispatch(workspace, claimed, journal, *, reconcile=False):
    """Record the provider result for an already claimed RoutineKeel operation."""
    request = claimed["dispatch"]
    budget = request["arguments"]["model_budget"]
    if (request["tool"] != "course_ollama_copyedit"
            or any(request[key] != budget[key] for key in ("scope_hash", "idempotency_key"))):
        raise ValueError("Dispatch budget and claimed operation do not match")
    graph = GraphSession(Workspace(workspace).runtime, claimed["session_id"])
    state = read_json(graph.path)
    task = next((task for task in state["pending_tasks"].values()
                 if task.get("idempotency_key") == budget["idempotency_key"]), None)
    if (
        not task or not task.get("claimed") or task["scope_hash"] != budget["scope_hash"]
        or digest(task["scope"]) != budget["scope_hash"]
        or task["scope"]["tool"] != request["tool"]
        or task["scope"]["resources"]["model_calls"] != budget["max_calls"]
        or request["arguments"] != {**task["inputs"], "model_budget": budget}
    ):
        raise ValueError("Run checkpoint does not authorize this model dispatch")
    resources = task["scope"]["resources"]
    size = resources["model_call_batch"]["size"]
    arguments = {"model_budget": budget} if reconcile else dict(request["arguments"])
    if not reconcile and request.get("deadline_epoch") is not None:
        arguments["deadline_epoch"] = request["deadline_epoch"]
    async with connect(journal, batch_size=size, cancellation=graph.folder / "cancel-request.json") as (session, _, _):
        reply = await session.call_tool(
            "course_copyedit_receipt" if reconcile else "course_ollama_copyedit",
            arguments,
            read_timeout_seconds=max(30, budget["max_calls"] * 185),
        )
    result = reply.structured_content
    if reply.is_error or not result:
        raise ValueError("Course host has no verifiable receipt")
    if result["outcome"] == "unknown":
        return {"outcome": "unknown", "completed_segments": result.get("completed_segments"),
                "measurement": result.get("measurement")}
    if any(result[key] != budget[key] for key in ("scope_hash", "idempotency_key")):
        raise ValueError("Receipt belongs to another operation")
    measurement = result["measurement"]
    item_ids = [item["id"] for item in request["arguments"]["segments"]]
    if not isinstance(measurement, dict) or not usage_evidence(resources, measurement) or not batch_ids_match(
        measurement, item_ids, size, require_items=task["scope"]["version"] == "0.2.1",
    ):
        raise ValueError("Batch receipt does not match the claimed item IDs")
    usage = {"model_calls": measurement["model_calls"], "cost_micro_usd": 0}
    for source, target in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")):
        if type(measurement.get(source)) is int:
            usage[target] = measurement[source]
    record_observation(
        workspace, budget["idempotency_key"], budget["scope_hash"], content_hash(result),
        result["outcome"], result["outputs"], measurement=measurement,
        usage=usage,
    )
    return {"outcome": result["outcome"], "measurement": measurement}


def _local_models(endpoint):
    with urlopen(endpoint.rstrip("/") + "/api/tags", timeout=5) as response:
        return json.load(response)["models"]


async def observe(cases, journal, *, batch_size=4, endpoint=DEFAULT_ENDPOINT, model=DEFAULT_MODEL):
    tool_name = "course_ollama_copyedit"
    async with connect(journal, batch_size=batch_size, endpoint=endpoint, model=model) as (session, connection, provider):
        tools = await session.list_tools()
        tool = next(tool for tool in tools.tools if tool.name == tool_name)
        facts = {
            "server": connection.server_info.name,
            "version": connection.server_info.version,
            "tool": tool.name,
            "input_schema": tool.input_schema,
            "output_schema": tool.output_schema,
            "implementation_sha256": hashlib.sha256(provider.read_bytes()).hexdigest(),
            "qualification_sha256": hashlib.sha256(provider.with_name("qualify_course_host.py").read_bytes()).hexdigest(),
            "model_call_batch": {"input": "segments", "size": batch_size},
            "model": model,
            "endpoint": endpoint,
        }
        models = await asyncio.to_thread(_local_models, endpoint)
        installed = next(item for item in models if item["name"] == model)
        facts["model_version"] = installed["digest"]
        observations = []
        for case in cases:
            started = monotonic()
            calls = (len(case["inputs"]["segments"]) + batch_size - 1) // batch_size
            identity = content_hash(["qualification", facts, case])
            arguments = {**case["inputs"], "model_budget": {
                "idempotency_key": identity, "scope_hash": identity, "max_calls": calls,
            }}
            result = await session.call_tool(tool_name, arguments, read_timeout_seconds=max(30, calls * 185))
            if result.is_error or not result.structured_content:
                raise ValueError(result.content)
            receipt = result.structured_content
            if (receipt.get("idempotency_key"), receipt.get("scope_hash")) != (identity, identity):
                raise ValueError("Observation belongs to another qualification attempt")
            observations.append({
                "id": case["id"], "output": receipt["outputs"],
                "measurement": receipt["measurement"], "outcome": receipt["outcome"],
                "error": receipt.get("error"),
                "elapsed_ms": round((monotonic() - started) * 1000),
            })
    return {"facts": facts, "observations": observations}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cases", nargs="?", type=Path)
    parser.add_argument("--journal-parent", type=Path)
    parser.add_argument("--claimed-dispatch", type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--journal", type=Path)
    parser.add_argument("--reconcile", action="store_true")
    parser.add_argument("--batch-size", type=int, choices=(1, 4), default=4)
    parser.add_argument("--ollama-endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    if args.claimed_dispatch:
        if not args.workspace or not args.journal:
            parser.error("--claimed-dispatch requires --workspace and a persistent --journal")
        request = json.loads(args.claimed_dispatch.read_text("utf-8-sig"))
        if args.ollama_endpoint != DEFAULT_ENDPOINT or args.model != DEFAULT_MODEL:
            parser.error("endpoint and model overrides apply only to isolated observation")
        result = asyncio.run(dispatch(args.workspace, request, args.journal, reconcile=args.reconcile))
    else:
        cases = json.loads(args.cases.read_text("utf-8-sig")) if args.cases else []
        with TemporaryDirectory(prefix="rk-q-", dir=args.journal_parent) as folder:
            result = asyncio.run(observe(cases, Path(folder), batch_size=args.batch_size,
                                         endpoint=args.ollama_endpoint, model=args.model))
    print(json.dumps(result, ensure_ascii=True))
