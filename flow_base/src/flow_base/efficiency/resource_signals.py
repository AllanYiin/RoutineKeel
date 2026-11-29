"""Bounded optional profiling fields shared by Workers and isolated checks."""

import re

from ..runtime import digest

_IDENTITY = re.compile(r"[0-9a-f]{64}")
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}")
BACKENDS = {"cpu", "cuda", "mps", "metal", "rocm", "directml", "openvino", "vulkan"}
_COUNTS = {
    "device": ("gpu_operators", "cpu_operators", "intentional_cpu_operators",
               "required_memory_bytes", "available_memory_bytes", "resident_memory_bytes",
               "bytes_per_unit_upper_bound", "max_items_per_batch"),
    "inference": ("dtype_conversions", "device_synchronizations", "transfer_count", "requested_outputs",
                  "required_outputs", "compile_count", "compiled_shapes", "evictions", "oom_events"),
    "scheduling": ("parallel_workers", "threads_per_worker", "cpu_slots", "overlapping_runs",
                   "concurrent_oom_events", "solo_oom_events", "inflight_items", "inflight_limit",
                   "inflight_bytes", "inflight_byte_limit", "queue_growth_items",
                   "rate_limit_responses", "early_retries", "shards"),
}
_TIMES = {
    "device": (),
    "inference": ("conversion_ms", "compile_ms", "warmup_ms", "resident_idle_ms"),
    "scheduling": ("interactive_wait_ms", "interactive_limit_ms", "held_during_wait_ms",
                   "startup_ms", "longest_shard_ms", "work_ms"),
}
_FLAGS = {
    "device": ("allocation_enforced", "visibility_masked"),
    "inference": ("inference_only", "gradients_enabled", "training_mode", "output_contract_checked",
                  "precision_verified"),
    "scheduling": ("requests_shared_quota", "other_run_waiting", "mixed_priority",
                   "allocation_released", "bounded_producer"),
}


def normalize_profiling(raw):
    if not isinstance(raw, dict):
        return {}
    output = {}
    for group in ("device", "inference", "scheduling"):
        block = raw.get(group)
        if not isinstance(block, dict):
            continue
        accepted = _measurements(group, block)
        if group == "device":
            accepted.update(_device(block))
        if group == "inference":
            accepted.update(_precision(block))
        if accepted:
            output[group] = accepted
    return output


def _measurements(group, block):
    integers = {key: value for key in _COUNTS[group] if type(value := block.get(key)) is int
                and 0 <= value <= 2**53 - 1}
    times = {key: value for key in _TIMES[group] if type(value := block.get(key)) in (int, float)
             and 0 <= value <= 86_400_000}
    flags = {key: value for key in _FLAGS[group] if type(value := block.get(key)) is bool}
    return {**integers, **times, **flags}


def _device(block):
    identities = {key: value for key in ("selected_identity", "qualified_environment", "observed_environment")
                  if isinstance(value := block.get(key), str) and _IDENTITY.fullmatch(value)}
    allowed = _sequence(block.get("allocated_identities"), _IDENTITY)
    if allowed is not None:
        identities["allocated_identities"] = allowed
    labels = {key: value for key in ("engine", "engine_version", "driver_version")
              if isinstance(value := block.get(key), str) and _LABEL.fullmatch(value)}
    backend_lists = {}
    for key in ("host_backends", "visible_backends", "engine_backends"):
        values = block.get(key)
        if (isinstance(values, list) and len(values) <= len(BACKENDS)
                and all(isinstance(value, str) and value in BACKENDS for value in values)):
            backend_lists[key] = sorted(set(values))
    return {**identities, **labels, **backend_lists}


def _precision(block):
    result = {key: value for key in ("requested_precision", "observed_precision")
              if isinstance(value := block.get(key), str) and _LABEL.fullmatch(value)}
    supported = _sequence(block.get("supported_precisions"), _LABEL)
    if supported is not None:
        result["supported_precisions"] = supported
    return result


def _sequence(values, pattern):
    if (isinstance(values, list) and len(values) <= 32
            and all(isinstance(value, str) and pattern.fullmatch(value) for value in values)):
        return sorted(set(values))
    return None


def backend_environment(*, profile, device, precision, model, engine, version, driver, visibility):
    """Fingerprint compatibility fields, excluding sampled capacity and utilization."""
    parts = (profile, device, precision, model, engine, version, driver, visibility)
    return digest(["worker-backend-v1", *parts]) if all(isinstance(value, str) and value for value in parts) else None


def cuda_host_evidence(selection):
    """Project the CUDA evidence already collected by the adapter's planner."""
    gpu = ((selection or {}).get("environment") or {}).get("gpu", {})
    devices = gpu.get("devices") or []
    drivers = {device["driver_version"] for device in devices if device.get("driver_version")}
    inventory = {}
    if gpu.get("status") in {"detected", "not_detected"}:
        inventory["host_backends"] = ["cuda"] if gpu["status"] == "detected" else []
    if len(drivers) == 1:
        inventory["driver_version"] = next(iter(drivers))
    return inventory


def collect_backend_profiling(result, request, profile, env):
    profiling = normalize_profiling(result.get("execution_profiling"))
    if not profiling or "device" not in profiling:
        return profiling
    device = profiling["device"]
    for key in ("qualified_environment", "observed_environment", "host_backends", "driver_version"):
        device.pop(key, None)
    host = _device(request["host_device_evidence"]) if isinstance(request.get("host_device_evidence"), dict) else {}
    for key in ("host_backends", "driver_version"):
        if key in host:
            device[key] = host[key]
    visibility = {key: env.get(key) for key in ("CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES")}
    if visibility["CUDA_VISIBLE_DEVICES"] in ("", "-1") or visibility["NVIDIA_VISIBLE_DEVICES"] in ("", "none", "void"):
        device["visibility_masked"] = True
    observation = result.get("execution_device")
    observed = observation.get("observed") if isinstance(observation, dict) else None
    precision = profiling.get("inference", {}).get("observed_precision")
    fingerprint = backend_environment(
        profile=profile, device=observed, precision=precision, model=request.get("model_revision"),
        engine=device.get("engine"), version=device.get("engine_version"),
        driver="cpu" if observed == "cpu" else device.get("driver_version"),
        visibility=digest(visibility),
    )
    if fingerprint is not None:
        device["observed_environment"] = fingerprint
    expected = request.get("qualified_backend_environment")
    if isinstance(expected, str) and _IDENTITY.fullmatch(expected):
        device["qualified_environment"] = expected
    return profiling
