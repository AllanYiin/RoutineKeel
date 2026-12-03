"""Opt-in reuse of one local MCP connection for a fixed set of Graph host tasks."""

import asyncio
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from ..graph.capabilities import live_tool, read_host_inventory
from ..graph.external import read_observation
from ..runtime import FlowError, digest
from ..workflow_sources import checked_package_path
from .host_dispatch import (
    ConfiguredMCPSource,
    changed_mcp_contract,
    configured_mcp_source,
    dispatch_mcp,
    open_mcp_connection,
)

MAX_TASKS = 16
MAX_INPUT_BYTES = 16 * 1024
DEADLINE_SECONDS = 120
TASK_ID = re.compile(r"[0-9a-f]{64}")


def _checked_task_ids(value):
    if (
        not isinstance(value, list)
        or not 2 <= len(value) <= MAX_TASKS
        or any(
            not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id)
            for task_id in value
        )
        or len(set(value)) != len(value)
    ):
        raise FlowError(
            "INVALID_CONFIGURATION", "批次需要 2 到 16 個不重複的有效待辦識別。"
        )
    return value


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def read_batch_tasks(path):
    path = checked_package_path(path)
    if not path.is_file():
        raise FlowError("INVALID_CONFIGURATION", "批次清單必須是本機的一般檔案。")
    try:
        with path.open("rb") as file:
            body = file.read(MAX_INPUT_BYTES + 1)
        if len(body) > MAX_INPUT_BYTES:
            raise ValueError("batch file exceeds its bound")
        request = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_keys)
        if (
            not isinstance(request, dict)
            or request.keys() != {"schema_version", "task_ids"}
            or type(request["schema_version"]) is not int
            or request["schema_version"] != 1
        ):
            raise ValueError("unexpected batch envelope")
    except (OSError, ValueError, RecursionError) as exc:
        raise FlowError(
            "INVALID_CONFIGURATION", "批次清單須為 16 KiB 以內的第 1 版 UTF-8 JSON。"
        ) from exc
    return _checked_task_ids(request["task_ids"])


@dataclass(frozen=True)
class BatchPlan:
    source: ConfiguredMCPSource
    tasks: tuple
    receipt_ids: tuple
    scope_hash: str


def _local_principal():
    try:
        return os.getuid() if hasattr(os, "getuid") else os.getlogin()
    except OSError as exc:
        raise FlowError("PERMISSION_DENIED", "無法確認本機宿主身分。") from exc


def _batch_catalog(workspace, source):
    inventory = read_host_inventory(workspace, refresh=False, local_files_only=True)
    if not inventory:
        raise FlowError("CAPABILITY_UNAVAILABLE", "請先透過既有宿主入口取得工具清冊。")
    if inventory.get("source_config_hash") != digest(source.document):
        raise changed_mcp_contract()
    return inventory["tools"]


def _validate_batch_tool(workspace, task, source, catalog):
    scope = task["scope"]
    if task["kind"] != "host" or scope.get("model_profile") or scope.get("permissions"):
        raise FlowError("PERMISSION_DENIED", "批次只允許無額外權限的本機宿主待辦。")
    resources = scope.get("resources") or {}
    if resources.get("model_calls") or resources.get("cost_micro_usd"):
        raise FlowError("PERMISSION_DENIED", "批次只允許零費用且不呼叫模型的工具。")
    record = live_tool(
        workspace, scope["tool"], scope["version"], offline=True, catalog=catalog
    )
    grant = source.entry["grants"].get(scope.get("provider_tool"), {})
    if (
        grant.get("batch_reuse") is not True
        or record.get("network") is not False
        or record.get("side_effect") != "none"
        or record.get("permissions")
        or record.get("source_id") != source.source_id
        or record.get("provider_tool") != scope.get("provider_tool")
    ):
        raise FlowError(
            "PERMISSION_DENIED", "工具須在受信來源中明示允許本機無副作用批次。"
        )
    return record


