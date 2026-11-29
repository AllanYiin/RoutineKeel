"""Rule boundaries for measured Worker observations."""

import pytest
from flow_base.efficiency.inference_assessment import inference_findings
from flow_base.efficiency.resource_signals import (
    collect_backend_profiling,
    normalize_profiling,
)
from flow_base.efficiency.worker_metrics import distribution, normalize_measurement


def _measurement(**changes):
    return normalize_measurement({
        "schema_version": 1, "unit": "audio_samples", "timing_basis": "blocking_completion",
        "completed_items": 5, "model_loads": 1, "batches": 5, "single_item_batches": 5,
        "processed_units": 200, "useful_units": 191, "padding_units": 9,
        "phases_ms": {"preparation": 10, "inference": 30, "handoff": 15},
        "item_samples": [{"size": size, "prepare_ms": 2, "inference_ms": size / 25}
                         for size in (10, 20, 30, 40, 100)],
        **changes,
    })


def _rules(execution, *, requested="auto", selected="cuda", observed="cuda",
           identity="a" * 64, external=(), profiling=None):
    worker = {"event_id": "fixture", "requested_device": requested, "observed_device": observed,
              "execution_locus": "local_runtime", "worker_process": {"identity": identity},
              "execution": execution, "selected_device": selected, "profiling": normalize_profiling(profiling)}
    report = {"worker_performance": {"coverage": "observed", "workers": [worker]},
              "worker_devices": [], "device_coverage": "observed",
              "graph": {"external_operations": list(external)}}
    return {row["rule_id"]: row for row in inference_findings(report)}


@pytest.mark.parametrize(("rule", "changes"), [
    ("INF-01", {"model_loads": 5}),
    ("INF-04", {"phases_ms": {"inference": 20, "handoff": 21}}),
    ("INF-05", {"padding_units": 90}),
    ("INF-07", {"phases_ms": {"preparation": 35, "inference": 30}}),
    ("INF-10", {"useful_units": 160}),
    ("QA-03", {"timing_basis": "dispatch_only"}),
])
def test_observed_rule_distinguishes_a_normal_window_from_a_specific_symptom(rule, changes):
    assert _rules(_measurement())[rule]["verdict"] == "pass"
    result = _rules(_measurement(**changes))[rule]
    assert result["verdict"] == "warning"
    assert result["evidence"]["observations"][0]["event_id"] == "fixture"


def test_explicit_cpu_and_unknown_attribution_are_separate_from_gpu_activity():
    rules = _rules(_measurement(), requested="cpu", observed="cpu", external=[{"status": "completed"}])
    assert rules["DEV-08"]["verdict"] == "pass"
    assert rules["DEV-10"]["verdict"] == "needs_evidence"
    assert rules["INF-07"]["verdict"] == "not_applicable"
    assert _rules(_measurement(), identity=None)["DEV-10"]["verdict"] == "needs_evidence"
    cached = _measurement(completed_items=0, cached_items=5, model_loads=0, item_samples=[])
    assert _rules(cached, observed=None)["DEV-10"]["verdict"] == "not_applicable"


def test_distribution_requires_sufficient_complete_commensurate_samples():
    row = {"size": 1, "prepare_ms": 1, "inference_ms": 2}
    tail = {**row, "size": 100, "inference_ms": 100}
    small = _measurement(completed_items=2, item_samples=[row, tail])
    assert distribution(small)["median_ms"] is None
    bounded = _measurement(completed_items=22, item_samples=[row] * 20 + [tail] * 2)
    summary = distribution(bounded)
    assert summary["p95_ms"] == 101 and summary["median_ms"] == 3
    assert summary["input_size_min"] == 1 and summary["input_size_max"] == 100
    clipped = _measurement(completed_items=65, item_samples=[row] * 64 + [tail])
    assert len(clipped["item_samples"]) == 64 and distribution(clipped)["p95_ms"] is None
    partial = _measurement(completed_items=2, item_samples=[row, {**tail, "size": True}])
    assert partial["sample_coverage"] == "partial"


