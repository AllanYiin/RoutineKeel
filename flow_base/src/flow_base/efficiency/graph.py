"""Read existing Graph usage attributed to this exact Run."""

import json
import re

from routinekeel_contracts.errors import StudioError

from ..graph.external import receipt_path
from ..graph.model_budget import batch_item_summary, usage_evidence
from ..runtime import FlowError, digest, read_json
from ..usage import number
from .children import observed_children, tool_round_usage
from .collection_repair import observed_fold
from .deterministic import deterministic_options
from .expansion import graph_expansion
from .graph_routes import observed_consumers, route_audit, route_observation
from .graph_work import iteration_progress, pure_work
from .model_work import model_candidates, model_iteration, model_short_circuit
from .tool_observation import safe_observation

_COUNTERS = ("model_calls", "tool_calls", "cost_micro_usd", "prompt_tokens", "completion_tokens")
_SESSION_ID = re.compile(r"job_[a-f0-9]{32}")
_FINGERPRINT = re.compile(r"[a-f0-9]{64}")
_MAX_SESSIONS = 256
_MAX_SNAPSHOT_BYTES = 16_000_000


def inspect_graph_usage(runtime, run_id):
    result = {"coverage": "unknown", "nodes": [], "external_operations": [], "evidence_watermark": None}
    session_id = "job_" + run_id.removeprefix("run_")
    root = (runtime.home / "blueprint_jobs").resolve()
    if not root.is_relative_to(runtime.home.resolve()):
        return result
    state, used_bytes = _read_state(root, session_id, _MAX_SNAPSHOT_BYTES)
    if state.get("run_id") != run_id or state.get("owner_session"):
        return result
    if candidate := observed_fold(state):
        result["collection_rewrite_candidate"] = candidate
    records = state.get("nodes")
    if (isinstance(records, dict) and all(isinstance(row, dict) and "status" in row for row in records.values())
            and (state.get("cancelled") or any(row["status"] == "failed" for row in records.values()))):
        from ..graph.session import graph_run_status

        status = graph_run_status(state)
        if status in ("failed", "cancelled"):
            result["terminal_state"] = status

    visited, external = set(), {}
    queue = [(session_id, "", None)]
    remaining_bytes = 64_000_000 - used_bytes
    partial = False
    while queue and len(visited) < _MAX_SESSIONS and remaining_bytes:
        current, prefix, owner = queue.pop()
        if current in visited:
            partial = True
            continue
        visited.add(current)
        if current == session_id:
            snapshot = state
        else:
            snapshot, size = _read_state(root, current, min(_MAX_SNAPSHOT_BYTES, remaining_bytes))
            remaining_bytes -= size
        if not snapshot or snapshot.get("owner_session") != owner:
            partial = True
            continue
        rows, children = _graph_nodes(snapshot, current, prefix)
        result["nodes"].extend(rows)
        external.update(_external_operations(runtime, snapshot, current, prefix))
        partial |= snapshot.get("efficiency_external_truncated") is True
        queue.extend((child, child_prefix, current) for child, child_prefix in reversed(children))

    result["external_operations"] = list(external.values())
    result["step_attempt_id"] = state.get("efficiency_step_attempt")
    result["expansion_estimates"] = graph_expansion((state.get("plan") or {}).get("graph"), state.get("bindings"))
    if partial or queue:
        result["coverage"] = "partial"
    elif result["external_operations"] or any(
        row.get("model_short_circuit") or row.get("model_iteration")
        or row.get("iteration_progress") or row.get("pure_work")
        or any(value is not None for value in row["units"].values())
        for row in result["nodes"]
    ):
        result["coverage"] = "observed_nodes"
    result["evidence_watermark"] = digest([result["nodes"], result["external_operations"], result["coverage"]])
    return result


