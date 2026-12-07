"""Decide whether matched collection trials support preselecting two workers."""

import math
import os
import platform
import statistics
import sys
from pathlib import Path

from .. import __version__
from ..graph.collection_policy import collection_enabled, effective_slots
from ..outputs import reject_links
from ..runtime import FlowError, digest, read_json, sha256

_ORDERS = (["base", "candidate"], ["candidate", "base"])
VARIANT_FIELDS = (
    "draft_id",
    "build_id",
    "plan_hash",
    "archive_sha256",
    "bindings_hash",
)


def environment_fingerprint():
    graph = Path(__file__).resolve().parents[1] / "graph"
    return digest(
        {
            "platform": platform.platform(),
            "python": sys.version,
            "runtime": __version__,
            "cpu_count": os.cpu_count(),
            "scheduler": {
                name: sha256(graph / name)
                for name in ("collection_run.py", "session.py")
            },
        }
    )


def _p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def _valid_samples(rows, minimum):
    if len(rows) < minimum:
        return False
    for index, row in enumerate(rows):
        if row.get("order") != _ORDERS[index % 2]:
            return False
        for name in ("base", "candidate"):
            sample = row.get(name, {})
            elapsed = sample.get("elapsed_ms")
            if (
                type(elapsed) not in (int, float)
                or not math.isfinite(elapsed)
                or elapsed <= 0
                or sample.get("status") != "complete"
            ):
                return False
    return True


def _compare(aa, ab, slots):
    result = {"calibration_pairs": len(aa), "comparison_pairs": len(ab)}
    if not _valid_samples(aa, 5):
        return {**result, "status": "undetermined", "reason": "calibration_incomplete"}
    noise = _p95(
        [abs(row["base"]["elapsed_ms"] - row["candidate"]["elapsed_ms"]) for row in aa]
    )
    calibration_p50 = statistics.median(row["base"]["elapsed_ms"] for row in aa)
    noise_limit = max(20, 0.05 * calibration_p50)
    result.update(noise_p95_ms=noise, noise_limit_ms=noise_limit)
    if noise > noise_limit:
        return {**result, "status": "undetermined", "reason": "calibration_noise"}
    if not _valid_samples(ab, 40):
        return {**result, "status": "undetermined", "reason": "comparison_incomplete"}
    for row in [*aa, *ab]:
        left, right = row["base"], row["candidate"]
        for property_name in (
            "output_sha256",
            "use",
            "effects",
            "permissions",
            "quality_sha256",
        ):
            value = left.get(property_name)
            if value is None or value != right.get(property_name):
                return {**result, "status": "rejected", "reason": property_name}
        if (
            left["effects"]
            or left["permissions"]
            or set(left["use"]) != {"model_calls", "cost_micro_usd"}
            or any(
                type(value) is not int or value != 0 for value in left["use"].values()
            )
        ):
            return {
                **result,
                "status": "rejected",
                "reason": "outside_local_pure_scope",
            }
    if any(
        row["base"].get("observed_slots") != 1
        or row["candidate"].get("observed_slots") != slots
        for row in ab
    ):
        return {**result, "status": "undetermined", "reason": "concurrency_unobserved"}
    base = [row["base"]["elapsed_ms"] for row in ab]
    candidate = [row["candidate"]["elapsed_ms"] for row in ab]
    base_p50, candidate_p50 = statistics.median(base), statistics.median(candidate)
    base_p95, candidate_p95 = _p95(base), _p95(candidate)
    gain = (base_p50 - candidate_p50) / base_p50
    result.update(
        base_p50_ms=base_p50,
        candidate_p50_ms=candidate_p50,
        p50_gain=gain,
        base_p95_ms=base_p95,
        candidate_p95_ms=candidate_p95,
    )
    if gain < 0.15 or candidate_p95 > base_p95 + max(20, 0.05 * base_p95):
        return {**result, "status": "rejected", "reason": "performance_threshold"}
    return {**result, "status": "passed"}


def assess_parallelism(receipt, scope):
    """Only a measured, exact scope with equivalent outputs can preselect parallelism."""
    if receipt.get("scope") != scope or scope.get("max_in_flight") != 2:
        return {"status": "undetermined", "reason": "scope_changed", "preselect": False}
    if not scope.get("equivalence_sha256"):
        return {
            "status": "undetermined",
            "reason": "missing_equivalence",
            "preselect": False,
        }
    if scope.get("measurement") != "workflow_end_to_end":
        return {
            "status": "undetermined",
            "reason": "missing_end_to_end_evidence",
            "preselect": False,
        }
    dimensions = {
        thermal: _compare(
            receipt.get(thermal, {}).get("aa", []),
            receipt.get(thermal, {}).get("ab", []),
            scope["max_in_flight"],
        )
        for thermal in ("cold", "warm")
    }
    statuses = {result["status"] for result in dimensions.values()}
    status = (
        "rejected"
        if "rejected" in statuses
        else ("passed" if statuses == {"passed"} else "undetermined")
    )
    return {"status": status, "preselect": status == "passed", "dimensions": dimensions}


def trial_recommendation(workspace, candidate, equivalence):
    from ..blueprints.installer import checked_candidate, draft_dir
    from ..blueprints.source import require

    if (
        os.environ.get("ROUTINEKEEL_COLLECTION_PARALLEL_ADVICE_DISABLED") == "1"
        or not collection_enabled()
        or effective_slots({"max_in_flight": 2}) < 2
    ):
        return {
            "status": "undetermined",
            "reason": "capacity_unavailable",
            "preselect": False,
        }
    path = (
        draft_dir(workspace, candidate["draft_id"])
        / "builds"
        / candidate["build_id"]
        / "collection-parallel.json"
    )
    try:
        reject_links(path)
        if not path.is_file():
            return {
                "status": "undetermined",
                "reason": "missing_measurements",
                "preselect": False,
            }
        require(path.stat().st_size <= 1_048_576, "並行試做證據超出可讀範圍。")
        receipt = read_json(path)
        scope = receipt["scope"]
        expected = {
            **scope,
            "environment_sha256": environment_fingerprint(),
            "equivalence_sha256": digest(equivalence),
            "variants": {
                **scope["variants"],
                "base": {key: candidate[key] for key in VARIANT_FIELDS},
            },
        }
        assessment = assess_parallelism(receipt, expected)
        if assessment["preselect"]:
            proposal = scope["variants"]["candidate"]
            folder = (
                draft_dir(workspace, proposal["draft_id"])
                / "builds"
                / proposal["build_id"]
            )
            reject_links(folder)
            record = read_json(folder / "verification.json")
            record, *_ = checked_candidate(workspace, folder, record["install_hash"])
            require(
                all(record[key] == proposal[key] for key in VARIANT_FIELDS),
                "並行量測的候選包已變更。",
            )
            assessment["review_candidate"] = proposal
        return {**assessment, "node": scope["node"], "scope_sha256": digest(scope)}
    except (OSError, FlowError, KeyError, ValueError, TypeError, AttributeError):
        return {
            "status": "undetermined",
            "reason": "invalid_measurements",
            "preselect": False,
        }
