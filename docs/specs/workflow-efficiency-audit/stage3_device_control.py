"""Exercise configured-device requalification using an independent CPU fixture."""

import argparse
import gc
import json
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flow_base.core.service import WorkflowService
from flow_base.graph.qualification import complete_bindings
from flow_base.runtime import FlowError

IDENT = "fixture.device_echo"
DISTRIBUTION = "routinekeel-efficiency-device-control"
TEXT = {"type": "string"}


def install_fixture():
    prefix = Path(sys.prefix).resolve()
    if not prefix.name.startswith("rk-stage3-control-env-") or sys.prefix == sys.base_prefix:
        raise ValueError("device control requires a disposable verification environment")
    site = prefix / "Lib" / "site-packages" if sys.platform == "win32" else (
        prefix / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    )
    module = site / "rk_device_control.py"
    manifest = site / "rk_device_control.adapters.json"
    record = site / "routinekeel_efficiency_device_control-1.0.0.dist-info"
    record.mkdir()
    module.write_text(
        'def echo(data, params):\n'
        '    if params["device"] != "cpu":\n'
        '        raise ValueError("fixture only supports its original CPU selection")\n'
        '    return {"answer": data["source"].upper(), "actual_device": "cpu"}\n',
        encoding="utf-8",
    )
    manifest.write_text(json.dumps({IDENT: {
        "id": IDENT, "version": "1.0.0", "capability": "fixture.text_device", "capability_version": "1.0.0",
        "provider_version": "1.0.0", "locus": "local_runtime", "tool": IDENT, "distribution": DISTRIBUTION,
        "inputs": {"source": TEXT}, "outputs": {"answer": TEXT, "actual_device": TEXT}, "permissions": [],
        "side_effect": "none", "network": False, "platforms": ["win32", "linux", "darwin"],
        "max_cost_micro_usd": 0,
    }}), encoding="utf-8")
    (record / "METADATA").write_text(f"Name: {DISTRIBUTION}\nVersion: 1.0.0\n", encoding="utf-8")
    (record / "entry_points.txt").write_text(
        f"[routinekeel.portable_adapters]\n{IDENT}=rk_device_control:echo\n", encoding="utf-8",
    )
    (record / "RECORD").write_text(
        "rk_device_control.py,,\nrk_device_control.adapters.json,,\n", encoding="utf-8",
    )


def _case(text):
    return {"inputs": {"text": text}, "expected": {"answer": text.upper(), "device": "cpu"}}


def _graph():
    return {
        "blueprint_schema_version": 2, "graph_contract_version": "2.3",
        "workflow": {"id": "device_control", "goal": "沿已選定裝置重驗本機文字能力", "revision": 1, "version": "1.0.0"},
        "inputs": {"text": TEXT},
        "nodes": [{
            "id": "device", "kind": "task", "capability": "fixture.text_device", "capability_version": "1.0.0",
            "inputs": {"source": {"source": "input://text", "port": TEXT}},
            "outputs": {"answer": TEXT, "actual_device": TEXT}, "parameters": {"device": "cpu"},
            "permissions": [], "side_effect": "none",
            "capability_requirement": {
                "id": "device", "capability": "fixture.text_device", "version": "1.0.0", "required": True,
                "portability": "pinned", "pinned_adapter": f"{IDENT}@1.0.0", "execution_loci": ["local_runtime"],
            },
        }],
        "outputs": {"answer": "artifact://device/answer", "device": "artifact://device/actual_device"},
        "quality_contract": {"golden_cases": [_case("fixed")], "adapter_cases": {"device": [
            {"id": "device-proof", "inputs": {"source": "device"}, "expected": {"answer": "DEVICE", "actual_device": "cpu"}},
            {"id": "device-unicode", "inputs": {"source": "ß Café"}, "expected": {"answer": "SS CAFÉ", "actual_device": "cpu"}},
        ]}},
        "provenance": {},
    }


