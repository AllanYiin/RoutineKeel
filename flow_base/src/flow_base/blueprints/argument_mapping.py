"""Revision-bound evidence for assigning a selected tool's input ports."""

from copy import deepcopy

from routinekeel_contracts.graph import GraphPort, Task
from routinekeel_contracts.graph_validator import (
    compatible,
    validate_blueprint,
    validate_structure,
)

from ..graph.capabilities import BUILTINS, live_tool
from ..runtime import FlowError, digest
from .source import require


def _target(graph, path):
    names = path.split("/")
    for index, part in enumerate(names):
        node = next((row for row in graph.nodes if row.id == part), None)
        require(node is not None, "找不到此具名工具步驟")
        if index == len(names) - 1 and isinstance(node, Task):
            return graph, node
        require(hasattr(node, "body"), "目標路徑須通過已宣告的子流程")
        graph = node.body
    raise FlowError("INPUT_INVALID", "目標須為具名工具步驟")


def _sources(graph, node, order, guards):
    yield from (
        (name, f"input://{name}", source) for name, source in graph.inputs.items()
    )
    earlier = set(order[: order.index(node.id)])
    for source in graph.nodes:
        if (
            source.id in earlier
            and guards[source.id].items() <= guards[node.id].items()
        ):
            yield from (
                (name, f"artifact://{source.id}/{name}", port)
                for name, port in source.outputs.items()
            )


def _selected_tool(node, path, bindings, workspace, catalog):
    if binding := bindings.get(path):
        return (
            binding["tool"],
            binding["version"],
            binding["inputs"],
            binding.get("fingerprint", binding.get("receipt_id")),
        )
    if node.capability_requirement is not None:
        raise FlowError(
            "CAPABILITY_UNAVAILABLE", "請先選定並查核工具版本，再規劃輸入欄位。"
        )
    if node.capability in BUILTINS:
        return (
            node.capability,
            node.capability_version,
            {key: item.port.model_dump() for key, item in node.inputs.items()},
            None,
        )
    tool = live_tool(
        workspace, node.capability, node.capability_version, catalog=catalog
    )
    return node.capability, node.capability_version, tool["inputs"], tool["receipt_id"]


def _input_row(name, port, current, sources):
    candidates = []
    for source_name, reference, source in sources:
        if compatible(source, port):
            candidates.append(
                {
                    "source": reference,
                    "port": source.model_dump(exclude_none=True),
                    "name_match": source_name == name,
                    "conversion": "none"
                    if source.type == port.type
                    else (
                        "integer_as_number"
                        if (source.type, port.type) == ("integer", "number")
                        else "as_json"
                    ),
                }
            )
    candidates.sort(
        key=lambda row: (row["source"] != current, not row["name_match"], row["source"])
    )
    exact = [row["source"] for row in candidates if row["name_match"]]
    chosen = (
        current
        if any(row["source"] == current for row in candidates)
        else exact[0]
        if len(exact) == 1
        else None
    )
    if chosen is not None:
        status = "bound" if chosen == current else "exact_match"
    else:
        status = (
            "needs_review"
            if candidates
            else "needs_input"
            if port.required
            else "optional"
        )
    return {
        "status": status,
        "target": port.model_dump(exclude_none=True),
        "current": current,
        "suggested": chosen,
        "candidates": candidates[:8],
        "omitted_candidates": max(0, len(candidates) - 8),
    }


def plan_arguments(graph, request, *, work, revision, bindings, workspace, snapshot):
    require(
        isinstance(request, dict) and set(request) <= {"step", "scope_hash", "choices"},
        "具名欄位規劃參數不符",
    )
    path = request.get("step")
    require(
        isinstance(path, str) and 0 < len(path) <= 640, "請指定目前工作流的具名工具步驟"
    )
    model, _ = validate_blueprint(graph)
    context, node = _target(model, path)
    guards = {}
    order = validate_structure(
        context,
        max_nodes=401,
        extended=True,
        route_guards=guards,
        collection=context is model and model.graph_contract_version == "2.4",
    )
    catalog, observed = snapshot
    name, version, inputs, tool_evidence = _selected_tool(
        node, path, bindings, workspace, catalog
    )
    require(len(inputs) <= 64, "具名工具輸入超過規劃上限")
    sources = list(_sources(context, node, order, guards))
    rows = {
        key: _input_row(
            key,
            GraphPort.model_validate(port),
            node.inputs[key].source if key in node.inputs else None,
            sources,
        )
        for key, port in sorted(inputs.items())
    }
    scope = digest([work, revision, graph, path, name, version, inputs, tool_evidence])
    response = {
        "status": "preview",
        "step": path,
        "tool": name,
        "version": version,
        "revision": revision,
        "scope_hash": scope,
        "inputs": rows,
        "observation_id": observed["id"],
    }
    if "choices" in request:
        choices = request["choices"]
        require(
            request.get("scope_hash") == scope, "工具欄位對映範圍已失效，請重新預覽"
        )
        require(
            isinstance(choices, dict) and choices.keys() <= rows.keys(),
            "選擇包含未宣告的工具輸入",
        )
        proposed = {}
        for key, row in rows.items():
            source = choices.get(key, row["suggested"])
            if source is None and not row["target"]["required"]:
                continue
            require(
                isinstance(source, str)
                and any(item["source"] == source for item in row["candidates"]),
                "請為具名必填輸入選擇有效來源：" + key,
            )
            proposed[key] = {"source": source, "port": row["target"]}
        response.update(
            status="proposed",
            proposed_inputs=proposed,
            proposal_hash=digest([scope, proposed]),
        )
    return response


def apply_proposed_arguments(graph, preview):
    require(preview["status"] == "proposed", "請提交當版已選定的具名輸入")
    draft = deepcopy(graph)
    draft["provenance"] = {}
    draft["quality_contract"].pop("execution_review", None)
    body = draft
    parts = preview["step"].split("/")
    for part in parts[:-1]:
        body = next(node["body"] for node in body["nodes"] if node["id"] == part)
    target = next(node for node in body["nodes"] if node["id"] == parts[-1])
    target["inputs"] = preview["proposed_inputs"]
    return draft
