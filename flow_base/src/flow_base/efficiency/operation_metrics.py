"""Typed operating measurements attributed to a Run or Step Attempt."""

import math
import re

from ..runtime import FlowError
from . import collection_enabled
from .log import retained_events

EVENT = "efficiency.operation_measured"
_HASH = re.compile(r"[0-9a-f]{64}")
_COUNTS = {
    "memory": ("small_input_bytes", "large_input_bytes", "small_peak_bytes", "large_peak_bytes"),
    "progress": ("regions", "progress_bytes", "progress_writes", "checkpoint_bytes"),
    "progress_pair": ("small_regions", "large_regions", "small_progress_bytes", "large_progress_bytes"),
    "database": ("statements", "items", "scans"),
    "resource": ("verified_bytes", "downloaded_bytes"),
    "space": ("required_bytes", "available_bytes"),
    "network": ("requests", "connections", "payload_bytes"),
    "handles": ("rounds", "before", "after", "released_tolerance"),
    "retention": ("retained_bytes", "limit_bytes"),
    "retry": ("attempts", "max_attempts"),
    "resume": ("confirmed_items", "executed_items", "repeated_items", "stale_items_used"),
    "document_index": ("sources", "indexes_built", "indexes_reused"),
    "document_ocr": ("pages", "native_pages", "scan_candidates", "full_page_ocr", "native_pages_ocr",
                     "other_pages_ocr", "scan_pages_read", "low_confidence_pages", "image_ocr"),
    "document_search": ("candidates_found", "candidates_returned", "duplicates_removed",
                        "searches_reused", "searches_executed", "sources_found", "sources_returned",
                        "minimum_sources"),
    "media_decode": ("source_decodes", "reference_samples", "analysis_samples", "separator_input_samples",
                      "scratch_audio_bytes"),
    "media_selection": ("sample_rate", "source_samples", "selected_samples", "skipped_silence_samples", "regions"),
}
_TIMES = {
    "progress": ("progress_ms", "worker_ms"),
    "database": ("wait_ms",),
    "network": ("network_ms", "setup_ms"),
    "retry": ("retry_after_ms", "elapsed_before_retry_ms", "backoff_ms"),
    "deadline": ("remaining_ms", "operation_limit_ms"),
}
_FLAGS = {
    "memory": ("matched_workload",),
    "progress_pair": ("matched_workload",),
    "database": ("same_statement",),
    "resource": ("contiguous_transfer",),
    "network": ("reused_connection", "integrity_checked"),
    "keys": ("same_semantics", "same_key"),
    "resume": ("complete", "checkpoint_validated"),
    "retry": ("retried",),
    "deadline": ("operation_started",),
    "document_index": ("stale_rejected",),
    "document_ocr": ("reused",),
    "document_search": ("bounded", "insufficient"),
}
_ENUMS = {
    "memory": {"memory_scope": {"python_heap", "process_rss"}},
    "handles": {"handle_scope": {"process_handles", "tracked_streams"}},
    "keys": {"factor": {"content", "prompt", "authorization", "model", "backend", "run_id", "free_vram", "path"}},
    "retry": {"failure_class": {"permanent", "rate_limit", "transient", "deadline"}},
    "document_ocr": {"mode": {"native_only", "image_ocr", "native_changed", "scan_unresolved"}},
}
_FINGERPRINTS = {"resource": ("resource_fingerprint",),
                 "document_search": ("source_scope", "query_fingerprint", "evidence_fingerprint")}
_KINDS = _COUNTS.keys() | _TIMES.keys() | _FLAGS.keys() | _ENUMS.keys()


def _normalized(kind, data):
    if not isinstance(kind, str) or kind not in _KINDS or not isinstance(data, dict):
        return None
    fields = {}
    for key in _COUNTS.get(kind, ()):
        value = data.get(key)
        if type(value) is int and 0 <= value <= 2**53 - 1:
            fields[key] = value
    for key in _TIMES.get(kind, ()):
        value = data.get(key)
        if (type(value) in (int, float) and -86_400_000 <= value <= 86_400_000 and math.isfinite(value)
                and (value >= 0 or key == "remaining_ms")):
            fields[key] = value
    for key in _FLAGS.get(kind, ()):
        if type(data.get(key)) is bool:
            fields[key] = data[key]
    for key, choices in _ENUMS.get(kind, {}).items():
        val = data.get(key)
        if isinstance(val, str) and val in choices:
            fields[key] = val
    for key in _FINGERPRINTS.get(kind, ()):
        val = data.get(key)
        if isinstance(val, str) and _HASH.fullmatch(val):
            fields[key] = val
    return fields or None


def record_operation(runtime, kind, data):
    from ..core.run_context import current

    context = current(runtime)
    if context is None or context.event_sink is None or not collection_enabled():
        return
    fields = _normalized(kind, data)
    if fields:
        try:
            context.event_sink.record(EVENT, attributes={"operation_kind": kind, "operation_metrics": fields})
        except FlowError:
            pass


def inspect_operations(folder, run_id, *, attempt_id=None, graph_node=None):
    names = {EVENT, "process.exited", "step.failed", "run.failed", "run.cancelled"}
    events, partial = retained_events(folder, "flight", run_id, names)
    measurements, lifecycle = [], []
    for event in events:
        if attempt_id is not None and event.get("step_attempt_id") != attempt_id:
            continue
        if graph_node is not None and (event.get("graph_session_id"), event.get("graph_node_id")) != graph_node:
            continue
        attrs = event.get("attributes")
        if not isinstance(attrs, dict):
            continue
        identity = {"event_id": event.get("event_id"), "step_attempt_id": event.get("step_attempt_id")}
        if event["event"] == EVENT:
            kind = attrs.get("operation_kind")
            data = _normalized(kind, attrs.get("operation_metrics"))
            if data is not None:
                measurements.append({**identity, "kind": kind, "metrics": data})
        else:
            status, code = attrs.get("status"), attrs.get("code")
            lifecycle.append({**identity, "event": event["event"],
                              "status": status if status in ("succeeded", "failed", "cancelled", "timeout") else None,
                              "code": code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_]{1,64}", code) else None})
    return {"coverage": "partial" if partial else "observed" if measurements or lifecycle else "unknown",
            "measurements": measurements, "lifecycle": lifecycle}
