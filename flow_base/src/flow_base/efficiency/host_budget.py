"""Attach the common dispatch ledger to a Graph claim and its scoped receipt."""

from ..usage import number
from .budget import DispatchBudget, configured_limits


def prepare_host_claim(runtime, root_run_id, task):
    scope = task["scope"]
    limits = configured_limits(runtime, run_id=root_run_id, node=[scope["session_id"], scope["node_id"]])
    if not limits:
        return None, None, None
    resources = scope.get("resources") or {}
    calls = number(resources.get("model_calls"))
    profile = scope.get("model_profile") or {}
    tool_mode = profile.get("tool_mode") or {}
    external_tools = bool(tool_mode) and _has_opaque_tool(scope)
    if profile:
        tool_limit = number(tool_mode.get("max_tool_calls")) if external_tools else 0
        requests = calls + tool_limit if calls is not None and tool_limit is not None else None
    else:
        requests = 1 + (calls or 0)
    upper = {
        "requests": requests,
        "tokens": number(resources.get("tokens")),
        "micro_usd": None if external_tools else number(resources.get("cost_micro_usd")),
    }
    budget = DispatchBudget(runtime)
    return budget, limits, budget.reserve(task["idempotency_key"], limits, upper)


def reconcile_host_claim(runtime, task, receipt):
    budget = DispatchBudget(runtime)
    key = task["idempotency_key"]
    if receipt is None:
        if budget.state(key) == "reserved":
            # The Graph claim is durable, but its owner never received permission to send.
            budget.release_unsent(key, "durable claim without transport send marker")
            return "not_executed"
        budget.require_reconciliation(key)
        return None

    reference = receipt["provider_receipt"]
    if receipt["outcome"] == "not_executed":
        budget.release_unsent(key, reference, reconciled=True)
        return "not_executed"
    scope = task["scope"]
    resources = scope.get("resources") or {}
    usage = receipt.get("usage") or {}
    reported_calls = number(usage.get("model_calls"))
    profile = scope.get("model_profile") or {}
    tool_mode = profile.get("tool_mode")
    if profile:
        child_calls = None if tool_mode and _has_opaque_tool(scope) else 0
        requests = reported_calls + child_calls if reported_calls is not None and child_calls is not None else None
    else:
        requests = 1 + (reported_calls or 0) if reported_calls is not None or not resources.get("model_calls") else None
    prompt, completion = number(usage.get("prompt_tokens")), number(usage.get("completion_tokens"))
    actual = {
        "requests": requests,
        "tokens": prompt + completion if prompt is not None and completion is not None else None,
        "micro_usd": number(usage.get("cost_micro_usd")),
    }
    budget.settle(key, reference, actual)
    return receipt["outcome"]


def _has_opaque_tool(scope):
    registry = scope.get("tool_registry")
    return not registry or any(entry["binding"].get("provider") != "builtin" for entry in registry.values())
