"""Attribute model work avoided by validated Graph control flow."""

from routinekeel_contracts.base_steps import REVISER

from ..graph.controls import predicate_value
from ..runtime import digest
from ..usage import number


def model_short_circuit(node, record, evidence, bindings):
    if not node or record.get("status") != "succeeded":
        return None
    kind = evidence.get("kind")
    key = node["id"]
    if kind == "revision_not_required" and node.get("capability") == REVISER:
        if not _model_binding(bindings.get(key)) or record.get("receipt") or record.get("external_claim"):
            return None
        if not _verified_outputs(record):
            return None
        calls = number((record.get("usage") or {}).get("model_calls"))
        return {"reason": kind, "model_capable_steps": 1, "model_calls": calls if calls is not None else 0}

    if kind not in ("foreach", "iteration") or type(evidence.get("count")) is not int or evidence["count"] != 0:
        return None
    loop = record.get("loop") or {}
    if (loop.get("items") != [] or loop.get("index") != 0 or loop.get("epoch") != record.get("attempt")
            or loop.get("external_claim") or not _verified_outputs(record)):
        return None
    calls = number((loop.get("spent") or {}).get("model_calls"))
    declared_limit = number((node.get("limits") or {}).get("max_model_calls"))
    if calls is None or not declared_limit:
        return None
    if kind == "foreach" and node.get("kind") == "foreach":
        if loop.get("inputs_hash") != digest([]) or record["outputs"] != {"results": []}:
            return None
        reason = "empty_collection"
    elif kind == "iteration" and node.get("kind") == "repeat_until":
        if not _initial_condition(node, loop, record["outputs_hash"]):
            return None
        reason = "condition_already_met"
    else:
        return None
    skipped = sum(_model_binding(binding) for path, binding in bindings.items() if path.startswith(key + "/"))
    return {"reason": reason, "model_capable_steps": skipped, "model_calls": calls} if skipped else None


def _verified_outputs(record):
    outputs = record.get("outputs")
    return isinstance(outputs, dict) and digest(outputs) == record.get("outputs_hash")


def _initial_condition(node, loop, outputs_hash):
    condition, body = node.get("condition") or {}, node.get("body") or {}
    if (not condition.get("source") or condition["source"] != (body.get("outputs") or {}).get("value")
            or "value" not in loop):
        return False
    initial = loop["value"]
    if loop.get("inputs_hash") != digest(initial) or digest({"value": initial}) != outputs_hash:
        return False
    try:
        return predicate_value(condition, initial)
    except (KeyError, TypeError, ValueError):
        return False


def _model_binding(binding):
    if not isinstance(binding, dict):
        return False
    resources = binding.get("resources") or {}
    if (number(resources.get("model_calls")) or 0) > 0 or "model_call_batch" in resources:
        return True
    return any(_model_binding(child) for child in (binding.get("chain_bindings") or {}).values())


def model_work_findings(report):
    graph = report.get("graph") or {}
    operations, settled = set(), set()
    for row in graph.get("external_operations", []):
        if row["outcome"] == "not_executed":
            continue
        key = row["graph_session_id"], row["node_path"], row["attempt"]
        operations.add(key)
        if any(round_["settlement_state"] == "final" for round_ in row.get("local_model_rounds", [])):
            settled.add(key)
    observations = []
    for node in graph.get("nodes", []):
        if skip := node.get("model_short_circuit"):
            key = node["graph_session_id"], node["node_path"], node["attempt"]
            if skip["model_calls"] > 0 or key in settled:
                verdict = "warning"
            else:
                verdict = "needs_evidence" if key in operations else "pass"
            observations.append({"node_path": node["node_path"], "attempt": node["attempt"], **skip, "verdict": verdict,
                                 **({"settled_model_receipt": True} if key in settled else {})})
    statuses = {row["verdict"] for row in observations}
    verdict = "needs_evidence"
    if "warning" in statuses:
        verdict = "warning"
    elif statuses == {"pass"} and graph.get("coverage") == "observed_nodes":
        verdict = "pass"
    return [{"rule_id": "LLM-02", "rule_version": 1, "scope": "graph_model_short_circuit", "verdict": verdict,
             "evidence": {"observations": observations}}]
