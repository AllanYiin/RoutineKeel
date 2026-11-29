"""Read qualification evidence from an existing design or completion revision."""

import re

from ..blueprints.completion_store import CompletionStore
from ..runtime import FlowError, digest
from ..usage import number

_WORK_ID = re.compile(r"(?:completion|design)_[a-f0-9]{32}")
_FINGERPRINT = re.compile(r"[a-f0-9]{64}")
_VERDICTS = {"PASS", "FAIL", "NOT_RUN"}


def inspect_work(runtime, work_id):
    if not isinstance(work_id, str) or not _WORK_ID.fullmatch(work_id):
        raise FlowError("INVALID_CONFIGURATION", "請提供有效的設計或補強工作識別碼")
    state = CompletionStore(runtime).read(work_id, read_only=True)
    qualifications = []
    for node, outcome in state.get("qualification", {}).items():
        report = outcome.get("report")
        if not isinstance(report, dict):
            continue
        cases = []
        for case in (report.get("conformance") or {}).get("cases", []):
            status = case.get("status")
            if status in _VERDICTS:
                cases.append({"case_id": case.get("id"), "status": status,
                              "elapsed_ms": number(case.get("elapsed_ms"))})
        qualifications.append({
            "node_path": node,
            "scope": "target_qualification",
            "verdict": report.get("verdict") if report.get("verdict") in _VERDICTS else None,
            "environment_fingerprint": _fingerprint(report.get("environment_fingerprint")),
            "case_fingerprint": _fingerprint(report.get("case_hash")),
            "cases": cases,
        })
    revision = state["revision"]
    return {
        "work_id": work_id,
        "revision": revision,
        "coverage": "qualification" if qualifications else "unknown",
        "evidence_watermark": digest([work_id, revision, qualifications]),
        "qualifications": qualifications,
    }


def _fingerprint(value):
    return value if isinstance(value, str) and _FINGERPRINT.fullmatch(value) else None
