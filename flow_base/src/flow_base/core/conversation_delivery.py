"""Render a production result from its authoritative queue and delivery receipts."""
from __future__ import annotations

from contextlib import closing
from urllib.parse import quote

from ..runtime import FlowError, sha256
from .conversation_cases import cases_for
from .lifecycle import resolve_manifest_reference
from .service_queries import list_run_artifacts


def _reviewed_continuation(service, status):
    if status.get("delivery_status") != "withheld" or not status.get("run_id"):
        return status
    runtime = service.workspace.runtime
    with closing(runtime.connect()) as db:
        review = db.execute(
            "SELECT published.run_id FROM graph_previews preview "
            "JOIN graph_published published ON published.assessment_id=preview.assessment_id "
            "JOIN deliveries d ON d.run_id=published.run_id AND d.status='published' "
            "WHERE preview.run_id=? AND published.revision=( "
            "SELECT COALESCE(MAX(revision),0) FROM graph_feedback WHERE assessment_id=preview.assessment_id"
            ") ORDER BY d.published_at DESC LIMIT 1",
            (status["run_id"],),
        ).fetchone()
    if not review:
        return status
    actual = service.get_run_status(review["run_id"])
    return {**status, "root_run_id": status["run_id"], "run_id": review["run_id"],
            "status": actual["execution_status"], "result_status": actual["result_status"],
            "delivery_status": actual["delivery_status"]}


def conversation_result(service, status, case):
    if case:
        status = _reviewed_continuation(service, status)
    result = {
        **status, "result_available": False, "artifacts": [],
        "conversation_delivery": {"status": "blocked", "code": "FORMAL_CASE_RECEIPT_REQUIRED"},
    }
    if case is None:
        return result
    case_id = case["case_id"]
    if service.user_turn_source is not None:
        cases_for(service).status(case_id)
    result["case_id"] = case_id
    if status.get("run_id"):
        from .agent import from_run

        session_id = from_run(service.workspace.runtime, status.get("root_run_id") or status["run_id"])
        if session_id:
            result["blueprint_session_id"] = session_id

    def outcome(state, code):
        result["conversation_delivery"] = {"status": state, "code": code, "case_id": case_id}

    if status["status"] != "succeeded":
        failed = status["status"] in {"failed", "cancelled", "interrupted"}
        outcome("blocked" if failed else "in_progress", status.get("error_code") or "EXECUTION_PENDING")
        return result
    if status["result_status"] != "accepted" or status["delivery_status"] != "published":
        if status["result_status"] in {"blocked", "rejected"}:
            outcome("blocked", "QUALITY_REJECTED" if status["result_status"] == "rejected" else "QUALITY_BLOCKED")
        else:
            outcome("review_pending", "QUALITY_PENDING")
        return result
    try:
        artifacts = list_run_artifacts(service, status["run_id"], formal=True)
    except FlowError as exc:
        if exc.code != "DELIVERY_INVALID":
            raise
        outcome("blocked", exc.code)
        return result
    named = [item for item in artifacts if item["path"].startswith("artifacts/")]
    identities = {item["delivery_id"] for item in named}
    if len(identities) != 1:
        outcome("blocked", "DELIVERY_INVALID")
        return result
    delivery_id = identities.pop()
    outputs = [{**item, "reference": f"routinekeel://deliveries/{delivery_id}/{quote(item['path'])}"} for item in named]
    result.update(
        result_available=True, artifacts=outputs,
        conversation_delivery={"status": "published", "case_id": case_id, "run_id": status["run_id"],
                               "delivery_id": delivery_id, "artifacts": outputs},
    )
    return result


def resolve_download(service, execution_id, reference):
    """Resolve a name issued by the case result for a host-side download."""
    current = service.get_workflow_result(execution_id).get("conversation_delivery") or {}
    if current.get("status") != "published":
        raise FlowError("DELIVERY_INVALID", "目前沒有可下載的正式成品")
    item = next((row for row in current["artifacts"] if row["reference"] == reference), None)
    if item is None:
        raise FlowError("DELIVERY_INVALID", "下載引用與這次正式交付不符")
    runtime = service.workspace.runtime
    with closing(runtime.connect()) as db:
        manifest = db.execute(
            "SELECT a.manifest_json FROM deliveries d JOIN artifact_sets a ON a.artifact_set_id=d.artifact_set_id "
            "WHERE d.delivery_id=? AND d.run_id=? AND d.status='published'",
            (current["delivery_id"], current["run_id"]),
        ).fetchone()
    if manifest is None:
        raise FlowError("DELIVERY_INVALID", "正式交付已變更")
    parent = resolve_manifest_reference(runtime, manifest[0]).parent
    from ..outputs import reject_links

    path = parent / item["path"]
    reject_links(path)
    if not path.resolve().is_relative_to(parent.resolve()) or not path.is_file() or sha256(path) != item["sha256"]:
        raise FlowError("DELIVERY_INVALID", "下載檔案與本次正式交付指紋不符")
    return path
