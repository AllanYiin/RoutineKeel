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
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from zipfile import ZipFile

from flow_base.adapters.host_dispatch import dispatch_mcp
from flow_base.adapters.host_dispatch_batch import DEADLINE_SECONDS, dispatch_batch
from flow_base.core.service import WorkflowService
from flow_base.execution.supervisor import process_started_at
from flow_base.graph.capabilities import host_inventory_path, read_host_inventory
from flow_base.graph.external import read_observation
from flow_base.runtime import atomic_json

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


def provider_activity(root):
    return tuple(
        path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        for path in (root / "process-starts.txt", root / "tool-calls.txt")
    )


def check_activity(root, before, starts, calls):
    processes, invocations = (
        entries[len(previous) :]
        for previous, entries in zip(before, provider_activity(root), strict=True)
    )
    pids = [int(entry) for entry in processes]
    live = [pid for pid in pids if process_started_at(pid) is not None]
    activity = {
        "process_starts": len(pids),
        "calls": len(invocations),
        "cleanup": {"provider_pids": pids, "live_pids": live},
    }
    if (len(pids), len(invocations)) != (starts, calls) or live:
        raise RuntimeError(f"Unexpected provider activity: {activity}")
    return activity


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


def prime_inventory(workspace):
    """Complete catalog discovery outside either arm's timed interval."""
    inventory = read_host_inventory(workspace)
    expires = datetime.fromisoformat(inventory["expires_at"])
    if (expires - datetime.now(UTC)).total_seconds() <= DEADLINE_SECONDS + 10:
        cache = host_inventory_path(workspace)
        # The benchmark owns this transient cache in its isolated output directory.
        cache.replace(cache.with_suffix(".previous.json"))
        inventory = read_host_inventory(workspace)
        expires = datetime.fromisoformat(inventory["expires_at"])
    if (expires - datetime.now(UTC)).total_seconds() <= DEADLINE_SECONDS + 10:
        raise RuntimeError(
            "Host inventory validity does not cover the measurement window."
        )


def sample(root, work, mode):
    service, _, _, _ = work
    session, tasks = pending(work, 5)
    prime_inventory(service.workspace.root)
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
        return perf_counter()

    before = provider_activity(root)
    start = perf_counter()
    dispatch_done = asyncio.run(invoke())
    finished = perf_counter()
    return {
        "seconds": finished - start,
        "timing": {
            "dispatch_seconds": dispatch_done - start,
            "runner_shutdown_seconds": finished - dispatch_done,
        },
        **check_activity(root, before, 1 if mode == "reuse" else 5, 5),
        "receipts": check_receipts(work, session, tasks),
    }


def single(root, work, runtime, baseline_source=None):
    service, _, _, _ = work
    session, tasks = pending(work, 1)
    prime_inventory(service.workspace.root)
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
    before = provider_activity(root)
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
    return {
        "seconds": duration,
        **check_activity(root, before, 1, 1),
        "receipts": check_receipts(work, session, tasks),
    }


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
    report = {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "candidate_sha256": args.candidate_sha256,
        "baseline": args.baseline_label,
        "scope": "single" if args.single_only else "full",
        "runtime_drives": {
            "prior": args.baseline_python.drive,
            "candidate": Path(sys.executable).drive,
        },
        "inventory_setup": "refreshed before timing when validity is insufficient",
        "status": "running",
        "warmups": [],
        "aa": [],
        "ab": [],
        "single": [],
    }

    def retain():
        atomic_json(root / "comparison.json", report)

    def attempt(group, index, arm, operation, *values):
        try:
            return operation(*values)
        except (Exception, KeyboardInterrupt) as error:
            report["status"] = (
                "interrupted" if isinstance(error, KeyboardInterrupt) else "error"
            )
            report["failure"] = {
                "group": group,
                "index": index,
                "arm": arm,
                "type": type(error).__name__,
                "message": str(error),
            }
            retain()
            raise

    retain()
    groups = (
        ("aa", args.aa_pairs, ("a", "a_control")),
        ("ab", args.pairs, ("reopen", "reuse")),
        ("single", args.single_pairs, ("prior", "candidate")),
    )
    if args.single_only:
        groups = groups[-1:]
        single_work = attempt("setup", 1, "single-workflow", install, root, 1)
    else:
        work = attempt("setup", 1, "batch-workflow", install, root, 5)
        single_work = attempt("setup", 2, "single-workflow", install, root, 1)
        for mode in ("reopen", "reuse"):
            for _ in range(2):
                result = attempt(
                    "warmups",
                    len(report["warmups"]) + 1,
                    mode,
                    sample,
                    root,
                    work,
                    mode,
                )
                report["warmups"].append({"mode": mode, **result})
                retain()
    enough = args.single_pairs >= 30 and (
        args.single_only or args.aa_pairs >= 10 and args.pairs >= 30
    )
    summary, gates = {}, {}
    for group, count, modes in groups:
        for index in range(count):
            order = modes if index % 2 == 0 else modes[::-1]
            row = {"index": index + 1, "order": order}
            report[group].append(row)
            for mode in order:
                if group == "single":
                    runtime, source = (
                        (args.baseline_python, args.baseline_source)
                        if mode == "prior"
                        else (Path(sys.executable), None)
                    )
                    row[mode] = attempt(
                        group,
                        index + 1,
                        mode,
                        single,
                        root,
                        single_work,
                        runtime,
                        source,
                    )
                else:
                    row[mode] = attempt(
                        group,
                        index + 1,
                        mode,
                        sample,
                        root,
                        work,
                        "reuse" if mode == "reuse" else "reopen",
                    )
                retain()
            print(f"{group} {index + 1}/{count}", file=progress, flush=True)
        result = summary[group] = compare(report[group], *modes)
        if group == "aa":
            gates[group] = all(
                0.9 <= result[metric] <= 1.1 for metric in ("p50_ratio", "p95_ratio")
            )
            if enough and args.stop_on_aa_failure and not gates[group]:
                report["stopped_after"] = group
                break
        elif group == "ab":
            gates[group] = result["p50_ratio"] <= 0.75 and result["p95_ratio"] <= 1.1
        else:
            gates[group] = result["p95_ratio"] <= 1.1
    report.update(
        summary=summary,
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
    parser.add_argument(
        "--single-only",
        action="store_true",
        help="Measure only the prior and candidate single-dispatch comparison",
    )
    parser.add_argument(
        "--stop-on-aa-failure",
        action="store_true",
        help="Stop a formal run after recording an out-of-range A/A comparison",
    )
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
