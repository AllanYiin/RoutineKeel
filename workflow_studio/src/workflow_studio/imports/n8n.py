"""Read the n8n 2.49.9 reference subset without evaluating source expressions."""

import hashlib
import json
import math
import os
import re
import stat
from collections import Counter, deque
from pathlib import Path

from ..contracts import StudioError
from ..mermaid_rendering import render_flowchart

PROFILE = "n8n@2.49.9"
MAPPING_VERSION = 1
NORMALIZER_VERSION = 2
MAX_BYTES = 8 * 1024 * 1024
MAX_DEPTH = 64
MAX_NODES = 1000
MAX_EDGES = 4000
MANUAL = "n8n-nodes-base.manualTrigger"
SET = "n8n-nodes-base.set"
IF = "n8n-nodes-base.if"
_NODES = {MANUAL: (1, "手動啟動"), SET: (3.5, "設定欄位"), IF: (2.4, "單筆條件")}
_FIELD = re.compile(r"^[A-Za-z_][A-Za-z_0-9]{0,63}$")
PREDICATE_FIELD = re.compile(r"[a-z][a-z0-9_]{0,63}")
_EXPRESSION = re.compile(r"^=\{\{\s*\$json\.([A-Za-z_][A-Za-z_0-9]{0,63})\s*\}\}$")
_UNSAFE_FIELDS = {"__proto__", "constructor", "prototype"}
_TYPES = {"string": str, "number": (int, float), "boolean": bool}
_END = object()
_RUNTIME_OVERRIDES = {
    "executeOnce": False,
    "alwaysOutputData": False,
    "retryOnFail": False,
    "continueOnFail": False,
    "onError": "stopWorkflow",
    "disabled": False,
}


