"""Measure the Windows blueprint readiness entry using fixed, offline binding fixtures."""

import argparse
import json
import os
import platform
import sys
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from flow_base.blueprints.binding_operations import BindingOperations
from flow_base.core.service import WorkflowService
from flow_base.graph import portable
from flow_base.graph.qualification import complete_bindings
from flow_base.runtime import digest

COUNTS = (1, 8, 32)
SWITCH = "ROUTINEKEEL_BINDING_BATCH_DISABLED"
ENABLE = "ROUTINEKEEL_BINDING_BATCH_ENABLED"


def fixture(count, *, qualify=False):
    port = {"type": "string", "required": True}
    names = [f"copy_{index}" for index in range(count)]
    quality = {
        "golden_cases": [
            {
                "inputs": {"text": "local"},
                "expected": dict.fromkeys(names, "local"),
            }
        ]
    }
    if qualify:
        quality["adapter_cases"] = {
            name: [
                {"id": case, "inputs": {"source": value}, "expected": {"result": value}}
                for case, value in (("first", "local"), ("second", "evidence"))
            ]
            for name in names
        }
    return {
        "blueprint_schema_version": 2,
        "graph_contract_version": "2.4",
        "workflow": {
            "id": "binding_probe",
            "goal": "offline binding",
            "revision": 1,
            "version": "1.0.0",
        },
        "inputs": {"text": port},
        "nodes": [
            {
                "id": name,
                "kind": "task",
                "capability": "text.copy",
                "capability_version": "1",
                "inputs": {"source": {"source": "input://text", "port": port}},
                "outputs": {"result": port},
                "permissions": [],
                "side_effect": "none",
                "capability_requirement": {
                    "id": name,
                    "capability": "text.copy",
                    "version": "1.0.0",
                    "required": True,
                    "portability": "flexible",
                    "execution_loci": ["local_runtime"],
                },
            }
            for name in names
        ],
        "outputs": {name: f"artifact://{name}/result" for name in names},
        "quality_contract": quality,
        "provenance": {},
    }


@contextmanager
def workspace(root, graph):
    with TemporaryDirectory(prefix="bb-", dir=root) as directory:
        base = Path(directory)
        source = base / "source.zip"
        with ZipFile(source, "w") as archive:
            archive.writestr("graph/blueprint.json", json.dumps(graph))
        service = WorkflowService(base)
        source_id = service.install_workflow(archive=source)["draft_id"]
        yield service, source_id


def observe(service, source_id, *, sequential, qualify=False):
    name = (
        "_read_installed_local_tools"
        if hasattr(portable, "_read_installed_local_tools")
        else "installed_local_tools"
    )
    original = getattr(portable, name)
    scans = 0

    def count(*args):
        nonlocal scans
        scans += 1
        return original(*args)

    with (
        patch.dict(os.environ, {ENABLE: "1", SWITCH: "1" if sequential else "0"}),
        patch.object(
            portable,
            name,
            count,
        ),
    ):
        started = perf_counter_ns()
        report = service.resolve_blueprint_capabilities(source_id, offline=True)
        evidence = None
        if qualify and report["status"] == "blocked":
            selections = {
                row["node"]: row["automatic_candidates"][0]
                for row in report["portable_decisions"]
            }
            evidence = complete_bindings(
                service.workspace,
                source_id,
                selections,
                {},
                offline=True,
                operation_store=BindingOperations(
                    service.workspace.runtime, f"probe-{uuid4().hex}"
                ),
            )
            if evidence["status"] != "qualified":
                raise ValueError(
                    "The fixed offline fixture could not commit its binding lock."
                )
        elapsed = perf_counter_ns() - started
    # Volatile readiness timestamps and per-work diagnostic IDs aren't binding decisions.
    decisions = {
        key: report[key]
        for key in ("status", "bindings", "gaps", "fingerprint", "portable_decisions")
    }
    if evidence:
        decisions["binding_results"] = {
            name: {
                key: binding[key] for key in binding if key != "qualification_receipt"
            }
            for name, binding in evidence["lock"]["bindings"].items()
        }
        decisions["verdicts"] = {
            name: item["verdict"] for name, item in evidence["reports"].items()
        }
    return {"ms": elapsed / 1e6, "scans": scans, "decisions_sha256": digest(decisions)}


def paired(root, graph, *, count, candidate, warm, qualify=False):
    rows = []
    with workspace(root, graph) as reused:
        if warm:
            observe(*reused, sequential=True, qualify=qualify)
            observe(*reused, sequential=not candidate, qualify=qualify)
        for index in range(count):
            row = {}
            order = ("baseline", "other") if index % 2 == 0 else ("other", "baseline")
            for label in order:
                sequential = label == "baseline" or not candidate
                if warm:
                    row[label] = observe(
                        *reused, sequential=sequential, qualify=qualify
                    )
                else:
                    with workspace(root, graph) as fresh:
                        row[label] = observe(
                            *fresh, sequential=sequential, qualify=qualify
                        )
            rows.append(row)
    return rows


def percentile95(values):
    return sorted(values)[(95 * len(values) + 99) // 100 - 1]


def summarize(rows, calibration, *, single):
    left = [row["baseline"]["ms"] for row in rows]
    right = [row["other"]["ms"] for row in rows]
    noise = percentile95(calibration)
    p95 = percentile95(left)
    tolerance = max(20.0, p95 * 0.05)
    equivalent = all(
        row["baseline"]["decisions_sha256"] == row["other"]["decisions_sha256"]
        for row in rows
    )
    improvement = 100 * (median(left) - median(right)) / median(left)
    return {
        "pairs": len(rows),
        "baseline_p50_ms": median(left),
        "other_p50_ms": median(right),
        "baseline_p95_ms": p95,
        "other_p95_ms": percentile95(right),
        "improvement_percent": improvement,
        "aa_delta_p95_ms": noise,
        "aa_limit_ms": tolerance,
        "equivalent": equivalent,
        "passed": len(rows) >= 40
        and noise <= tolerance
        and equivalent
        and percentile95(right) <= p95 + tolerance
        and (single or improvement >= 15),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--pairs", type=int, default=40)
    parser.add_argument("--baseline-only", action="store_true")
    parser.add_argument(
        "--qualify", action="store_true", help="Include the eight-node lock commit"
    )
    args = parser.parse_args()
    if sys.platform != "win32" or args.pairs < 1:
        parser.error(
            "This benchmark requires native Windows and a positive pair count."
        )
    artifact = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "qualification": args.qualify,
        "results": [],
    }
    for count in (8,) if args.qualify else COUNTS:
        graph = fixture(count, qualify=args.qualify)
        for temperature in ("cold", "warm"):
            options = {
                "count": args.pairs,
                "warm": temperature == "warm",
                "qualify": args.qualify,
            }
            aa = paired(args.scratch, graph, candidate=False, **options)
            deltas = [abs(row["baseline"]["ms"] - row["other"]["ms"]) for row in aa]
            ab = (
                []
                if args.baseline_only
                else paired(args.scratch, graph, candidate=True, **options)
            )
            summary = summarize(ab or aa, deltas, single=count == 1)
            artifact["results"].append(
                {
                    "requirements": count,
                    "temperature": temperature,
                    "fixture_sha256": digest(graph),
                    "aa": aa,
                    "ab": ab,
                    "summary": summary,
                }
            )
            args.output.write_text(
                json.dumps(artifact, indent=2) + "\n", encoding="utf-8"
            )
            print(count, temperature, json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