def test_queue_lost_lease_warns_and_incomplete_reconciliation_stays_unknown():
    from flow_base.efficiency.scheduling import queue_finding

    active = {"coverage": "observed", "queue_status": "running", "run_status": "running",
              "idempotent_run_link": True, "lease_expired": False}
    assert queue_finding(active)["verdict"] == "needs_evidence"
    assert queue_finding({**active, "lease_expired": True})["verdict"] == "warning"
    terminal = {**active, "queue_status": "succeeded", "run_status": "succeeded", "lease_expired": None}
    assert queue_finding(terminal)["verdict"] == "pass"
    assert queue_finding({**terminal, "coverage": "partial"})["verdict"] == "needs_evidence"


@pytest.mark.parametrize(("rule", "group", "healthy", "defect"), [
    ("DEV-06", "device", {"gpu_operators": 80, "cpu_operators": 20, "intentional_cpu_operators": 20},
     {"intentional_cpu_operators": 0}),
    ("DEV-07", "device", {"allocation_enforced": True, "selected_identity": "a" * 64,
                           "allocated_identities": ["a" * 64], "available_memory_bytes": 2048,
                           "required_memory_bytes": 1024}, {"available_memory_bytes": 512}),
    ("DEV-09", "device", {"qualified_environment": "a" * 64, "observed_environment": "a" * 64},
     {"observed_environment": "b" * 64}),
    ("INF-02", "inference", {"inference_only": True, "gradients_enabled": False, "training_mode": False},
     {"gradients_enabled": True}),
    ("INF-03", "inference", {"requested_precision": "float16", "observed_precision": "float16",
                             "supported_precisions": ["float16", "int8"]}, {"observed_precision": "int8"}),
    ("INF-05", "inference", {"oom_events": 0}, {"oom_events": 1}),
    ("INF-08", "inference", {"requested_outputs": 1, "required_outputs": 1, "output_contract_checked": True},
     {"requested_outputs": 2}),
    ("INF-09", "inference", {"compile_count": 1, "compiled_shapes": 1, "compile_ms": 2, "warmup_ms": 2},
     {"compile_count": 3}),
    ("INF-11", "inference", {"resident_idle_ms": 0, "evictions": 0}, {"resident_idle_ms": 1000}),
    ("SCHED-01", "scheduling", {"parallel_workers": 2, "threads_per_worker": 2, "cpu_slots": 4},
     {"threads_per_worker": 3}),
    ("SCHED-02", "scheduling", {"overlapping_runs": 2, "concurrent_oom_events": 0, "solo_oom_events": 0},
     {"concurrent_oom_events": 1}),
    ("SCHED-03", "scheduling", {"bounded_producer": True, "inflight_items": 2, "inflight_limit": 4,
                                "inflight_bytes": 120, "inflight_byte_limit": 200}, {"inflight_bytes": 201}),
    ("SCHED-04", "scheduling", {"requests_shared_quota": True, "rate_limit_responses": 1, "early_retries": 0},
     {"early_retries": 1}),
    ("SCHED-05", "scheduling", {"mixed_priority": True, "interactive_wait_ms": 20, "interactive_limit_ms": 25},
     {"interactive_wait_ms": 26}),
    ("SCHED-06", "scheduling", {"allocation_released": True, "held_during_wait_ms": 0, "other_run_waiting": True},
     {"held_during_wait_ms": 20}),
    ("SCHED-07", "scheduling", {"startup_ms": 5, "work_ms": 30, "longest_shard_ms": 12, "shards": 3},
     {"longest_shard_ms": 28}),
])
def test_resource_rules_have_independent_healthy_and_fault_cases(rule, group, healthy, defect):
    other = {"scheduling": {"other_run_waiting": True}} if rule == "INF-11" else {}
    assert _rules(_measurement(), profiling={**other, group: healthy})[rule]["verdict"] == "pass"
    result = _rules(_measurement(), profiling={**other, group: {**healthy, **defect}})[rule]
    assert result["verdict"] == "warning"
    assert result["evidence"]["observations"][0]["event_id"] == "fixture"


