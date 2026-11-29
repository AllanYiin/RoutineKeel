"""Interleave matched local runs of two verified, isolated workflow packages."""

import io
import json
import platform
import statistics
import subprocess
import sys
import zipfile
from pathlib import Path
from time import monotonic, monotonic_ns

from ..blueprints.installer import _temporary_check, checked_candidate, draft_dir
from ..blueprints.sessions import Assets
from ..blueprints.source import require
from ..blueprints.trial import matches, stage_fixtures
from ..execution.process import worker_environment
from ..runtime import FlowError, atomic_json, digest, read_json

_WARM_PAIRS = 5


def isolated_bindings(bindings):
    for binding in bindings.values():
        resources = binding.get("resources") or {}
        if (binding.get("provider") not in {"builtin", "portable_local"}
                or binding.get("network") is not False or binding.get("permissions")
                or binding.get("permission_scope") or binding.get("side_effect") != "none"
                or any(resources.get(key) for key in ("network", "model_calls", "cost_micro_usd"))):
            return False
    return True


def paired_trial(service, pairs, case, deadline):
    """Use confirmed case inputs. Live host tasks are never part of this measurement."""
    from ..evolution.comparison import case_content

    if case.get("replies"):
        return {"status": "needs_runtime_evidence", "reason": "case_requires_host_or_review"}
    workload = {"inputs": case["inputs"], "config": case.get("config", {})}
    matched_input_hash = digest(case_content(service.workspace.root, workload))
    with _temporary_check(service.workspace.root, "rk-paired-") as temporary:
        directory = Path(temporary)
        variants = {}
        for key, (draft, proof) in pairs.items():
            build = draft_dir(service.workspace, draft) / "builds" / proof["build_id"]
            result = _stage(service.workspace, directory / key, build, proof, case)
            if result is None:
                return {"status": "needs_runtime_evidence", "reason": "binding_requires_other_side_effect_scope"}
            require(digest(case_content(directory / key, workload)) == matched_input_hash,
                    "配對試做的輸入素材在複製時變更。")
            variants[key] = result
        request = directory / "pair.json"
        result_path = directory / "measurements.json"
        atomic_json(request, {"variants": variants, "case": case, "result": str(result_path),
                              "matched_input_hash": matched_input_hash})
        remaining = deadline - monotonic()
        if remaining <= 0:
            return {"status": "not_run", "reason": "comparison_deadline"}
        catalog = directory / "offline-catalog.json"
        atomic_json(catalog, {"version": 1, "expires_at": "2099-01-01T00:00:00+00:00", "tools": {}})
        env = worker_environment() | {"ROUTINEKEEL_HOST_CATALOG": str(catalog), "FLOW_BASE_OUTPUT": "quiet"}
        try:
            process = subprocess.run(
                [sys.executable, "-I", "-B", "-m", "flow_base.efficiency.paired_trial", str(request)],
                cwd=directory, env=env, timeout=remaining, capture_output=True, check=False,
            )
            if process.returncode or not result_path.is_file():
                return {"status": "failed", "reason": "paired_local_execution_failed"}
            return read_json(result_path)
        except subprocess.TimeoutExpired:
            return {"status": "not_run", "reason": "comparison_deadline"}


def _stage(workspace, root, build, proof, case):
    from routinekeel_contracts.graph_validator import validate_blueprint

    from ..graph.locking import copy_lock_for_trial
    from ..graph.preparation import copy_preparations
    from ..graph.qualification import graph_fingerprint
    from ..workspace import Workspace

    record, manifest, files, _, _, bindings = checked_candidate(
        workspace, build, proof["install_hash"], check_live=False,
    )
    if not isolated_bindings(bindings):
        return None
    require(record["archive_sha256"] == proof["archive_hash"], "配對試做需要同一個候選包。")
    task = root / manifest.id
    task.mkdir(parents=True)
    for name, data in files.items():
        (task / name).write_bytes(data)
    with zipfile.ZipFile(io.BytesIO(files[manifest.package])) as wheel:
        plan = json.loads(wheel.read(manifest.python_module + "/plan.json"))
    atomic_json(root / "share_states/blueprint_bindings" / (digest(plan) + ".json"), bindings)
    copy_preparations(workspace.runtime, Workspace(root).runtime, bindings)
    locks = {binding["lock_hash"] for binding in bindings.values() if "lock_hash" in binding}
    if locks:
        graph, _ = validate_blueprint(json.loads(files["workflow.ir.json"]))
        require(len(locks) == 1, "配對試做需要同一份資格鎖定。")
        copy_lock_for_trial(workspace.root, root, graph_fingerprint(graph), next(iter(locks)))
    stage_fixtures(workspace.root, root, case)
    return {"root": str(root), "workflow_id": manifest.id, "plan_hash": digest(plan),
            "bindings_hash": digest(bindings), "archive_hash": record["archive_sha256"]}


def _run_local_pairs(request):
    from ..core.service import WorkflowService

    case = request["case"]
    variants = request["variants"]
    services = {key: WorkflowService(Path(variant["root"])) for key, variant in variants.items()}
    for key, service in services.items():
        source = Path(variants[key]["root"]) / "paired-input.json"
        atomic_json(source, {"inputs": case["inputs"], "config": case.get("config", {})})
        prepared = service.launch_prepare(variants[key]["workflow_id"], offline=True)
        require(prepared["prepared"]["ok"] and prepared["verified"]["ok"], "配對試做的本機備妥失敗。")
    timings = []
    for index in range(_WARM_PAIRS + 1):
        order = ("base", "candidate") if index % 2 == 0 else ("candidate", "base")
        sample = {}
        for key in order:
            service = services[key]
            variant = variants[key]
            root = Path(variant["root"])
            start = monotonic_ns()
            report = service.run_workflow_sync({
                "task": variant["workflow_id"], "source": root / "paired-input.json",
                "output": root / f"sample-{index}", "offline": True,
            })
            elapsed = monotonic_ns() - start
            graph = report["blueprint"]
            require(graph["status"] == "complete" and set(graph["outputs"]) == set(case["expected"])
                    and matches(graph["outputs"], case["expected"], Assets(service.workspace.runtime)),
                    "配對試做未維持獨立案例的輸出。")
            sample[key] = {"elapsed_ms": elapsed / 1_000_000, "run_id": report["run_id"],
                           "output_hash": digest(graph["outputs"])}
        timings.append({"order": list(order), **sample})
    warm = timings[1:]
    baseline = statistics.median(row["base"]["elapsed_ms"] for row in warm)
    difference = statistics.median(row["base"]["elapsed_ms"] - row["candidate"]["elapsed_ms"] for row in warm)
    mad = statistics.median(abs(row["base"]["elapsed_ms"] - baseline) for row in warm)
    threshold = max(20, baseline * 0.05, 2 * mad)
    return {"status": "observed", "coverage": "isolated_local_execution", "first_runtime": timings[0],
            "warm_workspace_pairs": warm, "matched_input_hash": request["matched_input_hash"],
            "environment_fingerprint": digest([platform.system(), platform.release(), platform.machine(),
                                               platform.python_implementation(), platform.python_version()]),
            "variants": {key: {name: value for name, value in variant.items() if name != "root"}
                         for key, variant in variants.items()},
            "median_saved_ms": difference, "noise_mad_ms": mad, "improvement_threshold_ms": threshold,
            "observed_improvement": difference > threshold}


if __name__ == "__main__":
    request = read_json(Path(sys.argv[1]))
    try:
        evidence = _run_local_pairs(request)
    except FlowError as error:
        evidence = {"status": "failed", "reason": error.code}
    atomic_json(Path(request["result"]), evidence)