def control(root):
    service = WorkflowService(root)
    archive = root / "source.zip"
    with zipfile.ZipFile(archive, "w") as packed:
        packed.writestr("control/blueprint.json", json.dumps(_graph(), ensure_ascii=False))
    draft = service.install_workflow(archive=archive)["draft_id"]
    qualified = complete_bindings(service.workspace, draft, {"device": f"{IDENT}@1.0.0"}, {}, offline=True)
    proof = qualified["outcomes"]["device"]["report"]
    assert proof["verdict"] == "PASS", proof
    work = service.blueprint_completion("start", payload={
        "draft_id": draft, "intent": "build", "request_id": "original-device-control", "offline": True,
    })
    work_id = work["work_id"]
    current = service.inspect_efficiency(work_id=work_id)
    finding = next(row for row in current["assessment"]["findings"] if row["rule_id"] == "DEV-02")
    request = {
        "action": "requalify_device", "node_path": "device", "finding_ref": finding["finding_ref"],
        "request_id": "requalify-original-cpu", "expected_version": "1.0.0",
    }
    scope = {"finding_ref": finding["finding_ref"], "user_text": "隔離測具暫准延後裝置重驗"}
    waiver = service.workflow_evolution(work_id, "efficiency_waiver", {
        **scope, "action": "grant", "owner": "CPU 測具負責人", "reason": "等待隔離 CPU 試做",
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
    })
    try:
        service.workflow_evolution(work_id, "prepare_efficiency", request)
    except FlowError as error:
        assert "例外" in str(error)
    else:
        raise AssertionError("active waiver did not suspend preparation for its finding")
    closed = service.workflow_evolution(work_id, "efficiency_waiver", {
        **scope, "action": "revoke", "waiver_id": waiver["waiver_id"], "work_revision": current["revision"],
    })
    assert closed["event"] == "revoked"
    assert service.workflow_evolution(work_id, "efficiency_waiver", {
        "action": "history", "finding_ref": finding["finding_ref"], "work_revision": current["revision"],
    }) == [waiver, closed]
    proposal = service.workflow_evolution(work_id, "prepare_efficiency", request)
    assert proposal["phase"] == "exported", proposal.get("qualification") or proposal.get("qualification_gap")
    assert proposal["qualification"]["verdict"] == "PASS"
    assert proposal["efficiency_repair"]["adapter"] == f"{IDENT}@1.0.0"
    assert proposal["candidate_key"] != draft and proposal["base_wheel_hash"] is None
    holdout = root / "independent.json"
    holdout.write_text(json.dumps([_case("獨立 CPU")], ensure_ascii=False), encoding="utf-8")
    compared = service.workflow_evolution(work_id, "compare", {
        "proposal_id": proposal["proposal_id"], "expected_revision": proposal["revision"],
        "request_id": "device-comparison", "change_cases": [_case("control-ß")],
        "holdout_file": str(holdout), "holdout_origin": "independent CPU fixture",
        "unseen_by_proposer": True, "limits": {"model_calls": 0}, "max_compare_seconds": 240,
    })
    assert compared["phase"] == "compared", compared.get("comparison")
    assert compared["comparison"]["paired"]["status"] == "observed"
    assert service.workspace.discover(read_only=True).get("device_control") is None
    return {"scope": "isolated CPU control", "original_work": work_id, "base_draft": draft,
            "waiver_events": [waiver["event"], closed["event"]],
            "candidate_draft": proposal["candidate_key"], "qualification": "PASS",
            "comparison": compared["phase"], "paired": compared["comparison"]["paired"], "installed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    install_fixture()
    with tempfile.TemporaryDirectory(prefix="rk-stage3-device-") as folder:
        evidence = control(Path(folder))
        gc.collect()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(evidence, stream, ensure_ascii=False, indent=2)
    print("PASS: original work, fresh configured CPU qualification, isolated comparison and no installation")


if __name__ == "__main__":
    main()
