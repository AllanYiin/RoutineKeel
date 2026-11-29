"""Bounded measurements from the Worker that performed the recorded work."""

import math
import re
from statistics import median

from ..runtime import digest
from .device import _ACTION, _FINGERPRINT, _trace, _valid_device
from .log import retained_events
from .resource_signals import normalize_profiling

PERFORMANCE_EVENT = "worker.performance_observed"
MAX_ITEM_SAMPLES = 64
_PROCESS_TOKEN = re.compile(r"proc_[0-9a-f]{32}")
_MEASUREMENT_BASIS = {"blocking_completion", "synchronized_device", "dispatch_only"}
_UNITS = {"items", "audio_samples", "pixels", "tokens", "bytes"}
_OUTCOMES = {"succeeded", "failed", "timeout", "cancelled"}
_FAILURES = {"PROCESS_START", "PROCESS_FAILED", "PROCESS_TIMEOUT", "PROCESS_CANCELLED",
             "PROCESS_LOG_FAILED", "PROCESS_EVIDENCE"}
_COUNTS = ("model_loads", "model_load_attempts", "batches", "single_item_batches",
           "completed_items", "cached_items", "processed_units", "useful_units", "padding_units",
           "progress_bytes", "progress_writes")
_PHASES = ("preparation", "load", "inference", "compile", "transfer", "handoff", "progress")


def _count(value):
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


def _milliseconds(value):
    return value if type(value) in (int, float) and 0 <= value <= 86_400_000 else None


def _known(source, fields, validate):
    if not isinstance(source, dict):
        return {}
    return {key: value for key in fields if (value := validate(source.get(key))) is not None}


def _fingerprint(value):
    return value if isinstance(value, str) and _FINGERPRINT.fullmatch(value) else None


def normalize_measurement(source):
    """Keep declared units and completed samples, excluding unrecognized Worker data."""
    if not isinstance(source, dict) or type(source.get("schema_version")) is not int or source["schema_version"] != 1:
        return None
    unit = source.get("unit")
    basis = source.get("timing_basis")
    if not isinstance(unit, str) or unit not in _UNITS or not isinstance(basis, str) or basis not in _MEASUREMENT_BASIS:
        return None
    counts = _known(source, _COUNTS, _count)
    phases = _known(source.get("phases_ms"), _PHASES, _milliseconds)
    samples = source.get("item_samples")
    measurements = []
    if isinstance(samples, list):
        for sample in samples[:MAX_ITEM_SAMPLES]:
            timing = _known(sample, ("prepare_ms", "inference_ms"), _milliseconds)
            size = _count(sample.get("size")) if isinstance(sample, dict) else None
            if size is not None and len(timing) == 2:
                measurements.append({"size": size, **timing})
    complete = isinstance(samples, list) and len(samples) == len(measurements) == counts.get("completed_items")
    return {
        "unit": unit, "timing_basis": basis, "counts": counts, "phases_ms": phases,
        "model_fingerprint": _fingerprint(source.get("model_fingerprint")),
        "item_samples": measurements, "sample_coverage": "complete" if complete else "partial",
    }


def record_performance(runtime, context, request, profile, process, *, result=None, failure_code=None):
    action = request.get("action")
    if not isinstance(action, str) or not _ACTION.fullmatch(action):
        return
    token = process.get("token")
    started = process.get("started_at")
    if not isinstance(token, str) or not _PROCESS_TOKEN.fullmatch(token):
        return
    result = result if isinstance(result, dict) else {}
    device = result.get("execution_device")
    device = device if isinstance(device, dict) else {}
    execution = normalize_measurement(result.get("execution_performance"))
    launched_pid = _count(process.get("pid"))
    producer = result.get("worker_process")
    producer = producer if isinstance(producer, dict) else {}
    pid, parent = _count(producer.get("pid")), _count(producer.get("parent_pid"))
    direct = bool(pid and pid == launched_pid)
    nested = bool(pid and launched_pid and parent == launched_pid and pid != parent)
    profiling = normalize_profiling(result.get("execution_profiling")) if direct or nested else {}
    if failure_code is None and execution is None and not (direct or nested):
        return
    child = {
        "token": token, "launcher_pid": launched_pid, "pid": pid if direct or nested else None,
        "identity": digest([token, pid, launched_pid, started]) if direct or nested else None,
        "attribution": "direct" if direct else "launcher_child" if nested else "unknown",
        "duration_ms": _milliseconds(process.get("duration_ms")),
        "peak_rss_bytes": _count(process.get("peak_rss_bytes")) if direct else None,
        "launcher_peak_rss_bytes": _count(process.get("peak_rss_bytes")),
        "status": process.get("status") if process.get("status") in _OUTCOMES else None,
        "failure_code": failure_code if failure_code in _FAILURES else None,
    }
    preferred = request.get("requested_device", request.get("device"))
    _trace(runtime, context, PERFORMANCE_EVENT, {"worker_performance": {
        "worker_action": action, "execution_locus": "local_runtime", "profile_fingerprint": _fingerprint(profile),
        "requested_device": "auto" if preferred == "auto" else _valid_device(preferred),
        "selected_device": _valid_device(request.get("device")),
        "observed_device": _valid_device(device.get("observed")) if _count(device.get("executed")) else None,
        "worker_process": child, "execution": execution, "profiling": profiling,
    }})


