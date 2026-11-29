"""Retain explicit advisory exceptions for an exact efficiency evidence revision."""

import re
from datetime import datetime, timezone

from ..blueprints.source import require
from ..runtime import atomic_json, digest, read_json

_FINGERPRINT = re.compile(r"[a-f0-9]{64}")
_ADVISORY = {"warning", "needs_evidence"}


def _path(runtime, subject, finding_ref):
    return runtime.home / "efficiency_waivers" / digest(subject) / (finding_ref + ".json")


def _history(path):
    try:
        return read_json(path)
    except FileNotFoundError:
        return []


def _timestamp(value):
    try:
        timestamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        timestamp = None
    require(timestamp is not None and timestamp.tzinfo is not None, "例外期限需要含時區的 ISO 8601 時間。")
    return timestamp.astimezone(timezone.utc)


def _status(record, now):
    if record["event"] == "revoked":
        return "revoked"
    return "active" if _timestamp(record["expires_at"]) > now else "expired"


def annotate(runtime, assessment):
    folder = runtime.home / "efficiency_waivers" / digest(assessment["subject"])
    if not folder.is_dir():
        return
    now = datetime.now(timezone.utc)
    for finding in assessment["findings"]:
        if finding["verdict"] not in _ADVISORY:
            continue
        history = _history(folder / (finding["finding_ref"] + ".json"))
        if history:
            latest = history[-1]
            finding["waiver"] = {"waiver_id": latest["waiver_id"], "status": _status(latest, now),
                                 "owner": latest["owner"], "expires_at": latest["expires_at"]}


def manage(service, origin, *, action, finding_ref, owner=None, reason=None, expires_at=None,
           user_text=None, node_path=None, attempt_id=None, work_revision=None, waiver_id=None):
    require(action in ("grant", "revoke", "history"), "無此效率例外操作。")
    require(isinstance(origin, str) and 0 < len(origin) <= 256, "需要例外的原工作識別碼。")
    require(isinstance(finding_ref, str) and _FINGERPRINT.fullmatch(finding_ref),
            "需要有效的效率發現指紋。")
    is_work = origin.startswith(("completion_", "design_"))
    subject = {"work_id": origin} if is_work else {"run_id": origin, "step_attempt_id": attempt_id}
    if is_work:
        require(node_path is None and attempt_id is None, "設計工作例外以當次工作修訂為範圍。")
        if action != "grant":
            require(type(work_revision) is int and work_revision >= 0,
                    "請提供例外收據上的設計工作修訂。")
            subject["revision"] = work_revision
    elif node_path is not None:
        subject["node_path"] = node_path

    if action == "grant":
        report = service.inspect_efficiency(**({
            "work_id": origin,
        } if is_work else {"run_id": origin, "node_path": node_path, "attempt_id": attempt_id}))
        assessment = report["assessment"]
        subject = assessment["subject"]
        finding = next((row for row in assessment["findings"] if row["finding_ref"] == finding_ref), None)
        require(finding is not None and finding["verdict"] in _ADVISORY,
                "例外只適用於目前證據上的效率提醒或待取證發現。")

    runtime = service.workspace.runtime
    path = _path(runtime, subject, finding_ref)
    if action == "history":
        return _history(path)
    require(isinstance(user_text, str) and 0 < len(user_text.strip()) <= 4096, "需要本次使用者實際回覆。")
    with runtime.state_lock("efficiency-waiver:" + digest([subject, finding_ref]), timeout=5):
        history = _history(path)
        now = datetime.now(timezone.utc)
        if action == "revoke":
            require(history and history[-1]["waiver_id"] == waiver_id, "效率例外已變更，請重讀收據。")
            last = history[-1]
            if last["event"] == "revoked":
                return last
            record = {**last, "event": "revoked", "revoked_at": now.isoformat(), "revocation_text": user_text}
        else:
            expiry = _timestamp(expires_at)
            require(expiry > now, "效率例外期限須晚於現在。")
            require(isinstance(owner, str) and 0 < len(owner.strip()) <= 256, "需要例外負責人。")
            require(isinstance(reason, str) and 0 < len(reason.strip()) <= 4096, "需要例外原因。")
            require(not history or _status(history[-1], now) != "active", "此發現已有生效中的效率例外。")
            record = {
                "event": "granted", "waiver_id": digest([subject, finding_ref, now.isoformat()]),
                "subject": subject, "finding_ref": finding_ref, "rule_id": finding["rule_id"],
                "rule_version": finding["rule_version"], "scope": finding["scope"],
                "invalidating_fingerprints": [assessment["evidence_watermark"], finding_ref],
                "owner": owner, "reason": reason, "user_text": user_text,
                "granted_at": now.isoformat(), "expires_at": expiry.isoformat(),
            }
        atomic_json(path, [*history, record])
        return record
