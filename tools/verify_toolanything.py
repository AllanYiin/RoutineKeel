"""Measure the configured stdio integration on installed RoutineKeel runtimes."""

import argparse
import asyncio
import json
import math
import os
import statistics
import subprocess
import sys
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from zipfile import ZipFile

from flow_base.adapters.host_dispatch import dispatch_mcp
from flow_base.adapters.host_dispatch_batch import dispatch_batch
from flow_base.core.service import WorkflowService
from flow_base.graph.external import read_observation

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "toolanything"
OUTPUT = {"rows": 2, "columns": 2, "header_names": ["name", "qty"]}
PROVIDER = """
import os
import sys
from pathlib import Path
root = Path(sys.argv[1])
os.environ['TOOLANYTHING_HOME'] = str(root / 'provider-home')
def note(name):
    with (root / (name + '.txt')).open('a', encoding='utf-8') as log:
        log.write(str(os.getpid()) + '\\n')

from toolanything.core import ToolRegistry
from toolanything.core.policy import ToolPolicyDecision
from toolanything.runtime import serve
from toolanything.standard_tools.data import register_data_tools

class Observe:
    def before_tool_call(self, tool, arguments, context):
        note('tool-calls')
        return ToolPolicyDecision(True)

registry = ToolRegistry()
available = ToolRegistry()
register_data_tools(available)
registry.register(available.get_tool('standard.data.csv_inspect'))
registry.set_execution_policy(Observe())
note('process-starts')
serve(stdio=True, registry=registry)
"""


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def counters(root):
    return tuple(
        len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0
        for path in (root / "process-starts.txt", root / "tool-calls.txt")
    )


def prepare(root, provider_python):
    root.mkdir()
    script = root / "provider.py"
    script.write_text(PROVIDER, encoding="utf-8")
    source = read(EXAMPLE / "sources.example.json")
    entry = source["sources"]["toolanything"]
    entry.update(command=str(provider_python), args=["-IB", str(script), str(root)])
    entry["grants"]["standard.data.csv_inspect"]["batch_reuse"] = True
    configuration = root / "sources.json"
    save(configuration, source)
    os.environ["ROUTINEKEEL_HOST_SOURCES"] = str(configuration)
    os.environ.pop("ROUTINEKEEL_HOST_CATALOG", None)
    os.environ["FLOW_BASE_CODEX_SESSION_FILE"] = str(root / "unused-session.jsonl")


def install(root, size):
    workspace = root / f"work-{size}"
    workspace.mkdir()
    template = read(EXAMPLE / "graph.json")
    node = template["nodes"][0]
    template["nodes"] = [{**deepcopy(node), "id": f"inspect_{i}"} for i in range(size)]
    template["outputs"] = {
        f"{key}_{i}": f"artifact://inspect_{i}/{key}"
        for i in range(size)
        for key in OUTPUT
    }
    expected = {
        f"{key}_{i}": value for i in range(size) for key, value in OUTPUT.items()
    }
    inputs = {"text": (EXAMPLE / "sample.csv").read_text(encoding="utf-8")}
    template["quality_contract"] = {
        "golden_cases": [
            {
                "inputs": inputs,
                "expected": expected,
                "replies": [
                    {"step": f"inspect_{i}", "kind": "host", "outputs": OUTPUT}
                    for i in range(size)
                ],
            }
        ]
    }
    source = workspace / "source.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("graph/blueprint.json", json.dumps(template))
    service = WorkflowService(workspace)
    draft = service.install_workflow(archive=source)["draft_id"]
    resolution = service.resolve_blueprint_capabilities(draft)
    if resolution["gaps"]:
        raise RuntimeError(resolution["gaps"])
    candidate = service.install_workflow(
        draft_id=draft,
        resolution={
            "capability_fingerprint": resolution["fingerprint"],
        },
    )
    if candidate["status"] != "verified":
        raise RuntimeError("Synthetic qualification failed.")
    service.install_workflow(
        draft_id=draft,
        build_id=candidate["build_id"],
        install_hash=candidate["install_hash"],
    )
    request = workspace / "input.json"
    save(request, {"inputs": inputs})
    return service, request, template["workflow"]["id"], expected


def pending(work, count):
    service, request, workflow, _ = work
    view = service.run_workflow_sync({"task": workflow, "source": request})["blueprint"]
    tasks = view["pending_tasks"]
    if len(tasks) != count or any(task["claimed"] for task in tasks):
        raise RuntimeError("Work did not reach the expected ready state.")
    return view["session_id"], tasks


def check_receipts(work, session_id, tasks):
    service, _, _, expected = work
    workspace = service.workspace.root
    result = service.blueprint_task(session_id, "status")
    if result["status"] != "complete" or result["outputs"] != expected:
        raise RuntimeError("Work did not complete with the expected CSV values.")
    receipts = tuple(
        read_observation(workspace, task["idempotency_key"], task["scope_hash"])
        for task in tasks
    )
    if any(
        not row or row["outcome"] != "succeeded" or row["outputs"] != OUTPUT
        for row in receipts
    ):
        raise RuntimeError("Missing or incorrect provider receipts.")
    return [row["provider_receipt"] for row in receipts]