def inspect_performance(folder, run_id, *, attempt_id=None, graph_node=None):
    events, partial = retained_events(folder, "flight", run_id, {PERFORMANCE_EVENT})
    rows = []
    for event in events:
        if attempt_id is not None and event.get("step_attempt_id") != attempt_id:
            continue
        if graph_node is not None and (event.get("graph_session_id"), event.get("graph_node_id")) != graph_node:
            continue
        attributes = event.get("attributes")
        worker = _read_worker(attributes.get("worker_performance")) if isinstance(attributes, dict) else None
        if worker is None:
            partial = True
            continue
        rows.append({**worker, **{key: event.get(key) for key in (
            "event_id", "step_attempt_id", "graph_session_id", "graph_node_id", "graph_attempt",
        )}})
    return {"coverage": "partial" if partial else "observed" if rows else "unknown", "workers": rows}


def _read_worker(worker):
    if not isinstance(worker, dict) or worker.get("execution_locus") != "local_runtime":
        return None
    action, process = worker.get("worker_action"), worker.get("worker_process")
    if not isinstance(action, str) or not _ACTION.fullmatch(action) or not isinstance(process, dict):
        return None
    token = process.get("token")
    if not isinstance(token, str) or not _PROCESS_TOKEN.fullmatch(token):
        return None
    execution = worker.get("execution")
    if isinstance(execution, dict) and isinstance(execution.get("counts"), dict):
        coverage = execution.get("sample_coverage")
        execution = normalize_measurement({**execution["counts"], **execution, "schema_version": 1})
        if execution is not None and coverage != "complete":
            execution["sample_coverage"] = "partial"
    else:
        execution = None
    requested, status, failure = worker.get("requested_device"), process.get("status"), process.get("failure_code")
    attribution = process.get("attribution")
    return {
        "worker_action": action, "execution_locus": "local_runtime",
        "profile_fingerprint": _fingerprint(worker.get("profile_fingerprint")),
        "requested_device": "auto" if requested == "auto" else _valid_device(requested),
        "selected_device": _valid_device(worker.get("selected_device")),
        "observed_device": _valid_device(worker.get("observed_device")),
        "worker_process": {
            "token": token, "pid": _count(process.get("pid")), "identity": _fingerprint(process.get("identity")),
            "launcher_pid": _count(process.get("launcher_pid")),
            "attribution": attribution if attribution in ("direct", "launcher_child") else "unknown",
            "duration_ms": _milliseconds(process.get("duration_ms")),
            "peak_rss_bytes": _count(process.get("peak_rss_bytes")),
            "launcher_peak_rss_bytes": _count(process.get("launcher_peak_rss_bytes")),
            "status": status if isinstance(status, str) and status in _OUTCOMES else None,
            "failure_code": failure if isinstance(failure, str) and failure in _FAILURES else None,
        },
        "execution": execution,
        "profiling": normalize_profiling(worker.get("profiling")),
    }


def distribution(execution):
    samples = execution["item_samples"]
    elapsed = sorted(row["prepare_ms"] + row["inference_ms"] for row in samples)
    completed = execution["sample_coverage"] == "complete" and execution["timing_basis"] != "dispatch_only"
    sizes = [row["size"] for row in samples]
    return {
        "samples": len(elapsed), "input_size_min": min(sizes) if sizes else None,
        "input_size_max": max(sizes) if sizes else None,
        "observed_min_ms": elapsed[0] if elapsed else None,
        "observed_max_ms": elapsed[-1] if elapsed else None,
        "median_ms": median(elapsed) if completed and len(elapsed) >= 5 else None,
        "p95_ms": elapsed[math.ceil(len(elapsed) * .95) - 1] if completed and len(elapsed) >= 20 else None,
    }
