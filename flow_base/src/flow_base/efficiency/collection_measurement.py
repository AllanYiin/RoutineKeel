"""Measure verified local collection packages with matched workflow runs."""

from copy import deepcopy
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic_ns

from ..blueprints.installer import draft_dir
from ..blueprints.sessions import Assets
from ..blueprints.source import require
from ..blueprints.trial import matches
from ..graph.collection_policy import admissible_binding, collection_advice
from ..runtime import FlowError, atomic_json, digest, read_json
from .collection_parallel import (
    VARIANT_FIELDS,
    _compare,
    assess_parallelism,
    environment_fingerprint,
)
from .paired_trial import _stage


def measure_collection(service, profiles, node, receipt_path):
    from ..core.service import WorkflowService

    source = service.workspace
    folders = {
        name: draft_dir(source, draft) / "builds" / proof["build_id"]
        for name, (draft, proof) in profiles.items()
    }
    baseline, candidate = (
        read_json(folders[name] / "workflow.ir.json") for name in ("base", "candidate")
    )
    original_nodes = deepcopy(baseline["nodes"])
    advice = next(
        (
            row
            for row in collection_advice(
                baseline, profiles["base"][1]["capability_evidence"]
            )
            if row["node"] == node and row["status"] == "trial_available"
        ),
        None,
    )
    require(advice is not None, "此集合不適用本機並行量測。")
    target = next(row for row in original_nodes if row["id"] == node)
    require(target.get("execution") is not None, "原案須具備同一份項目執行契約。")
    target["execution"] = advice["candidate"]["execution"]
    baseline_provenance = {
        name: value
        for name, value in baseline["provenance"].items()
        if name != "design_review"
    }
    require(
        {**baseline, "nodes": original_nodes, "provenance": baseline_provenance}
        == candidate,
        "並行方案只允許改變同一集合的執行槽數。",
    )
    equivalence = profiles["base"][1]["evidence"].get("collection_rewrite", {})
    cases = read_json(folders["base"] / "cases.json")
    require(
        equivalence.get("status") in {"business_cases_passed", "paired_cases_equal"}
        and equivalence["plan_hash"] == profiles["base"][1]["plan_hash"]
        and equivalence["cases_sha256"] == digest(cases),
        "並行比較須沿用已通過的循序驗收範圍。",
    )
    case = next(
        (
            value
            for value in cases
            if not value.get("replies") and not value.get("expected_error")
        ),
        None,
    )
    require(case is not None, "並行比較需封閉的本機案例。")
    scope = {
        "measurement": "workflow_end_to_end",
        "max_in_flight": 2,
        "node": node,
        "workload_sha256": digest(case),
        "environment_sha256": environment_fingerprint(),
        "equivalence_sha256": digest(equivalence),
        "variants": {
            name: {key: proof[key] for key in VARIANT_FIELDS}
            for name, (_, proof) in profiles.items()
        },
    }
    receipt = {
        "scope": scope,
        **{thermal: {"aa": [], "ab": []} for thermal in ("cold", "warm")},
    }
    atomic_json(receipt_path, receipt)

    def arm(root, name):
        _, proof = profiles[name]
        require(
            all(admissible_binding(b) for b in proof["capability_evidence"].values()),
            "只可量測已確認無外部效果的本機純綁定。",
        )
        staged = _stage(
            source,
            root,
            folders[name],
            {
                "install_hash": proof["install_hash"],
                "archive_hash": proof["archive_sha256"],
            },
            case,
        )
        require(staged is not None, "量測目標沒有本機隔離資格。")
        runtime = WorkflowService(root)
        request = root / "measurement.json"
        atomic_json(
            request, {"inputs": case["inputs"], "config": case.get("config", {})}
        )
        launched = runtime.launch_prepare(staged["workflow_id"], offline=True)
        require(
            launched["prepared"]["ok"] and launched["verified"]["ok"],
            "量測工作區備妥失敗。",
        )
        return runtime, request, staged["workflow_id"]

    def observe(prepared):
        runtime, request, workflow = prepared
        start = monotonic_ns()
        try:
            report = runtime.run_workflow_sync(
                {"task": workflow, "source": request, "offline": True}
            )
        except FlowError as error:
            return {"status": "failed", "code": error.code}
        elapsed = (monotonic_ns() - start) / 1_000_000
        result = report.get("blueprint", {})
        outputs = result.get("outputs", {})
        ok = (
            result.get("status") == "complete"
            and set(outputs) == set(case["expected"])
            and matches(outputs, case["expected"], Assets(runtime.workspace.runtime))
        )
        loop = result.get("nodes", {}).get(node, {}).get("loop", {})
        return {
            "run_id": report["run_id"],
            "elapsed_ms": elapsed,
            "status": "complete" if ok else "failed",
            "observed_slots": loop.get("peak_in_flight"),
            "output_sha256": digest(outputs),
            "quality_sha256": digest([result.get("result_status"), ok]),
            "effects": [],
            "permissions": [],
            "use": {
                key: loop.get("spent", {}).get(key)
                for key in ("model_calls", "cost_micro_usd")
            },
        }

    def pair(root, phase, index, warm=None):
        keys = ("base", "candidate") if index % 2 == 0 else ("candidate", "base")
        row = {"order": list(keys)}
        for key in keys:
            profile = "base" if phase == "aa" else key
            ready = warm[key] if warm is not None else arm(root / key, profile)
            row[key] = observe(ready)
        return row

    for phase, count in (("aa", 5), ("ab", 40)):
        if phase == "ab" and any(
            _compare(receipt[thermal]["aa"], [], 2)["reason"] != "comparison_incomplete"
            for thermal in ("cold", "warm")
        ):
            break
        for thermal in ("cold", "warm"):
            root = Path(mkdtemp(prefix="rkcm-", dir=source.root))
            receipt[thermal][f"{phase}_workspace"] = root.name
            warm = None
            if thermal == "warm":
                warm = {
                    key: arm(root / key, "base" if phase == "aa" else key)
                    for key in ("base", "candidate")
                }
                for ready in warm.values():
                    require(
                        observe(ready)["status"] == "complete", "暖機案例未通過。"
                    )
            for index in range(count):
                row = pair(root / str(index), phase, index, warm=warm)
                receipt[thermal][phase].append(row)
                atomic_json(receipt_path, receipt)
    receipt["decision"] = assess_parallelism(receipt, scope)
    atomic_json(receipt_path, receipt)
    return receipt