def sample(root, work, mode):
    service, _, _, _ = work
    session, tasks = pending(work, 5)
    ids = [task["id"] for task in tasks]
    if mode == "reuse":
        preview = asyncio.run(dispatch_batch(service, session, ids))
        if preview["batch_status"] != "ready":
            raise RuntimeError(preview["blocker"])

    async def invoke():
        if mode == "reuse":
            result = await dispatch_batch(
                service,
                session,
                ids,
                execute=True,
                scope_sha256=preview["scope_sha256"],
            )
            if result["batch_status"] != "completed":
                raise RuntimeError(result["blocker"])
        else:
            for task_id in ids:
                await dispatch_mcp(service, session, task_id)

    before = counters(root)
    start = perf_counter()
    asyncio.run(invoke())
    duration = perf_counter() - start
    after = counters(root)
    difference = [end - beginning for beginning, end in zip(before, after, strict=True)]
    if difference != [1 if mode == "reuse" else 5, 5]:
        raise RuntimeError(f"Unexpected subprocess or tool count: {difference}")
    return {
        "seconds": duration,
        "process_starts": difference[0],
        "calls": difference[1],
        "receipts": check_receipts(work, session, tasks),
    }


def single(root, work, runtime, baseline_source=None):
    service, _, _, _ = work
    session, tasks = pending(work, 1)
    env = os.environ.copy()
    if baseline_source:
        env["PYTHONPATH"] = os.pathsep.join(
            str(baseline_source / relative)
            for relative in (
                "flow_base/src",
                "flow_base/components/workflow_contracts/src",
            )
        )
    elif runtime != Path(sys.executable):
        env.pop("PYTHONPATH", None)
    before = counters(root)
    start = perf_counter()
    result = subprocess.run(
        [
            str(runtime),
            "-B",
            "-m",
            "flow_base",
            "--workspace",
            str(service.workspace.root),
            "host-dispatch",
            session,
            tasks[0]["id"],
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=90,
        check=False,
    )
    duration = perf_counter() - start
    if result.returncode or not json.loads(result.stdout)["ok"]:
        raise RuntimeError("Single dispatch failed: " + result.stdout + result.stderr)
    after = counters(root)
    if [end - beginning for beginning, end in zip(before, after, strict=True)] != [
        1,
        1,
    ]:
        raise RuntimeError("Unexpected single dispatch subprocess or tool count.")
    return {"seconds": duration, "receipts": check_receipts(work, session, tasks)}


def stats(values):
    times = sorted(row["seconds"] for row in values)
    return {
        "p50": statistics.median(times),
        "p95": times[math.ceil(len(times) * 0.95) - 1],
    }


def compare(rows, first, second):
    left = stats([row[first] for row in rows])
    right = stats([row[second] for row in rows])
    return {
        "first": left,
        "second": right,
        "p50_ratio": right["p50"] / left["p50"],
        "p95_ratio": right["p95"] / left["p95"],
    }


def run_suite(args, progress):
    root = args.output
    prepare(root, args.provider_python)
    work = install(root, 5)
    single_work = install(root, 1)
    report = {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "candidate_sha256": args.candidate_sha256,
        "baseline": args.baseline_label,
        "status": "running",
        "warmups": [],
        "aa": [],
        "ab": [],
        "single": [],
    }

    def retain():
        save(root / "comparison.json", report)

    for mode in ("reopen", "reuse"):
        for _ in range(2):
            report["warmups"].append({"mode": mode, **sample(root, work, mode)})
            retain()
    for group, count, modes in (
        ("aa", args.aa_pairs, ("a", "a_control")),
        ("ab", args.pairs, ("reopen", "reuse")),
        ("single", args.single_pairs, ("prior", "candidate")),
    ):
        for index in range(count):
            order = modes if index % 2 == 0 else modes[::-1]
            row = {"index": index + 1, "order": order}
            for mode in order:
                if group == "single":
                    if mode == "prior":
                        row[mode] = single(
                            root,
                            single_work,
                            args.baseline_python,
                            args.baseline_source,
                        )
                    else:
                        row[mode] = single(root, single_work, Path(sys.executable))
                else:
                    row[mode] = sample(
                        root, work, "reuse" if mode == "reuse" else "reopen"
                    )
            report[group].append(row)
            retain()
            print(f"{group} {index + 1}/{count}", file=progress, flush=True)
    aa = compare(report["aa"], "a", "a_control")
    ab = compare(report["ab"], "reopen", "reuse")
    one = compare(report["single"], "prior", "candidate")
    enough = args.aa_pairs >= 10 and args.pairs >= 30 and args.single_pairs >= 30
    gates = {
        "aa": all(0.9 <= aa[metric] <= 1.1 for metric in ("p50_ratio", "p95_ratio")),
        "ab": ab["p50_ratio"] <= 0.75 and ab["p95_ratio"] <= 1.1,
        "single": one["p95_ratio"] <= 1.1,
    }
    report.update(
        summary={"aa": aa, "ab": ab, "single": one},
        gates=gates,
        status=("pass" if all(gates.values()) else "fail") if enough else "sample_only",
    )
    retain()
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output", type=Path, required=True, help="New isolated verification directory"
    )
    parser.add_argument("--provider-python", type=Path, required=True)
    parser.add_argument("--baseline-python", type=Path, required=True)
    parser.add_argument("--baseline-source", type=Path)
    parser.add_argument("--baseline-label", required=True)
    parser.add_argument("--candidate-sha256", required=True)
    parser.add_argument("--pairs", type=int, default=30)
    parser.add_argument("--aa-pairs", type=int, default=10)
    parser.add_argument("--single-pairs", type=int, default=30)
    args = parser.parse_args()
    if min(args.pairs, args.aa_pairs, args.single_pairs) < 1:
        parser.error("All sample groups require a positive count.")
    for argument in ("output", "provider_python", "baseline_python", "baseline_source"):
        if value := getattr(args, argument):
            setattr(args, argument, value.absolute())
    progress = sys.stderr
    log = args.output.with_suffix(".log")
    with log.open("x", encoding="utf-8") as stream, redirect_stdout(stream):
        report = run_suite(args, progress)
    print(json.dumps({"status": report["status"], "summary": report["summary"]}))
    return 2 if report["status"] == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())
