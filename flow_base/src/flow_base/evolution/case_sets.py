"""Immutable synthetic comparison cases and their operator-confirmed scope."""

import json
import re
from pathlib import Path

from ..blueprints.source import require
from ..outputs import reject_links
from ..runtime import atomic_json, digest

GROUPS = ("fixed", "holdout", "boundary")
VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
SET_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}")
ERROR = re.compile(r"[A-Z][A-Z0-9_]{0,79}")
MAX_BYTES = 2 * 1024**2


def _read(path):
    reject_links(path)
    require(path.suffix == ".json" and path.is_file() and path.stat().st_size <= MAX_BYTES,
            "案例集須為工作區內不超過 2 MiB 的 JSON。")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "案例集超過大小限制。")
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        require(False, "案例集 JSON 無法讀取。")


def _case(case, group):
    require(isinstance(case, dict) and isinstance(case.get("inputs"), dict)
            and set(case) <= {"inputs", "expected", "expected_error", "expected_result_status", "config", "replies"}
            and isinstance(case.get("config", {}), dict) and isinstance(case.get("replies", []), list)
            and all(isinstance(reply, dict) for reply in case.get("replies", [])),
            "案例需要輸入、獨立判準及可重放的設定。")
    fault = case.get("expected_error")
    if fault is None:
        require(isinstance(case.get("expected"), dict) and bool(case["expected"]), "案例須宣告預期具名成果。")
    else:
        require(group == "boundary" and isinstance(fault, str) and ERROR.fullmatch(fault)
                and fault not in {"INVALID_CONFIGURATION", "TEST_FAILED", "UNEXPECTED_ERROR", "TRIAL_PROCESS_EXIT"}
                and set(case).isdisjoint({"expected", "expected_result_status"}),
                "失敗邊界須提供唯一的具名錯誤判準。")
    if "expected_result_status" in case:
        require(case["expected_result_status"] in ("accepted", "rejected", "needs_review", "processed", "success"),
                "無法使用此品質判定。")


def _summary(workspace, document):
    from .comparison import case_content

    require(isinstance(document, dict)
            and set(document) == {"schema_version", "id", "version", "origin", "unseen_by_proposer", *GROUPS}
            and type(document["schema_version"]) is int and document["schema_version"] == 1
            and isinstance(document["id"], str) and SET_ID.fullmatch(document["id"])
            and isinstance(document["version"], str) and len(document["version"]) <= 40
            and VERSION.fullmatch(document["version"])
            and type(document["unseen_by_proposer"]) is bool
            and isinstance(document["origin"], str) and 0 < len(document["origin"].strip()) <= 240,
            "案例集須包含格式、識別碼、SemVer 及合成資料來源。")
    require(all(isinstance(document[group], list) for group in GROUPS)
            and 0 < sum(len(document[group]) for group in GROUPS) <= 20, "案例集須包含 1–20 組案例。")
    for group in GROUPS:
        for case in document[group]:
            _case(case, group)
    content = case_content(workspace.root, document)
    return {"id": document["id"], "version": document["version"], "sha256": digest(content),
            "origin": document["origin"], "groups": {group: len(document[group]) for group in GROUPS},
            "cases": {group: [digest(case) for case in content[group]] for group in GROUPS},
            "missing": [name for name, present in (("holdout", document["holdout"]),
                         ("independent_holdout_confirmation", document["unseen_by_proposer"])) if not present]}


def preview(service, state, source):
    require(isinstance(source, str) and source.strip(), "請指定一份本機案例集。")
    supplied = Path(source).expanduser()
    reject_links(service.workspace.root / supplied)
    path = service._path(supplied, allow_external=False)
    document = _read(path)
    summary = _summary(service.workspace, document)
    scope = digest([state["proposal_id"], state.get("base_source_hash"), state.get("candidate_key"), summary])
    return {"case_set": summary, "scope_sha256": scope, "purpose": "synthetic_comparison"}, document


def registry(workspace, reference):
    require(isinstance(reference.get("id"), str) and SET_ID.fullmatch(reference["id"])
            and isinstance(reference.get("version"), str) and len(reference["version"]) <= 40
            and VERSION.fullmatch(reference["version"]), "案例集參照無效。")
    target = workspace.runtime.home / "evolution_case_sets" / reference["id"] / (reference["version"] + ".json")
    reject_links(target)
    return target


def confirm(service, state, params):
    review, document = preview(service, state, params["case_set_file"])
    answer = params.get("case_set_user_text")
    require(params.get("case_set_scope_sha256") == review["scope_sha256"]
            and isinstance(answer, str) and 0 < len(answer.strip()) <= 4000,
            "請確認相同版本的案例集範圍並留下實際答覆。")
    summary = review["case_set"]
    workspace = service.workspace
    target = registry(workspace, summary)
    with workspace.runtime.lock("evolution-case-set:" + summary["id"] + "@" + summary["version"]):
        if target.exists():
            saved = _read(target)
            require(saved["summary"] == summary and _summary(workspace, saved["document"]) == summary,
                    "案例集版本內容或素材已改變，請建立新版本。")
        else:
            atomic_json(target, {"summary": summary, "document": document})
    return summary, document, {"scope_sha256": review["scope_sha256"], "user_text": answer,
                               "request_id": params["request_id"]}


def recheck(workspace, summary):
    target = registry(workspace, summary)
    body = _read(target)
    require(body["summary"] == summary and _summary(workspace, body["document"]) == summary,
            "案例集或本機素材已改變，請重新比較。")
