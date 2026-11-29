"""Observation of actual Worker execution, including cache-only responses."""

import re

from ..runtime import FlowError
from ..usage import number
from . import collection_enabled
from .log import retained_events

_DEVICES = frozenset({"cpu", "cuda", "mps", "metal", "rocm", "directml", "openvino"})
_ACTION = re.compile(r"[a-z][a-z0-9_]{0,63}")
_EVENT = "worker.device_observed"
_BLOCKED = "worker.device_blocked"
_LABEL = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}")
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


def require_selected_device(request):
    required = request["required_device"]
    if _valid_device(required) is None or request.get("device") != required:
        raise FlowError("PREFLIGHT_BLOCKED", "Worker 尚未選定已要求的運算裝置",
                        required_device=_valid_device(required), selected_device=_valid_device(request.get("device")))


def require_observed_device(request, observation):
    expected = request["required_device"]
    observation = observation if isinstance(observation, dict) else {}
    actual = _valid_device(observation.get("observed"))
    executed, cached = number(observation.get("executed")), number(observation.get("cached"))
    if executed == 0 and cached is not None:
        return
    if not executed or actual != expected:
        raise FlowError("PREFLIGHT_BLOCKED", "Worker 回執未證實使用已要求的運算裝置，已停止後續步驟",
                        required_device=expected, observed_device=actual, executed_items=executed,
                        reason="device_mismatch" if actual else "device_unverified")


def record_device(runtime, request, observation, context, *, elapsed_ms):
    fields = _device_fields({
        "worker_action": request.get("action"),
        "requested_device": request.get("requested_device", request.get("device")),
        "selected_device": observation.get("selected", request.get("device")),
        "required_device": request.get("required_device"),
        "observed_device": observation.get("observed"),
        "executed_items": observation.get("executed"),
        "cached_items": observation.get("cached"),
        "device_backend": observation.get("backend"),
        "device_precision": observation.get("precision"),
        "fallback_reason": observation.get("fallback_reason"),
        "cache_evidence": observation.get("cache_evidence"),
    })
    if fields is not None:
        _trace(runtime, context, _EVENT, {**fields, "duration_ms": elapsed_ms})


def record_device_block(runtime, request, context, details):
    action = request.get("action")
    if not isinstance(action, str) or not _ACTION.fullmatch(action):
        return
    _trace(runtime, context, _BLOCKED, {
        "worker_action": action, "selected_device": _valid_device(request.get("device")),
        "required_device": _valid_device(request.get("required_device")),
        "observed_device": _valid_device(details.get("observed_device")),
        "executed_items": number(details.get("executed_items")),
        "reason": details.get("reason", "selection_mismatch"),
    })


def _trace(runtime, context, event, fields):
    from ..core.run_context import current

    context = context or current()
    if (not collection_enabled() or context is None or not context.attempt_id or context.event_sink is None
            or context.runtime.home != runtime.home):
        return
    try:
        context.event_sink.record(event, attributes=fields,
                                  step_attempt_id=context.attempt_id)
    except FlowError:
        # An unavailable observation cannot invalidate work that already finished.
        pass


def inspect_devices(folder, run_id, *, attempt_id=None):
    events, partial = retained_events(folder, "flight", run_id, {_EVENT, _BLOCKED, "step.cache_hit", "step.finished"})
    rows = [row for event in events if (row := _device_event(event, attempt_id)) is not None]
    coverage = "partial" if partial else "observed" if rows else "unknown"
    return rows, coverage


def _device_event(event, attempt):
    attempt_id = event.get("step_attempt_id")
    if attempt is not None and attempt != attempt_id:
        return None
    attributes = event.get("attributes")
    if not isinstance(attributes, dict):
        return None
    identity = {name: event.get(name) for name in (
        "event_id", "step_attempt_id", "span_id", "parent_span_id",
        "graph_session_id", "graph_node_id", "graph_attempt",
    )}
    if event["event"] == "step.cache_hit" or attributes.get("device_applicability") == "not_applicable":
        return {**identity, "scope": "workflow_step", "step_id": attributes.get("step_id"),
                "device_verdict": "not_applicable", "observed_device": None,
                "cache_evidence": attributes.get("cache_key")}
    if event["event"] == _BLOCKED:
        return {**identity, "scope": "device_gate", "device_verdict": "blocked",
                **{name: attributes.get(name) for name in (
                    "worker_action", "selected_device", "required_device", "observed_device", "executed_items", "reason",
                )}}
    if event["event"] != _EVENT:
        return None
    fields = _device_fields(attributes)
    if fields is None:
        return None
    requested, observed = fields["requested_device"], fields["observed_device"]
    expected = requested if requested in _DEVICES else fields["selected_device"]
    if not fields["executed_items"]:
        verdict = "not_applicable"
    elif expected is not None and expected != observed:
        verdict = "device_mismatch"
    else:
        verdict = "observed"
    return {**identity, **fields,
            "scope": "worker_execution", "duration_ms": number(attributes.get("duration_ms")),
            "process_id": number(event.get("process_id")), "elapsed_ms": number(event.get("elapsed_ms")),
            "device_verdict": verdict}


def _device_fields(fields):
    action = fields.get("worker_action")
    executed, cached = number(fields.get("executed_items")), number(fields.get("cached_items"))
    if not isinstance(action, str) or not _ACTION.fullmatch(action) or executed is None or cached is None:
        return None
    actual = _valid_device(fields.get("observed_device"))
    if executed and actual is None:
        return None
    requested, cache = fields.get("requested_device"), fields.get("cache_evidence")
    result = {
        "worker_action": action,
        "requested_device": "auto" if requested == "auto" else _valid_device(requested),
        "selected_device": _valid_device(fields.get("selected_device")),
        "required_device": _valid_device(fields.get("required_device")),
        "observed_device": actual if executed else None,
        "executed_items": executed,
        "cached_items": cached,
        "cache_evidence": cache if cached and isinstance(cache, str) and _FINGERPRINT.fullmatch(cache) else None,
    }
    for name in ("device_backend", "device_precision", "fallback_reason"):
        value = fields.get(name)
        result[name] = value if isinstance(value, str) and _LABEL.fullmatch(value) else None
    return result


def _valid_device(value):
    return value if isinstance(value, str) and value in _DEVICES else None
