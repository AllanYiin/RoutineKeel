"""Operator-side execution of one authorized Graph task over configured MCP."""

import asyncio
import json
import os
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from time import time

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError
from referencing import Registry

from ..blueprints.source import check_schema, require
from ..graph.capabilities import _host_path, live_tool
from ..graph.external import read_submission, record_observation, record_submission
from ..graph.pricing import require_current_price
from ..graph.session import checked_value
from ..runtime import FlowError, digest
from .host_inventory import observe_source, read_source_configuration


def _validator(schema):
    require(isinstance(schema, dict), "工具須提供可驗證的結構化合約。")
    check_schema(schema)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise FlowError("INVALID_CONFIGURATION", "工具的結構化合約無效。") from exc
    return Draft202012Validator(schema, registry=Registry(), format_checker=FormatChecker())


def _reconcile(service, session_id, task_id):
    view = service.blueprint_task(session_id, "status")
    if any(task["id"] == task_id and task.get("claimed") for task in view.get("pending_tasks", [])):
        return service.blueprint_task(session_id, "reconcile", {"revision": view["revision"], "task_id": task_id})
    return view


def dispatch_remaining(deadline):
    return max(0, deadline - time()) if deadline is not None else None


def record_expired_dispatch(workspace, dispatch):
    key = dispatch["idempotency_key"]
    record_observation(workspace, key, dispatch["scope_hash"], digest([key, "deadline_before_send"]),
                       "not_executed", {})


def pending_dispatch(service, session_id, task_id, *, scope_hash=None, accept_claimed=False):
    view = service.blueprint_task(session_id, "status")
    task = next((item for item in view.get("pending_tasks", []) if item["id"] == task_id), None)
    if task is None and view["status"] in {"complete", "failed", "cancelled"}:
        return view, None
    require(task is not None and task["kind"] in {"host", "external"}, "請指定已可領取的宿主工具待辦。")
    if scope_hash is not None:
        require(task["scope_hash"] == scope_hash, "批次待辦範圍已變更，請重新預覽。")
    if task.get("claimed") and not accept_claimed:
        return _reconcile(service, session_id, task_id), None
    return view, task


async def dispatch_host(service, session_id, task_id, *, on_delta=None):
    view, task = pending_dispatch(service, session_id, task_id, accept_claimed=True)
    if task is None:
        return view
    if task["scope"].get("host_transport") == "codex":
        raise FlowError("CAPABILITY_UNAVAILABLE", "原工作須從擁有這個工具連線的 Codex 宿主接續。",
                        reason="CODEX_HOST_CONNECTION_REQUIRED", next_action="dispatch_codex_task")
    if task["scope"].get("model_profile"):
        if task.get("claimed"):
            return _reconcile(service, session_id, task_id)
        from .host_model import dispatch_model

        return await asyncio.to_thread(dispatch_model, service, session_id, view, task, on_delta=on_delta)
    return await dispatch_mcp(service, session_id, task_id)


