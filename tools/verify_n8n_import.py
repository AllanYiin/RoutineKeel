"""Compare the pinned n8n CLI and an installed RoutineKeel package on synthetic fixtures."""

import argparse
import copy
import json
import os
import secrets
import socket
import subprocess
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from flow_base.core.service import WorkflowService
from flow_base.graph.session import GraphSession
from flow_base.runtime import atomic_json, digest, read_json
from workflow_studio.imports.n8n import PROFILE, preview_n8n
from workflow_studio.imports.n8n_graph import GRAPH_MAPPING_VERSION, compile_graph

ROOT = Path(__file__).resolve().parents[1]


def synthetic_cases():
    basic = read_json(ROOT / "tests/fixtures/n8n/single-item-if.json")
    alternate = copy.deepcopy(basic)
    alternate["nodes"][1]["parameters"]["assignments"]["assignments"][0]["value"] = "YES"
    linear = copy.deepcopy(basic)
    manual, assign, _, rename, _ = linear["nodes"]
    assign["parameters"]["assignments"]["assignments"] = [
        {"name": "empty", "type": "string", "value": ""},
        {"name": "max", "type": "number", "value": 2**53 - 1},
        {"name": "active", "type": "boolean", "value": False},
        {"name": "description", "type": "string", "value": "合成字串 🧪"},
    ]
    rename["parameters"]["assignments"]["assignments"] = [
        {"name": target, "type": kind, "value": f"={{{{ $json.{field} }}}}"}
        for target, field, kind in (
            ("renamed", "description", "string"), ("duplicate", "description", "string"),
            ("text", "empty", "string"), ("number", "max", "number"), ("flag", "active", "boolean"),
        )
    ]
    linear["nodes"] = [manual, assign, rename]
    linear["connections"]["Assign"]["main"][0][0]["node"] = rename["name"]
    del linear["connections"]["If"]
    typed = []
    for kind, left, right, name in (
        ("number", 2**53 - 1, 2**53 - 1, "number_boundary"),
        ("boolean", False, True, "strict_boolean_default"),
    ):
        variant = copy.deepcopy(basic)
        variant["nodes"][1]["parameters"]["assignments"]["assignments"][0].update(value=left, type=kind)
        rule = variant["nodes"][2]["parameters"]["conditions"]["conditions"][0]
        rule["operator"]["type"] = kind
        rule["rightValue"] = right
        typed.append((name, variant))
    return [("matches", basic), ("case_sensitive_default", alternate), ("typed_rename", linear), *typed]


def setup_n8n(root, executable):
    with socket.socket() as broker:
        broker.bind(("127.0.0.1", 0))
        port = str(broker.getsockname()[1])
    home = root / "n8n-home"
    home.mkdir()
    env = {key: value for key, value in os.environ.items() if key in {"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP"}}
    env.update(
        HOME=str(home), USERPROFILE=str(home), N8N_USER_FOLDER=str(home),
        N8N_DIAGNOSTICS_ENABLED="false", N8N_VERSION_NOTIFICATIONS_ENABLED="false", N8N_TEMPLATES_ENABLED="false",
        N8N_COMMUNITY_PACKAGES_ENABLED="false", N8N_RUNNERS_MODE="external",
        N8N_RUNNERS_BROKER_PORT=port, N8N_RUNNERS_AUTH_TOKEN=secrets.token_urlsafe(),
    )

    def cli(*args):
        return subprocess.run([str(executable), *args], capture_output=True, text=True, encoding="utf-8",
                              timeout=120, cwd=root, env=env, check=True).stdout

    assert cli("--version").strip() == PROFILE.partition("@")[2]
    return cli


