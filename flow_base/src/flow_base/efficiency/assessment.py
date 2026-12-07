"""Efficiency rules evaluated only from their observed scope."""

from ..runtime import digest
from .cache_activity import cache_findings
from .cost_accounting import cost_findings
from .dispatch_assessment import dispatch_findings
from .graph_routes import route_findings
from .graph_work import graph_work_findings
from .inference_assessment import inference_findings
from .io_activity import io_findings
from .media_activity import media_findings
from .model_context import context_findings
from .model_work import model_work_findings
from .retrieval_activity import retrieval_findings
from .retry_activity import retry_findings
from .scheduling import queue_finding


def assess_run(report):
    from .collection_repair import finding as collection_finding

    devices = report["worker_devices"]
    graph = report.get("graph") or {}
    operations = graph.get("external_operations", [])
    direct = report["registered_workflow_api"]
    host = report["host_thread"]
    providers = [scope for operation in operations for scope in (
        operation["provider"], *(tool["provider"] for tool in operation["tool_submissions"]),
    )]
    finite = [scope for scope in providers if scope["provider_requests"] is not None]
    hidden = [row for row in operations if (row["provider"]["provider_requests"] or 0) > 1
              or any((tool["provider"]["provider_requests"] or 0) > 1 for tool in row["tool_submissions"])]
    mismatch = [row["event_id"] for row in devices if row["device_verdict"] == "device_mismatch"]
    examined = [row for row in devices if row.get("observed_device")
                and (row.get("requested_device") not in (None, "auto") or row.get("selected_device"))]
    has_device = report["device_coverage"] == "observed"
    device_verdict = "needs_evidence"
    if mismatch:
        device_verdict = "warning"
    elif has_device and devices:
        if all(row["device_verdict"] == "not_applicable" for row in devices):
            device_verdict = "not_applicable"
        elif examined:
            device_verdict = "pass"
    mixed, breakdown = _timing(devices)
    time_verdict = "needs_evidence"
    if mixed:
        time_verdict = "warning" if breakdown["cpu_share_percent"] > 50 else "pass"
    elif has_device and devices and all(row.get("observed_device") in (None, "cpu") for row in devices):
        time_verdict = "not_applicable"

    direct_known = direct["coverage"] == "observed"
    missing = sum(scope["provider_requests"] is None for scope in providers)
    missing += sum(_missing_provider_usage(row) for scope in providers for row in scope["requests"])
    missing += direct["pending_requests"]
    missing += int(direct["coverage"] == "partial" and not direct["pending_requests"])
    normalized = direct["normalized_receipts"] + sum(
        row["settlement_state"] == "final" and row["units"]["input_total"] is not None
        for scope in providers for row in scope["requests"]
    )
    rounds = [row for row in operations if row["local_model_rounds"]]
    worker_items = {}
    for row in devices:
        if row["scope"] == "worker_execution":
            action = row["worker_action"]
            worker_items[action] = worker_items.get(action, 0) + row["executed_items"]
    findings = [
        _finding("DEV-02", device_verdict, {"mismatch_event_ids": mismatch}),
        _finding("DEV-04", time_verdict, breakdown),
        _finding("TOOL-03", "warning" if hidden else "pass" if providers and len(providers) == len(finite)
                 else "needs_evidence", {"request_keys": [row["request_key"] for row in hidden]}),
        _finding("COST-01", "pass" if operations or direct_known else "needs_evidence", {
            "local_model_rounds_known": sum(len(row["local_model_rounds"]) for row in rounds) if rounds else None,
            "graph_claims_observed": len(operations) if operations else None,
            "nested_tool_submissions_known": sum(len(row["tool_submissions"]) for row in rounds) if rounds else None,
            "provider_scopes": len(finite),
            "worker_executed_items_by_action": worker_items,
        }),
        _finding("COST-02", "needs_evidence" if missing or (not direct_known and not finite) else "pass", {
            "direct_coverage": direct["coverage"], "host_attribution": host["run_attribution"],
            "opaque_provider_scopes": sum(scope["provider_requests"] is None for scope in providers),
        }),
        _finding("COST-03", "pass" if not missing and (direct_known or finite) else "needs_evidence",
                 {"missing_or_pending": missing}),
        _finding("COST-04", "pass" if normalized else "not_applicable" if direct_known and not operations
                 else "needs_evidence", {"normalized_receipts": normalized}),
        _finding("COST-05", "pass" if direct["deduplicated_receipts"] or any(row["requests"] for row in finite)
                 else "needs_evidence",
                 {"direct_replays": direct["deduplicated_receipts"]}),
        _finding("QA-04", "warning" if report["device_coverage"] == "partial" else "needs_evidence",
                 {"retention_coverage": report["device_coverage"], "paired_cost": None}),
    ]
    subject = {field: report[field] for field in ("run_id", "step_attempt_id", "node_path") if field in report}
    return assessment_result(subject, digest(report), [
        *findings[:-1], *dispatch_findings(report), *inference_findings(report), *cache_findings(report),
        *io_findings(report), *retry_findings(report), *context_findings(report), *model_work_findings(report),
        *retrieval_findings(report), *media_findings(report), *cost_findings(report), *graph_work_findings(report),
        *route_findings(report), *collection_finding(report),
        queue_finding(report.get("queue_observation", {})), findings[-1],
    ])


def _missing_provider_usage(row):
    if row["settlement_state"] != "final":
        return True
    input_tokens, output_tokens = row["units"]["input_total"], row["units"]["output"]
    if input_tokens is None and output_tokens is None and (row.get("metering") or {}).get("quantities"):
        return False
    return input_tokens is None or output_tokens is None


def assessment_result(subject, watermark, findings):
    """Bind a repairable finding to the exact read-only evidence it was evaluated against."""
    version = 2
    identity = digest([version, subject, watermark, findings])
    return {
        "policy_version": version,
        "assessment_id": identity,
        "subject": subject,
        "evidence_watermark": watermark,
        "findings": [{**finding, "finding_ref": digest([identity, index, finding])}
                     for index, finding in enumerate(findings)],
    }


def _finding(rule, verdict, evidence):
    return {"rule_id": rule, "rule_version": 1, "verdict": verdict, "scope": "run_observation", "evidence": evidence}


def _timing(devices):
    rows = [row for row in devices if row["scope"] == "worker_execution"
            and row.get("observed_device") and row.get("duration_ms") is not None
            and row.get("elapsed_ms") is not None]
    detail = {"scope": "sequential_observed_workers", "cpu_share_percent": None, "cpu_ms": None, "total_ms": None}
    if not any(row["observed_device"] == "cpu" for row in rows) or not any(
        row["observed_device"] != "cpu" for row in rows
    ):
        return False, detail
    processes = {row["process_id"] for row in rows}
    if len(processes) != 1 or None in processes:
        return False, detail
    last = -1
    for row in sorted(rows, key=lambda item: item["elapsed_ms"]):
        if row["elapsed_ms"] - row["duration_ms"] < last:
            return False, detail
        last = row["elapsed_ms"]
    total = sum(row["duration_ms"] for row in rows)
    if not total:
        return False, detail
    cpu = sum(row["duration_ms"] for row in rows if row["observed_device"] == "cpu")
    return True, {**detail, "cpu_share_percent": round(cpu * 100 / total, 2), "cpu_ms": cpu, "total_ms": total}
