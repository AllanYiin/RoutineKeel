"""Versioned pure operators and exact integer prefix work."""

from itertools import accumulate
from math import isfinite
from operator import add, mul, sub

from routinekeel_contracts.graph import COLLECTION_COMBINE, COLLECTION_PREFIX_SUM

from ..runtime import FlowError

_OPERATIONS = {
    "add": add,
    "subtract": sub,
    "multiply": mul,
    "minimum": min,
    "maximum": max,
    "concat": add,
}
_EXACT_INTEGER = 2**53 - 1


def validate_arithmetic_task(node):
    result = node.outputs.get("result")
    valid = result is not None and set(node.outputs) == {"result"} and result.required
    if valid and node.capability == COLLECTION_COMBINE:
        operation = node.parameters.get("operation")
        allowed = {"string"} if operation == "concat" else {"integer", "number"}
        valid = (
            isinstance(operation, str)
            and operation in _OPERATIONS
            and result.type in allowed
            and set(node.parameters) == {"operation"}
            and set(node.inputs) == {"left", "right"}
            and all(
                binding.port.required and binding.port.type == result.type
                for binding in node.inputs.values()
            )
        )
    elif valid and node.capability == COLLECTION_PREFIX_SUM:
        value = node.inputs.get("item")
        valid = (
            set(node.inputs) == {"item"}
            and not node.parameters
            and value.port.required
            and all(
                port.type == "array"
                and port.items is not None
                and port.items.type == "integer"
                for port in (value.port, result)
            )
        )
    if not valid:
        raise FlowError("GRAPH_INVALID", "集合計算步驟的操作或有型別輸入輸出不符。")


def combine(operation, left, right):
    result = _OPERATIONS[operation](left, right)
    if (
        (type(result) is int and abs(result) > _EXACT_INTEGER)
        or (type(result) is float and not isfinite(result))
        or (isinstance(result, str) and len(result.encode("utf-8")) > 1024**2)
    ):
        raise FlowError("COLLECTION_VALUE_LIMIT", "累計中間值超出有限的交付範圍。")
    return result


def check_integer_sum(values):
    if (
        len(values) > 10000
        or any(type(value) is not int for value in values)
        or sum(map(abs, values)) > _EXACT_INTEGER
    ):
        raise FlowError("COLLECTION_VALUE_LIMIT", "整數前綴加總超過可驗證的精確範圍。")


def integer_prefix_sum(values):
    check_integer_sum(values)
    return list(accumulate(values))


def merge_prefix_blocks(blocks):
    output = []
    offset = 0
    for block in blocks:
        output.extend(offset + subtotal for subtotal in block)
        offset += block[-1]
    return output