def _graph_nodes(state, session_id, prefix):
    records = state.get("nodes")
    if not isinstance(records, dict):
        return [], []
    history = state.get("history")
    completions = {
        (row["step"], row["attempt"]): row["evidence"]
        for row in history if isinstance(row, dict) and isinstance(row.get("step"), str)
        and type(row.get("attempt")) is int and isinstance(row.get("evidence"), dict)
        and row["evidence"].get("kind") in (
            "local_cache", "local_execution", "foreach", "iteration", "revision_not_required", "host_receipt", "route", "join",
        )
    } if isinstance(history, list) else {}
    graph = (state.get("plan") or {}).get("graph") or {}
    definitions = {node["id"]: node for node in graph.get("nodes", ()) if isinstance(node, dict)
                   and isinstance(node.get("id"), str)}
    bindings = state.get("bindings")
    bindings = bindings if isinstance(bindings, dict) else {}
    candidates = model_candidates(state, definitions, records, bindings, completions)
    audit = route_audit(state) if any(node.get("kind") == "switch" for node in definitions.values()) else None
    consumed = None
    if records and not state.get("cancelled") and all(isinstance(record, dict) and record.get("status") in {"succeeded", "skipped"}
                                                    for record in records.values()):
        try:
            consumed = observed_consumers(state["plan"], definitions, records)
        except StudioError:
            pass
    nodes, children = [], []
    for node_path, record in records.items():
        if not isinstance(record, dict):
            continue
        usage = record.get("usage")
        units = {unit: number(usage.get(unit)) if isinstance(usage, dict) else None
                 for unit in _COUNTERS}
        measurement = record.get("measurement")
        measured = (isinstance(measurement, dict) and measurement.get("model_calls") == units["model_calls"]
                    and usage_evidence({"model_call_batch": True}, measurement))
        items = batch_item_summary(measurement) if measured else None
        attempt = number(record.get("attempt"))
        completion = completions.get((node_path, attempt), {})
        cached_from = completion.get("source") if completion.get("kind") == "local_cache" else None
        binding = bindings.get(node_path)
        device_independent = (isinstance(binding, dict) and binding.get("provider") == "builtin"
                              and binding.get("tool") in {"text.copy", "json.identity"})
        replacements = deterministic_options(definitions.get(node_path, {}), binding or {}) if (
            record.get("status") == "succeeded" and units["model_calls"] == 1 and completion.get("kind") == "host_receipt"
        ) else []
        nodes.append({
            "node_path": prefix + node_path,
            "graph_session_id": session_id,
            "graph_node_id": node_path,
            "attempt": attempt,
            "units": units,
            "measured_batches": len(measurement["batches"]) if measured else None,
            **({"model_batch_items": items} if items else {}),
            "device_verdict": ("not_applicable" if record.get("status") == "succeeded"
                               and (cached_from or device_independent) else "needs_evidence"),
            "cache_evidence": digest(cached_from) if isinstance(cached_from, str) else None,
            "iteration_stop": record.get("iteration_stop") if record.get("iteration_stop") in (
                "MAX_ITEMS", "MAX_ITERATIONS", "RESOURCE_LIMIT", "TIME_LIMIT", "NO_NEW_PROGRESS",
            ) else None,
            "next_item_bound": {unit: number(value) for unit, value in (record.get("next_item_bound") or {}).items()
                                if unit in ("work", "model_calls", "cost_micro_usd")},
            **({"model_short_circuit": shortcut} if (shortcut := model_short_circuit(
                definitions.get(node_path), record, completion, bindings,
            )) else {}),
            **({"model_iteration": progress} if (progress := model_iteration(definitions.get(node_path), record)) else {}),
            **({"iteration_progress": progress} if (progress := iteration_progress(definitions.get(node_path), record)) else {}),
            **({"pure_work": work} if (work := pure_work(
                state, prefix, definitions.get(node_path), record, binding or {}, completion,
            )) else {}),
            **route_observation(state, definitions.get(node_path, {}), record, completion, definitions, bindings, consumed, audit),
            **({"model_candidate": candidates[node_path]} if node_path in candidates else {}),
            **({"deterministic_options": replacements} if replacements else {}),
        })
        chain, loop = record.get("chain", {}), record.get("loop", {})
        if isinstance(chain, dict) and _is_session_id(chain.get("child_session")):
            children.append((chain["child_session"], f"{prefix}{node_path}/"))
        if isinstance(loop, dict) and isinstance(loop.get("items"), list):
            children.extend(
                (item["child_session"], f"{prefix}{node_path}[{item['index']}]/")
                for item in loop["items"][:_MAX_SESSIONS + 1] if isinstance(item, dict)
                and _is_session_id(item.get("child_session")) and number(item.get("index")) is not None
            )
    return nodes, children


def _external_operations(runtime, state, session_id, prefix):
    result = {}
    receipts = state.get("efficiency_external")
    for row in receipts[-128:] if isinstance(receipts, list) else ():
        if (not isinstance(row, dict) or row.get("graph_session_id") != session_id
                or not isinstance(row.get("node"), str) or not _is_fingerprint(row.get("request_key"))):
            continue
        result[row["request_key"]] = {
            "request_key": row["request_key"], "graph_session_id": session_id,
            "node_path": prefix + row["node"], "attempt": number(row.get("attempt")),
            "outcome": row.get("outcome") if row.get("outcome") in ("succeeded", "failed", "not_executed") else "unknown",
            "receipt_fingerprint": row.get("receipt_fingerprint") if _is_fingerprint(row.get("receipt_fingerprint")) else None,
            **({"tool_observation": observed} if (observed := safe_observation(row.get("tool_observation"))) else {}),
            **observed_children(row.get("usage")),
        }
    tasks = state.get("pending_tasks")
    for task in tasks.values() if isinstance(tasks, dict) else ():
        if not isinstance(task, dict) or not task.get("claimed"):
            continue
        scope, key = task.get("scope"), task.get("idempotency_key")
        if (not isinstance(scope, dict) or scope.get("session_id") != session_id
                or not isinstance(scope.get("node_id"), str) or not _is_fingerprint(key) or key in result):
            continue
        result[key] = {
            "request_key": key, "graph_session_id": session_id,
            "node_path": prefix + scope["node_id"], "attempt": number(scope.get("attempt")),
            "outcome": "unknown", "receipt_fingerprint": None,
            **observed_children(_claimed_rounds(runtime, task, key)),
        }
    return result


def _claimed_rounds(runtime, task, key):
    if not task["scope"].get("tool_registry"):
        return {}
    try:
        path = receipt_path(runtime.workspace_root, key).with_suffix(".tool-rounds.json")
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 2_000_000:
            return {}
        journal = read_json(path)
    except (OSError, ValueError, FlowError):
        return {}
    if not isinstance(journal, dict) or journal.get("scope_hash") != task.get("scope_hash"):
        return {}
    return tool_round_usage(journal, key)


def _read_state(root, session_id, limit):
    path = root / session_id / "state.json"
    try:
        if path.resolve() != path:
            return {}, 0
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            return {}, limit
        state = json.loads(data)
        return (state if isinstance(state, dict) else {}), len(data)
    except (OSError, ValueError):
        return {}, 0


def _is_session_id(value):
    return isinstance(value, str) and _SESSION_ID.fullmatch(value) is not None


def _is_fingerprint(value):
    return isinstance(value, str) and _FINGERPRINT.fullmatch(value) is not None