def _unique_pairs(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("duplicate member")
        values[key] = value
    return values


def _number(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("non-finite number")
    return parsed


def _reject_nonfinite(_):
    raise ValueError("non-finite number")


def _read(data):
    if len(data) > MAX_BYTES:
        raise StudioError("IMPORT_SOURCE_LIMIT", "來源超過 8 MiB。")
    try:
        workflow = json.loads(
            data.decode("utf-8-sig"),
            object_pairs_hook=_unique_pairs,
            parse_float=_number,
            parse_constant=_reject_nonfinite,
        )
    except (UnicodeError, ValueError, RecursionError) as error:
        raise StudioError(
            "IMPORT_SOURCE_INVALID", "來源須為有效 UTF-8 JSON，且不能有重複欄位或非有限數字。"
        ) from error
    if not isinstance(workflow, dict):
        raise StudioError("IMPORT_SOURCE_INVALID", "來源須為一個 n8n 工作流物件。")
    stack = [iter((workflow,))]
    while stack:
        value = next(stack[-1], _END)
        if value is _END:
            stack.pop()
            continue
        if len(stack) > MAX_DEPTH:
            raise StudioError("IMPORT_SOURCE_LIMIT", "來源 JSON 超過 64 層。")
        if isinstance(value, dict):
            stack.append(iter(value.values()))
        elif isinstance(value, list):
            stack.append(iter(value))
    return workflow


def _scalar(value, kind):
    if kind not in _TYPES:
        return False
    if kind == "number":
        return type(value) in (int, float) and -(2**53 - 1) <= value <= 2**53 - 1
    if type(value) is not _TYPES[kind]:
        return False
    return kind != "string" or (
        len(value) <= 65536
        and not value.startswith(("=", "asset:"))
        and not any(0xD800 <= ord(char) <= 0xDFFF for char in value)
    )


def _supported_set(parameters):
    if (
        parameters.keys() - {"mode", "assignments", "includeOtherFields", "options"}
        or parameters.get("mode", "manual") != "manual"
        or parameters.get("includeOtherFields", False) is not False
        or parameters.get("options", {}) not in ({}, {"dotNotation": False})
    ):
        return False
    assignments = parameters.get("assignments")
    if not isinstance(assignments, dict) or assignments.keys() != {"assignments"}:
        return False
    fields = assignments["assignments"]
    if not isinstance(fields, list) or not 1 <= len(fields) <= 64:
        return False
    seen = set()
    for field in fields:
        if not isinstance(field, dict) or field.keys() - {"id", "name", "value", "type"}:
            return False
        name, value, kind = (field.get(key) for key in ("name", "value", "type"))
        if (
            not isinstance(name, str)
            or not _FIELD.fullmatch(name)
            or name in seen
            or name in _UNSAFE_FIELDS
            or not isinstance(kind, str)
        ):
            return False
        if not (
            _scalar(value, kind)
            or (kind in _TYPES and isinstance(value, str) and _EXPRESSION.fullmatch(value))
        ):
            return False
        seen.add(name)
    return True


def _supported_if(parameters):
    if parameters.keys() - {"conditions", "options"} or parameters.get("options", {}) != {}:
        return False
    condition = parameters.get("conditions")
    if not isinstance(condition, dict) or condition.keys() != {
        "combinator",
        "conditions",
        "options",
    }:
        return False
    rules = condition["conditions"]
    options = condition["options"]
    if (
        condition["combinator"] != "and"
        or not isinstance(rules, list)
        or len(rules) != 1
        or not isinstance(options, dict)
        or options.keys() - {"caseSensitive", "leftValue", "typeValidation", "version"}
        or options.get("caseSensitive") is not True
        or options.get("typeValidation") != "strict"
        or options.get("leftValue", "") != ""
        or options.get("version", 4) != 4
    ):
        return False
    rule = rules[0]
    if not isinstance(rule, dict) or rule.keys() - {"id", "leftValue", "rightValue", "operator"}:
        return False
    operator, left = rule.get("operator"), rule.get("leftValue")
    if (
        not isinstance(operator, dict)
        or operator.keys() != {"type", "operation"}
        or not isinstance(left, str)
    ):
        return False
    kind = operator["type"]
    expression = _EXPRESSION.fullmatch(left)
    return (
        isinstance(kind, str)
        and operator["operation"] == "equals"
        and expression is not None
        and PREDICATE_FIELD.fullmatch(expression[1]) is not None
        and _scalar(rule.get("rightValue"), kind)
    )


def _typed_output(kind, parameters, incoming_fields):
    if kind == MANUAL:
        return {}
    if kind == IF:
        rule = parameters["conditions"]["conditions"][0]
        field = _EXPRESSION.fullmatch(rule["leftValue"])[1]
        return incoming_fields if incoming_fields.get(field) == rule["operator"]["type"] else None
    fields = parameters["assignments"]["assignments"]
    output = {}
    for field in fields:
        value, field_type = field["value"], field["type"]
        expression = _EXPRESSION.fullmatch(value) if isinstance(value, str) else None
        if expression and incoming_fields.get(expression[1]) != field_type:
            return None
        output[field["name"]] = field_type
    return output


def _diagram(nodes, edges):
    if len(nodes) > 20:
        return None
    diagram_nodes = [
        {
            "id": node["source_node_id"],
            "label": node["label"],
            "shape": "terminal" if node["kind"] == "entry" else node["kind"],
            "owner": "workflow",
        }
        for node in nodes
    ]
    return render_flowchart(
        diagram_nodes,
        edges,
        title="n8n 來源結構預覽",
        description="已遮蔽來源節點及連線。具名條件出口依來源輸出索引呈現。",
    )


def preview_n8n(data):
    raw = _read(data)
    nodes, connections = raw.get("nodes"), raw.get("connections")
    if not isinstance(nodes, list) or not isinstance(connections, dict) or not nodes:
        raise StudioError("IMPORT_SOURCE_INVALID", "來源須包含 n8n 節點和連線物件。")
    if len(nodes) > MAX_NODES:
        raise StudioError("IMPORT_SOURCE_LIMIT", "來源超過 1,000 個節點。")

    issues = []
    issue_count = 0

    def issue(code, pointer, ref=None):
        nonlocal issue_count
        issue_count += 1
        if len(issues) < 200:
            issues.append(
                {
                    "code": code,
                    "source_pointer": pointer,
                    "source_node_id": ref,
                    "severity": "blocking",
                    "affected_behavior": "只保留來源結構供校閱",
                    "next_action": "修訂來源後重新預覽，或在草案重新設計這段流程。",
                }
            )

    if raw.get("pinData") or raw.get("staticData"):
        issue("IMPORT_SOURCE_STATE", "/")
    settings = raw.get("settings", {})
    if settings not in ({}, {"executionOrder": "v1"}):
        issue("IMPORT_UNSUPPORTED_SETTINGS", "/settings")
    names, source_ids, identities, kinds, normalized, trigger = {}, set(), set(), {}, [], []
    types_to_check = {}
    for index, node in enumerate(nodes):
        pointer = f"/nodes/{index}"
        if not isinstance(node, dict) or any(
            not isinstance(node.get(k), str) or not node[k] for k in ("id", "name", "type")
        ):
            raise StudioError("IMPORT_SOURCE_INVALID", "節點須有唯一名稱、識別與型別。")
        name, source_id, kind = (node[k] for k in ("name", "id", "type"))
        if name in names or source_id in source_ids:
            raise StudioError("IMPORT_SOURCE_INVALID", "來源節點包含重複名稱或識別。")
        try:
            ref = "n8n_" + hashlib.sha256(source_id.encode()).hexdigest()[:16]
        except UnicodeError as error:
            raise StudioError("IMPORT_SOURCE_INVALID", "來源節點識別含不合法字符。") from error
        if ref in identities:
            raise StudioError("IMPORT_SOURCE_INVALID", "來源節點識別重疊。")
        names[name] = ref
        kinds[ref] = kind
        source_ids.add(source_id)
        identities.add(ref)
        definition = _NODES.get(kind)
        normalized.append(
            {
                "source_node_id": ref,
                "target_node_id": ref,
                "source_pointer": pointer,
                "label": definition[1] if definition else "未支援節點",
                "kind": "decision" if kind == IF else ("entry" if kind == MANUAL else "task"),
            }
        )
        if node.get("credentials") or node.get("webhookId"):
            issue("IMPORT_EXTERNAL_BINDING", pointer, ref)
        if any(
            type(node.get(key, default)) is not type(default) or node.get(key, default) != default
            for key, default in _RUNTIME_OVERRIDES.items()
        ):
            issue("IMPORT_RUNTIME_OVERRIDE", pointer, ref)
        if kind == MANUAL:
            trigger.append(ref)
        if definition is None:
            issue("IMPORT_UNSUPPORTED_NODE", pointer, ref)
            continue
        version = node.get("typeVersion")
        if type(version) not in (int, float) or version != definition[0]:
            issue("IMPORT_UNSUPPORTED_VERSION", pointer, ref)
            continue
        parameters = node.get("parameters", {})
        if not isinstance(parameters, dict):
            raise StudioError("IMPORT_SOURCE_INVALID", "節點參數須為 JSON 物件。")
        compatible = (
            not parameters
            if kind == MANUAL
            else (_supported_set(parameters) if kind == SET else _supported_if(parameters))
        )
        if not compatible:
            issue("IMPORT_UNSUPPORTED_PARAMETERS", pointer, ref)
        else:
            types_to_check[ref] = (kind, parameters, pointer)

    outgoing = {ref: set() for ref in names.values()}
    edges = []
    edge_count = 0
    incoming = Counter()
    for parent, channels in connections.items():
        if parent not in names or not isinstance(channels, dict) or channels.keys() != {"main"}:
            issue("IMPORT_UNSUPPORTED_CONNECTION", "/connections")
            continue
        slots = channels["main"]
        if not isinstance(slots, list) or len(slots) > 2:
            issue("IMPORT_UNSUPPORTED_CONNECTION", "/connections", names[parent])
            continue
        for output, destinations in enumerate(slots):
            if not isinstance(destinations, list):
                issue("IMPORT_UNSUPPORTED_CONNECTION", "/connections", names[parent])
                continue
            for slot, item in enumerate(destinations):
                edge_count += 1
                if edge_count > MAX_EDGES:
                    raise StudioError("IMPORT_SOURCE_LIMIT", "來源超過 4,000 條連線。")
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("node"), str)
                    or item["node"] not in names
                    or item.get("type") != "main"
                    or type(item.get("index")) is not int
                    or item["index"] != 0
                ):
                    issue("IMPORT_UNSUPPORTED_CONNECTION", "/connections", names[parent])
                    continue
                start, end = names[parent], names[item["node"]]
                if output > 0 and kinds[start] != IF:
                    issue("IMPORT_UNSUPPORTED_CONNECTION", "/connections", start)
                    continue
                if end in outgoing[start]:
                    issue("IMPORT_OVERLAPPING_ROUTE", "/connections", start)
                    continue
                outgoing[start].add(end)
                incoming[end] += 1
                edges.append(
                    {
                        "from": start,
                        "to": end,
                        "source_output": output,
                        "source_connection_index": slot,
                        "label": ("符合" if output == 0 else "不符合")
                        if kinds[start] == IF
                        else "",
                    }
                )
    roots = {ref for ref in outgoing if not incoming[ref]}
    if len(trigger) != 1 or roots != set(trigger):
        issue("IMPORT_ENTRY_UNSUPPORTED", "/nodes")
    if len(nodes) > 199:
        issue("IMPORT_GRAPH_LIMIT", "/nodes")
    if sum(kind == IF for kind in kinds.values()) > 1:
        issue("IMPORT_COMPLEX_BRANCH_UNSUPPORTED", "/nodes")
    exit_counts = Counter((edge["from"], edge["source_output"]) for edge in edges)
    for ref, kind in kinds.items():
        if exit_counts[ref, 0] > 1 or exit_counts[ref, 1] > 1:
            issue("IMPORT_FAN_OUT_UNSUPPORTED", "/connections", ref)
        elif kind == IF and (exit_counts[ref, 0], exit_counts[ref, 1]) != (1, 1):
            issue("IMPORT_INCOMPLETE_BRANCH", "/connections", ref)
    if any(count > 1 for count in incoming.values()):
        issue("IMPORT_FAN_IN_UNSUPPORTED", "/connections")
    queue = deque(sorted(roots))
    remaining = incoming.copy()
    visited = set()
    fields_by_node = {ref: {} for ref in roots}
    while queue:
        item = queue.popleft()
        visited.add(item)
        fields = fields_by_node.get(item)
        output_fields = None
        if fields is not None and item in types_to_check:
            kind, parameters, pointer = types_to_check[item]
            output_fields = _typed_output(kind, parameters, fields)
            if output_fields is None:
                issue("IMPORT_UNSUPPORTED_SEMANTIC", pointer, item)
        for target in sorted(outgoing[item]):
            remaining[target] -= 1
            if not remaining[target]:
                queue.append(target)
                if incoming[target] == 1:
                    fields_by_node[target] = output_fields
    if visited != set(outgoing):
        issue("IMPORT_UNREACHABLE_NODE", "/connections")

    return {
        "format": "n8n",
        "profile": PROFILE,
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "mapping_version": MAPPING_VERSION,
        "normalizer_version": NORMALIZER_VERSION,
        "status": "blocked" if issues else "review_required",
        "nodes": normalized,
        "edges": edges,
        "issues": issues,
        "issue_count": issue_count,
        "diagram": _diagram(normalized, edges),
        "executable": False,
    }


