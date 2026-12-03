"""A workflow tool uses the durable queue and checks authority at dispatch."""

import asyncio
import json
import subprocess
import sys
from contextlib import closing

import pytest
from flow_base.core.conversation_cases import UserTurn
from flow_base.core.conversation_delivery import resolve_download
from flow_base.core.queue import QueueStore
from flow_base.core.service import WorkflowService
from flow_base.dynamic_tools.invocation import source_fingerprint
from flow_base.execution.queue_worker import run_queue_worker
from flow_base.runtime import FlowError
from mcp import Client, StdioServerParameters
from test_graph_builder import import_graph
from test_quality_feedback import quality_graph
from test_workflow_tool_registry import _enable, _install_test_graph

FIXTURE_TURN = UserTurn("tool-transport-fixture", "user-1", "執行測試流程")
MANAGED_ENTRY = (
    "from flow_base.cli import main; from flow_base.core.conversation_cases import UserTurn; "
    f"raise SystemExit(main(user_turn_source=lambda: UserTurn({FIXTURE_TURN.session_id!r}, "
    f"{FIXTURE_TURN.user_event_id!r}, {FIXTURE_TURN.text!r})))"
)


def managed_tool_case(workspace, workflow_id):
    service = WorkflowService(workspace, user_turn_source=lambda: FIXTURE_TURN)
    case = service.agent_workflow(case_action="open", workflow_id=workflow_id)
    return service, case["case_id"]


def managed_tool_cli(workspace, *arguments):
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-c",
            MANAGED_ENTRY,
            "--workspace",
            str(workspace),
            *map(str, arguments),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=45,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)["result"]


def _inputs(workspace):
    source = workspace / "tool-input.json"
    source.write_text(json.dumps({"inputs": {"text": "ok"}}), encoding="utf-8")
    _, manifest = _install_test_graph(workspace, source=quality_graph())
    service, case = managed_tool_case(workspace, "graph_alpha")
    activation = _enable(service.workflow_tools, f"graph_alpha@{manifest['version']}")
    contract = service.workflow_tools.describe(activation["tool_ref"])
    return (
        service,
        contract,
        {"source": source.name, "output": "tool-output"},
        activation,
        case,
    )


def _planned(service, contract, arguments, case_id=None):
    return service.plan_workflow_tool(
        contract["tool_ref"], contract["contract_sha256"], arguments, case_id=case_id
    )


def _submit(service, contract, planned, arguments, **context):
    return service.submit_workflow_tool(
        contract["tool_ref"],
        contract["contract_sha256"],
        planned["execution_spec_hash"],
        planned["scope_sha256"],
        arguments,
        **context,
    )


def test_cli_mcp_and_service_share_plan_and_execution_receipt(workspace):
    service, contract, arguments, _, case = _inputs(workspace)
    reference, signature = contract["tool_ref"], contract["contract_sha256"]
    cli_plan = managed_tool_cli(
        workspace,
        "workflow-tools",
        "plan",
        reference,
        "--contract-sha256",
        signature,
        "--input",
        arguments["source"],
        "--output",
        arguments["output"],
        "--case-id",
        case,
    )
    assert (
        cli_plan == _planned(service, contract, arguments, case) and cli_plan["ready"]
    )

    async def invoke():
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-B",
                "-c",
                MANAGED_ENTRY,
                "--workspace",
                str(workspace),
                "mcp-stdio",
                "--workflow-tools",
            ],
        )
        async with Client(params) as client:
            outcome = await client.call_tool(
                "submit_workflow_tool",
                {
                    "tool_ref": reference,
                    "contract_sha256": signature,
                    "execution_spec_hash": cli_plan["execution_spec_hash"],
                    "scope_sha256": cli_plan["scope_sha256"],
                    "arguments": arguments,
                    "case_id": case,
                },
            )
            envelope = json.loads(outcome.content[0].text)
            assert envelope["ok"], envelope
            return envelope["result"]

    queued = asyncio.run(invoke())
    assert queued == _submit(service, contract, cli_plan, arguments, case_id=case)
    repeated_by_cli = managed_tool_cli(
        workspace,
        "workflow-tools",
        "submit",
        reference,
        "--contract-sha256",
        signature,
        "--execution-spec-hash",
        cli_plan["execution_spec_hash"],
        "--scope-sha256",
        cli_plan["scope_sha256"],
        "--input",
        arguments["source"],
        "--output",
        arguments["output"],
        "--case-id",
        case,
    )
    assert repeated_by_cli == queued
    assert queued["receipt_id"] and queued["status"] == "queued"
    worker = run_queue_worker(workspace, once=True, poll_interval=0.01)
    assert worker["processed"] == 1
    result = service.get_workflow_status(queued["execution_id"])
    assert result["status"] == "succeeded"
    delivery = service.get_workflow_result(queued["execution_id"])[
        "conversation_delivery"
    ]
    assert delivery["status"] == "published", delivery
    (item,) = [
        row for row in delivery["artifacts"] if row["path"] == "artifacts/results.json"
    ]
    path = resolve_download(service, queued["execution_id"], item["reference"])
    outputs = json.loads(path.read_bytes())
    assert outputs == {"original": "ok", "upper": "OK"}
    assert (
        _submit(service, contract, cli_plan, arguments, case_id=case)["receipt_id"]
        == queued["receipt_id"]
    )


