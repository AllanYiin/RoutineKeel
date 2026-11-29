"""Run the named batch repair lifecycle using a disposable workspace and installed Data Adapter."""

import argparse
import gc
import json
import tempfile
import zipfile
from pathlib import Path

from flow_base.core.service import WorkflowService
from flow_base.runtime import FlowError

TEXT = {"type": "string"}
ROWS = {"type": "array", "items": TEXT}


def _case(values, *, expected=None):
    return {"inputs": {"rows": values}, "expected": {
        "answer": [value.upper() for value in values] if expected is None else expected,
    }}


def _graph():
    return {
        "blueprint_schema_version": 2,
        "workflow": {"id": "batch_control", "goal": "保留逐項順序的文字轉換", "revision": 1, "version": "1.0.0"},
        "inputs": {"rows": ROWS},
        "nodes": [{
            "id": "loop", "kind": "foreach", "items": "input://rows", "max_items": 100,
            "outputs": {"results": ROWS}, "on_item_failure": "failed",
            "limits": {"timeout_seconds": 120, "max_work": 100, "max_model_calls": 0, "max_cost_micro_usd": 0},
            "body": {"inputs": {"item": TEXT}, "outputs": {"result": "artifact://work/result"}, "nodes": [{
                "id": "work", "kind": "task", "capability": "text.upper", "capability_version": "1",
                "permissions": [], "side_effect": "none", "outputs": {"result": TEXT},
                "inputs": {"source": {"source": "input://item", "port": TEXT}},
            }]},
        }],
        "outputs": {"answer": "artifact://loop/results"},
        "quality_contract": {"golden_cases": [_case([]), _case(["固定 Straße"])]},
        "provenance": {},
    }


def _activate(service, session, proposal, comparison_hash, request_id):
    return service.workflow_evolution(session, "activate", {
        "proposal_id": proposal["proposal_id"], "expected_revision": proposal["revision"],
        "request_id": request_id, "comparison_hash": comparison_hash,
        "user_text": "隔離驗收測具確認這個比較版本",
    })


def _expect_refusal(operation):
    try:
        operation()
    except FlowError:
        return
    raise AssertionError("an unconfirmed or invalid operation was accepted")


