"""Local, single-object field assignment using a sealed mapping of values."""

import math
import os
import re

from ..runtime import FlowError

CAPABILITY = "json.record"
_FIELD = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,63}")
_RESERVED = {"__proto__", "constructor", "prototype"}
N8N_PROFILE = "n8n@2.49.9"
N8N_MAPPING_VERSION = 1


def require_n8n_mapping_enabled():
    if os.environ.get("ROUTINEKEEL_N8N_IMPORT_DISABLED") == "1" or os.environ.get("ROUTINEKEEL_N8N_MAPPING_V1_DISABLED") == "1":
        raise FlowError("IMPORT_DISABLED", "n8n 單筆來源對映目前已關閉。")


def check_source_import(graph):
    origin = graph.get("provenance", {}).get("source_import")
    if not isinstance(origin, dict):
        return
    if origin.get("format") == "paradoxism":
        if os.environ.get("ROUTINEKEEL_PARADOXISM_IMPORT_DISABLED") == "1":
            raise FlowError("IMPORT_DISABLED", "Paradoxism 偽代碼匯入已停用。")
        if (origin.get("profile") != "paradoxism-python@1" or type(origin.get("mapping_version")) is not int
                or origin["mapping_version"] != 1):
            raise FlowError("IMPORT_UNSUPPORTED_SEMANTIC", "此偽代碼對映版本缺少資格驗證。")
        return
    if origin.get("format") != "n8n":
        return
    require_n8n_mapping_enabled()
    if (origin.get("profile") != N8N_PROFILE or type(origin.get("mapping_version")) is not int
            or origin["mapping_version"] != N8N_MAPPING_VERSION):
        raise FlowError("IMPORT_UNSUPPORTED_SEMANTIC", "此 n8n 來源對映版本缺少資格驗證。")


def _name(value):
    return isinstance(value, str) and _FIELD.fullmatch(value) and value not in _RESERVED


def _scalar(kind, value):
    if kind == "string":
        if type(value) is not str or len(value) > 65536:
            return False
        return all(not 0xD800 <= ord(character) <= 0xDFFF for character in value)
    if kind == "boolean":
        return type(value) is bool
    return kind == "number" and type(value) in {int, float} and -(2**53 - 1) <= value <= 2**53 - 1 and math.isfinite(value)


def validate_mapping(node):
    if (node.inputs.keys() not in (set(), {"item"}) or node.outputs.keys() != {"item"}
            or any(p.port.type != "object" or not p.port.required for p in node.inputs.values())
            or node.outputs["item"].type != "object" or not node.outputs["item"].required
            or node.parameters.keys() != {"fields"}):
        raise FlowError("GRAPH_UNSUPPORTED", "欄位映射須使用具名 item 物件埠和 fields 參數。")
    fields = node.parameters["fields"]
    if not isinstance(fields, dict) or len(fields) > 64:
        raise FlowError("GRAPH_UNSUPPORTED", "欄位映射最多接受 64 個欄位。")
    for name, assignment in fields.items():
        if not _name(name) or not isinstance(assignment, dict):
            raise FlowError("GRAPH_UNSUPPORTED", "欄位映射名稱與宣告格式無效。")
        kind = assignment.get("type")
        has_field = (assignment.keys() == {"type", "field"} and "item" in node.inputs
                     and _name(assignment["field"]) and kind in ("string", "number", "boolean"))
        has_constant = assignment.keys() == {"type", "value"} and _scalar(kind, assignment["value"])
        if not (has_field or has_constant):
            raise FlowError("GRAPH_UNSUPPORTED", "欄位映射須為已宣告的常值或直接來源欄位。")


def assign(values, parameters):
    item = values.get("item", {})
    output = {}
    for field, rule in parameters["fields"].items():
        if "field" in rule:
            if rule["field"] not in item:
                raise FlowError("GRAPH_INVALID", "欄位映射的來源物件缺少必要欄位。")
            value = item[rule["field"]]
        else:
            value = rule["value"]
        if not _scalar(rule["type"], value):
            raise FlowError("GRAPH_INVALID", "欄位映射的來源值與宣告型別不符。")
        output[field] = value
    return {"item": output}