def _preview_plan(service, session_id, task_ids):
    view = service.blueprint_task(session_id, "status")
    if view.get("session_id") != session_id or view.get("code") == "REBIND_REQUIRED":
        raise FlowError(
            "REBIND_REQUIRED", "原工作的綁定須先重驗。", next_action="review_rebinding"
        )
    waiting = {task["id"]: task for task in view.get("pending_tasks", ())}
    tasks = tuple(waiting.get(task_id) for task_id in task_ids)
    if any(
        task is None or task.get("claimed") or task["kind"] != "host" for task in tasks
    ):
        raise FlowError(
            "INVALID_CONFIGURATION", "所有批次待辦必須屬原工作、已就緒且尚未領取。"
        )
    source_ids = {task["scope"].get("source_id") for task in tasks}
    if len(source_ids) != 1 or None in source_ids:
        raise FlowError(
            "INVALID_CONFIGURATION", "同一批次必須使用同一個本機 MCP 來源。"
        )
    workspace = service.workspace.root
    source = configured_mcp_source(workspace, source_ids.pop())
    if Path(source.entry["command"]).anchor.startswith(("//", "\\\\")):
        raise FlowError("PERMISSION_DENIED", "批次需要本機 MCP 執行檔。")
    catalog = _batch_catalog(workspace, source)
    authority = tuple(
        _validate_batch_tool(workspace, task, source, catalog)["receipt_id"]
        for task in tasks
    )
    scope_hash = digest(
        {
            "workspace": str(workspace.resolve()),
            "principal": _local_principal(),
            "session_id": session_id,
            "workflow": [view["workflow_id"], view["version"]],
            "source": [
                source.source_id,
                str(source.path.resolve()),
                digest(source.document),
            ],
            "tasks": [
                [task["id"], task["scope_hash"], receipt]
                for task, receipt in zip(tasks, authority, strict=True)
            ],
        }
    )
    return BatchPlan(source, tasks, authority, scope_hash)


def _report(session_id, task_ids):
    return {
        "schema_version": 1,
        "session_id": session_id,
        "batch_status": "blocked",
        "scope_sha256": None,
        "blocker": None,
        "next_action": None,
        "ordered_items": [
            {"task_id": value, "status": "not_sent", "sent": False}
            for value in task_ids
        ],
    }


def _blocker(error):
    return {"code": error.details.get("reason", error.code), "message": str(error)}


def _item_outcome(workspace, task, view, *, prior=False):
    active = next(
        (item for item in view.get("pending_tasks", ()) if item["id"] == task["id"]),
        None,
    )
    receipt = read_observation(workspace, task["idempotency_key"], task["scope_hash"])
    if active and active.get("claimed"):
        return {
            "status": "reconcile_required",
            "sent": None,
            "code": "RECONCILE_REQUIRED",
        }
    if receipt:
        node = view.get("nodes", {}).get(task["step"], {})
        succeeded = (
            receipt["outcome"] == "succeeded" and node.get("status") == "succeeded"
        )
        item = {
            "status": ("already_settled" if prior else "completed")
            if succeeded
            else "blocked",
            "sent": not prior and receipt["outcome"] != "not_executed",
            "receipt_ref": receipt["provider_receipt"],
        }
        if run_id := view.get("run_id"):
            item["run_id"] = run_id
        if not succeeded:
            item["code"] = node.get("error", "EXTERNAL_FAILED")
        return item
    return {
        "status": "blocked",
        "sent": False,
        "code": view.get("code", "INVALID_CONFIGURATION"),
    }


async def _dispatch_item(service, session_id, task, receipt_id, connection):
    workspace = service.workspace.root
    view = service.blueprint_task(session_id, "status")
    active = next(
        (item for item in view.get("pending_tasks", ()) if item["id"] == task["id"]),
        None,
    )
    if active is None:
        return _item_outcome(workspace, task, view, prior=True)
    if active["scope_hash"] != task["scope_hash"]:
        raise changed_mcp_contract()
    if view.get("code") == "REBIND_REQUIRED":
        raise FlowError(
            "REBIND_REQUIRED", "原工作的綁定須先重驗。", next_action="review_rebinding"
        )
    if (
        configured_mcp_source(workspace, connection.source.source_id)
        != connection.source
    ):
        raise changed_mcp_contract()
    catalog = _batch_catalog(workspace, connection.source)
    if (
        _validate_batch_tool(workspace, active, connection.source, catalog)[
            "receipt_id"
        ]
        != receipt_id
    ):
        raise changed_mcp_contract()
    result = await dispatch_mcp(
        service,
        session_id,
        task["id"],
        connection=connection,
        scope_hash=task["scope_hash"],
        catalog=catalog,
    )
    return _item_outcome(workspace, task, result, prior=bool(active.get("claimed")))


def _inspect_interrupted_item(service, session_id, task, *, keep_unclaimed=False):
    try:
        view = service.blueprint_task(session_id, "status")
        if keep_unclaimed and any(
            row["id"] == task["id"] and not row.get("claimed")
            for row in view.get("pending_tasks", ())
        ):
            return {"status": "not_sent", "sent": False}
        return _item_outcome(service.workspace.root, task, view)
    except (FlowError, OSError, ValueError):
        return {
            "status": "reconcile_required",
            "sent": None,
            "code": "RECONCILE_REQUIRED",
        }