def test_revoked_and_changed_materials_stop_unclaimed_tool_runs(workspace):
    service, contract, arguments, activation, case = _inputs(workspace)
    original = _planned(service, contract, arguments, case)
    with pytest.raises(FlowError) as mismatched:
        _submit(
            service,
            contract,
            original,
            {**arguments, "output": "different"},
            case_id=case,
        )
    assert mismatched.value.code == "RUN_SPEC_MISMATCH"
    first = _submit(service, contract, original, arguments, case_id=case)
    Store = QueueStore(service.workspace.runtime)
    service.workflow_tools.deactivate(
        contract["tool_ref"], activation["record_version"], "local-fixture"
    )
    run_queue_worker(workspace, once=True, poll_interval=0.01)
    assert (
        Store.get(first["execution_id"])["error_code"] == "TOOL_AUTHORIZATION_REVOKED"
    )
    assert Store.get(first["execution_id"])["run_id"] is None

    _enable(service.workflow_tools, "graph_alpha@1.0.0")
    latest = _planned(service, contract, arguments, case)
    with pytest.raises(FlowError) as old_approval:
        _submit(service, contract, original, arguments, case_id=case)
    assert old_approval.value.code == "RUN_SPEC_MISMATCH"
    second = _submit(service, contract, latest, arguments, case_id=case)
    (workspace / arguments["source"]).write_text(
        json.dumps({"inputs": {"text": "changed since enqueue"}}), encoding="utf-8"
    )
    run_queue_worker(workspace, once=True, poll_interval=0.01)
    assert Store.get(second["execution_id"])["run_id"] is None
    assert Store.get(second["execution_id"])["error_code"] == "RUN_SPEC_MISMATCH"


def test_revocation_keeps_prior_claim_receipt_and_blocks_a_new_worker(workspace):
    service, contract, arguments, activation, case = _inputs(workspace)
    plan = _planned(service, contract, arguments, case)
    queued = _submit(service, contract, plan, arguments, case_id=case)
    execution_id = queued["execution_id"]
    store = QueueStore(service.workspace.runtime)
    claimed = store.claim(execution_id, "original-worker")
    assert claimed is not None and claimed["receipt_id"]

    service.workflow_tools.deactivate(
        contract["tool_ref"], activation["record_version"], "local-fixture"
    )
    replay = store.claim(execution_id, "original-worker")
    assert replay is not None and replay["receipt_id"] == claimed["receipt_id"]
    assert store.claim(execution_id, "replacement-worker") is None
    final = store.get(execution_id)
    assert final["error_code"] == "TOOL_AUTHORIZATION_REVOKED"
    assert final["run_id"] is None