async def dispatch_mcp(service, session_id, task_id, *, connection=None, scope_hash=None, catalog=None):
    """Claim once, store the actual provider response, then reconcile the same operation."""
    workspace = service.workspace.root
    view, task = pending_dispatch(service, session_id, task_id, scope_hash=scope_hash, accept_claimed=True)
    if task is None:
        return view
    if task.get("claimed"):
        return await _resume_submission(service, session_id, task, connection=connection, catalog=catalog)

    scope = task["scope"]
    resources = scope.get("resources") or {}
    require(not resources.get("model_calls", 0), "模型工具需要具實際用量回執的宿主執行器。")
    record = live_tool(workspace, scope["tool"], scope["version"], offline=connection is not None, catalog=catalog)
    paid = bool(scope.get("pricing") or resources.get("cost_micro_usd", 0) or record.get("payment_required"))
    billing = None
    if paid:
        require(scope.get("pricing") and task["kind"] == "external",
                "付費 MCP 工具需要已核准的費率和具範圍待辦。")
        require_current_price(scope)
        billing = _paid_receipt_fields(record, scope["pricing"]["currency"])
    dispatched = False
    claim_error = None
    try:
        async with _mcp_call(
            workspace, scope, record, task["inputs"], scope.get("parameters", {}), connection=connection,
            billing=billing,
        ) as send:
            try:
                claimed = service.blueprint_task(session_id, "claim", {"revision": view["revision"], "task_id": task_id})
            except FlowError as error:
                # Surface the admission error after the transport's task group has closed.
                claim_error = error
            else:
                dispatch = claimed.get("dispatch")
                if dispatch is None:
                    return claimed
                dispatched = True
                require(
                    dispatch["scope_hash"] == task["scope_hash"]
                    and dispatch["provider_tool"] == scope["provider_tool"]
                    and dispatch["arguments"] == task["inputs"]
                    and dispatch.get("parameters", {}) == scope.get("parameters", {}),
                    "MCP 領取回覆與目前範圍不符。",
                )
                remaining = dispatch_remaining(dispatch.get("deadline_epoch"))
                if remaining == 0:
                    record_expired_dispatch(workspace, dispatch)
                else:
                    async with asyncio.timeout(remaining):
                        result = await send(dispatch["idempotency_key"], dispatch["scope_hash"])
                    if result is not None:
                        _record_result(workspace, dispatch, result)
    except FlowError as error:
        if error.details.get("reason") == "HOST_TOOL_CONTRACT_CHANGED":
            error.details.setdefault("session_id", session_id)
        raise
    except Exception as exc:
        if claim_error is not None:
            raise claim_error from exc
        if not dispatched:
            raise FlowError("CAPABILITY_UNAVAILABLE", "MCP 連線中斷，尚未領取原操作。") from exc
    if claim_error is not None:
        raise claim_error
    view = _reconcile(service, session_id, task_id)
    if billing is not None and record.get("async_result") and view.get("code") == "RECONCILE_REQUIRED":
        if read_submission(workspace, task["idempotency_key"], task["scope_hash"]):
            return {**view, "next_action": "poll_original_submission"}
    return view


def _record_result(workspace, task, result):
    record_observation(
        workspace, task["idempotency_key"], task["scope_hash"], result.receipt, result.outcome, result.outputs,
        usage=result.usage, efficiency_usage={"provider": result.children} if result.children is not None else None,
    )


async def _resume_submission(service, session_id, task, *, connection, catalog):
    workspace = service.workspace.root
    view = _reconcile(service, session_id, task["id"])
    if not any(row["id"] == task["id"] for row in view.get("pending_tasks", [])):
        return view
    scope = task["scope"]
    if not scope.get("pricing"):
        return view
    ticket = read_submission(workspace, task["idempotency_key"], task["scope_hash"])
    if ticket is None:
        return view
    record = live_tool(workspace, scope["tool"], scope["version"], catalog=catalog)
    billing = _paid_receipt_fields(record, scope["pricing"]["currency"])
    async with _mcp_call(workspace, scope, record, task["inputs"], scope.get("parameters", {}),
                         connection=connection, billing=billing) as send:
        result = await send(task["idempotency_key"], task["scope_hash"], ticket=ticket)
    if result is None:
        return {**view, "next_action": "poll_original_submission"}
    _record_result(workspace, task, result)
    return _reconcile(service, session_id, task["id"])


@dataclass(frozen=True)
class ConfiguredMCPSource:
    path: Path
    document: dict
    source_id: str

    @property
    def entry(self):
        return self.document["sources"][self.source_id]


@dataclass(frozen=True)
class MCPConnection:
    source: ConfiguredMCPSource
    client: object


@dataclass(frozen=True)
class MCPResult:
    outcome: str
    outputs: dict
    receipt: str
    children: object
    usage: dict | None = None