async def dispatch_batch(
    service, session_id, task_ids, *, execute=False, scope_sha256=None, on_event=None
):
    task_ids = _checked_task_ids(task_ids)
    if execute != (
        isinstance(scope_sha256, str) and TASK_ID.fullmatch(scope_sha256) is not None
    ):
        raise FlowError(
            "INVALID_CONFIGURATION", "執行批次需要同一份預覽的 --scope-sha256。"
        )
    if not execute and scope_sha256 is not None:
        raise FlowError("INVALID_CONFIGURATION", "--scope-sha256 只用於執行批次。")
    report = _report(session_id, task_ids)

    def event(name, **fields):
        if on_event:
            on_event({"event": name, "session_id": session_id, **fields})

    try:
        plan = _preview_plan(service, session_id, task_ids)
        if execute and scope_sha256 != plan.scope_hash:
            raise FlowError("INVALID_CONFIGURATION", "批次範圍已變更，請重新預覽。")
    except FlowError as error:
        report.update(
            blocker=_blocker(error),
            next_action=error.details.get("next_action", "preview"),
        )
        if not execute:
            event("batch.previewed", status="blocked", count=len(task_ids))
        return report

    report.update(
        scope_sha256=plan.scope_hash,
        count=len(task_ids),
        source_id=plan.source.source_id,
    )
    if not execute:
        for item in report["ordered_items"]:
            item["status"] = "ready"
        report.update(batch_status="ready", next_action="execute")
        event("batch.previewed", status="ready", count=len(task_ids))
        return report

    started = perf_counter()
    index = None
    connections = 0
    error = None
    cancelled = False
    event("batch.started", count=len(task_ids))
    try:
        async with (
            asyncio.timeout(DEADLINE_SECONDS),
            open_mcp_connection(plan.source) as connection,
        ):
            connections = 1
            for index, (task, receipt_id, item) in enumerate(
                zip(plan.tasks, plan.receipt_ids, report["ordered_items"], strict=True)
            ):
                try:
                    item.update(
                        await _dispatch_item(
                            service, session_id, task, receipt_id, connection
                        )
                    )
                except FlowError as item_error:
                    item.update(_inspect_interrupted_item(service, session_id, task))
                    if item["status"] == "completed":
                        item.update(status="already_settled", sent=False)
                    else:
                        error = item_error
                        if item["status"] == "blocked":
                            item["code"] = item_error.code
                event(
                    "batch.item_settled",
                    index=index + 1,
                    status=item["status"],
                    sent=item["sent"],
                )
                if item["status"] not in {"completed", "already_settled"}:
                    if error is None:
                        error = FlowError(
                            item["code"], "批次已停止，請查閱原待辦與回執。"
                        )
                    break
                index = None
                await asyncio.sleep(0)
    except asyncio.CancelledError:
        cancelled = True
        error = FlowError("INTERRUPTED", "批次已取消，請查閱原待辦與回執。")
    except TimeoutError:
        error = FlowError("PROCESS_TIMEOUT", "批次已逾時，請查閱原待辦與回執。")
    except FlowError as connection_error:
        error = connection_error
    except Exception:  # noqa: BLE001 - The SDK can wrap launch, protocol, and cleanup failures in a group.
        error = FlowError(
            "CAPABILITY_UNAVAILABLE", "MCP 連線或清理失敗，請查閱原待辦。"
        )

    if index is not None and report["ordered_items"][index]["status"] == "not_sent":
        task = plan.tasks[index]
        item = report["ordered_items"][index]
        item.update(
            _inspect_interrupted_item(service, session_id, task, keep_unclaimed=True)
        )
        event(
            "batch.item_settled",
            index=index + 1,
            status=item["status"],
            sent=item["sent"],
        )

    complete = sum(
        item["status"] in {"completed", "already_settled"}
        for item in report["ordered_items"]
    )
    if error is None:
        report.update(batch_status="completed")
    else:
        unknown = any(
            item["status"] == "reconcile_required" for item in report["ordered_items"]
        )
        report.update(
            batch_status="cancelled"
            if cancelled
            else ("partial" if complete or unknown else "blocked"),
            blocker=_blocker(error),
            next_action="reconcile"
            if unknown
            else error.details.get("next_action", "preview"),
        )
    event(
        "batch.closed",
        status=report["batch_status"],
        count=len(task_ids),
        completed=complete,
        connections_opened=connections,
        elapsed_ms=round((perf_counter() - started) * 1000),
    )
    return report
