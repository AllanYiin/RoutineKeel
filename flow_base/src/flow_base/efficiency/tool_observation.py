"""Content-free measurements at the tool submission and response boundaries."""

import re

from ..runtime import canonical, digest
from ..usage import number

_IDENTITY_ARGUMENTS = frozenset({"item_id", "record_id", "document_id", "page"})
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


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
    return {
        "tool_fingerprint": tool,
        "arguments_fingerprint": digest(arguments),
        "same_item_context": remaining,
        "item_fingerprint": item,
        "read_only": readonly,
        "ordinal": ordinal,
    }


def received_tool(observation, outputs, outputs_hash=None):
    return {
        **observation,
        "output_fingerprint": outputs_hash if outputs_hash is not None else digest(outputs),
        "output_bytes": len(canonical(outputs).encode("utf-8")),
    }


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
    return {**fields, "ordinal": number(value.get("ordinal")), "output_bytes": number(value.get("output_bytes")),
            "read_only": value.get("read_only") is True}
