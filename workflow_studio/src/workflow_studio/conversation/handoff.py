"""Reopen the original Studio result for a Runtime design request."""

import json
import re
from uuid import uuid4

from workflow_studio.contracts import StudioError

from ..project.models import canonical_json
from ..project.service import now
from .interviews import digest

ACTIONS = frozenset(
    {
        "create",
        "prepare_workflow_draft",
        "prepare_n8n_draft",
        "prepare_paradoxism_draft",
        "prepare_workflow_submission",
        "confirm_workflow_submission",
        "reply_batch",
        "attach",
    }
)


def _reference(db, action, project_id, result):
    if action == "attach":
        revision = db.execute(
            "SELECT version FROM studio_projects WHERE project_id=?", (project_id,)
        ).fetchone()[0]
        return {
            "revision": revision,
            "source_id": result["source_id"],
            "source_version": result["version"],
        }
    return {"revision": result["revision"]}


def _snapshot(db, project_id, revision):
    row = db.execute(
        """SELECT r.snapshot_json FROM studio_interview_revisions r
           JOIN studio_interviews i USING(session_id) WHERE i.project_id=? AND r.revision=?""",
        (project_id, revision),
    ).fetchone()
    if row is None:
        raise StudioError(
            "HANDOFF_RESULT_UNAVAILABLE", "Studio 的原始版次不可讀，請核對原工作收據。"
        )
    return json.loads(row[0])


def _result(studio, action, project_id, ref, db):
    if action == "attach":
        source = studio.sources.get(project_id, ref["source_id"], version=ref["source_version"])
        return {
            "source_id": source.source_id,
            "version": source.version,
            "preview": source.manifest,
        }
    state = _snapshot(db, project_id, ref["revision"])
    if action in {
        "prepare_workflow_draft",
        "prepare_n8n_draft",
        "prepare_paradoxism_draft",
        "prepare_workflow_submission",
    }:
        return state["blueprint_proposal"]
    if action == "confirm_workflow_submission":
        from .blueprints import submission_result

        return submission_result(studio, state)
    return state


def _envelope(row, ref):
    return {
        "schema_version": 1,
        "issuer": "studio",
        "stage": row["stage"],
        "receipt_id": row["receipt_id"],
        "operation_key": row["operation_key"],
        "work_id": row["work_id"],
        "input_sha256": row["input_sha256"],
        "parent_receipt_ids": [row["parent_receipt_id"]],
        "status": "committed",
        "created_at": row["created_at"],
        "project_id": row["project_id"],
        "studio_revision": ref["revision"],
        "studio_revision_id": f"{row['project_id']}:{ref['revision']}",
        "studio_revision_sha256": ref["authority_sha256"],
    }


def _legacy_revision(db, action, params):
    if action == "attach":
        return None
    if action == "create":
        return db.execute(
            "SELECT 1 FROM studio_interview_revisions WHERE request_id=?",
            ("create:" + params["request_id"],),
        ).fetchone()
    return db.execute(
        """SELECT 1 FROM studio_interview_revisions r
           JOIN studio_interviews i USING(session_id) WHERE i.project_id=? AND r.request_id=?""",
        (params["project_id"], params["request_id"]),
    ).fetchone()


def perform(studio, action, params, context, invoke):
    patterns = {
        "work_id": r"design_[a-f0-9]{32}",
        "operation_key": r"[a-f0-9]{64}",
        "input_sha256": r"[a-f0-9]{64}",
        "parent_receipt_id": r"receipt_[a-f0-9]{32}",
    }
    if (
        action not in ACTIONS
        or not isinstance(context, dict)
        or context.keys() != patterns.keys()
        or any(
            not isinstance(context[name], str) or not re.fullmatch(pattern, context[name])
            for name, pattern in patterns.items()
        )
    ):
        raise StudioError("INPUT_INVALID", "設計交接識別碼不符。")
    transport_sha = digest({"action": action, "params": params})
    stage = "studio." + action
    with studio.repository.transaction() as db:
        row = db.execute(
            "SELECT * FROM studio_handoff_receipts WHERE work_id=? AND operation_key=?",
            (context["work_id"], context["operation_key"]),
        ).fetchone()
        if row is not None:
            if (
                row["stage"] != stage
                or row["studio_input_sha256"] != transport_sha
                or any(row[field] != context[field] for field in patterns)
            ):
                raise StudioError("REVISION_CONFLICT", "同一設計交接已使用不同內容。")
            ref = json.loads(row["result_ref_json"])
            try:
                result = _result(studio, action, row["project_id"], ref, db)
            except (StudioError, OSError, KeyError, ValueError) as exc:
                raise StudioError(
                    "HANDOFF_RESULT_UNAVAILABLE", "Studio 原結果無法重建，請核對原工作收據。"
                ) from exc
            if digest(result) != row["result_sha256"]:
                raise StudioError(
                    "HANDOFF_RESULT_UNAVAILABLE", "Studio 原結果指紋不符，請核對原工作收據。"
                )
            return {**result, "handoff_receipt": _envelope(row, ref)}

        legacy = _legacy_revision(db, action, params)
        result = invoke()
        project_id = result.get("project_id") or params["project_id"]
        ref = _reference(db, action, project_id, result)
        ref["authority_sha256"] = digest(
            result if action == "attach" else _snapshot(db, project_id, ref["revision"])
        )
        if legacy:
            return {
                **result,
                "handoff_receipt": {
                    "status": "legacy_link",
                    "issuer": "studio",
                    "project_id": project_id,
                    "studio_revision": ref["revision"],
                    "studio_revision_id": f"{project_id}:{ref['revision']}",
                    "studio_revision_sha256": ref["authority_sha256"],
                },
            }
        row = {
            **context,
            "stage": stage,
            "studio_input_sha256": transport_sha,
            "receipt_id": "receipt_" + uuid4().hex,
            "created_at": now(),
            "project_id": project_id,
            "result_sha256": digest(result),
            "result_ref_json": canonical_json(ref),
        }
        db.execute(
            """INSERT INTO studio_handoff_receipts(
                receipt_id,project_id,work_id,stage,operation_key,input_sha256,studio_input_sha256,
                parent_receipt_id,created_at,result_ref_json,result_sha256)
               VALUES (:receipt_id,:project_id,:work_id,:stage,:operation_key,:input_sha256,:studio_input_sha256,
                       :parent_receipt_id,:created_at,:result_ref_json,:result_sha256)""",
            row,
        )
        return {**result, "handoff_receipt": _envelope(row, ref)}