def _result_path(value):
    parts = value if isinstance(value, list) else [value]
    require(1 <= len(parts) <= 12 and all(
        (isinstance(part, str) and 1 <= len(part) <= 200) or (type(part) is int and 0 <= part < 100_000)
        for part in parts
    ), "MCP 回執欄位須為具名鍵或由具名鍵與陣列位置組成的路徑。")
    return tuple(parts)


def _result_field(value, path):
    for part in path:
        if isinstance(value, dict) and isinstance(part, str) and part in value:
            value = value[part]
        elif isinstance(value, list) and type(part) is int and part < len(value):
            value = value[part]
        else:
            raise KeyError(part)
    return value


def _tool_result_data(result, result_format):
    if result.structured_content is not None or result_format != "json_text":
        return result.structured_content
    if len(result.content) != 1 or result.content[0].type != "text":
        return None
    body = result.content[0].text
    if len(body) > 2 * 1024**2:
        return None
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        return None


def _result_format(record):
    value = record.get("result_format", "structured")
    require(value in ("structured", "json_text"), "未知的宿主 MCP 結果格式。")
    return value


def _paid_receipt_fields(record, currency):
    mapping = record.get("billing_result")
    require(isinstance(mapping, dict) and set(mapping) == {"receipt_id", "billing_microunits", "currency"},
            "付費 MCP 來源須設定單筆供應商回執與實際用量欄位。")
    paths = {name: _result_path(value) for name, value in mapping.items()}
    require(len(set(paths.values())) == len(paths), "付費 MCP 回執與用量須使用不同欄位。")
    return paths, currency


def _paid_result(billing, structured):
    if not isinstance(structured, dict):
        return None
    mapping, currency = billing
    try:
        receipt_id = _result_field(structured, mapping["receipt_id"])
        amount = _result_field(structured, mapping["billing_microunits"])
        reported_currency = _result_field(structured, mapping["currency"])
    except KeyError:
        return None
    if (reported_currency != currency or not isinstance(receipt_id, str)
            or not 1 <= len(receipt_id.strip()) <= 512 or type(amount) is not int or amount < 0):
        return None
    return receipt_id, {
        "model_calls": 0, "cost_micro_usd": amount if currency == "USD" else 0, "billing_microunits": amount,
    }


def _async_result_fields(record):
    descriptor = record.get("async_result")
    if descriptor is None:
        return None
    require(isinstance(descriptor, dict) and set(descriptor) == {
        "job_id", "status_tool", "status_argument", "status_field", "succeeded", "failed",
    }, "非同步 MCP 來源須設定任務識別、狀態工具及終止狀態。")
    require(all(isinstance(descriptor[key], str) and 1 <= len(descriptor[key]) <= 200
                for key in ("status_tool", "status_argument")),
            "非同步 MCP 狀態欄位無效。")
    require(all(type(descriptor[key]) in {int, str} for key in ("succeeded", "failed"))
            and descriptor["succeeded"] != descriptor["failed"], "非同步 MCP 終止狀態無效。")
    return {**descriptor, "job_id": _result_path(descriptor["job_id"]),
            "status_field": _result_path(descriptor["status_field"])}


def configured_mcp_source(workspace, source_id):
    configuration = _host_path(workspace, os.environ.get("ROUTINEKEEL_HOST_SOURCES"))
    require(configuration is not None and source_id, "此待辦須來自已配置且固定來源的宿主 MCP 工具。")
    try:
        config = read_source_configuration(configuration)
        config["sources"][source_id]
    except (OSError, TypeError, ValueError, KeyError) as exc:
        raise FlowError("CAPABILITY_UNAVAILABLE", "無法開啟已配置的 MCP 來源。") from exc
    return ConfiguredMCPSource(configuration, config, source_id)


