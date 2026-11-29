"""Content-free measurements at the tool submission and response boundaries."""

import re

from ..runtime import canonical, digest
from ..usage import number

_IDENTITY_ARGUMENTS = frozenset({"item_id", "record_id", "document_id", "page"})
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_MAX_ITEMS = 256


def submitted_tool(binding, arguments, *, ordinal=None):
    tool = binding.get("fingerprint") or binding.get("binding_fingerprint")
    if not isinstance(tool, str):
        tool = digest([binding.get("provider"), binding.get("tool"), binding.get("version")])
    values = arguments if isinstance(arguments, dict) else {}
    selectors = _IDENTITY_ARGUMENTS & values.keys()
    remaining, item = None, None
    if len(selectors) == 1:
        selector = next(iter(selectors))
        value = values[selector]
        if type(value) in (str, int):
            remaining = digest([selector, type(value).__name__, {k: v for k, v in values.items() if k != selector}])
            item = digest(value)
    builtin = binding.get("provider") == "builtin"
    readonly = ((binding.get("side_effect") == "none" or builtin)
                and not binding.get("permissions"))
    items = _item_keys(values.get("items"))
    return {
        "tool_fingerprint": tool,
        "arguments_fingerprint": digest(arguments),
        "same_item_context": remaining,
        "item_fingerprint": item,
        "read_only": readonly,
        "ordinal": ordinal,
        **({"batch_input_items": len(items), "batch_input_order": digest(items),
            "batch_input_membership": digest(sorted(items))} if items is not None else {}),
    }


def received_tool(observation, outputs, outputs_hash=None):
    items = _item_keys(outputs.get("results")) if "batch_input_items" in observation and isinstance(outputs, dict) else None
    return {
        **observation,
        "output_fingerprint": outputs_hash if outputs_hash is not None else digest(outputs),
        "output_bytes": len(canonical(outputs).encode("utf-8")),
        **({"batch_output_items": len(items), "batch_output_order": digest(items)} if items is not None else {}),
    }


def _item_keys(rows):
    if not isinstance(rows, list) or len(rows) > _MAX_ITEMS:
        return None
    keys = []
    for row in rows:
        key = row.get("item_id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not 1 <= len(key) <= 256:
            return None
        keys.append(digest(key))
    return keys if len(keys) == len(set(keys)) else None


def safe_observation(value):
    if not isinstance(value, dict):
        return None
    fields = {}
    for name in ("tool_fingerprint", "arguments_fingerprint", "same_item_context", "item_fingerprint",
                 "output_fingerprint"):
        field = value.get(name)
        if isinstance(field, str) and _FINGERPRINT.fullmatch(field):
            fields[name] = field
    if not {"tool_fingerprint", "arguments_fingerprint"} <= fields.keys():
        return None
    for side in ("input", "output"):
        count, order = (f"batch_{side}_{suffix}" for suffix in ("items", "order"))
        size, fingerprint = number(value.get(count)), value.get(order)
        if size is not None and size <= _MAX_ITEMS and isinstance(fingerprint, str) and _FINGERPRINT.fullmatch(fingerprint):
            fields.update({count: size, order: fingerprint})
    membership = value.get("batch_input_membership")
    if "batch_input_items" in fields and isinstance(membership, str) and _FINGERPRINT.fullmatch(membership):
        fields["batch_input_membership"] = membership
    return {**fields, "ordinal": number(value.get("ordinal")), "output_bytes": number(value.get("output_bytes")),
            "read_only": value.get("read_only") is True}