def read_source(workspace, relative, *, suffix=".json", max_bytes=MAX_BYTES):
    from ..ingestion.security import reject_links, safe_relative

    name = safe_relative(relative)
    root = Path(workspace).resolve()
    path = root / name
    if path.suffix.lower() != suffix:
        message = (
            "請選取工作區內的 n8n JSON 檔。"
            if suffix == ".json"
            else f"請選取工作區內的 {suffix} 來源檔。"
        )
        raise StudioError("IMPORT_SOURCE_INVALID", message)
    try:
        chain = tuple(
            reversed(
                (
                    path,
                    *(
                        parent
                        for parent in path.parents
                        if parent.is_relative_to(root) and parent != root
                    ),
                )
            )
        )
        for part in chain:
            reject_links(part)
        initial = path.lstat()
        if not stat.S_ISREG(initial.st_mode) or not path.resolve().is_relative_to(root):
            raise StudioError("IMPORT_SOURCE_INVALID", "匯入來源須為工作區內的一般檔案。")
        if initial.st_size > max_bytes:
            limit = "8 MiB" if max_bytes == MAX_BYTES else f"{max_bytes:,} 位元組"
            raise StudioError("IMPORT_SOURCE_LIMIT", f"來源超過 {limit}。")
        flags = (
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not os.path.samestat(initial, os.fstat(stream.fileno())):
                raise StudioError("IMPORT_SOURCE_UNAVAILABLE", "選取的來源在開啟時已更換。")
            data = stream.read(max_bytes + 1)
            for part in chain:
                reject_links(part)
            current = path.lstat()
            if (
                not os.path.samestat(initial, current)
                or initial.st_mtime_ns != current.st_mtime_ns
                or initial.st_size != current.st_size
                or len(data) != initial.st_size
            ):
                raise StudioError("IMPORT_SOURCE_UNAVAILABLE", "選取的來源在讀取時已更換。")
    except OSError as error:
        message = (
            "讀不到選取的工作區 n8n 來源。" if suffix == ".json" else "讀不到選取的工作區來源。"
        )
        raise StudioError("IMPORT_SOURCE_UNAVAILABLE", message) from error
    return data


def preview_source(workspace, relative):
    return preview_n8n(read_source(workspace, relative))
