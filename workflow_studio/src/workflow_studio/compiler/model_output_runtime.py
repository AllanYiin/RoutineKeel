"""Bounded, closed model output schemas shared by Studio and its trusted wheel."""

import json
import math

SCALAR_TYPES = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}
_MAX_DEPTH = 8
_MAX_FIELDS = 30
_MAX_ITEMS = 256
_MAX_SCHEMA_NODES = 200
_MAX_RESULT_NODES = 10_000


def _array_range(schema):
    minimum, maximum = schema.get("minItems", 0), schema.get("maxItems", _MAX_ITEMS)
    if (
        type(minimum) is not int
        or type(maximum) is not int
        or not 0 <= minimum <= maximum <= _MAX_ITEMS
    ):
        raise ValueError("Array item limits are invalid")
    return minimum, maximum


def validate_output_schema(schema):
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise ValueError("Model output schema requires an object root")
    stack = [(schema, 0)]
    count = 0
    while stack:
        entry, depth = stack.pop()
        count += 1
        if not isinstance(entry, dict) or depth > _MAX_DEPTH or count > _MAX_SCHEMA_NODES:
            raise ValueError("Schema depth or size exceeds the permitted bounds")
        kind = entry.get("type")
        if kind == "object":
            properties = entry.get("properties")
            if (
                set(entry) - {"type", "properties", "required", "additionalProperties"}
                or entry.get("additionalProperties", False) is not False
                or not isinstance(properties, dict)
                or len(properties) > _MAX_FIELDS
                or any(
                    not isinstance(name, str) or not 1 <= len(name) <= 128 for name in properties
                )
            ):
                raise ValueError("Object properties must form a bounded, closed schema")
            required = entry.get("required", list(properties))
            if (
                not isinstance(required, list)
                or any(not isinstance(name, str) for name in required)
                or len(set(required)) != len(required)
                or not set(required) <= properties.keys()
            ):
                raise ValueError("Required properties must be unique and declared")
            stack.extend((child, depth + 1) for child in properties.values())
        elif kind == "array":
            if set(entry) - {"type", "items", "minItems", "maxItems"} or "items" not in entry:
                raise ValueError("Array schemas require one item schema")
            _array_range(entry)
            stack.append((entry["items"], depth + 1))
        elif not isinstance(kind, str) or kind not in SCALAR_TYPES or set(entry) != {"type"}:
            raise ValueError("Unsupported model output schema")


def _unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate output property")
        result[name] = value
    return result


def _reject_constant(_):
    raise ValueError("Non-finite JSON number")


def parse_output(text, schema):
    """Parse JSON once, with no coercion or external schema resolution."""
    value = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    stack = [(value, schema)]
    count = 0
    while stack:
        item, entry = stack.pop()
        count += 1
        if count > _MAX_RESULT_NODES:
            raise ValueError("Too many values in the model result")
        kind = entry["type"]
        if kind == "object":
            properties = entry["properties"]
            if (
                not isinstance(item, dict)
                or not item.keys() <= properties.keys()
                or not set(entry.get("required", list(properties))) <= item.keys()
            ):
                raise ValueError("Result object properties do not match the schema")
            stack.extend((child, properties[name]) for name, child in item.items())
        elif kind == "array":
            minimum, maximum = _array_range(entry)
            if not isinstance(item, list) or not minimum <= len(item) <= maximum:
                raise ValueError("Result array does not meet the item limits")
            stack.extend((child, entry["items"]) for child in item)
        elif (
            type(item) not in SCALAR_TYPES[kind] or type(item) is float and not math.isfinite(item)
        ):
            raise ValueError("Result value does not match its declared type")
    return value


def response_schema(parameters):
    if "output_schema" in parameters and parameters["output_schema"] is not None:
        return parameters["output_schema"]
    return {
        "type": "object",
        "properties": {name: {"type": kind} for name, kind in parameters["output_fields"].items()},
    }
