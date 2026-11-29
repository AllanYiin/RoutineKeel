"""Evaluate device attribution and inference work using scoped Worker receipts."""

from . import device_assessment, scheduler_checks
from .batch_capacity import plan_padded_batches
from .worker_metrics import distribution

_DEVICE_CHECKS = {
    "DEV-01": device_assessment.visibility,
    "DEV-05": device_assessment.compatibility,
    "DEV-06": device_assessment.placement,
    "DEV-07": device_assessment.allocation,
    "DEV-09": device_assessment.environment,
}
_SCHEDULING_CHECKS = {
    "SCHED-01": scheduler_checks.cpu_threads,
    "SCHED-02": scheduler_checks.accelerator_contention,
    "SCHED-03": scheduler_checks.backpressure,
    "SCHED-04": scheduler_checks.provider_rate,
    "SCHED-05": scheduler_checks.interactive_wait,
    "SCHED-06": scheduler_checks.idle_allocation,
    "SCHED-07": scheduler_checks.sharding,
}


def inference_findings(report):
    performance = report.get("worker_performance") or {"coverage": "unknown", "workers": []}
    workers = performance["workers"]
    def evaluate(rule, check):
        return _finding(rule, performance, [
            (row, check(row, data) if (data := row.get("execution")) is not None else ("needs_evidence", {}))
            for row in workers
        ])

    return [
        *[_finding(rule, performance, [(row, check(row)) for row in workers])
          for rule, check in _DEVICE_CHECKS.items()],
        _finding("DEV-08", performance, [
            (row, _cpu_preference(row)) for row in workers
        ]),
        _attribution(report, performance),
        evaluate("INF-01", lambda _row, data: _reloads(data)),
        _finding("INF-02", performance, [(row, _training(row)) for row in workers]),
        _finding("INF-03", performance, [(row, _precision(row)) for row in workers]),
        evaluate("INF-04", lambda _row, data: _singleton_dispatch(data)),
        _finding("INF-05", performance, [(row, _padding(row)) for row in workers]),
        evaluate("INF-06", _transfers),
        evaluate("INF-07", _preparation),
        _finding("INF-08", performance, [(row, _requested_outputs(row)) for row in workers]),
        evaluate("INF-09", _compilation),
        evaluate("INF-10", lambda _row, data: _repeated_work(data)),
        _finding("INF-11", performance, [(row, _residency(row)) for row in workers]),
        *[_finding(rule, performance, [(row, _scheduling(row, check)) for row in workers])
          for rule, check in _SCHEDULING_CHECKS.items()],
        evaluate("QA-03", lambda _row, data: _timing(data)),
    ]


def _finding(rule_id, performance, rows):
    retained = [{"event_id": worker["event_id"], "verdict": state, **detail}
                for worker, (state, detail) in rows]
    verdicts = {item["verdict"] for item in retained}
    verdict = "needs_evidence"
    if "warning" in verdicts:
        verdict = "warning"
    elif performance["coverage"] == "observed" and "needs_evidence" not in verdicts:
        if "pass" in verdicts:
            verdict = "pass"
        elif verdicts == {"not_applicable"}:
            verdict = "not_applicable"
    return {"rule_id": rule_id, "rule_version": 1, "scope": "worker_observation",
            "verdict": verdict, "evidence": {"coverage": performance["coverage"], "observations": retained}}


def _attribution(report, performance):
    graph = report.get("graph") or {}
    remote_count = len(graph.get("external_operations", []))
    rows = []
    for worker in performance["workers"]:
        process = worker["worker_process"]
        detail = {"execution_locus": worker["execution_locus"], "process_identity": process["identity"],
                  "observed_device": worker["observed_device"]}
        cached = (worker.get("execution") or {}).get("counts", {})
        if cached.get("completed_items") == 0 and cached.get("cached_items", 0) > 0:
            state = "not_applicable"
        else:
            state = "pass" if process["identity"] and worker["observed_device"] else "needs_evidence"
        rows.append((worker, (state, detail)))
    finding = _finding("DEV-10", performance, rows)
    finding["evidence"]["opaque_external_operation_count"] = remote_count
    if remote_count:
        finding["verdict"] = "needs_evidence"
    elif not rows and report["device_coverage"] == "observed" and report["worker_devices"] and all(
        row["device_verdict"] == "not_applicable" for row in report["worker_devices"]
    ):
        finding["verdict"] = "not_applicable"
    return finding


