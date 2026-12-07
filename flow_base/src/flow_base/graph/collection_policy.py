"""Admission and local capacity for configured collection execution."""

import os

from routinekeel_contracts.graph import ForEach, Task

from ..runtime import digest


def collection_enabled():
    return os.environ.get("ROUTINEKEEL_COLLECTION_EXECUTION_DISABLED") != "1"


def collection_build_paused(graph):
    return not collection_enabled() and any(node.get("execution") for node in graph["nodes"])


def effective_slots(execution):
    return min(execution["max_in_flight"], os.cpu_count() or 1)


def admissible_binding(binding):
    from .capabilities import BUILTINS

    resources = binding.get("resources") or {}
    return (
        binding.get("provider") == "builtin"
        and binding.get("tool") in BUILTINS
        and binding.get("side_effect") == "none"
        and binding.get("network") is False
        and not binding.get("permissions")
        and resources.get("model_calls") == 0
        and resources.get("cost_micro_usd") == 0
    )


def collection_binding_gaps(graph, bindings):
    for node in graph.nodes:
        if not isinstance(node, ForEach) or node.execution is None:
            continue
        for step in node.body.nodes:
            path = f"{node.id}/{step.id}"
            if (
                isinstance(step, Task)
                and path in bindings
                and not admissible_binding(bindings[path])
            ):
                yield {
                    "node": path,
                    "tool": step.capability,
                    "code": "COLLECTION_UNSAFE_BINDING",
                    "reason": "集合執行需要可驗證的本機純工具；可校閱舊版循序配置。",
                }


def collection_advice(graph, bindings):
    """Suggest a testable alternate plan using only the already resolved bindings."""
    for node in graph["nodes"]:
        if node["kind"] != "foreach":
            continue
        execution = node.get("execution") or {"mode": "foreach", "max_in_flight": 1}
        key = node["id"]
        blockers = []
        if node["on_item_failure"] == "review_required":
            blockers.append({"step": key, "reason": "review_required"})
        verified = {}
        for step in node["body"]["nodes"]:
            path = f"{key}/{step['id']}"
            if step["kind"] == "task":
                binding = bindings.get(path, {})
                if admissible_binding(binding):
                    verified[path] = binding.get("fingerprint") or digest(binding)
                else:
                    blockers.append({"step": path, "reason": "unverified_pure_binding"})
            elif step["kind"] not in {"switch", "join"} or step.get("on_error") == "review_required":
                blockers.append({"step": path, "reason": "nested_iteration_or_review"})
        if execution["mode"] == "accumulate" and execution.get("accumulation") != "integer_sum":
            blockers.append({"step": key, "reason": "depends_on_previous_prefix"})
        if node["max_items"] < 2 or effective_slots({"max_in_flight": 2}) < 2:
            blockers.append({"step": key, "reason": "less_than_two_eligible_slots"})
        if blockers:
            status = "keep_sequential"
        else:
            status = "configured" if execution["max_in_flight"] > 1 else "trial_available"
        case = {
            "node": key, "mode": execution["mode"], "status": status, "blockers": blockers,
            "graph_sha256": digest(graph), "binding_fingerprints": verified,
        }
        if status == "trial_available":
            case["candidate"] = {"graph_contract_version": "2.4", "execution": {**execution, "max_in_flight": 2}}
        case["scope_sha256"] = digest(case)
        yield case
