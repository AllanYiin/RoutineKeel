"""Collection suggestions grounded in a completed installed Graph Run."""

import os

from routinekeel_contracts.collection_shape import fold_ordered_text_steps

from ..graph.collection_policy import admissible_binding
from ..runtime import digest

ACTION = "fold_ordered_collection"
RULE = "GRAPH-09"


def eligible_fold(graph):
    quality = graph["quality_contract"]
    provenance = graph["provenance"]
    if (
        "execution_review" in quality
        or "document_indexes" in quality
        or quality.get("adapter_cases")
        or set(provenance) - {"lineage"}
    ):
        return None
    return fold_ordered_text_steps(graph)


def observed_fold(state):
    if os.environ.get("ROUTINEKEEL_COLLECTION_SUGGESTIONS_DISABLED") == "1":
        return None
    plan = state.get("plan", {})
    graph = plan.get("graph", {})
    if plan.get("format") != 2 or state.get("cancelled") or state.get("pending_tasks"):
        return None
    if not eligible_fold(graph):
        return None
    paths = [node["id"] for node in graph["nodes"]]
    bindings = state.get("bindings", {})
    if (
        set(paths) != set(bindings)
        or any(not admissible_binding(bindings[path]) for path in paths)
        or any(
            state["nodes"][path].get("status") != "succeeded"
            or state["nodes"][path].get("attempt") != 1
            for path in paths
        )
    ):
        return None
    return {
        "action": ACTION,
        "source_sha256": plan["source_hash"],
        "plan_sha256": state["plan_hash"],
        "bindings_sha256": digest(bindings),
        "workflow_version": plan["version"],
        "node_path": paths[0],
        "covered_steps": paths,
        "review_summary": "把相同的逐筆文字處理合成一個可維護步驟，保留順序及各自具名成果。",
    }


def finding(report):
    graph = report.get("graph") or {}
    evidence = graph.get("collection_rewrite_candidate")
    if (
        evidence is None
        or report.get("node_path", evidence["node_path"]) != evidence["node_path"]
    ):
        return []
    return [
        {
            "rule_id": RULE,
            "rule_version": 1,
            "verdict": "warning",
            "scope": "observed_ordered_collection",
            "evidence": evidence,
        }
    ]
