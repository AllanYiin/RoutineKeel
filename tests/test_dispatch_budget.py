"""Stage 2 budget arbitration at the actual send boundary."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from flow_base.efficiency.budget import DispatchBudget
from flow_base.intent import model_intent
from flow_base.runtime import FlowError, Runtime, atomic_json, read_json
from flow_base.workspace import Workspace

COMMAND = """
import os
import sys
from pathlib import Path
from flow_base.efficiency.budget import DispatchBudget
from flow_base.runtime import FlowError, Runtime
home, key, mode = sys.argv[1:]
store = DispatchBudget(Runtime(Path(home)))
try:
    store.reserve(key, {"workspace":{"requests":1,"micro_usd":10}}, {"requests":1,"micro_usd":7,"tokens":40})
except FlowError as e:
    print(e.code)
else:
    if mode == "reserve-crash":
        print("reserved", flush=True)
        os._exit(16)
    if store.begin_send(key):
        print("send", flush=True)
        if mode == "crash":
            os._exit(17)
    else:
        print("already claimed")
"""


def test_two_processes_compete_for_one_dispatch_and_cannot_send_twice(tmp_path):
    runtime = Runtime(tmp_path / "share_states")
    budget = DispatchBudget(runtime)
    processes = [
        subprocess.Popen([sys.executable, "-c", COMMAND, str(runtime.home), f"operation-{index}", "normal"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        for index in range(2)
    ]
    responses = []
    for process in processes:
        with process:
            body, error = process.communicate(timeout=30)
            assert process.returncode == 0, error
            responses.append(body.strip())
    assert sorted(responses) == ["BUDGET_EXHAUSTED", "send"]
    row, = budget.pending()
    assert not budget.begin_send(row["request_key"])
    assert budget.committed("workspace") == {"requests": 1, "micro_usd": 7, "tokens": 40}


def test_exit_after_send_holds_risk_until_a_late_receipt_can_reconcile(tmp_path):
    runtime = Runtime(tmp_path / "share_states")
    budget = DispatchBudget(runtime)
    result = subprocess.run([sys.executable, "-c", COMMAND, str(runtime.home), "lost", "crash"],
                            capture_output=True, text=True, encoding="utf-8", timeout=30, check=False)
    assert result.returncode == 17 and result.stdout.strip() == "send", result.stderr
    assert budget.pending()[0]["state"] == "sent"
    assert budget.require_reconciliation("lost")
    assert not budget.begin_send("lost")
    with pytest.raises(FlowError, match="未確認"):
        budget.release_unsent("lost", "no observation")
    with pytest.raises(FlowError) as rejected:
        budget.reserve("next", {"workspace": {"micro_usd": 10}}, {"micro_usd": 4})
    assert rejected.value.code == "BUDGET_EXHAUSTED"
    first = budget.settle("lost", "provider usage partial", {"requests": 1, "tokens": 8})
    assert budget.pending()[0]["state"] == "reconcile_required"
    assert budget.committed("workspace")["micro_usd"] == 7
    corrected = budget.settle("lost", "provider final", {"requests": 1, "tokens": 8, "micro_usd": 2},
                              supersedes=first)
    assert budget.settle("lost", "provider usage partial", {"requests": 1, "tokens": 8}) == corrected
    assert budget.pending() == [] and budget.committed("workspace")["micro_usd"] == 2


def test_process_exit_before_send_needs_the_original_unsent_reservation_to_release(tmp_path):
    runtime = Runtime(tmp_path / "share_states")
    budget = DispatchBudget(runtime)
    stopped = subprocess.run([sys.executable, "-c", COMMAND, str(runtime.home), "unsent", "reserve-crash"],
                             capture_output=True, text=True, encoding="utf-8", timeout=30, check=False)
    assert stopped.returncode == 16 and stopped.stdout.strip() == "reserved"
    assert budget.pending()[0]["state"] == "reserved"
    budget.release_unsent("unsent", "durable reservation without transport send marker")
    assert not budget.begin_send("unsent")
    resumed = subprocess.run([sys.executable, "-c", COMMAND, str(runtime.home), "replacement", "normal"],
                             capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    assert resumed.stdout.strip() == "send"


def test_cancelled_before_send_and_unknown_upper_bounds_leave_no_unaccounted_dispatch(tmp_path):
    budget = DispatchBudget(Runtime(tmp_path / "share_states"))
    limits = {"workspace": {"requests": 1}, "run:fixture": {"tokens": 80}}
    with pytest.raises(FlowError) as unknown:
        budget.reserve("opaque", limits, {"requests": 1})
    assert unknown.value.details["reason"] == "unknown_upper_bound"
    assert budget.pending() == []
    budget.reserve("cancelled", limits, {"requests": 1, "tokens": 25})
    budget.release_unsent("cancelled", "cancellation before transport")
    assert not budget.begin_send("cancelled")
    assert budget.committed("workspace")["requests"] == 0
    budget.reserve("ready", limits, {"requests": 1, "tokens": 25})
    with pytest.raises(FlowError) as lowered:
        budget.begin_send("ready", limits={"workspace": {"requests": 1}, "run:fixture": {"tokens": 24}})
    assert lowered.value.code == "BUDGET_EXHAUSTED"
    assert budget.pending()[0]["state"] == "reserved"
    assert budget.begin_send("ready", limits=limits)


def test_v009_backup_can_be_restored_in_an_independent_database(tmp_path, monkeypatch):
    from flow_base.storage import migrations

    runtime = Runtime(tmp_path / "share_states")
    with monkeypatch.context() as prior:
        prior.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:8])
        runtime.register_flow("fixture", "1", "prior-hash", "Fixture")
    runtime = Runtime(runtime.home)
    DispatchBudget(runtime)
    backup = runtime.home / "state.sqlite3.before-v009.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    with (closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as original,
          closing(sqlite3.connect(restored)) as copy):
        original.backup(copy)
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert copy.execute("PRAGMA user_version").fetchone()[0] == 8
        assert copy.execute("SELECT task_id FROM flows").fetchone()[0] == "fixture"
    with closing(runtime.connect()) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == migrations.MIGRATIONS[-1].VERSION
        assert db.execute("SELECT COUNT(*) FROM dispatch_reconciliation").fetchone()[0] == 0


def test_router_shares_configured_budget_across_distinct_jobs_and_keeps_lost_requests_held(workspace):
    ws = Workspace(workspace)
    settings = ws.runtime.home / "settings"
    atomic_json(settings / "router.json", {
        "enabled": True, "model": "fixture", "pricing_verified": True, "pricing_note": "fixture pricing",
        "budget_usd": 0.25, "input_usd_per_million": 1, "output_usd_per_million": 2,
    })
    atomic_json(settings / "efficiency-budget.json", {"schema_version": 1, "workspace": {"requests": 1}})
    calls = []

    def transport(*args):
        calls.append(args)
        raise ConnectionError("fixture response lost")

    task = ws.task("fixture_copy")
    with pytest.raises(ConnectionError, match="response lost"):
        model_intent(ws, "first request", transport=transport, selected=task)
    for text, code in (("first request", "LLM_UNCERTAIN"), ("different request", "BUDGET_EXHAUSTED")):
        with pytest.raises(FlowError) as error:
            model_intent(ws, text, transport=transport, selected=task)
        assert error.value.code == code
    assert len(calls) == 1
    row, = DispatchBudget(ws.runtime).pending()
    assert row["state"] == "reconcile_required"
    from flow_base.efficiency.budget import inspect_run_limits

    observed, = inspect_run_limits(ws.runtime, "fixture")["scopes"]
    assert observed["remaining"]["requests"] == 0
    assert observed["pending"] == [{"request_key": row["request_key"], "state": "reconcile_required"}]


def test_provider_retry_after_is_shared_before_reserving_another_route(workspace, monkeypatch):
    from email.message import Message
    from urllib.error import HTTPError

    from flow_base.efficiency import rate_gate

    stamp = 1_700_000_000.0
    monkeypatch.setattr(rate_gate, "time", type("Clock", (), {"time": staticmethod(lambda: stamp)}))
    ws = Workspace(workspace)
    atomic_json(ws.runtime.home / "settings/router.json", {
        "enabled": True, "model": "fixture", "pricing_verified": True, "pricing_note": "fixture pricing",
        "budget_usd": 0.25, "input_usd_per_million": 1, "output_usd_per_million": 2,
    })
    task = ws.task("fixture_copy")
    headers = Message()
    headers["Retry-After"] = "10"
    submissions = []

    def transport(settings, payload):
        submissions.append(payload)
        raise HTTPError(settings.endpoint, 429, "fixture limited", headers, None)

    with pytest.raises(HTTPError, match="fixture limited"):
        model_intent(ws, "limited route", transport=transport, selected=task)
    second = Workspace(workspace)
    with pytest.raises(FlowError) as cooldown:
        model_intent(second, "another route", transport=transport, selected=second.task("fixture_copy"))
    assert cooldown.value.code == "LLM_RATE_LIMITED" and cooldown.value.details["retry_after_seconds"] == 10
    assert len(submissions) == 1 and len(DispatchBudget(ws.runtime).pending()) == 1
    stamp += 10
    with pytest.raises(HTTPError, match="fixture limited"):
        model_intent(second, "another route", transport=transport, selected=second.task("fixture_copy"))
    assert len(submissions) == 2


@pytest.mark.parametrize(
    ("worker_request", "observation", "blocked", "sent"),
    [
        ({"device": "cpu", "required_device": "cuda"}, {"observed": "cpu", "executed": 1, "cached": 0}, True, False),
        ({"device": "cuda", "required_device": "cuda"}, {"observed": "cpu", "executed": 1, "cached": 0}, True, True),
        ({"device": "cuda", "required_device": "cuda"}, {"observed": None, "executed": 1, "cached": 0}, True, True),
        ({"device": "cuda", "required_device": "cuda"}, {"observed": None, "executed": 0, "cached": 2}, False, True),
        ({"device": "auto"}, {"observed": "cpu", "executed": 1, "cached": 0, "fallback_reason": "RuntimeError"},
         False, True),
    ],
)
def test_hard_device_observation_controls_worker_continuation(
    tmp_path, monkeypatch, worker_request, observation, blocked, sent,
):
    import flow_base.runtime as runtime_module

    runtime = Runtime(tmp_path / "share_states")
    runtime.workers["fixture"] = tmp_path / "bounded_adapter.py"
    monkeypatch.setattr(runtime, "environment", lambda _key: (tmp_path, Path(sys.executable)))
    calls = []

    def execute(arguments, **_kwargs):
        calls.append(True)
        envelope = read_json(arguments[2])
        atomic_json(Path(envelope["response_path"]), {"execution_device": observation})

    monkeypatch.setattr(runtime_module, "run_process", execute)
    options = {"action": "fixture", **worker_request}
    if blocked:
        with pytest.raises(FlowError) as error:
            runtime.worker("fixture", options, log=tmp_path / "worker.log")
        assert error.value.code == "PREFLIGHT_BLOCKED"
    else:
        assert runtime.worker("fixture", options, log=tmp_path / "worker.log")["execution_device"] == observation
    assert bool(calls) is sent


def test_late_overage_is_kept_as_actual_and_blocks_following_dispatch(tmp_path):
    from flow_base.efficiency.budget import inspect_run_limits
    from flow_base.efficiency.dispatch_assessment import dispatch_findings

    runtime = Runtime(tmp_path / "share_states")
    budget = DispatchBudget(runtime)
    atomic_json(runtime.home / "settings/efficiency-budget.json",
                {"schema_version": 1, "workspace": {"micro_usd": 10}})
    limits = {"workspace": {"micro_usd": 10}}
    budget.reserve("provider-op", limits, {"micro_usd": 4})
    assert budget.begin_send("provider-op")
    budget.settle("provider-op", "late-provider-invoice", {"micro_usd": 11})
    assert budget.committed("workspace")["micro_usd"] == 11
    with pytest.raises(FlowError) as gate:
        budget.reserve("unstarted", limits, {"micro_usd": 1})
    assert gate.value.code == "BUDGET_EXHAUSTED"
    report = {"worker_devices": [], "dispatch_budget": inspect_run_limits(runtime, "fixture")}
    finding = next(row for row in dispatch_findings(report) if row["rule_id"] == "COST-06")
    assert finding["verdict"] == "blocked"
    assert finding["evidence"]["overdrawn_limits"] == [{"scope": "workspace", "unit": "micro_usd"}]


def test_pending_dispatch_export_is_read_only_and_keeps_historical_holds(tmp_path):
    from flow_base.efficiency.budget import inspect_pending_dispatches
    from test_workspace import cli

    runtime = Workspace(tmp_path).runtime
    budget = DispatchBudget(runtime)
    limits = {"workspace": {"requests": 2, "micro_usd": 10}}
    budget.reserve("north", limits, {"requests": 1, "micro_usd": 4})
    budget.reserve("south", limits, {"requests": 1, "micro_usd": 6})
    assert budget.begin_send("north")
    assert budget.require_reconciliation("north")
    first = cli(tmp_path, "efficiency", "pending-dispatches", "--limit", "1")["result"]
    row, = first["dispatches"]
    assert first["next_cursor"] == "north"
    assert row["request_key"] == "north" and row["state"] == "reconcile_required"
    assert row["reserved"]["micro_usd"] == 4 and row["actual"]["micro_usd"] is None
    remaining = inspect_pending_dispatches(runtime, cursor=first["next_cursor"], limit=1)
    assert remaining["next_cursor"] is None and remaining["dispatches"][0]["request_key"] == "south"
    assert [item["state"] for item in budget.pending()] == ["reconcile_required", "reserved"]


def test_host_retry_budget_covers_model_rounds_without_counting_builtin_tools_as_external(tmp_path):
    from flow_base.efficiency.host_budget import (
        prepare_host_claim,
        reconcile_host_claim,
    )

    runtime = Runtime(tmp_path / "share_states")
    policy = runtime.home / "settings/efficiency-budget.json"
    atomic_json(policy, {"schema_version": 1, "workspace": {"requests": 2, "micro_usd": 0}})
    scope = {"session_id": "session", "node_id": "node", "resources": {"model_calls": 2, "cost_micro_usd": 0},
             "model_profile": {"tool_mode": {"max_tool_calls": 1}},
             "tool_registry": {"tool": {"binding": {"provider": "builtin"}}}}
    task = {"scope": scope, "idempotency_key": "bounded-host"}
    budget, limits, state = prepare_host_claim(runtime, "run", task)
    assert state == "reserved" and budget.committed("workspace")["requests"] == 2
    assert budget.begin_send(task["idempotency_key"], limits=limits)
    assert not budget.begin_send(task["idempotency_key"], limits=limits)
    reconcile_host_claim(runtime, task, {
        "outcome": "succeeded", "provider_receipt": "fixture-receipt",
        "usage": {"model_calls": 2, "tool_calls": 1, "cost_micro_usd": 0},
    })
    assert budget.pending() == [] and budget.committed("workspace")["requests"] == 2
    atomic_json(policy, {"schema_version": 1, "workspace": {"requests": 10, "micro_usd": 0}})
    scope["tool_registry"]["tool"]["binding"]["provider"] = "desktop_host"
    with pytest.raises(FlowError) as rejected:
        prepare_host_claim(runtime, "run", {**task, "idempotency_key": "opaque-host"})
    assert rejected.value.code == "BUDGET_EXHAUSTED" and rejected.value.details["unit"] == "micro_usd"