def _cpu_preference(row):
    requested, observed = row["requested_device"], row["observed_device"]
    detail = {"requested_device": requested, "observed_device": observed,
              "reason": "explicit_cpu" if requested == "cpu" else None}
    if requested == observed == "cpu":
        return "pass", detail
    if observed is not None and observed != "cpu" and requested != "cpu":
        return "not_applicable", detail
    return "needs_evidence", detail


def _reloads(data):
    count = data["counts"]
    loads, items = count.get("model_loads"), count.get("completed_items")
    detail = {"model_loads": loads, "completed_items": items, "model_load_ms": data["phases_ms"].get("load")}
    if items == 0 and count.get("cached_items", 0) > 0:
        return "not_applicable" if loads == 0 else "needs_evidence", detail
    if loads is None or items is None or items < 3:
        return "needs_evidence", detail
    return ("warning" if loads >= 2 and loads * 2 >= items else "pass"), detail


def _singleton_dispatch(data):
    counts, phases = data["counts"], data["phases_ms"]
    batches, single = counts.get("batches"), counts.get("single_item_batches")
    handoff, inference = phases.get("handoff"), phases.get("inference")
    detail = {"batches": batches, "single_item_batches": single,
              "handoff_ms": handoff, "inference_ms": inference}
    if batches is None or single is None or batches < 3 or single > batches:
        return "needs_evidence", detail
    if single * 5 < batches * 4:
        return "pass", detail
    if handoff is None or inference is None or data["timing_basis"] == "dispatch_only":
        return "needs_evidence", detail
    return ("warning" if handoff >= inference else "pass"), detail


def _padding(row):
    data = row.get("execution") or {}
    counts = data.get("counts", {})
    padded, useful = counts.get("padding_units"), counts.get("useful_units")
    oom = _inference(row).get("oom_events")
    detail = {"padded_units": padded, "useful_units": useful, "unit": data.get("unit"), "oom_events": oom}
    if oom or padded is not None and useful is not None and padded > 0 and padded * 4 >= padded + useful:
        proposal = _batch_projection(row, data)
        if proposal is not None:
            detail["capacity_projection"] = proposal
        return "warning", detail
    if padded is None or useful is None or padded + useful == 0:
        return "needs_evidence", detail
    return "pass", detail


def _batch_projection(row, data):
    device = (row.get("profiling") or {}).get("device", {})
    available, resident, per_unit, limit = (device.get(key) for key in (
        "available_memory_bytes", "resident_memory_bytes", "bytes_per_unit_upper_bound", "max_items_per_batch",
    ))
    if (device.get("allocation_enforced") is not True or available is None or resident is None
            or not per_unit or not limit or data.get("sample_coverage") != "complete" or not data.get("item_samples")):
        return None
    return plan_padded_batches(
        [row["size"] for row in data["item_samples"]], available_bytes=available, resident_bytes=resident,
        bytes_per_unit=per_unit, max_items=limit,
    )


def _preparation(row, data):
    prepare, inference = (data["phases_ms"].get(key) for key in ("preparation", "inference"))
    observed = row["observed_device"]
    detail = {"preparation_ms": prepare, "inference_ms": inference, "observed_device": observed}
    if observed == "cpu":
        return "not_applicable", detail
    if observed is None or prepare is None or not inference or data["timing_basis"] == "dispatch_only":
        return "needs_evidence", detail
    return ("warning" if prepare >= inference else "pass"), detail


def _repeated_work(data):
    counts = data["counts"]
    processed, useful = counts.get("processed_units"), counts.get("useful_units")
    detail = {"processed_units": processed, "useful_units": useful, "unit": data["unit"]}
    if not processed or useful is None or useful > processed:
        return "needs_evidence", detail
    return ("warning" if (processed - useful) * 5 >= processed else "pass"), detail


