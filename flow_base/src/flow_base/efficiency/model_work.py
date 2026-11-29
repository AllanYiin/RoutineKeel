"""Attribute model work avoided by validated Graph control flow."""

from collections import defaultdict

from routinekeel_contracts.base_steps import REVISER
from routinekeel_contracts.errors import StudioError
from routinekeel_contracts.references import parse_reference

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


def model_iteration(node, record):
    if not node or node.get("kind") != "repeat_until":
        return None
    loop = record.get("loop") or {}
    spent = loop.get("spent") or {}
    calls, completed = number(spent.get("model_calls")), number(loop.get("index"))
    if not calls or not completed:
        return None
    policy = node.get("progress")
    stopped = record.get("iteration_stop") == "NO_NEW_PROGRESS"
    count = number(loop.get("progress_repetitions")) if policy else None
    if policy is None and set(node["body"]["outputs"]) == {"value"}:
        seen = {loop.get("inputs_hash")}
        count = 0
        for item in loop["items"][:completed]:
            output = item.get("result_hash")
            if output is not None:
                count = count + 1 if output in seen else 0
                seen.add(output)
    return {"rounds_completed": completed, "model_calls": calls, "cost_micro_usd": number(spent.get("cost_micro_usd")),
            "repetitions": count, "repetition_limit": policy["max_no_new_rounds"] if policy else None,
            "stopped_for_no_progress": stopped, "condition_met": loop.get("satisfied") is True}


def model_candidates(state, definitions, records, bindings, completions):
    if state.get("cancelled") or any(
        not isinstance(row, dict) or row.get("status") not in {"succeeded", "skipped"} for row in records.values()
    ):
        return {}
    plan = state.get("plan") or {}
    try:
        consumed = _consumed_outputs(plan, definitions, records)
    except StudioError:
        return {}
    result = {}
    for key, record in records.items():
        node, binding = definitions.get(key, {}), bindings.get(key, {})
        model = binding.get("model_profile") or {}
        usage = record.get("usage") or {}
        calls = number(usage.get("model_calls"))
        completion = completions.get((key, record.get("attempt")), {})
        if (node.get("kind") != "task" or binding.get("provider") != "desktop_host" or not model
                or model.get("tool_mode") or not binding.get("fingerprint") or not record.get("inputs_hash")
                or record.get("status") != "succeeded" or completion.get("kind") != "host_receipt"
                or not completion.get("receipt") or not calls):
            continue
        scope = digest([binding["fingerprint"], node["outputs"], record["inputs_hash"],
                        plan.get("skill_documents", {}).get(key)])
        result[key] = {"request_fingerprint": scope, "model_calls": calls,
                       "cost_micro_usd": number(usage.get("cost_micro_usd")),
                       "consumed": key in consumed or bool(record.get("output_checks"))}
    return result


