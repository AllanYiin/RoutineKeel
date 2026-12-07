"""Recognize bounded collection shapes before presenting a workflow draft."""

import os

from routinekeel_contracts.collection_shape import fold_ordered_text_steps, text_collection
from routinekeel_contracts.errors import StudioError
from routinekeel_contracts.graph_validator import validate_blueprint

from .collection_requirements import CollectionRequirements, collection_body
from .interviews import digest

RULE_VERSION = 1


def _lift_typed_collection(graph, facts):
    if len(graph["nodes"]) != 1:
        return None
    (step,) = graph["nodes"]
    if (
        step["kind"] != "task"
        or step["capability_version"] != "1"
        or step["side_effect"] != "none"
        or step["depends_on"]
        or step["permissions"]
        or step["evidence"]
        or step.get("capability_requirement")
        or len(step["inputs"]) != 1
        or len(step["outputs"]) != 1
    ):
        return None
    binding = next(iter(step["inputs"].values()))
    name, port = next(iter(step["outputs"].items()))
    source = binding["source"]
    previous = f"artifact://{step['id']}/{name}"
    if (
        binding["port"]["type"] != "array"
        or port["type"] != "array"
        or not (binding["port"].get("items") and port.get("items"))
        or not source.startswith("input://")
        or graph["inputs"].get(source.removeprefix("input://")) != binding["port"]
        or any(ref != previous for ref in graph["outputs"].values())
    ):
        return None
    detail = collection_body(step, binding["port"]["items"], port["items"], facts)
    if detail is None:
        return None
    mode, options, body = detail
    node = text_collection(step, source, maximum=10_000)
    node.update(body=body, outputs={"results": port}, on_item_failure=facts.item_failure)
    node["execution"].update(mode=mode, **options)
    target = f"artifact://{step['id']}/results"
    candidate = {
        **graph,
        "graph_contract_version": "2.4",
        "nodes": [node],
        "outputs": dict.fromkeys(graph["outputs"], target),
    }
    mapping = {"nodes": {step["id"]: step["id"]}, "ports": {previous: target}}
    return candidate, "typed_" + mode, mapping


def rewrite_draft(graph, requirements=None):
    if (
        os.environ.get("ROUTINEKEEL_COLLECTION_REWRITE_DISABLED") == "1"
        or graph.get("provenance")
        or any(node.get("execution") for node in graph["nodes"])
    ):
        return graph, None
    try:
        facts = CollectionRequirements.model_validate({} if requirements is None else requirements)
        selection = _lift_typed_collection(graph, facts)
        if selection is None and requirements is None:
            selection = fold_ordered_text_steps(graph)
        if selection is None:
            return graph, None
        candidate, rule, mapping = selection
        model, _ = validate_blueprint(candidate)
    except (StudioError, ValueError):
        return graph, None
    normalized = model.model_dump(mode="json", exclude_none=True)
    return normalized, {
        "status": "pending_trial",
        "rule_id": rule,
        "rule_version": RULE_VERSION,
        "reference_kind": "paired_graph"
        if rule == "fold_ordered_uppercase"
        else "independent_cases",
        "requirements": requirements,
        "base_graph_hash": digest(graph),
        "candidate_graph_hash": digest(normalized),
        "mapping": mapping,
        "original_graph": graph,
    }