@asynccontextmanager
async def open_mcp_connection(source):
    from .host_inventory import source_client

    try:
        async with source_client(source.entry, source.path.parent, read_timeout_seconds=25) as client:
            yield MCPConnection(source, client)
    except ImportError as exc:
        raise FlowError("CAPABILITY_UNAVAILABLE", "無法開啟已配置的 MCP 來源。") from exc


def changed_mcp_contract():
    return FlowError(
        "CAPABILITY_UNAVAILABLE", "MCP 工具的設定、版本或合約已改變，請先重驗綁定。",
        reason="HOST_TOOL_CONTRACT_CHANGED", next_action="review_rebinding",
    )


@asynccontextmanager
async def _mcp_call(workspace, binding, record, arguments, parameters, *, connection=None, billing=None):
    source_id, provider_tool = binding.get("source_id"), binding.get("provider_tool")
    require(provider_tool and record.get("source_id") == source_id and record.get("provider_tool") == provider_tool,
            "此待辦須來自已配置且固定來源的宿主 MCP 工具。")
    source = configured_mcp_source(workspace, source_id)
    if connection is not None and connection.source != source:
        raise changed_mcp_contract()
    if parameters:
        require("parameters" not in arguments, "工具輸入與保留的 parameters 欄位重疊。")
        arguments = {**arguments, "parameters": parameters}
    require(_validator(record.get("input_schema")).is_valid(arguments), "派送資料與 MCP 輸入合約不符。")
    output_validator = _validator(record.get("output_schema") or record.get("result_schema"))
    output_format = _result_format(record)
    async_result = _async_result_fields(record) if billing is not None else None
    ports = record["outputs"]
    downloads = {}
    if "asset_downloads" in record:
        from .host_mcp_assets import asset_downloads

        downloads = asset_downloads(record, ports)
    mapping = record.get("output_mapping", {name: name for name in ports})
    require(isinstance(mapping, dict) and mapping.keys() == ports.keys(), "MCP 工具的具名輸出映射無效。")
    mapping = {name: _result_path(value) for name, value in mapping.items()}
    transport = nullcontext(connection) if connection is not None else open_mcp_connection(source)
    async with asyncio.timeout(40), transport as active:
        client = active.client
        live = await observe_source(client, source_id, source.entry)
        observed = live["tools"].get(binding["tool"], {})
        contract = {key: value for key, value in record.items() if key != "portable_qualification"}
        current = {key: value for key, value in observed.items() if key != "portable_qualification"}
        unchanged = current == contract and source.document == read_source_configuration(source.path)
        poll = poll_input = poll_output = poll_format = submission_contract = None
        if unchanged and async_result is not None:
            poll = next((row for row in live["tools"].values()
                         if row["provider_tool"] == async_result["status_tool"]), None)
            require(poll and poll.get("allowed") is True and poll.get("side_effect") == "none"
                    and not poll.get("permissions") and not poll.get("payment_required") and not poll.get("pricing")
                    and not any((poll.get("resources") or {}).get(key) for key in ("model_calls", "cost_micro_usd")),
                    "非同步 MCP 狀態工具必須是同來源已授權的唯讀工具。")
            poll_input = _validator(poll.get("input_schema"))
            poll_output = _validator(poll.get("output_schema") or poll.get("result_schema"))
            poll_format = _result_format(poll)
            submission_contract = digest([contract, poll])

        async def send(operation_key, scope_hash=None, *, ticket=None):
            # A single session-level call also avoids the SDK's automatic retries.
            tool, inputs, validator, result_format = provider_tool, arguments, output_validator, output_format
            if ticket is not None:
                require(async_result and ticket["contract"] == submission_contract,
                        "原供應商任務的狀態工具或契約已變更，請沿原來源查證。")
                tool = poll["provider_tool"]
                inputs = {async_result["status_argument"]: ticket["job_id"]}
                require(poll_input.is_valid(inputs), "原任務識別碼與狀態工具輸入契約不符。")
                validator, result_format = poll_output, poll_format
            result = await client.session.call_tool(
                tool, inputs, read_timeout_seconds=25,
                meta={"routinekeel/idempotencyKey": operation_key},
            )
            outputs, outcome = {}, "failed"
            structured = _tool_result_data(result, result_format)
            valid = isinstance(structured, dict) and validator.is_valid(structured)
            if async_result is not None:
                if not valid or result.is_error:
                    return None
                try:
                    job_id = _result_field(structured, async_result["job_id"])
                    status = _result_field(structured, async_result["status_field"]) if ticket is not None else None
                except KeyError:
                    return None
                if ticket is None:
                    record_submission(workspace, operation_key, scope_hash, job_id, submission_contract)
                    return None
                if job_id != ticket["job_id"] or status not in (async_result["succeeded"], async_result["failed"]):
                    return None
            observed = _paid_result(billing, structured) if billing is not None and valid else None
            if billing is not None and observed is None:
                return None
            if not result.is_error and valid and (async_result is None or status == async_result["succeeded"]):
                try:
                    values = {name: _result_field(structured, path) for name, path in mapping.items()}
                    if downloads:
                        from .host_mcp_assets import materialize_media

                        values = await materialize_media(workspace, values, ports, downloads)
                    outputs = {name: checked_value(value, ports[name]) for name, value in values.items()}
                    outcome = "succeeded"
                except FlowError as error:
                    if error.code == "HOST_MEDIA_PENDING":
                        return None
                except KeyError:
                    pass
            from ..efficiency import collection_enabled
            from ..efficiency.children import provider_children

            children = provider_children(result.meta, operation_key) if collection_enabled() else None
            identity = [record["receipt_id"], operation_key, result.model_dump(mode="json")]
            if observed is None:
                return MCPResult(outcome, outputs, digest(identity), children)
            provider_receipt, usage = observed
            receipt = digest([record["receipt_id"], operation_key, provider_receipt, usage, outcome, outputs])
            return MCPResult(outcome, outputs, receipt, children, usage)

        if unchanged:
            yield send
    if not unchanged:
        # Raise after the SDK task group closes so its ExceptionGroup cannot hide the cause.
        raise changed_mcp_contract()