def _consumed_outputs(plan, definitions, records):
    references = list((plan.get("graph") or {}).get("outputs", {}).values())
    for key, node in definitions.items():
        if records.get(key, {}).get("status") != "succeeded":
            continue
        references.extend(port["source"] for port in node.get("inputs", {}).values())
        references.extend(ref for ref in node.get("evidence", ()) if ref.startswith("artifact://"))
        kind = node["kind"]
        if kind == "switch":
            references.append(node["condition"]["source"])
        elif kind == "foreach":
            references.append(node["items"])
        elif kind == "repeat_until":
            references.append(node["initial"]["source"])
        elif kind == "join" and node["policy"] == "selected_branch":
            route = records.get(node["switch"], {}).get("selected_route")
            branches = node["branches"]
            references.extend(branches[route].values() if route in branches else (
                value for branch in branches.values() for value in branch.values()
            ))
    parsed = (parse_reference(reference) for reference in references)
    return {ref.owner for ref in parsed if ref.scheme == "artifact"}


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
    observations, loops, batches = [], [], []
    candidates = defaultdict(list)
    for node in graph.get("nodes", []):
        if skip := node.get("model_short_circuit"):
            key = node["graph_session_id"], node["node_path"], node["attempt"]
            if skip["model_calls"] > 0 or key in settled:
                verdict = "warning"
            else:
                verdict = "needs_evidence" if key in operations else "pass"
            observations.append({"node_path": node["node_path"], "attempt": node["attempt"], **skip, "verdict": verdict,
                                 **({"settled_model_receipt": True} if key in settled else {})})
        if progress := node.get("model_iteration"):
            loops.append({"node_path": node["node_path"], "attempt": node["attempt"], **progress})
        if candidate := node.get("model_candidate"):
            candidates[node["graph_session_id"], candidate["request_fingerprint"]].append({
                "node_path": node["node_path"], **candidate,
            })
        if batch := node.get("model_batch_items"):
            units = node["units"]
            batches.append({"node_path": node["node_path"], **batch,
                            "input_tokens": units.get("prompt_tokens"), "output_tokens": units.get("completion_tokens")})
    statuses = {row["verdict"] for row in observations}
    verdict = "needs_evidence"
    if "warning" in statuses:
        verdict = "warning"
    elif statuses == {"pass"} and graph.get("coverage") == "observed_nodes":
        verdict = "pass"
    return [
        {"rule_id": "LLM-01", "rule_version": 1, "scope": "deterministic_replacement", "verdict": "needs_evidence",
         "evidence": {"candidates": [{"node_path": node["node_path"], "options": node["deterministic_options"]}
                                     for node in graph.get("nodes", ()) if node.get("deterministic_options")]}},
        {"rule_id": "LLM-02", "rule_version": 1, "scope": "graph_model_short_circuit", "verdict": verdict,
         "evidence": {"observations": observations}},
        {"rule_id": "LLM-03", "rule_version": 1, "scope": "recorded_local_model_routing", "verdict": "needs_evidence",
         "evidence": {"settled_model_attempts": len(settled), "requires": "model_routing_comparison"}},
        _iteration_finding(loops), _candidate_finding(candidates),
        *_batch_findings(batches),
    ]


def _iteration_finding(rows):
    warning = any(row["repetitions"] and row["repetition_limit"] is None and not row["condition_met"] for row in rows)
    verified = any(row["stopped_for_no_progress"] or row["condition_met"] and row["repetition_limit"] for row in rows)
    verdict = "warning" if warning else "pass" if verified else "needs_evidence"
    return {"rule_id": "LLM-05", "rule_version": 1, "scope": "graph_model_iterations", "verdict": verdict,
            "evidence": {"observations": rows}}


def _candidate_finding(candidates):
    groups = []
    for rows in candidates.values():
        if len(rows) < 2:
            continue
        unused = [row for row in rows if not row["consumed"]]
        costs = [row["cost_micro_usd"] for row in unused]
        groups.append({"candidates": rows, "unconsumed_model_calls": sum(row["model_calls"] for row in unused),
                       "unconsumed_cost_micro_usd": sum(costs) if None not in costs else None})
    verdict = ("warning" if any(group["unconsumed_model_calls"] for group in groups)
               else "pass" if groups else "needs_evidence")
    return {"rule_id": "LLM-06", "rule_version": 1, "scope": "graph_model_candidates", "verdict": verdict,
            "evidence": {"groups": groups}}


def _batch_findings(rows):
    packed = any(row["completed_items"] > row["request_count"] for row in rows)
    blocked = any(row["blocked_item_batches"] for row in rows)
    verified = any(row["verified_item_batches"] for row in rows)
    return [
        {"rule_id": "LLM-08", "rule_version": 1, "scope": "metered_model_batches",
         "verdict": "pass" if packed else "needs_evidence", "evidence": {"observations": rows}},
        {"rule_id": "LLM-09", "rule_version": 1, "scope": "model_batch_item_integrity",
         "verdict": "blocked" if blocked else "pass" if verified else "needs_evidence", "evidence": {"observations": rows}},
    ]
