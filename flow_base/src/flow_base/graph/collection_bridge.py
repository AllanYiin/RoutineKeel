"""Sealed positional bridges for folding already named workflow ports."""

from ..runtime import FlowError

PACK_ITEMS = "data.pack_items"
PROJECT_ITEMS = "data.project_items"
BRIDGES = {PACK_ITEMS, PROJECT_ITEMS}


def _sealed_order(parameters, ports):
    order = parameters.get("order")
    return (
        set(parameters) == {"order"}
        and isinstance(order, list)
        and 1 <= len(order) <= 64
        and all(isinstance(key, str) for key in order)
        and len(set(order)) == len(order)
        and set(order) == ports
    )


def validate_bridge(node):
    if node.capability == PACK_ITEMS:
        array = node.outputs.get("results")
        ports = {name: item.port for name, item in node.inputs.items()}
        shape_matches = set(node.outputs) == {"results"}
    else:
        binding = node.inputs.get("items")
        array = binding.port if binding else None
        ports = node.outputs
        shape_matches = set(node.inputs) == {"items"}
    if (
        not shape_matches
        or array is None
        or array.type != "array"
        or not array.required
        or array.items is None
        or not array.items.required
        or not _sealed_order(node.parameters, ports.keys())
        or any(port != array.items for port in ports.values())
    ):
        raise FlowError(
            "GRAPH_INVALID", "集合橋接須有可驗證的具名埠、相同元素型別及固定順序。"
        )


def execute_bridge(tool, values, parameters):
    order = parameters["order"]
    if tool == PACK_ITEMS:
        return {"results": [values[name] for name in order]}
    items = values["items"]
    if len(items) != len(order):
        raise FlowError("GRAPH_INVALID", "集合成果數量與原具名輸出不符。")
    return dict(zip(order, items, strict=True))
