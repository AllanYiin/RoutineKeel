"""Scoped external requests. Only the host records a separately observed execution receipt."""

import re
from pathlib import Path

from filelock import FileLock

from ..blueprints.source import require
from ..outputs import reject_links
from ..runtime import atomic_json, digest, read_json
from .model_budget import scoped_resources


def scope_for(session_id, node_id, attempt, binding, values, configuration, *,
              parameters=None, skill_documents=None):
    scope = {
        "session_id": session_id,
        "node_id": node_id,
        "attempt": attempt,
        "tool": binding["tool"],
        "version": binding["version"],
        "binding_fingerprint": binding.get("fingerprint", binding.get("authority_hash")),
        "destination": binding.get("destination") or binding.get("tool"),
        "permissions": binding.get("permissions", []),
        "resources": scoped_resources(binding, values),
        "arguments": values,
        "configuration_hash": digest(configuration),
    }
    if parameters:
        scope["parameters"] = parameters
    if skill_documents:
        scope["skill_documents_hash"] = digest(skill_documents)
    for key in ("source_id", "provider_tool", "host_transport", "model_profile", "pricing", "payment_required"):
        if key in binding:
            scope[key] = binding[key]
    if "model_profile" in scope:
        scope["result_schema_hash"] = digest(binding.get("result_schema"))
    if "tool_registry" in binding:
        scope["tool_registry"] = binding["tool_registry"]
    return scope, digest(scope)


def receipt_path(workspace, key):
    from .capabilities import host_inventory_path

    require(isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key), "對外操作識別碼無效")
    configured = host_inventory_path(workspace)
    require(configured, "缺少宿主回執來源")
    root = configured.resolve().parent / "receipts"
    require(
        not root.resolve().is_relative_to(Path(workspace).resolve()), "宿主回執不能來自資料工作區"
    )
    path = root / (key + ".json")
    reject_links(path)
    return path


def record_observation(
    workspace, key, scope_hash, provider_receipt, outcome, outputs, *, usage=None, stream=None,
    measurement=None, efficiency_usage=None,
):
    """Host integration API. No CLI or MCP tool exposes this writer to the workflow."""
    path = receipt_path(workspace, key)
    require(
        isinstance(provider_receipt, str)
        and provider_receipt.strip()
        and outcome in {"succeeded", "not_executed", "failed"},
        "缺少獨立工具觀測",
    )
    receipt = {
        "key": key,
        "scope_hash": scope_hash,
        "provider_receipt": provider_receipt,
        "outcome": outcome,
        "outputs": outputs,
        "outputs_hash": digest(outputs),
    }
    if usage is not None:
        require(
            isinstance(usage, dict)
            and ({"model_calls", "cost_micro_usd"} <= usage.keys() or "billing_microunits" in usage)
            and all(type(n) is int and n >= 0 for n in usage.values()),
            "用量回執無效",
        )
        receipt["usage"] = usage
    if measurement is not None:
        from .model_budget import usage_evidence

        require(
            isinstance(measurement, dict) and usage is not None
            and type(usage.get("model_calls")) is int
            and measurement.get("model_calls") == usage["model_calls"]
            and usage_evidence({"model_call_batch": True}, measurement),
            "分批模型量測回執無效",
        )
        receipt["measurement"] = measurement
    if stream is not None:
        require(
            isinstance(stream, dict)
            and stream.get("completed") is True
            and type(stream.get("count")) is int
            and stream["count"] > 0
            and re.fullmatch(r"[0-9a-f]{64}", str(stream.get("hash", ""))),
            "完成回執需要完整串流指紋",
        )
        receipt["stream"] = stream
    if efficiency_usage is not None:
        require(isinstance(efficiency_usage, dict), "效率用量回執格式無效")
        from ..efficiency.children import observed_children

        receipt["efficiency_usage"] = observed_children(efficiency_usage)
    path.parent.mkdir(exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=10):
        if path.exists():
            previous = read_json(path)
            require(
                all(receipt.get(k) == v for k, v in previous.items())
                and set(receipt) - set(previous) <= {"usage", "stream", "measurement", "efficiency_usage"},
                "同一操作有不一致的回執",
            )
            if previous != receipt:
                snapshot = path.with_name(path.stem + "-" + digest(previous) + ".json")
                if not snapshot.exists():
                    atomic_json(snapshot, previous)
                atomic_json(path, receipt)
        else:
            atomic_json(path, receipt)
    return receipt


def read_observation(workspace, key, scope_hash):
    path = receipt_path(workspace, key)
    if not path.is_file():
        return None
    receipt = read_json(path)
    require(
        receipt.get("key") == key
        and receipt.get("scope_hash") == scope_hash
        and receipt.get("provider_receipt")
        and receipt.get("outcome") in {"succeeded", "not_executed", "failed"}
        and digest(receipt.get("outputs")) == receipt.get("outputs_hash"),
        "工具回執與本次操作不符",
    )
    return receipt


def record_submission(workspace, key, scope_hash, job_id, contract):
    """Persist a provider job locator before waiting for its final receipt."""
    path = receipt_path(workspace, key).with_suffix(".submission.json")
    reject_links(path)
    require(isinstance(job_id, str) and 1 <= len(job_id) <= 512 and not any(c in job_id for c in "\r\n"),
            "供應商任務識別碼無效。")
    ticket = {"key": key, "scope_hash": scope_hash, "job_id": job_id, "contract": contract}
    path.parent.mkdir(exist_ok=True)
    lock = path.with_suffix(".lock")
    reject_links(lock)
    with FileLock(str(lock), timeout=10):
        if path.exists():
            require(read_json(path) == ticket, "同一操作有不同的供應商任務識別碼。")
        else:
            atomic_json(path, ticket)
    return ticket


def read_submission(workspace, key, scope_hash):
    path = receipt_path(workspace, key).with_suffix(".submission.json")
    reject_links(path)
    if not path.is_file():
        return None
    ticket = read_json(path)
    require(ticket.get("key") == key and ticket.get("scope_hash") == scope_hash,
            "供應商任務識別碼與本次操作不符。")
    return ticket
