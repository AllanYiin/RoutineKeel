"""Compare actual Windows runs of a verified draft and its two-slot variant."""

import argparse
import sys
from copy import deepcopy
from pathlib import Path

from flow_base.blueprints import installer
from flow_base.blueprints.source import inspect_blueprint, require
from flow_base.core.service import WorkflowService
from flow_base.efficiency.collection_measurement import measure_collection
from flow_base.efficiency.repair import _draft
from flow_base.runtime import atomic_json, read_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--draft", required=True)
    parser.add_argument("--build", required=True)
    parser.add_argument("--node", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Run this comparison on native Windows.")
    service = WorkflowService(args.workspace.absolute())
    workspace = service.workspace
    folder = installer.draft_dir(workspace, args.draft)
    original = installer.read_archive(folder / "source.zip")
    source, _ = inspect_blueprint(original)
    baseline = folder / "builds" / args.build
    proof = read_json(baseline / "verification.json")
    require(
        proof["draft_id"] == args.draft
        and proof["build_id"] == args.build
        and proof["evidence"]["collection_rewrite"]["status"]
        in {
            "business_cases_passed",
            "paired_cases_equal",
        },
        "循序版必須已有同案驗收證據。",
    )
    graph = deepcopy(source["graph"])
    # This derivative is used only inside the isolated comparison below.
    # Its new graph does not inherit the original confirmed graph receipt.
    graph["provenance"].pop("design_review", None)
    node = next(node for node in graph["nodes"] if node["id"] == args.node)
    require(
        node["kind"] == "foreach" and node["execution"]["max_in_flight"] == 1,
        "請使用有明確項目契約的循序集合。",
    )
    node["execution"]["max_in_flight"] = 2
    data, candidate = _draft(graph, original)
    installer.recover_embedded_draft(workspace, data, candidate)
    resolution = service.resolve_blueprint_capabilities(candidate, offline=True)
    require(resolution["status"] == "ready", "並行量測的候選綁定尚未備妥。")
    candidate_proof = installer.verify(
        workspace,
        candidate,
        {"capability_fingerprint": resolution["fingerprint"]},
        read_json(baseline / "cases.json"),
        offline=True,
    )
    measured = measure_collection(
        service,
        {
            "base": (args.draft, proof),
            "candidate": (candidate, candidate_proof),
        },
        args.node,
        args.output.resolve(),
    )
    atomic_json(baseline / "collection-parallel.json", measured)
    print(measured["decision"])


if __name__ == "__main__":
    main()
