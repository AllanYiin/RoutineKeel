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
        assert db.execute("PRAGMA user_version").fetchone()[0] == 9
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

    task = ws.task("ai_flow02")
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
