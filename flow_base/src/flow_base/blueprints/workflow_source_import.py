"""Persist redacted source reviews and open their editable, inert design work."""

import os
import re

from ..runtime import FlowError, atomic_json, digest, read_json
from ..studio import studio_request
from .source import require

OPERATIONS = {"preview_import_source", "apply_import_source", "import_source_status", "cancel_import_source"}
_IMPORT_ID = re.compile(r"import_[0-9a-f]{32}")


def _source_changed(import_id):
    return FlowError(
        "IMPORT_SOURCE_CHANGED", "選取來源已更新或無法讀取，請重新預覽。",
        retriable=True, affected_scope=import_id, next_action="preview_import_source", evidence_ref=import_id,
    )


def _inspect(service, path):
    return studio_request(service.workspace.root, "preview_n8n_source", {"relative": path})


def _attempt(runtime, import_id):
    require(isinstance(import_id, str) and _IMPORT_ID.fullmatch(import_id), "請指定來源匯入識別碼。")
    return runtime.home / "workflow_imports" / "attempts" / f"{import_id}.json"


def _record(path):
    if not path.is_file():
        raise FlowError("IMPORT_NOT_FOUND", "找不到這項來源匯入。")
    return read_json(path)


def _public(record, report, *, work=None):
    fields = {key: record[key] for key in ("import_id", "revision", "report_sha256", "previous_import_id")}
    return {
        **fields, "status": "cancelled" if record.get("cancelled") else report["status"],
        "source_sha256": report["source_sha256"], "profile": report["profile"], "issues": report["issues"],
        "issue_count": report["issue_count"],
        "redacted_preview": {key: report[key] for key in ("nodes", "edges", "diagram")},
        "executable": False,
        **({"work_id": work["work_id"], "design_revision": work["revision"]} if work else {}),
    }


def source_import(service, store, operation, body):
    runtime = service.workspace.runtime
    reports = runtime.home / "workflow_imports" / "reports"
    if (operation in {"preview_import_source", "apply_import_source"}
            and os.environ.get("ROUTINEKEEL_N8N_IMPORT_DISABLED") == "1"):
        raise FlowError("IMPORT_DISABLED", "n8n 來源匯入目前已關閉，可繼續查閱原有報告。")
    if operation != "import_source_status":
        request = body.get("request_id")
        require(isinstance(request, str) and request.strip() and len(request) <= 96
                and not request.startswith("internal:"), "請提供來源匯入請求識別碼。")
        try:
            request_sha256 = digest(body)
        except UnicodeError as error:
            raise FlowError("INVALID_CONFIGURATION", "來源匯入請求含不合法字符。") from error
    if operation == "preview_import_source":
        require(set(body) <= {"format", "path", "request_id", "previous_import_id"} and body.get("format") == "n8n"
                and isinstance(body.get("path"), str) and 0 < len(body["path"]) <= 1000,
                "請指定工作區內 n8n JSON 的相對路徑。")
        import_id = "import_" + digest(["n8n", request])[:32]
        target = _attempt(runtime, import_id)
        if target.is_file():
            record = _record(target)
            if record["request_sha256"] != request_sha256:
                raise FlowError("REVISION_CONFLICT", "此匯入請求識別碼已用於其他來源。")
        else:
            previous = body.get("previous_import_id")
            if previous is not None:
                _record(_attempt(runtime, previous))
            report = _inspect(service, body["path"])
            report_sha256 = digest(report)
            report_path = reports / f"{report_sha256}.json"
            if not report_path.is_file():
                atomic_json(report_path, report)
            record = {
                "import_id": import_id, "revision": 1, "report_sha256": report_sha256, "previous_import_id": previous,
                "source_path": body["path"], "request_sha256": request_sha256,
            }
            atomic_json(target, record)
    else:
        allowed = {"import_id"} if operation == "import_source_status" else {
            "import_id", "expected_revision", "report_sha256", "request_id",
        }
        require(set(body) == allowed, "來源匯入操作參數不符。")
        import_id = body["import_id"]
        target = _attempt(runtime, import_id)
        record = _record(target)

    report = _record(reports / f"{record['report_sha256']}.json")
    require(digest(report) == record["report_sha256"], "來源匯入校閱指紋不符。")
    if operation == "preview_import_source":
        return _public({**record, "revision": 1, "cancelled": False}, report)
    work_id = "design_" + digest(["source-import", import_id])[:32]
    work = store.observe(work_id)
    if operation in {"apply_import_source", "cancel_import_source"}:
        if record.get("cancelled") and operation == "cancel_import_source" and record["cancel_request"] == request_sha256:
            return _public(record, report)
        if operation == "apply_import_source" and work is not None:
            replay = store.replay(work_id, request, request_sha256)
            if replay is not None:
                return _public(record, report, work=replay)
            raise FlowError("REVISION_CONFLICT", "來源已開啟草案，請從原工作繼續。", work_id=work_id)
        if (type(body["expected_revision"]) is not int or body["expected_revision"] != record["revision"]
                or body["report_sha256"] != record["report_sha256"] or record.get("cancelled") or work is not None):
            raise FlowError("REVISION_CONFLICT", "請先重新讀取目前的來源匯入校閱。")
        if operation == "cancel_import_source":
            record.update(revision=record["revision"] + 1, cancelled=True, cancel_request=request_sha256)
            atomic_json(target, record)
        else:
            try:
                current = _inspect(service, record["source_path"])
            except FlowError as error:
                if error.code.startswith("IMPORT_SOURCE_") or error.code == "INPUT_INVALID":
                    raise _source_changed(import_id) from error
                raise
            if digest(current) != record["report_sha256"]:
                raise _source_changed(import_id)
            work = _create_work(service, store, work_id, record, report, request, request_sha256)
    return _public(record, report, work=work)


def _create_work(service, store, work_id, record, report, request, request_sha256):
    from .workflow_design import _save, _studio_handoff

    project, studio_revision, handoff = _studio_handoff(
        service, store, work_id, request, request_sha256, "create", {
            "name": "n8n 匯入草案", "task": "校閱並修訂匯入結構，按 RoutineKeel 流程確認及驗收。", "request_id": work_id,
        },
    )
    provenance = {
        "import_id": record["import_id"], "report_sha256": record["report_sha256"],
        "source_sha256": report["source_sha256"], "mapping_version": report["mapping_version"],
        "profile": report["profile"], "status": report["status"],
    }
    return _save(store, {"work_id": work_id}, {
        "intent": "build", "presentation": "conversation", "status": "drafting", "project_id": project["project_id"],
        "studio_revision": studio_revision, "source_import": provenance,
    }, request, request_sha256, handoff=handoff)