async def invoke_model_tool_mcp(workspace, target, arguments, operation_key, *, deadline=None):
    """Send once within an already reserved, read-only ToolCalling operation."""
    from routinekeel_contracts.graph import Task

    from ..graph.capabilities import resolve_task

    binding = target["binding"]
    node = Task.model_validate(target["node"]).model_copy(update={
        "capability": binding["tool"], "capability_version": binding["version"],
    })
    record = live_tool(workspace, binding["tool"], binding["version"], offline=True)
    current = resolve_task(node, workspace, offline=True, catalog={binding["tool"]: record})
    resources = current.get("resources") or {}
    require(current["fingerprint"] == binding["fingerprint"] and current["side_effect"] == "none"
            and not current["permissions"] and not resources.get("model_calls") and not resources.get("cost_micro_usd"),
            "模型工具的 MCP 綁定或授權已變更，請先重驗。")
    attempted = False
    observed = None
    try:
        async with asyncio.timeout(dispatch_remaining(deadline)):
            async with _mcp_call(workspace, binding, record, arguments, node.parameters) as send:
                if dispatch_remaining(deadline) == 0:
                    raise FlowError("PROCESS_TIMEOUT", "迭代期限已到，停止工具派送")
                attempted = True
                observed = await send(operation_key)
    except Exception as exc:
        if observed is None:
            raise FlowError(
                "TOOL_RESULT_UNKNOWN" if attempted else "CAPABILITY_UNAVAILABLE",
                "模型工具的 MCP 執行結果不明，須查原回執。" if attempted else "模型工具的 MCP 來源驗證失敗。",
            ) from exc
    return observed.outcome, observed.outputs, observed.receipt, observed.children
