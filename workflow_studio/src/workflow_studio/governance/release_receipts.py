"""Stage evidence written by the Studio release transaction."""

from uuid import uuid4

from ..project.models import canonical_json
from ..project.service import now


def lookup_attempt(db, project_id, input_sha256):
    return db.execute(
        """SELECT r.status,r.payload_json FROM studio_release_handoff_receipts h
           JOIN studio_releases r USING(release_id)
           WHERE h.project_id=? AND h.input_sha256=? AND h.status='intent'
             AND r.status IN ('prepared','published') ORDER BY h.created_at DESC LIMIT 1""",
        (project_id, input_sha256),
    ).fetchone()


def record_intent(db, result, input_sha256):
    _append(db, result, input_sha256, "intent")


def record_outcome(db, result, status):
    intent = db.execute(
        "SELECT receipt_id,input_sha256 FROM studio_release_handoff_receipts WHERE release_id=? AND status='intent'",
        (result["release_id"],),
    ).fetchone()
    if intent:
        _append(db, result, intent["input_sha256"], status, intent["receipt_id"])


def _append(db, result, input_sha256, status, parent=None):
    evidence = {
        name: result[name]
        for name in (
            "workflow_id",
            "build_id",
            "approval_id",
            "package_hash",
            "manifest_hash",
        )
    }
    db.execute(
        """INSERT INTO studio_release_handoff_receipts(receipt_id,project_id,release_id,input_sha256,status,
           parent_receipt_id,created_at,evidence_json) VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(release_id,status) DO NOTHING""",
        (
            "receipt_" + uuid4().hex,
            result["project_id"],
            result["release_id"],
            input_sha256,
            status,
            parent,
            now(),
            canonical_json(evidence),
        ),
    )
