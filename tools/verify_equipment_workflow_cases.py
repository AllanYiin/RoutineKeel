"""Replay the existing equipment fixtures without opening an Outlook connection."""

import argparse
import csv
import io
import json
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from flow_base.blueprints.sessions import Assets
from flow_base.graph.base_steps import execute_local_step
from flow_base.runtime import atomic_json, digest
from flow_base.workspace import Workspace


def read_graph(path):
    with ZipFile(path) as archive:
        return json.loads(archive.read("design/blueprint.json"))


def run_case(root, nodes, case, adapters, outlook, delivery):
    context = case["inputs"]["run_context"]
    scenario = context["scenario"]
    assert context["source_profile"] == "isolated_test" and context["transport"] == "local_test_double"
    workflow = Workspace(root)
    assets = Assets(workflow.runtime)
    source = {"run_context": context, "start_context": {"intent": "run_maintenance_check"}}

    def read(node):
        return adapters.read_tsv(source, nodes[node]["parameters"])["table"]

    settings = read("read_notification_settings")
    checked = adapters.classify_due({
        "equipment_table": read("read_equipment_register"),
        "maintenance_table": read("read_maintenance_tracking"),
        "settings_table": settings,
    }, nodes["classify_due"]["parameters"])
    history = adapters.read_notification_history(
        {"run_context": context, "settings_table": settings}, nodes["read_notification_history"]["parameters"],
        assets=assets,
    )["notification_history"]
    left = checked["checked_rows"]
    if scenario == "reconciliation-mismatch":
        left = {**left, "device_ids": [*left["device_ids"], "fixture-injected-difference"]}
    plan, _ = execute_local_step(workflow, "base.reconciliation.plan", {}, nodes["plan_reconciliation"]["parameters"])
    reconciliation, _ = execute_local_step(workflow, "base.reconciliation.run", {
        "left": left, "right": checked["source_rows"], "plan": plan["plan"],
    }, {})
    decision = adapters.decide_notice({
        "assessment": checked["assessment"], "notification_history": history,
        "reconciled": reconciliation["matched"], "settings_table": settings,
    }, nodes["decide_notice"]["parameters"])
    transport = None
    if decision["eligible"]:
        mail = adapters.prepare_mail({
            "assessment": checked["assessment"], "decision": decision["decision"],
            "recipients_table": read("read_email_recipients"), "settings_table": settings,
        }, nodes["prepare_mail"]["parameters"])["mail_request"]
        if mail["status"] == "ready" and scenario in {"outlook-unavailable", "log-write-unavailable"}:
            # Inject a failure at the permissioned transport boundary, before any dispatch.
            reason = "outlook_unavailable" if scenario == "outlook-unavailable" else "log_write_unavailable"
            outcome = {"status": reason, "outlook_submissions": 0}
            transport = "simulated_preflight_failure"
        else:
            result = outlook.qualification_result({"mail_request": mail, "run_context": {
                "source_profile": context["source_profile"], "transport": context["transport"],
            }}, "a" * 64)
            outcome, transport = result["outcome"], "simulated_adapter_receipt"
    else:
        outcome = adapters.skip_mail({"decision": decision["decision"]}, {})["outcome"]
    prepared = delivery.prepare_run_results({
        "assessment": checked["assessment"], "outcome": outcome,
        "reconciliation": reconciliation["report"], "run_context": context,
    }, nodes["prepare_run_results"]["parameters"], assets=assets)
    session = workflow.runtime.home / "blueprint_jobs" / ("job_" + "a" * 32)
    atomic_json(session / "state.json", {"run_id": "fixture-run"})
    checkpoint = session / "steps" / "write"
    summary = delivery.write_notification_log(
        {"run_context": context, "run_summary": prepared["run_summary"]}, {},
        assets=assets, checkpoint_dir=None if scenario == "log-write-unavailable" else checkpoint,
    )["summary"]
    assert assets.resolve(prepared["tracking_report"]).is_file()
    expected = case["expected"]["summary"]
    failures = [key for key, value in expected.items() if summary.get(key) != value]
    return {"case": case["id"], "passed": not failures, "different_fields": failures,
            "differences": {key: {"expected": expected[key], "actual": summary.get(key)} for key in failures},
            "status": summary["status"], "transport": transport}


def draft_due_tomorrow(fixtures, adapters):
    read_fixture = fixtures.source_bytes

    def make_fixture(scenario, filename):
        raw = read_fixture(scenario, filename)
        if scenario != "draft" or filename != fixtures.TRACKING:
            return raw
        # Exercise the same business expectation with an independently controlled upcoming date.
        data = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter="\t"))
        assert len(data) == 2
        previous_date = adapters.parse_date(data[1][2])
        data[1][2] = (previous_date + timedelta(days=1)).isoformat()
        buffer = io.StringIO(newline="")
        csv.writer(buffer, delimiter="\t").writerows(data)
        return buffer.getvalue().encode("utf-8")

    return patch.object(fixtures, "source_bytes", make_fixture)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--revised", type=Path, required=True)
    parser.add_argument("--adapters", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    original, revised = read_graph(args.original), read_graph(args.revised)
    assert original["quality_contract"] == revised["quality_contract"]
    original_cases = original["quality_contract"]["golden_cases"]
    assert len(original_cases) == 20
    nodes = {node["id"]: node for node in revised["nodes"]}
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(args.adapters / "delivery"), str(args.adapters)]
    from types import SimpleNamespace

    import equipment_outlook
    from equipment_delivery import prepare_run_results, write_notification_log
    from rk_equipment_adapters import equipment_fixtures, equipment_maintenance

    delivery = SimpleNamespace(prepare_run_results=prepare_run_results, write_notification_log=write_notification_log)
    with tempfile.TemporaryDirectory(prefix="rk-equip-", dir=args.output.parent, ignore_cleanup_errors=True) as scratch:
        cases = [run_case(Path(scratch) / case["id"], nodes, case,
                          equipment_maintenance, equipment_outlook, delivery) for case in original_cases]
        draft_case = next(case for case in original_cases if case["id"] == "draft")
        with draft_due_tomorrow(equipment_fixtures, equipment_maintenance):
            controlled_draft = run_case(Path(scratch) / "draft-due-tomorrow", nodes, draft_case,
                                        equipment_maintenance, equipment_outlook, delivery)
    report = {
        "status": "PASS" if all(case["passed"] for case in cases) else "FAIL",
        "quality_contract_sha256": digest(original["quality_contract"]),
        "cases": cases, "external_communications": 0,
        "controlled_draft_replay": {"fixture": "one device due the day after the isolated basis date", **controlled_draft},
        "scope": "original deterministic adapters, reconciliation, local delivery, and simulated Outlook receipts",
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "passed": sum(case["passed"] for case in cases),
                      "failed": [case for case in cases if not case["passed"]]}, ensure_ascii=False))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