def test_graph_tool_uses_trusted_case_and_same_scope_does_not_queue_again(tmp_path):
    service, draft, resolution = import_graph(tmp_path, quality_graph())
    build = service.install_workflow(draft_id=draft, resolution=resolution)
    service.install_workflow(
        draft_id=draft, build_id=build["build_id"], install_hash=build["install_hash"]
    )
    enabled = _enable(service.workflow_tools, "graph_copy@1.0.0")
    contract = service.workflow_tools.describe(enabled["tool_ref"])
    request = tmp_path / "request.json"
    request.write_text(json.dumps({"inputs": {"text": "ok"}}), encoding="utf-8")
    arguments = {"source": request.name, "output": "graph-output"}
    assert not _planned(service, contract, arguments)["ready"]

    current = UserTurn("dynamic-formal", "user-1", "製作")
    managed = WorkflowService(tmp_path, user_turn_source=lambda: current)
    case = managed.agent_workflow(case_action="open", workflow_id="graph_copy")[
        "case_id"
    ]
    plan = _planned(managed, contract, arguments, case)
    assert plan["ready"]
    first = _submit(managed, contract, plan, arguments, case_id=case)
    assert (
        managed.get_workflow_result(first["execution_id"])["conversation_delivery"][
            "status"
        ]
        == "in_progress"
    )
    assert managed.get_workflow_result(first["execution_id"])["artifacts"] == []

    current = UserTurn("dynamic-formal", "user-2", "查看進度")
    managed.agent_workflow(case_action="open", case_id=case)
    assert (
        _submit(managed, contract, plan, arguments, case_id=case)["receipt_id"]
        == first["receipt_id"]
    )
    with pytest.raises(FlowError) as forged:
        _submit(managed, contract, plan, arguments, case_id=case, repeat=True)
    assert forged.value.code == "HOST_USER_EVENT_REQUIRED"
    run_queue_worker(tmp_path, once=True, poll_interval=0.01)
    delivery = managed.get_workflow_result(first["execution_id"])[
        "conversation_delivery"
    ]
    assert delivery["status"] == "published" and delivery["case_id"] == case
    QueueStore(managed.workspace.runtime).check_workflow_tool_for_run(
        delivery["run_id"]
    )

    current = UserTurn("dynamic-formal", "user-3", "重做")
    managed.agent_workflow(case_action="open", case_id=case)
    repeated = _submit(managed, contract, plan, arguments, case_id=case, repeat=True)
    assert repeated["execution_id"] != first["execution_id"]
    assert (
        _submit(managed, contract, plan, arguments, case_id=case, repeat=True)[
            "receipt_id"
        ]
        == repeated["receipt_id"]
    )
    with closing(managed.workspace.runtime.connect()) as db:
        assert db.execute("SELECT count(*) FROM execution_queue").fetchone()[0] == 2
    managed.workflow_tools.deactivate(
        contract["tool_ref"], enabled["record_version"], "local-fixture"
    )
    with pytest.raises(FlowError) as revoked:
        QueueStore(managed.workspace.runtime).check_workflow_tool_for_run(
            delivery["run_id"]
        )
    assert revoked.value.code == "TOOL_AUTHORIZATION_REVOKED"
    assert (
        managed.get_workflow_result(first["execution_id"])["conversation_delivery"][
            "status"
        ]
        == "published"
    )


def test_graph_material_scope_blocks_reserved_request_fields_and_protected_paths(
    tmp_path,
):
    request = tmp_path / "request.json"
    request.write_text('{"inputs":{},"session_id":"job_existing"}', encoding="utf-8")
    with pytest.raises(FlowError) as reserved:
        source_fingerprint(tmp_path, request, "graph_request_json")
    assert reserved.value.code == "INVALID_CONFIGURATION"
    private = tmp_path / ".env"
    private.write_text("private data", encoding="utf-8")
    request.write_text('{"inputs":{"file":{"$file":".env"}}}', encoding="utf-8")
    with pytest.raises(FlowError) as protected:
        source_fingerprint(tmp_path, request, "graph_request_json")
    assert protected.value.code == "PERMISSION_DENIED"
    source = tmp_path / "image.txt"
    source.write_text("original material", encoding="utf-8")
    request.write_text('{"inputs":{"file":{"$file":"image.txt"}}}', encoding="utf-8")
    fingerprint = source_fingerprint(tmp_path, request, "graph_request_json")
    source.write_text("changed material", encoding="utf-8")
    assert source_fingerprint(tmp_path, request, "graph_request_json") != fingerprint
