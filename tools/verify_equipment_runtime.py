"""Exercise the installed equipment Graph through Runtime with synthetic host replies."""

import argparse
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
from contextlib import ExitStack, redirect_stderr
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from flow_base.blueprints.trial import matches
from flow_base.core.service import WorkflowService
from flow_base.diagnostics import redact
from flow_base.graph.external import record_observation
from flow_base.graph.locking import copy_lock_for_trial
from flow_base.graph.qualification import graph_fingerprint
from flow_base.graph.session import GraphSession
from flow_base.runtime import FlowError, atomic_json, digest, sha256
from flow_base.workspace import Workspace
from routinekeel_contracts.graph_validator import validate_blueprint
from verify_equipment_workflow_cases import draft_due_tomorrow


WORKFLOW = "equipment-maintenance-notification"
FIXTURE_PROVIDER = {"source_profile": "isolated_test", "transport": "local_test_double"}


def stage_workspace(original_root, scratch, catalog_path):
    original = Workspace(original_root)
    source_folder = original.workflows_root / ("FLOW_" + WORKFLOW)
    manifest = json.loads((source_folder / "flow.json").read_bytes())
    if not isinstance(manifest["package"], str) or Path(manifest["package"]).name != manifest["package"]:
        raise ValueError("The source manifest must name a local wheel")
    wheel = source_folder / manifest["package"]
    if manifest["id"] != WORKFLOW or sha256(wheel) != manifest["sha256"]:
        raise ValueError("The source package does not match its equipment workflow manifest")
    with ZipFile(wheel) as archive:
        plan = json.loads(archive.read(manifest["module"] + "/plan.json"))
    test_workspace = scratch / "workspace"
    installed = test_workspace / "workflows" / source_folder.name
    installed.mkdir(parents=True)
    for source in (source_folder / "flow.json", wheel):
        shutil.copyfile(source, installed / source.name)
    service = WorkflowService(test_workspace)
    binding_name = digest(plan) + ".json"
    binding = json.loads((original.runtime.home / "blueprint_bindings" / binding_name).read_bytes())
    if digest(binding) != plan["bindings_hash"]:
        raise ValueError("The original lock does not match the installed workflow")
    atomic_json(service.workspace.runtime.home / "blueprint_bindings" / binding_name, binding)
    graph, _ = validate_blueprint(plan["graph"])
    for lock_hash in {item["lock_hash"] for item in binding.values() if "lock_hash" in item}:
        copy_lock_for_trial(original_root, test_workspace, graph_fingerprint(graph), lock_hash)

    inventory = json.loads(catalog_path.read_bytes())
    test_catalog = scratch / "host" / "catalog.json"
    names = {item.get("tool") for item in binding.values()}
    atomic_json(test_catalog, {
        "version": inventory["version"], "expires_at": inventory["expires_at"],
        "tools": {name: descriptor for name, descriptor in inventory["tools"].items() if name in names},
    })
    return service, plan, test_catalog


def task_payload(view, task):
    return {"revision": view["revision"], "task_id": task["id"],
            "scope_hash": task["scope_hash"], "payload_hash": task["payload_hash"]}


def simulated_outputs(dispatch, case, outlook):
    args = dispatch["arguments"]
    if dispatch["tool"] == "equipment.codex.intent":
        if args["invocation_text"] != case["inputs"]["invocation_text"]:
            raise ValueError("The intent request does not match the current synthetic case")
        return {"start_context": {"intent": "run_maintenance_check"}}
    if dispatch["tool"] != "equipment.codex.outlook":
        raise ValueError("No simulator is registered for the requested tool")
    mail = args["mail_request"]
    if any(not address.endswith("@example.invalid") for address in (*mail.get("to", []), *mail.get("cc", []))):
        raise ValueError("The simulator accepts only fixture email addresses")
    if case["id"] in {"outlook-unavailable", "log-write-unavailable"} and mail["status"] == "ready":
        status = case["id"].replace("-", "_")
        return {"outcome": {"status": status, "outlook_submissions": 0}}
    return outlook.qualification_result({"mail_request": mail, "run_context": FIXTURE_PROVIDER},
                                         dispatch["idempotency_key"])