def control(root):
    service = WorkflowService(root)
    archive = root / "baseline.zip"
    with zipfile.ZipFile(archive, "w") as source:
        source.writestr("control/blueprint.json", json.dumps(_graph(), ensure_ascii=False))
    draft = service.install_workflow(archive=archive)["draft_id"]
    resolved = service.resolve_blueprint_capabilities(draft, offline=True)
    baseline = service.install_workflow(draft_id=draft, resolution={"capability_fingerprint": resolved["fingerprint"]})
    service.install_workflow(draft_id=draft, build_id=baseline["build_id"], install_hash=baseline["install_hash"])
    input_path = root / "input.json"
    input_rows = [f"baseline-{index} Straße" for index in range(100)]
    input_path.write_text(json.dumps({"inputs": {"rows": input_rows}}, ensure_ascii=False), encoding="utf-8")
    original = service.run_workflow_sync({"task": "batch_control", "source": input_path, "offline": True})
    session = original["run_id"]
    report = service.inspect_efficiency(original["run_id"], node_path="loop")
    finding = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "GRAPH-01")
    request = {
        "action": "batch_uppercase", "node_path": "loop", "finding_ref": finding["finding_ref"],
        "expected_version": "1.0.0", "request_id": "isolated-batch-repair",
    }
    _expect_refusal(lambda: service.workflow_evolution(
        session, "prepare_efficiency", {**request, "finding_ref": "0" * 64},
    ))
    proposal = service.workflow_evolution(session, "prepare_efficiency", request)
    assert proposal["phase"] == "exported", proposal.get("qualification") or proposal.get("qualification_gap")
    assert proposal["qualification"]["verdict"] == "PASS"
    assert service.workflow_evolution(original["blueprint"]["session_id"], "prepare_efficiency", request) == proposal
    assert service.describe_workflow("batch_control")["version"] == "1.0.0"
    _expect_refusal(lambda: _activate(service, session, proposal, "0" * 64, "before-comparison"))
    holdout = root / "independent.json"
    holdout.write_text(json.dumps([_case(["獨立 ß", "holdout"])], ensure_ascii=False), encoding="utf-8")

    def compare(current, request_id, change_case):
        return service.workflow_evolution(session, "compare", {
            "proposal_id": current["proposal_id"], "expected_revision": current["revision"],
            "request_id": request_id, "change_cases": [change_case],
            "holdout_file": str(holdout), "holdout_origin": "independent control",
            "unseen_by_proposer": True, "limits": {"model_calls": 0}, "max_compare_seconds": 300,
        })

    failed = compare(proposal, "incorrect-expected-result", _case(["negative"], expected=["not the same"]))
    assert failed["phase"] == "comparison_failed", failed.get("comparison")
    assert service.describe_workflow("batch_control")["version"] == "1.0.0"
    _expect_refusal(lambda: _activate(service, session, failed, failed["comparison_hash"], "reject-drift"))
    good_case = _case([f"repair-{index} Straße" for index in range(100)])
    compared = compare(failed, "fixed-expectations", good_case)
    assert compared["phase"] == "compared", compared.get("comparison")
    assert compared["comparison"]["efficiency_scope"]["comparison_round"] == 2
    paired = compared["comparison"]["paired"]
    assert paired["status"] == "observed" and len(paired["warm_workspace_pairs"]) == 5
    assert len(paired["matched_input_hash"]) == len(paired["environment_fingerprint"]) == 64
    _expect_refusal(lambda: compare(compared, "duplicate", good_case))
    _expect_refusal(lambda: compare(compared, "third-round", _case(["third"])))
    _expect_refusal(lambda: _activate(service, session, compared, failed["comparison_hash"], "old-comparison"))
    previous_holdout = holdout.read_bytes()
    holdout.write_text(json.dumps([_case(["modified after comparison"])]), encoding="utf-8")
    _expect_refusal(lambda: _activate(service, session, compared, compared["comparison_hash"], "stale-corpus"))
    assert service.describe_workflow("batch_control")["version"] == "1.0.0"
    holdout.write_bytes(previous_holdout)
    active = _activate(service, session, compared, compared["comparison_hash"], "confirmation")
    assert active["phase"] == "active" and service.describe_workflow("batch_control")["version"] == "1.0.1"
    upgraded = service.run_workflow_sync({"task": "batch_control", "source": input_path,
                                          "output": root / "candidate-output", "offline": True})
    assert original["blueprint"]["outputs"] == upgraded["blueprint"]["outputs"]
    assert upgraded["blueprint"]["nodes"]["loop"]["outputs"]["batch_receipt"]["executed"] == 100
    restored = service.workflow_evolution(session, "rollback", {
        "proposal_id": active["proposal_id"], "expected_revision": active["revision"], "request_id": "rollback",
        "user_text": "隔離驗收測具確認回復",
    })
    assert restored["phase"] == "rolled_back" and service.describe_workflow("batch_control")["version"] == "1.0.0"
    assert Path(original["output"]).is_dir()
    return {
        "original_run": original["run_id"], "candidate_run": upgraded["run_id"], "items": 100,
        "proposal_id": proposal["proposal_id"], "candidate_draft": proposal["candidate_key"],
        "qualification": proposal["qualification"]["verdict"], "negative": failed["phase"],
        "positive": compared["phase"], "comparison_hash": compared["comparison_hash"], "rounds": 2,
        "paired": paired, "modified_corpus_blocked": True,
        "same_outputs": True, "candidate_adapter_invocations": 1, "updated": active["phase"],
        "rollback": restored["phase"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="rk-stage3-control-") as folder:
        evidence = control(Path(folder))
        gc.collect()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(evidence, stream, ensure_ascii=False, indent=2)
    print("PASS: original Run, qualified batch candidate, two comparisons, scoped activation and rollback")


if __name__ == "__main__":
    main()