def n8n_trace(cli, path, source):
    cli("import:workflow", f"--input={path}")
    raw = cli("execute", f"--id={source['id']}", "--rawOutput")
    start = raw.index("\n{\n") + 1 if not raw.startswith("{\n") else 0
    result, _ = json.JSONDecoder().raw_decode(raw[start:])
    assert result["finished"] is True and result["status"] == "success"
    run_data = result["data"]["resultData"]["runData"]
    roles = {node["name"]: node["type"].split(".")[-1] for node in source["nodes"]}
    trace = []
    for name, entries in run_data.items():
        attempt, = entries
        assert attempt["executionStatus"] == "success"
        output, = [(i, channel) for i, channel in enumerate(attempt["data"]["main"]) if channel]
        port, (record,) = output
        assert set(record) == {"json", "pairedItem"} and record["pairedItem"] == {"item": 0}
        trace.append((attempt["executionIndex"], {"node": name, "role": roles[name], "port": port, "item": record["json"]}))
    ordered = [row for _, row in sorted(trace)]
    assert ordered[-1]["node"] == result["data"]["resultData"]["lastNodeExecuted"]
    return ordered


def installed_trace(root, data, source, expected):
    root.mkdir()
    graph = compile_graph(data, workflow_id="n8n_comparison", golden_cases=[
        {"inputs": {}, "expected": {"result": expected}},
    ])
    service = WorkflowService(root)
    archive = root / "candidate-source.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("graph/blueprint.json", json.dumps(graph))
    imported = service.install_workflow(archive=archive)["draft_id"]
    resolution = service.resolve_blueprint_capabilities(imported)
    assert resolution["status"] == "ready"
    assert all(item["provider"] == "builtin" and item["side_effect"] == "none" and item["network"] is False
               for item in resolution["bindings"].values())
    build = service.install_workflow(draft_id=imported, resolution={"capability_fingerprint": resolution["fingerprint"]})
    assert build["status"] == "verified"
    service.install_workflow(draft_id=imported, build_id=build["build_id"], install_hash=build["install_hash"])
    request = root / "input.json"
    atomic_json(request, {"inputs": {}})
    run = service.run_workflow_sync({"task": "n8n_comparison", "source": request})
    view = run["blueprint"]
    assert view["status"] == "complete" and view["outputs"] == {"result": expected}
    state = read_json(GraphSession(service.workspace.runtime, view["session_id"]).path)
    preview = preview_n8n(data)
    original = dict(zip((node["source_node_id"] for node in preview["nodes"]), source["nodes"], strict=True))
    trace = []
    for entry in state["audit"]:
        ref = entry["node_id"]
        if ref not in original or entry["event"] != "running":
            continue
        record = view["nodes"][ref]
        assert record["status"] == "succeeded" and record["attempt"] == 1
        src = original[ref]
        role = src["type"].split(".")[-1]
        if role == "if":
            port = {"true": 0, "false": 1}[record["selected_route"]]
            artifact = next(node for node in graph["nodes"] if node["id"] == ref)["condition"]["source"]
            predecessor = artifact.removeprefix("artifact://").split("/")[0]
            item = view["nodes"][predecessor]["outputs"]["item"]
        else:
            port, item = 0, record["outputs"]["item"]
        trace.append({"node": src["name"], "role": role, "port": port, "item": item})
    assert len(trace) == len({row["node"] for row in trace})
    return trace, {"graph_sha256": digest(graph), "archive_sha256": build["archive_sha256"],
                   "validation": build["validation"]["status"], "run_id": run["run_id"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n8n", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    reports = []
    with TemporaryDirectory(prefix="rk-n8n-verification-") as location:
        root = Path(location)
        cli = setup_n8n(root, args.n8n.resolve())
        for index, (name, source) in enumerate(synthetic_cases()):
            source.update(id=f"RkN8nFixture{index:04}", active=False)
            fixture = root / f"{name}.json"
            atomic_json(fixture, source)
            expected = n8n_trace(cli, fixture, source)
            data = fixture.read_bytes()
            actual, receipts = installed_trace(root / name, data, source, expected[-1]["item"])
            assert expected == actual, (name, expected, actual)
            reports.append({"case": name, "node_trace": actual, "source_sha256": preview_n8n(data)["source_sha256"],
                            "effects": "none", "receipts": receipts})
    atomic_json(args.output, {"profile": PROFILE, "mapping_version": GRAPH_MAPPING_VERSION, "cases": reports})
    print(f"{len(reports)} n8n and installed RoutineKeel cases matched.")


if __name__ == "__main__":
    sys.exit(main())