def _timing(data):
    details = {"timing_basis": data["timing_basis"], "sample_coverage": data["sample_coverage"],
               "unit": data["unit"], **distribution(data)}
    if data["timing_basis"] == "dispatch_only":
        return "warning", details
    return ("pass" if details["median_ms"] is not None else "needs_evidence"), details


def _inference(row):
    return (row.get("profiling") or {}).get("inference", {})


def _training(row):
    prof = _inference(row)
    facts = {key: prof.get(key) for key in ("inference_only", "gradients_enabled", "training_mode")}
    if facts["inference_only"] is False:
        return "not_applicable", facts
    if facts["inference_only"] is True:
        if facts["gradients_enabled"] is True or facts["training_mode"] is True:
            return "warning", facts
        if facts["gradients_enabled"] is False and facts["training_mode"] is False:
            return "pass", facts
    return "needs_evidence", facts


def _precision(row):
    prof = _inference(row)
    requested, observed, available, conversions = (prof.get(key) for key in (
        "requested_precision", "observed_precision", "supported_precisions", "dtype_conversions",
    ))
    detail = {key: prof.get(key) for key in (
        "requested_precision", "observed_precision", "supported_precisions", "dtype_conversions", "conversion_ms",
    )}
    data = row.get("execution") or {}
    infer_ms = data.get("phases_ms", {}).get("inference")
    precision_matches = requested == observed or bool(
        requested in {"int8", "int16"} and observed and observed.startswith(requested + "_")
    )
    if requested and requested not in {"auto", "default"} and observed and not precision_matches:
        return "warning", detail
    if observed and available is not None and observed not in available or (
        conversions and conversions >= 2 and infer_ms and prof.get("conversion_ms", 0) * 5 >= infer_ms
    ):
        return "warning", detail
    if precision_matches and observed and (available is not None or prof.get("precision_verified") is True):
        return "pass", detail
    return "needs_evidence", detail


def _transfers(row, data):
    prof = _inference(row)
    phases = data["phases_ms"]
    transfer, compute = phases.get("transfer"), phases.get("inference")
    count, synchronizations = prof.get("transfer_count"), prof.get("device_synchronizations")
    detail = {"transfer_ms": transfer, "inference_ms": compute, "transfer_count": count,
              "device_synchronizations": synchronizations}
    if row.get("observed_device") == "cpu":
        return "not_applicable", detail
    if not row.get("observed_device") or transfer is None or not compute or data["timing_basis"] == "dispatch_only":
        return "needs_evidence", detail
    return ("warning" if transfer >= compute else "pass"), detail


def _requested_outputs(row):
    prof = _inference(row)
    requested, required = prof.get("requested_outputs"), prof.get("required_outputs")
    detail = {"requested_outputs": requested, "required_outputs": required,
              "output_contract_checked": prof.get("output_contract_checked")}
    if detail["output_contract_checked"] is not True or requested is None or required is None or requested < required:
        return "needs_evidence", detail
    return ("warning" if requested > required else "pass"), detail


def _compilation(row, data):
    prof = _inference(row)
    count, shapes = prof.get("compile_count"), prof.get("compiled_shapes")
    compile_ms, warmup = prof.get("compile_ms"), prof.get("warmup_ms")
    infer = data["phases_ms"].get("inference")
    detail = {"compile_count": count, "compiled_shapes": shapes, "compile_ms": compile_ms,
              "warmup_ms": warmup, "inference_ms": infer}
    if data["timing_basis"] == "dispatch_only" or None in (count, shapes, compile_ms, warmup) or not infer:
        return "needs_evidence", detail
    return ("warning" if count > shapes or compile_ms + warmup >= infer else "pass"), detail


def _residency(row):
    prof, sched = _inference(row), (row.get("profiling") or {}).get("scheduling", {})
    idle, evictions = prof.get("resident_idle_ms"), prof.get("evictions")
    waiting = sched.get("other_run_waiting")
    detail = {"resident_idle_ms": idle, "evictions": evictions, "other_run_waiting": waiting}
    if waiting and (idle or evictions):
        return "warning", detail
    if idle == evictions == 0 and waiting is not None:
        return "pass", detail
    return "needs_evidence", detail


def _scheduling(row, check):
    profiling = (row.get("profiling") or {}).get("scheduling", {})
    return check(profiling), profiling
