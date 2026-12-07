"""Lower business facts about a draft collection to bounded Graph shapes."""

from typing import Literal

from pydantic import Field
from routinekeel_contracts.graph import GraphPort, Predicate
from routinekeel_contracts.graph_validator import check_predicate
from routinekeel_contracts.models import Contract, Identifier


class NamedCheck(Contract):
    name: Identifier
    text_operation: Literal["uppercase", "copy"]


class CollectionRequirements(Contract):
    preview_in_input_order: bool = False
    group_size: int | None = Field(default=None, ge=0, le=10000)
    named_checks: list[NamedCheck] = Field(default_factory=list, max_length=32)
    total_starts_at_first: bool = False
    item_failure: Literal["failed", "review_required", "collect_errors"] = "failed"


def _port(kind):
    return {"type": kind, "required": True}


def _binding(name, port):
    return {"source": f"input://{name}", "port": port}


def _task(name, tool, inputs, result, parameters=None):
    return {
        "id": name,
        "kind": "task",
        "capability": tool,
        "capability_version": "1",
        "permissions": [],
        "side_effect": "none",
        "inputs": inputs,
        "outputs": {"result": result},
        "parameters": parameters or {},
    }


def collection_body(step, element, result, facts):
    """Return a mode, options and body only when the declared data shapes prove it."""
    if (
        sum(
            (
                facts.preview_in_input_order,
                facts.group_size is not None,
                bool(facts.named_checks),
                facts.total_starts_at_first,
            )
        )
        > 1
    ):
        return None
    tool = step["capability"]
    params = step["parameters"]
    inputs = {"item": element}
    options = {}
    if facts.named_checks:
        aliases = [entry.name for entry in facts.named_checks]
        if (
            tool != "json.identity"
            or params
            or len(set(aliases)) != len(aliases)
            or element != _port("string")
            or result != _port("object")
        ):
            return None
        tasks = [
            _task(
                entry.name,
                "text.upper" if entry.text_operation == "uppercase" else "text.copy",
                {"source": _binding("item", element)},
                element,
            )
            for entry in facts.named_checks
        ]
        outputs = {name: f"artifact://{name}/result" for name in aliases}
        return (
            "branch",
            {"branches": aliases},
            {"inputs": inputs, "nodes": tasks, "outputs": outputs},
        )
    if facts.group_size is not None:
        expected = {"type": "array", "required": True, "items": element}
        if tool != "json.identity" or params or result != expected:
            return None
        mode, options = "combinations", {"combination_size": facts.group_size}
        inputs["item"] = expected
        task = _task("action", tool, {"source": _binding("item", expected)}, result)
    elif facts.total_starts_at_first:
        if (
            tool != "data.combine"
            or set(params) != {"operation"}
            or params["operation"] not in ("add", "subtract", "minimum", "maximum")
            or result != element
            or element["type"] not in {"integer", "number"}
        ):
            return None
        mode = "accumulate"
        inputs["accumulator"] = element
        task = _task(
            "action",
            tool,
            {"left": _binding("accumulator", element), "right": _binding("item", element)},
            element,
            params,
        )
    elif tool == "data.predicate" and not facts.preview_in_input_order:
        if set(params) != {"predicate"} or result != element:
            return None
        predicate = Predicate.model_validate(params["predicate"])
        if predicate.source != "input://value":
            return None
        check_predicate(predicate, GraphPort.model_validate(element))
        mode = "filter"
        task = _task("action", tool, {"value": _binding("item", element)}, _port("boolean"), params)
    elif tool == "text.upper" and not params and element == result == _port("string"):
        mode = "map" if facts.preview_in_input_order else "foreach"
        task = _task("action", tool, {"source": _binding("item", element)}, result)
    else:
        return None
    return (
        mode,
        options,
        {"inputs": inputs, "nodes": [task], "outputs": {"result": "artifact://action/result"}},
    )
