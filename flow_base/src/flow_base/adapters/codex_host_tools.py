"""Dispatch a pinned workflow task through an owning Codex host integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from ..blueprints.sessions import Assets, refs
from ..blueprints.source import require
from ..graph.capabilities import live_tool
from ..graph.external import read_submission, record_observation, record_submission
from ..graph.pricing import (
    is_dispatch_profile_digest,
    quote_settled,
    require_current_price,
)
from ..graph.session import checked_value
from ..runtime import FlowError, digest
from .host_dispatch import (
    _reconcile,
    dispatch_remaining,
    pending_dispatch,
    record_expired_dispatch,
)


@dataclass(frozen=True)
class CodexToolObservation:
    """Result of a native Codex tool call or a read-only query of its original job."""

    outcome: str
    receipt_id: str
    outputs: dict | None = None
    usage: dict | None = None
    job_id: str | None = None


class CodexHostTools:
    """The owning host supplies callbacks and an independently observed tool catalog.

    ``invoke`` receives the pinned dispatch. ``poll`` accepts its stored provider
    job ID and may only read that job. Neither is supplied in model tool input.
    """

    def __init__(self, source_id, *, invoke, poll=None, dispatch_profiles=None):
        require(isinstance(source_id, str) and 1 <= len(source_id) <= 200
                and callable(invoke) and (poll is None or callable(poll)), "Codex 宿主工具連線無效。")
        require(dispatch_profiles is None or isinstance(dispatch_profiles, dict) and all(
            isinstance(tool, str) and tool and is_dispatch_profile_digest(profile)
            for tool, profile in dispatch_profiles.items()
        ), "Codex 宿主派送設定指紋無效。")
        self.source_id = source_id
        self.invoke = invoke
        self.poll = poll
        self.dispatch_profiles = dict(dispatch_profiles or {})

    async def dispatch(self, service, session_id, task_id, scope_hash):
        require(isinstance(scope_hash, str) and scope_hash, "請提供原待辦的範圍識別。")
        view, task = pending_dispatch(service, session_id, task_id, scope_hash=scope_hash, accept_claimed=True)
        if task is None:
            return view
        workspace = service.workspace.root
        scope = task["scope"]
        record = live_tool(workspace, scope["tool"], scope["version"])
        require(record.get("host_transport") == scope.get("host_transport") == "codex"
                and record.get("source_id") == scope.get("source_id") == self.source_id
                and record.get("provider_tool") == scope.get("provider_tool") and scope.get("provider_tool"),
                "此待辦須由原本觀測且核准的 Codex 工具連線執行。")
        resources = scope.get("resources") or {}
        require(not scope.get("model_profile") and not resources.get("model_calls", 0),
                "此待辦須使用原模型派送器。")
        paid = bool(scope.get("pricing") or resources.get("cost_micro_usd", 0) or record.get("payment_required"))
        if paid:
            require(scope.get("pricing") and task["kind"] == "external", "付費待辦須有適用的核准與費率。")
            if scope["pricing"].get("dispatch_profile_sha256") != self.dispatch_profiles.get(scope["tool"]):
                raise FlowError(
                    "CODEX_HOST_CONNECTION_REQUIRED",
                    "目前的帳號或派送設定與原核准範圍不符，請沿原設定核對待辦。",
                    tool=scope["tool"],
                )
        contract = digest({key: value for key, value in record.items() if key != "pricing"}) if scope.get("payment_required") else digest(record)

        if task.get("claimed"):
            view = _reconcile(service, session_id, task_id)
            if not any(row["id"] == task_id for row in view.get("pending_tasks", [])):
                return view
            ticket = read_submission(workspace, task["idempotency_key"], scope_hash)
            if ticket is None or self.poll is None:
                return view
            require(ticket["contract"] == contract, "原 Codex 工具契約有變更，請沿用原來源對帳。")
            operation = _native_operation(task)
            try:
                observation = await self.poll(operation, ticket["job_id"])
            except (TimeoutError, ConnectionError):
                return view
            require(isinstance(observation, CodexToolObservation) and observation.job_id == ticket["job_id"],
                    "Codex 查詢回執與原供應商任務不符。")
        else:
            if paid:
                require_current_price(scope)
            claimed = service.blueprint_task(session_id, "claim", {"revision": view["revision"], "task_id": task_id})
            if not (operation := claimed.get("dispatch")):
                return claimed
            require(operation["scope_hash"] == scope_hash and operation["provider_tool"] == scope["provider_tool"]
                    and operation["arguments"] == task["inputs"], "認領回執與本次 Codex 待辦不符。")
            remaining = dispatch_remaining(operation.get("deadline_epoch"))
            if remaining == 0:
                record_expired_dispatch(workspace, operation)
                return _reconcile(service, session_id, task_id)
            try:
                async with asyncio.timeout(remaining):
                    observation = await self.invoke({**operation, **_billing_scope(scope)})
            except (TimeoutError, ConnectionError):
                return _reconcile(service, session_id, task_id)
        _retain_observation(service, operation, task, record, contract, observation, paid=paid)
        return _reconcile(service, session_id, task_id)


def _native_operation(task):
    scope = task["scope"]
    return {"tool": scope["tool"], "provider_tool": scope["provider_tool"], "source_id": scope["source_id"],
            "arguments": task["inputs"], "parameters": scope.get("parameters", {}),
            "scope_hash": task["scope_hash"], "idempotency_key": task["idempotency_key"], **_billing_scope(scope)}


def _billing_scope(scope):
    return {"billing_scope": {"pricing": scope["pricing"], "resources": scope.get("resources", {})}} if scope.get("pricing") else {}


def _retain_observation(service, operation, task, record, contract, observation, *, paid):
    require(isinstance(observation, CodexToolObservation) and isinstance(observation.receipt_id, str)
            and observation.receipt_id.strip(), "Codex 宿主須提供可核對的原工具回執。")
    key, scope_hash = operation["idempotency_key"], operation["scope_hash"]
    workspace = service.workspace.root
    if observation.outcome == "pending":
        record_submission(workspace, key, scope_hash, observation.job_id, contract)
        return
    require(observation.outcome in {"succeeded", "failed", "not_executed"}, "不支援的 Codex 工具回執結果。")
    if paid and observation.outcome != "not_executed":
        try:
            quote_settled(task["scope"], observation.usage or {})
        except FlowError as error:
            if error.code != "PRICING_RECEIPT_REQUIRED":
                raise
            if observation.job_id is not None:
                record_submission(workspace, key, scope_hash, observation.job_id, contract)
            return
    outputs = observation.outputs if observation.outputs is not None else {}
    require(isinstance(outputs, dict) and (outputs.keys() == record["outputs"].keys()
            if observation.outcome == "succeeded" else not outputs), "Codex 工具回執不符合具名輸出。")
    for name, value in outputs.items():
        checked_value(value, record["outputs"][name])
    for token in refs(outputs):
        if token.startswith("asset:"):
            Assets(service.workspace.runtime).resolve(token)
    receipt = digest([record["receipt_id"], key, observation.receipt_id])
    record_observation(workspace, key, scope_hash, receipt, observation.outcome, outputs,
                       usage=observation.usage)