def run_case(service, case, outlook, *, task_reference=WORKFLOW):
    context = case["inputs"]["run_context"]
    if any(context.get(key) != value for key, value in FIXTURE_PROVIDER.items()):
        raise ValueError("Runtime replay requires the isolated fixture inputs and transport")
    source = service.workspace.root / (case["id"] + ".json")
    atomic_json(source, {"inputs": case["inputs"]})
    request = {"task": task_reference, "source": source, "offline": True}
    report = service.run_workflow_sync(request)
    view = report["blueprint"]
    session = GraphSession(service.workspace.runtime, view["session_id"])
    seen = []
    while view["status"] != "complete" and len(seen) < 8:
        tasks = view.get("pending_tasks", [])
        if len(tasks) != 1:
            raise ValueError(f"Unexpected workflow state: {view['status']}")
        task, = tasks
        if task["kind"] == "authorize_external" and task["step"] == "outlook_mail":
            view = session.interact("authorize", {**task_payload(view, task),
                               "user_text": "同意執行合成通知測試"}, simulation=True)
            tasks = view.get("pending_tasks", [])
            task, = tasks
        if task["kind"] not in {"host", "external"}:
            raise ValueError(f"Unexpected task kind: {task['kind']}")
        view = session.interact("claim", task_payload(view, task), simulation=True)
        dispatch = view["dispatch"]
        outputs = simulated_outputs(dispatch, case, outlook)
        record_observation(service.workspace.root, dispatch["idempotency_key"], dispatch["scope_hash"],
                           "synthetic-equipment-" + case["id"], "succeeded", outputs)
        view = session.interact("complete", {**task_payload(view, task), "outputs": outputs}, simulation=True)
        seen.append(task["step"])
    if view["status"] != "complete":
        raise ValueError("The workflow did not reach completion in the synthetic host replay")
    atomic_json(source, {"session_id": session.id})
    delivered = service.run_workflow_sync({**request, "output": service.workspace.root / "results" / case["id"]})
    observed = delivered["blueprint"]["outputs"]
    expected = case["expected"]
    errors = [key for key in expected if key not in observed or not matches(observed[key], expected[key], session.assets)]
    return {"case": case["id"], "passed": not errors, "different_outputs": errors,
            "run_id": report["run_id"], "delivery_run_id": delivered["run_id"], "simulated_host_steps": seen,
            "summary_status": observed.get("summary", {}).get("status")}


def prepare_fixture(case, controlled, scope):
    scenario = case["id"]
    if scenario == "draft" and controlled:
        from rk_equipment_adapters import equipment_fixtures, equipment_maintenance

        scope.enter_context(draft_due_tomorrow(equipment_fixtures, equipment_maintenance))
        return "one_day_until_due"
    if scenario == "reconciliation-mismatch":
        from rk_equipment_adapters import equipment_maintenance

        classify = equipment_maintenance.classify_due

        def differing_result(*args, **kwargs):
            result = classify(*args, **kwargs)
            checked = result["checked_rows"]
            result["checked_rows"] = {**checked, "device_ids": [*checked["device_ids"], "fixture-injected-difference"]}
            return result

        scope.enter_context(patch.object(equipment_maintenance, "classify_due", differing_result))
        return "reconciliation_difference"
    if scenario == "log-write-unavailable":
        import equipment_delivery

        scope.enter_context(patch.object(equipment_delivery, "_write_log", side_effect=OSError("fixture log unavailable")))
        return "local_log_write_denied"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed-workspace", required=True, type=Path)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--adapters", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--controlled-fixtures", action="store_true", help="Use one due-soon device in the draft fixture")
    args = parser.parse_args()
    original = args.installed_workspace.resolve(strict=True)
    evidence = args.output.resolve()
    if evidence.is_relative_to(original) or any(not re.fullmatch(r"[a-z0-9-]+", case) for case in args.case):
        parser.error("The report must be outside the installed workspace and case names must be fixture IDs")
    evidence.parent.mkdir(parents=True, exist_ok=True)
    run_area = Path(tempfile.mkdtemp(prefix="equipment-runtime-", dir=evidence.parent)).resolve()
    site = original / ".venv" / "Lib" / "site-packages"
    if not site.is_dir():
        raise ValueError("This replay requires the installed Windows equipment adapter distributions")
    sys.path.append(str(site))
    sys.dont_write_bytecode = True
    simulator = importlib.util.spec_from_file_location("equipment_outlook_fixture", args.adapters / "equipment_outlook.py")
    outlook = importlib.util.module_from_spec(simulator)
    simulator.loader.exec_module(outlook)

    service, plan, catalog = stage_workspace(original, run_area, args.catalog)
    os.environ.pop("ROUTINEKEEL_HOST_SOURCES", None)
    os.environ.update(ROUTINEKEEL_HOST_CATALOG=str(catalog), FLOW_BASE_CODEX_SESSION_FILE=str(run_area / "no-session.jsonl"))
    cases = [case for case in plan["graph"]["quality_contract"]["golden_cases"]
             if not args.case or case["id"] in args.case]
    if not cases or (args.case and {case["id"] for case in cases} != set(args.case)):
        parser.error("One or more requested fixture cases were not found")
    rows = []
    result = {"scope": "installed Graph, offline Runtime, synthetic host receipts", "external_communications": 0,
              "quality_contract_sha256": digest(plan["graph"]["quality_contract"]), "workspace": str(service.workspace.root),
              "controlled_fixtures": args.controlled_fixtures, "status": "RUNNING", "cases": rows}
    atomic_json(evidence, result)
    for case in cases:
        injection = None
        try:
            with ExitStack() as fixture:
                injection = prepare_fixture(case, args.controlled_fixtures, fixture)
                with (run_area / "runtime.log").open("a", encoding="utf-8") as log, redirect_stderr(log):
                    row = run_case(service, case, outlook)
        except (FlowError, RuntimeError, ValueError, OSError, KeyError) as error:
            row = {"case": case["id"], "passed": False, "error": getattr(error, "code", type(error).__name__),
                   "message": redact(str(error))[:600]}
        if injection:
            row["fixture_injection"] = injection
        rows.append(row)
        atomic_json(evidence, result)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    result["status"] = "PASS" if all(row["passed"] for row in rows) else "FAIL"
    atomic_json(evidence, result)
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
