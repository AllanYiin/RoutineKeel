"""Read qualification evidence from an existing design or completion revision."""

import json
import re

from ..blueprints.completion_store import CompletionStore
from ..outputs import reject_links
from ..runtime import FlowError, digest
from ..usage import number
from .assessment import assessment_result
from .dispatch_assessment import static_expansion_finding
from .expansion import graph_expansion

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
    estimates = _draft_expansion(runtime, state.get("draft_id") or state.get("source_id"))
    planning = _planning_observations(runtime, state)
    watermark = digest([work_id, revision, qualifications, estimates, planning])
    return {
        "work_id": work_id,
        "revision": revision,
        "coverage": "qualification" if qualifications else "unknown",
        "evidence_watermark": watermark,
        "qualifications": qualifications,
        "graph_expansion": estimates,
        "planning_observations": planning,
        "assessment": assessment_result({"work_id": work_id, "revision": revision}, watermark, [
            static_expansion_finding(estimates),
            {"rule_id": "DEV-02", "rule_version": 1, "verdict": "needs_evidence",
             "scope": "target_qualification", "evidence": {"qualified_nodes": len(qualifications)}},
            {"rule_id": "GRAPH-08", "rule_version": 1, "scope": "verified_binding_and_search",
             "verdict": "pass" if any(row.get("reused_binding") or row.get("search_fingerprint") for row in planning)
             else "needs_evidence", "evidence": {"observations": planning}},
        ]),
    }


def _fingerprint(value):
    return value if isinstance(value, str) and _FINGERPRINT.fullmatch(value) else None


def _planning_observations(runtime, state):
    observations = []
    references = state.get("toolchain_searches") or {}
    for decision in state.get("portable_decisions") or ():
        key = decision.get("node")
        if not isinstance(key, str):
            continue
        planning = decision.get("toolchain_planning") or {}
        if (decision.get("status") == "bound" and decision.get("code") is None and decision.get("selected_adapter")
                and (not planning or planning.get("evaluated") == 0)):
            observations.append({"node_path": key, "reused_binding": True, "evaluated": 0})
            continue
        reference = _fingerprint(references.get(key))
        if reference is None or planning.get("search_id") != reference:
            continue
        try:
            path = runtime.home / "toolchain_searches" / (reference + ".json")
            reject_links(path)
            with path.open("rb") as source:
                raw = source.read(4_000_001)
            checkpoint = json.loads(raw) if len(raw) <= 4_000_000 else None
            if not isinstance(checkpoint, dict) or digest(checkpoint) != reference:
                continue
            result = checkpoint["result"]
            evaluated = number(result.get("evaluated"))
            if evaluated is None or evaluated != planning.get("evaluated"):
                continue
        except (FlowError, OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
        observations.append({"node_path": key, "reused_binding": False, "evaluated": evaluated,
                             "search_fingerprint": reference, "limited": result.get("status") == "search_limit_reached"})
    return observations


def _draft_expansion(runtime, draft_id):
    if not _fingerprint(draft_id):
        return []
    from ..workflow_sources import directory

    try:
        path = directory(runtime.home, draft_id) / "blueprint.json"
        if path.resolve() != path:
            return []
        with path.open("rb") as source:
            body = source.read(4_000_001)
        draft = json.loads(body) if len(body) <= 4_000_000 else None
    except (FlowError, OSError, ValueError, RuntimeError):
        return []
    if not isinstance(draft, dict) or draft.get("source_hash") != draft_id:
        return []
    return graph_expansion(draft.get("graph"))
