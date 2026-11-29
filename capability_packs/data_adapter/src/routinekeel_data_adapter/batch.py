"""Bounded, resumable execution of independent local text transformations."""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from time import monotonic

_MAX_ITEMS = 100
_MAX_SOURCE_BYTES = 65_536
_SEQUENCE_SOURCE_BYTES = 1024 * 1024
_MAX_CHECKPOINT_BYTES = 6 * _SEQUENCE_SOURCE_BYTES + 512
_CONTRACT = "text.upper_batch@1.0.0"


def uppercase(items_input, parameters, *, checkpoint_dir=None, cancel_requested=None):
    """Preserve item order, reuse confirmed results, and return a receipt for each item."""
    items = items_input["items"]
    if parameters or not isinstance(items, list) or len(items) > _MAX_ITEMS:
        raise ValueError("invalid uppercase batch")
    return _uppercase(items, _MAX_SOURCE_BYTES, checkpoint_dir, cancel_requested)


def _uppercase(items, source_limit, checkpoint_dir, cancel_requested):
    ids = set()
    for item in items:
        if not isinstance(item, dict) or not _valid_id(item.get("item_id")) or item["item_id"] in ids:
            raise ValueError("batch requires distinct item IDs")
        ids.add(item["item_id"])

    root = _checkpoint_root(checkpoint_dir) if items and checkpoint_dir is not None else None
    records, executed, cached = [], 0, 0
    for item in items:
        identity = item["item_id"]
        if cancel_requested is not None and cancel_requested():
            records.append(_failure(identity, "cancelled", "cancelled_before_item", retryable=True))
            continue
        source = item.get("source")
        if set(item) != {"item_id", "source"} or not _valid_source(source, source_limit):
            records.append(_failure(identity, "failed", "invalid_source", retryable=False))
            continue

        key = _digest([_CONTRACT, identity, source])
        checkpoint = root / f"{key}.json" if root is not None else None
        previous = _restored(checkpoint, key)
        if previous is not None:
            records.append(_success(identity, previous))
            cached += 1
            continue
        executed += 1
        try:
            result = _transform(source)
            if checkpoint is not None:
                _persist(checkpoint, key, result)
        except OSError:
            records.append(_failure(identity, "failed", "local_io_failure", retryable=True))
        else:
            records.append(_success(identity, result))
    counts = {state: sum(row["status"] == state for row in records) for state in ("succeeded", "failed", "cancelled")}
    return {"results": records, "batch_receipt": {
        "contract": _CONTRACT, "submitted": len(items), "executed": executed, "reused": cached, **counts,
    }}


def uppercase_sequence(inputs, parameters, *, checkpoint_dir=None, cancel_requested=None):
    """Retain the scalar foreach workflow output for a qualified batched replacement."""
    maximum = parameters.get("max_items") if isinstance(parameters, dict) else None
    timeout = parameters.get("timeout_seconds") if isinstance(parameters, dict) else None
    if (type(maximum) is not int or not 1 <= maximum <= _MAX_ITEMS
            or type(timeout) is not int or not 1 <= timeout <= 86400
            or set(parameters) != {"max_items", "timeout_seconds"}):
        raise ValueError("invalid sequence batch limits")
    source = inputs["items"]
    if not isinstance(source, list) or len(source) > maximum:
        raise ValueError("sequence exceeds original item limit")
    deadline = monotonic() + timeout

    def stopped():
        return monotonic() >= deadline or bool(cancel_requested and cancel_requested())

    wrapped = [{"item_id": str(index), "source": item} for index, item in enumerate(source)]
    result = _uppercase(wrapped, _SEQUENCE_SOURCE_BYTES, checkpoint_dir, stopped)
    if result["batch_receipt"]["succeeded"] != len(wrapped) or (wrapped and stopped()):
        if cancel_requested and cancel_requested():
            # The Graph will retain the item receipt and put the enclosing Run in cancelled state.
            return {"results": [], "batch_receipt": result["batch_receipt"]}
        raise ValueError("sequence batch incomplete; confirmed item checkpoints retained")
    return {"results": [row["result"] for row in result["results"]], "batch_receipt": result["batch_receipt"]}


def _transform(source):
    return source.upper()


def _success(identity, value):
    return {"item_id": identity, "status": "succeeded", "result": value}


def _failure(identity, status, code, *, retryable):
    return {"item_id": identity, "status": status, "code": code, "retryable": retryable}


def _valid_id(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and bool(value.strip()) and _utf8_size(value) <= 256


def _valid_source(value, limit):
    return isinstance(value, str) and len(value) <= limit and _utf8_size(value) <= limit


def _utf8_size(value):
    try:
        return len(value.encode("utf-8"))
    except UnicodeEncodeError:
        return _SEQUENCE_SOURCE_BYTES + 1


def _checkpoint_root(path):
    root = Path(path).absolute()
    if root.resolve() != root:
        raise ValueError("batch checkpoint directory must not be a link")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _digest(value):
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _restored(path, key):
    if path is None or path.is_symlink():
        return None
    try:
        with path.open("rb") as stream:
            data = stream.read(_MAX_CHECKPOINT_BYTES + 1)
        value = json.loads(data) if len(data) <= _MAX_CHECKPOINT_BYTES else None
        if isinstance(value, dict) and value.get("key") == key:
            text = value.get("result")
            if isinstance(text, str) and value.get("result_hash") == _digest(text):
                return text
    except (OSError, ValueError):
        pass
    return None


def _persist(path, key, result):
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".batch-")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump({"key": key, "result": result, "result_hash": _digest(result)}, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