def test_device_availability_and_platform_compatibility_are_independent():
    device = {"engine": "ctranslate2", "engine_version": "4.6.0", "host_backends": ["cuda"],
              "engine_backends": ["cuda"], "visible_backends": ["cuda"]}
    rules = _rules(_measurement(), observed="cuda", profiling={"device": device})
    assert rules["DEV-01"]["verdict"] == rules["DEV-05"]["verdict"] == "pass"
    hidden = _rules(_measurement(), observed=None, profiling={"device": {**device, "visible_backends": []}})
    assert hidden["DEV-01"]["verdict"] == "warning" and hidden["DEV-05"]["verdict"] == "needs_evidence"
    unsupported = _rules(_measurement(), observed=None, profiling={"device": {**device, "engine_backends": ["cpu"]}})
    assert unsupported["DEV-05"]["verdict"] == "warning" and unsupported["DEV-01"]["verdict"] == "needs_evidence"
    masked = {**device, "visible_backends": [], "visibility_masked": True}
    assert _rules(_measurement(), observed=None, profiling={"device": masked})["DEV-01"]["verdict"] == "not_applicable"


def test_transfer_warning_uses_completed_timing_only():
    def result(basis, transfer):
        return _rules(_measurement(timing_basis=basis, phases_ms={"transfer": transfer, "inference": 30}))["INF-06"]

    assert result("blocking_completion", 2)["verdict"] == "pass"
    assert result("synchronized_device", 34)["verdict"] == "warning"
    assert result("dispatch_only", 34)["verdict"] == "needs_evidence"


def test_backend_fingerprint_excludes_capacity_and_rejects_worker_authority_claims():
    raw = {
        "execution_device": {"observed": "cuda"},
        "execution_profiling": {
            "device": {"engine": "ctranslate2", "engine_version": "4.6.0",
                       "qualified_environment": "f" * 64, "driver_version": "1"},
            "inference": {"observed_precision": "float16"},
        },
    }
    request = {"model_revision": "model-revision", "host_device_evidence": {
        "driver_version": "616.87", "available_memory_bytes": 3000, "host_backends": ["cuda"],
    }}
    env = {"CUDA_VISIBLE_DEVICES": "0"}
    device = collect_backend_profiling(raw, request, "a" * 64, env)["device"]
    stamp = device["observed_environment"]
    assert device["driver_version"] == "616.87" and "qualified_environment" not in device
    assert "available_memory_bytes" not in device
    request["host_device_evidence"]["available_memory_bytes"] = 1000
    assert collect_backend_profiling(raw, request, "a" * 64, env)["device"]["observed_environment"] == stamp
    assert collect_backend_profiling(raw, request, "a" * 64, {"CUDA_VISIBLE_DEVICES": "1"})[
        "device"]["observed_environment"] != stamp
    request["host_device_evidence"]["driver_version"] = "617.25"
    assert collect_backend_profiling(raw, request, "a" * 64, env)["device"]["observed_environment"] != stamp


def test_worker_warning_proposes_batches_only_when_item_sizes_and_memory_are_known():
    profiling = {"device": {"available_memory_bytes": 300, "resident_memory_bytes": 48,
                            "bytes_per_unit_upper_bound": 3, "max_items_per_batch": 3,
                            "allocation_enforced": True}}
    data = _measurement(padding_units=90)
    warning = _rules(data, profiling=profiling)["INF-05"]
    proposal = warning["evidence"]["observations"][0]["capacity_projection"]
    assert proposal["unadmitted"] == [{"position": 4, "size": 100}]
    assert all(batch["projected_bytes"] <= 300 for batch in proposal["batches"])
    unscoped = _rules(data, profiling={})["INF-05"]
    assert "capacity_projection" not in unscoped["evidence"]["observations"][0]
