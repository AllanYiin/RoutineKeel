"""Attribute repeated pure Graph work to its verified execution scope."""

import re
from collections import defaultdict

from ..runtime import digest
from ..usage import number

_ITERATION_PATH = re.compile(r"(.+)\[([0-9]+)\]/")
_STOP_REASONS = {"MAX_ITERATIONS", "RESOURCE_LIMIT", "TIME_LIMIT", "NO_NEW_PROGRESS"}


def iteration_progress(node, record):
    if not node or node.get("kind") != "repeat_until":
        return None
    loop = record.get("loop") or {}
    completed = number(loop.get("index"))
    if not completed:
        return None
    policy = node.get("progress")
    reason = record.get("iteration_stop")
    count = number(loop.get("progress_repetitions")) if policy else None
    if policy is None and set(node["body"]["outputs"]) == {"value"}:
        items = loop.get("items")
        if isinstance(items, list) and len(items) >= completed and all(isinstance(item, dict) for item in items[:completed]):
            seen = {loop.get("inputs_hash")}
            count = 0
            for item in items[:completed]:
                output = item.get("result_hash")
                if output is not None:
                    count = count + 1 if output in seen else 0
                    seen.add(output)
    return {"rounds_completed": completed, "repetitions": count,
            "repetition_limit": policy["max_no_new_rounds"] if policy else None,
            "iteration_limit": node.get("max_iterations"), "stop_reason": reason if reason in _STOP_REASONS else None,
            "stopped_for_no_progress": reason == "NO_NEW_PROGRESS", "condition_met": loop.get("satisfied") is True}


def pure_work(state, prefix, node, record, binding, completion):
    if (not node or node.get("kind") != "task" or node.get("side_effect") != "none" or node.get("permissions")
            or binding.get("provider") != "builtin" or binding.get("tool") not in {"text.copy", "text.upper", "json.identity"}
            or binding.get("network") is not False or binding.get("permissions") or binding.get("side_effect") != "none"
            or completion.get("kind") not in ("local_execution", "local_cache") or record.get("status") != "succeeded"
            or not record.get("inputs_hash") or not record.get("instance_id")
            or not isinstance(record.get("outputs"), dict) or digest(record["outputs"]) != record.get("outputs_hash")):
        return None
    item = _ITERATION_PATH.fullmatch(prefix)
    scope = {"loop_path": item[1], "iteration": int(item[2]), "parent_session": state["owner_session"]} if item else {}
    return {"work_fingerprint": digest([binding, record["inputs_hash"], node["outputs"]]),
            "result_fingerprint": record["outputs_hash"], "instance_fingerprint": digest(record["instance_id"]),
            "executed": completion["kind"] == "local_execution", **scope}


def _work_groups(groups):
    result = []
    for items in groups:
        if len(items) < 2:
            continue
        executed = {item["pure_work"]["instance_fingerprint"] for item in items if item["pure_work"]["executed"]}
        reused = sum(not item["pure_work"]["executed"] and item["cache_evidence"] in executed for item in items)
        result.append({"work_fingerprint": items[0]["pure_work"]["work_fingerprint"],
                       "nodes": [item["node_path"] for item in items], "actual_executions": len(executed),
                       "verified_reuses": reused, "unverified_reuses": len(items) - len(executed) - reused})
    return result


def graph_work_findings(report):
    graph = report.get("graph") or {}
    progress = []
    by_iteration, by_session = defaultdict(list), defaultdict(list)
    for node in graph.get("nodes", []):
        if observed := node.get("iteration_progress"):
            progress.append({"node_path": node["node_path"], **observed})
        if work := node.get("pure_work"):
            fingerprint = work["work_fingerprint"], work["result_fingerprint"]
            by_session[node["graph_session_id"], *fingerprint].append(node)
            if "loop_path" in work:
                by_iteration[work["parent_session"], work["loop_path"], node["graph_node_id"], *fingerprint].append(node)
    unbounded = any(row["repetitions"] and not row["repetition_limit"] and not row["condition_met"] for row in progress)
    stopped = any(row["stopped_for_no_progress"] and row["repetition_limit"] and not row["condition_met"]
                  for row in progress)
    iterations = [items for items in by_iteration.values() if len({item["pure_work"]["iteration"] for item in items}) > 1]
    return [
        _finding("GRAPH-02", "repeat_progress", "warning" if unbounded else "pass" if stopped else "needs_evidence",
                 {"iterations": progress}),
        _repetition_finding("GRAPH-03", "pure_work_across_iterations", _work_groups(iterations)),
        _repetition_finding("GRAPH-04", "pure_work_within_graph", _work_groups(by_session.values())),
    ]


def _repetition_finding(rule, scope, groups):
    repeated = any(group["actual_executions"] > 1 for group in groups)
    verified = bool(groups) and all(group["verified_reuses"] and not group["unverified_reuses"] for group in groups)
    return _finding(rule, scope, "warning" if repeated else "pass" if verified else "needs_evidence", {"groups": groups})


def _finding(rule, scope, verdict, evidence):
    return {"rule_id": rule, "rule_version": 1, "scope": scope, "verdict": verdict, "evidence": evidence}
