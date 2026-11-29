"""Conservative Graph expansion projections without preparing or dispatching tools."""

from ..usage import number

_DIMENSIONS = ("work", "model_calls", "cost_micro_usd")
_LOOPS = {"foreach": "max_items", "repeat_until": "max_iterations"}


def graph_expansion(graph, bindings=None):
    rows = []
    if isinstance(graph, dict) and isinstance(graph.get("nodes"), list):
        _graph_bound(graph["nodes"], bindings or {}, "", rows)
    return rows


def _graph_bound(nodes, bindings, prefix, rows):
    total = {"work": len(nodes), "model_calls": 0, "cost_micro_usd": 0}
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str):
            continue
        path = prefix + node["id"]
        kind = node.get("kind")
        if kind not in _LOOPS:
            if kind == "task":
                binding = bindings.get(path) or {}
                resources = binding.get("resources") or {}
                work = number(resources.get("work")) if binding.get("provider") == "toolchain" else 0
                _add(total, {"work": work, **{unit: number(resources.get(unit)) for unit in _DIMENSIONS[1:]}})
            continue
        requested = number(node.get(_LOOPS[kind]))
        body = node.get("body") or {}
        if requested is None or not isinstance(body, dict) or not isinstance(body.get("nodes"), list):
            _add(total, dict.fromkeys(_DIMENSIONS))
            continue
        child = _graph_bound(body["nodes"], bindings, path + "/", rows)
        projected = {unit: amount * requested if amount is not None else None for unit, amount in child.items()}
        declared = node.get("limits") or {}
        limits = {unit: number(declared.get(f"max_{unit}")) for unit in _DIMENSIONS}
        rows.append({
            "node_path": path,
            "declared_iterations": requested,
            "child_bound": child,
            "projected": projected,
            "limits": limits,
            "timeout_seconds": number(declared.get("timeout_seconds")),
            "exceeding": [unit for unit in _DIMENSIONS if projected[unit] is not None and limits[unit] is not None
                          and projected[unit] > limits[unit]],
        })
        _add(total, {unit: min(projected[unit], limit) if projected[unit] is not None and limit is not None
                     else limit for unit, limit in limits.items()})
    return total


def _add(target, extra):
    for unit, value in extra.items():
        target[unit] = target[unit] + value if target[unit] is not None and value is not None else None
