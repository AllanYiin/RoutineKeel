"""Lower the candidate single-item n8n profile to a pure Graph for qualification."""

import hashlib
from collections import defaultdict

from routinekeel_contracts.graph_validator import validate_blueprint

from ..contracts import StudioError
from .n8n import _EXPRESSION, IF, MANUAL, _read, preview_n8n, read_source

GRAPH_MAPPING_VERSION = 1
_RECORD = {"type": "object"}


def _unsupported(reason):
    raise StudioError("IMPORT_UNSUPPORTED_SEMANTIC", reason)


def _record(ref, source, predecessor, fields):
    return {
        "id": ref,
        "kind": "task",
        "depends_on": [predecessor] if predecessor else [],
        "inputs": {"item": {"source": source, "port": _RECORD}} if source else {},
        "outputs": {"item": _RECORD},
        "capability": "json.record",
        "capability_version": "1",
        "permissions": [],
        "side_effect": "none",
        "parameters": {"fields": fields},
    }


def _fields(node):
    rows = node["parameters"]["assignments"]["assignments"]
    fields = {}
    for row in rows:
        value = row["value"]
        expression = _EXPRESSION.fullmatch(value) if isinstance(value, str) else None
        assignment = {"field": expression[1]} if expression else {"value": value}
        fields[row["name"]] = {"type": row["type"], **assignment}
    return fields


def compile_graph(data, *, workflow_id, golden_cases, success_criteria=None):
    """Build a qualification candidate; callers must verify admission and actual review separately."""
    report = preview_n8n(data)
    if report["status"] == "blocked":
        _unsupported("來源含受阻的節點或連線，請回原工作修訂。")
    raw = _read(data)
    refs = [row["source_node_id"] for row in report["nodes"]]
    nodes = dict(zip(refs, raw["nodes"], strict=True))
    outgoing = defaultdict(dict)
    for edge in report["edges"]:
        outgoing[edge["from"]][edge["source_output"]] = edge["to"]
    (entry,) = [ref for ref, node in nodes.items() if node["type"] == MANUAL]
    converted = []

    def lower(ref, item=None, predecessor=None):
        while ref is not None:
            node = nodes[ref]
            destinations = outgoing[ref]
            if node["type"] == IF:
                rule = node["parameters"]["conditions"]["conditions"][0]
                field = _EXPRESSION.fullmatch(rule["leftValue"])[1]
                routes = {"true": destinations[0], "false": destinations[1]}
                converted.append(
                    {
                        "id": ref,
                        "kind": "switch",
                        "depends_on": [predecessor],
                        "on_error": "failed",
                        "condition": {
                            "source": item,
                            "field": field,
                            "field_type": rule["operator"]["type"],
                            "op": "equals",
                            "value": rule["rightValue"],
                        },
                        "routes": {route: [target] for route, target in routes.items()},
                    }
                )
                selected = {
                    route: {"item": lower(target, item, ref)} for route, target in routes.items()
                }
                join = "n8n_result"
                converted.append(
                    {
                        "id": join,
                        "kind": "join",
                        "policy": "selected_branch",
                        "switch": ref,
                        "branches": selected,
                        "outputs": {"item": _RECORD},
                    }
                )
                return f"artifact://{join}/item"
            fields = {} if node["type"] == MANUAL else _fields(node)
            converted.append(_record(ref, item, predecessor, fields))
            item, predecessor, ref = f"artifact://{ref}/item", ref, destinations.get(0)
        return item

    result = lower(entry)
    graph = {
        "blueprint_schema_version": 2,
        "graph_contract_version": "2.2",
        "workflow": {
            "id": workflow_id,
            "goal": "執行原 n8n 單筆純資料流程",
            "revision": 1,
            "version": "1.0.0",
        },
        "inputs": {},
        "nodes": converted,
        "outputs": {"result": result},
        "quality_contract": {
            "golden_cases": golden_cases,
            **({"success_criteria": success_criteria} if success_criteria else {}),
        },
        "provenance": {
            "source_import": {
                "format": "n8n",
                "profile": report["profile"],
                "mapping_version": GRAPH_MAPPING_VERSION,
                "source_sha256": report["source_sha256"],
            }
        },
    }
    validate_blueprint(graph)
    return graph


def compile_source(
    workspace, *, relative, source_sha256, workflow_id, golden_cases, success_criteria=None
):
    data = read_source(workspace, relative)
    if hashlib.sha256(data).hexdigest() != source_sha256:
        raise StudioError("IMPORT_SOURCE_CHANGED", "選取來源已更新，請重新預覽。")
    return compile_graph(
        data, workflow_id=workflow_id, golden_cases=golden_cases, success_criteria=success_criteria
    )


def imported_node(node_id, provenance):
    source = provenance.get("source_import")
    return isinstance(source, dict) and source.get("format") == "n8n" and node_id.startswith("n8n_")


def redact_source_node(node, provenance):
    """Show fixed imported values as references to the confirmed local source."""
    if not imported_node(node["id"], provenance):
        return node
    if node.get("capability") == "json.record":
        fields = node["parameters"].get("fields", {})
        if isinstance(fields, dict):
            parameters = {
                **node["parameters"],
                "fields": {
                    key: {**row, "value": "已遮蔽的來源常值"}
                    if isinstance(row, dict) and "value" in row
                    else row
                    for key, row in fields.items()
                },
            }
            return {**node, "parameters": parameters}
    if node["kind"] == "switch":
        return {**node, "condition": {**node["condition"], "value": "已遮蔽的來源判斷值"}}
    return node
