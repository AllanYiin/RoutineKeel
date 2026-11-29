"""Require observed Graph behavior before attributing skipped model work."""

import pytest
from flow_base.efficiency.model_work import (
    _consumed_outputs,
    model_candidates,
    model_work_findings,
)


@pytest.mark.parametrize(("coverage", "outcome", "settlement", "expected"), [
    ("observed_nodes", "not_executed", None, "pass"),
    ("observed_nodes", "unknown", "unknown", "needs_evidence"),
    ("partial", "not_executed", None, "needs_evidence"),
    ("observed_nodes", "failed", "final", "warning"),
])
def test_model_short_circuit_does_not_hide_matching_model_receipts(coverage, outcome, settlement, expected):
    identity = {"graph_session_id": "job_" + "a" * 32, "node_path": "revise", "attempt": 1}
    findings = model_work_findings({"graph": {
        "coverage": coverage,
        "nodes": [{**identity, "model_short_circuit": {
            "reason": "revision_not_required", "model_capable_steps": 1, "model_calls": 0,
        }}],
        "external_operations": [
            {**identity, "attempt": 2, "outcome": "failed", "local_model_rounds": [{"settlement_state": "final"}]},
            {**identity, "outcome": outcome, "local_model_rounds": [{"settlement_state": settlement}]},
        ],
    }})
    finding = next(item for item in findings if item["rule_id"] == "LLM-02")
    assert finding["verdict"] == expected


def test_candidate_consumption_counts_selected_branch_and_judge_inputs():
    definitions = {
        "route": {"kind": "switch", "condition": {"source": "artifact://judge/result"}},
        "choose": {"kind": "join", "policy": "selected_branch", "switch": "route",
                   "branches": {"true": {"result": "artifact://primary/result"},
                                "false": {"result": "artifact://backup/result"}}},
        "judge": {"kind": "task", "inputs": {"proposal": {"source": "artifact://primary/result"}}},
    }
    records = {key: {"status": "succeeded"} for key in definitions}
    records["route"]["selected_route"] = "true"
    plan = {"graph": {"outputs": {"result": "artifact://choose/result"}}}
    assert _consumed_outputs(plan, definitions, records) == {"choose", "judge", "primary"}


def test_unused_costed_port_excludes_review_and_named_output_consumers():
    from flow_base.efficiency.graph_routes import (
        observed_consumers,
        route_findings,
        route_observation,
    )

    definitions = {"paid": {"id": "paid", "kind": "task"}, "review": {
        "id": "review", "kind": "human_review", "inputs": {"check": {"source": "artifact://paid/review"}},
    }}
    records = {"paid": {"status": "succeeded", "outputs": {"kept": "value", "review": "case", "unused": "unused"},
                        "usage": {"model_calls": 1}}, "review": {"status": "succeeded"}}
    plan = {"graph": {"outputs": {"result": "artifact://paid/kept"}}}
    consumed = observed_consumers(plan, definitions, records)
    assert consumed == {"paid": {"kept", "review"}}
    evidence = route_observation({"plan": plan, "nodes": records}, definitions["paid"], records["paid"], {},
                                 definitions, {}, consumed, None)
    findings = route_findings({"graph": {"nodes": [{"node_path": "paid", **evidence}]}})
    assert findings[0]["verdict"] == "warning"
    assert findings[0]["evidence"]["unused_costed_ports"] == [{"node_path": "paid", "evidence": ["unused"]}]


def test_candidate_inspection_skips_runs_with_ambiguous_evidence_references():
    state = {"plan": {"graph": {"outputs": {"answer": "artifact://primary/result"}}}}
    definitions = {"primary": {"kind": "task", "evidence": ["artifact://unstructured label"]}}
    records = {"primary": {"status": "succeeded"}}
    assert model_candidates(state, definitions, records, {}, {}) == {}
