"""Qualify, install and run the CSV example in a new isolated workspace."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from zipfile import ZipFile

from flow_base.adapters.host_dispatch import dispatch_mcp
from flow_base.core.service import WorkflowService

EXPECTED = {"rows": 2, "columns": 2, "header_names": ["name", "qty"]}
ROOT = Path(__file__).resolve().parent


def write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--sandbox",
        type=Path,
        required=True,
        help="A new directory for the isolated example",
    )
    parser.add_argument("--provider-python", type=Path, required=True)
    args = parser.parse_args()
    provider_python = args.provider_python.absolute()
    if not provider_python.is_file():
        parser.error(
            "Choose the Python executable from the installed ToolAnything environment."
        )
    sandbox = args.sandbox.resolve()
    sandbox.mkdir()
    workspace = sandbox / "workspace"
    workspace.mkdir()
    configuration = sandbox / "sources.json"

    source = json.loads((ROOT / "sources.example.json").read_text(encoding="utf-8"))
    launch = source["sources"]["toolanything"]
    launch["command"] = str(provider_python)
    launch["args"] = [
        "-IB",
        str(ROOT / "serve_csv.py"),
        "--tool-home",
        str(sandbox / "provider-home"),
    ]
    launch["grants"]["standard.data.csv_inspect"]["platforms"] = [sys.platform]
    write_json(configuration, source)
    os.environ["ROUTINEKEEL_HOST_SOURCES"] = str(configuration)
    os.environ.pop("ROUTINEKEEL_HOST_CATALOG", None)
    os.environ["FLOW_BASE_CODEX_SESSION_FILE"] = str(sandbox / "unused-session.jsonl")

    inputs = {"text": (ROOT / "sample.csv").read_text(encoding="utf-8")}
    graph = json.loads((ROOT / "graph.json").read_text(encoding="utf-8"))
    graph["quality_contract"] = {
        "golden_cases": [
            {
                "inputs": inputs,
                "expected": EXPECTED,
                "replies": [
                    {"step": "inspect_csv", "kind": "host", "outputs": EXPECTED}
                ],
            }
        ]
    }
    archive = workspace / "workflow.zip"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("graph/blueprint.json", json.dumps(graph))

    service = WorkflowService(workspace)
    draft = service.install_workflow(archive=archive)["draft_id"]
    resolution = service.resolve_blueprint_capabilities(draft)
    write_json(sandbox / "resolution.json", resolution)
    if resolution["gaps"]:
        raise RuntimeError("Tool binding is incomplete. See resolution.json.")
    candidate = service.install_workflow(
        draft_id=draft,
        resolution={
            "capability_fingerprint": resolution["fingerprint"],
        },
    )
    write_json(sandbox / "candidate.json", candidate)
    if candidate["status"] != "verified":
        raise RuntimeError("Workflow qualification failed. See candidate.json.")
    installed = service.install_workflow(
        draft_id=draft,
        build_id=candidate["build_id"],
        install_hash=candidate["install_hash"],
    )
    write_json(sandbox / "installation.json", installed)
    request = workspace / "input.json"
    write_json(request, {"inputs": inputs})
    origin = service.run_workflow_sync(
        {"task": graph["workflow"]["id"], "source": request}
    )
    pending = origin["blueprint"]
    result = asyncio.run(
        dispatch_mcp(service, pending["session_id"], pending["pending"]["id"])
    )
    write_json(sandbox / "result.json", result)
    artifact = Path(result["output"]) / "artifacts/results.json"
    if result["status"] != "complete" or result["outputs"] != EXPECTED:
        raise RuntimeError("Unexpected execution result. See result.json.")
    if json.loads(artifact.read_text(encoding="utf-8")) != EXPECTED:
        raise RuntimeError("Unexpected values in results.json.")
    print(
        json.dumps(
            {"run_id": result["run_id"], "outputs": result["outputs"]},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
