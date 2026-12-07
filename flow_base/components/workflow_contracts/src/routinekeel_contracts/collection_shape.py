"""Pure graph transformations for qualified ordered text steps."""

from copy import deepcopy

_TEXT = {"type": "string", "required": True}
_TEXT_ARRAY = {"type": "array", "required": True, "items": _TEXT}


def text_collection(step, source, *, maximum):
    item = deepcopy(step)
    item.update(
        id="action",
        depends_on=[],
        inputs={"source": {"source": "input://item", "port": _TEXT}},
        outputs={"result": _TEXT},
    )
    return {
        "id": step["id"],
        "kind": "foreach",
        "items": source,
        "depends_on": step["depends_on"],
        "max_items": maximum,
        "on_item_failure": "failed",
        "outputs": {"results": _TEXT_ARRAY},
        "limits": {
            "timeout_seconds": 120,
            "max_work": maximum,
            "max_model_calls": 0,
            "max_cost_micro_usd": 0,
        },
        "body": {
            "inputs": {"item": _TEXT},
            "nodes": [item],
            "outputs": {"result": "artifact://action/result"},
        },
        "execution": {"mode": "foreach", "max_in_flight": 1, "retry_transient": False},
    }


def _uppercase(step):
    return (
        step["kind"] == "task"
        and step.get("capability") == "text.upper"
        and step.get("capability_version") == "1"
        and step.get("side_effect") == "none"
        and not step.get("permissions")
        and not step.get("parameters")
        and not step.get("capability_requirement")
        and not step.get("evidence")
        and set(step["inputs"]) == {"source"}
        and len(step["outputs"]) == 1
    )


def _bridge(identity, tool, inputs, outputs, order):
    return {
        "id": identity,
        "kind": "task",
        "capability": tool,
        "capability_version": "1",
        "permissions": [],
        "side_effect": "none",
        "inputs": inputs,
        "outputs": outputs,
        "parameters": {"order": order},
    }


def fold_ordered_text_steps(graph):
    steps = graph["nodes"]
    if not 2 <= len(steps) <= 64:
        return None
    inputs, previous_outputs, paths = {}, {}, {}
    sources = set()
    previous = []
    for position, step in enumerate(steps, 1):
        if not _uppercase(step) or step["depends_on"] != previous:
            return None
        binding = step["inputs"]["source"]
        source = binding["source"]
        port_name, port = next(iter(step["outputs"].items()))
        if (
            not source.startswith("input://")
            or source in sources
            or binding["port"] != _TEXT
            or port != _TEXT
            or graph["inputs"].get(source.removeprefix("input://")) != _TEXT
        ):
            return None
        sources.add(source)
        slot = f"item_{position}"
        inputs[slot] = binding
        previous_outputs[f"artifact://{step['id']}/{port_name}"] = (
            f"artifact://project_items/{slot}"
        )
        paths[step["id"]] = {"step": "each_item", "ordinal": position - 1}
        previous = [step["id"]]
    if set(graph["outputs"].values()) != set(previous_outputs):
        return None
    packed = _bridge(
        "pack_items", "data.pack_items", inputs, {"results": _TEXT_ARRAY}, list(inputs)
    )
    prototype = {**steps[0], "id": "each_item"}
    collection = text_collection(
        prototype, "artifact://pack_items/results", maximum=len(steps)
    )
    # Keep the legacy explicit-retry behaviour of the already expanded draft.
    collection.pop("execution")
    collection["limits"].update(timeout_seconds=86_400, max_work=10_000)
    projected = _bridge(
        "project_items",
        "data.project_items",
        {"items": {"source": "artifact://each_item/results", "port": _TEXT_ARRAY}},
        dict.fromkeys(inputs, _TEXT),
        list(inputs),
    )
    return (
        {
            **graph,
            "graph_contract_version": "2.4",
            "nodes": [packed, collection, projected],
            "outputs": {
                key: previous_outputs[value] for key, value in graph["outputs"].items()
            },
        },
        "fold_ordered_uppercase",
        {"nodes": paths, "ports": previous_outputs},
    )
