import asyncio
import json
import os
import subprocess
import sys

import pytest
from flow_base.adapters.host_dispatch import dispatch_mcp
from flow_base.adapters.host_dispatch_batch import dispatch_batch, read_batch_tasks
from flow_base.core.service import WorkflowService
from flow_base.runtime import FlowError
from test_graph_builder import data_graph, import_graph
from test_host_mcp_dispatch import echo_configuration


@pytest.fixture
def host_batch(tmp_path, monkeypatch):
    config, journal = echo_configuration(tmp_path)
    source = json.loads(config.read_text(encoding="utf-8"))
    source["sources"]["peer"]["grants"]["echo"]["batch_reuse"] = True
    config.write_text(json.dumps(source), encoding="utf-8")
    monkeypatch.delenv("ROUTINEKEEL_HOST_CATALOG", raising=False)
    monkeypatch.setenv("ROUTINEKEEL_HOST_SOURCES", str(config))
    monkeypatch.setenv(
        "FLOW_BASE_CODEX_SESSION_FILE", str(tmp_path / "unused-session.jsonl")
    )
    root = tmp_path / "workspace"
    root.mkdir()
    return root, config, journal


def start_jobs(root, values):
    graph = data_graph()
    original = graph["nodes"][1]
    graph["inputs"] = {f"text{i}": {"type": "string"} for i in range(len(values))}
    graph["nodes"] = [
        {
            **original,
            "id": f"inspect_{i}",
            "capability": "peer.echo",
            "inputs": {
                "source": {"source": f"input://text{i}", "port": {"type": "string"}}
            },
        }
        for i in range(len(values))
    ]
    graph["outputs"] = {
        f"result{i}": f"artifact://inspect_{i}/result" for i in range(len(values))
    }
    inputs = {f"text{i}": value for i, value in enumerate(values)}
    expected = {f"result{i}": value.upper() for i, value in enumerate(values)}
    graph["quality_contract"]["golden_cases"] = [
        {
            "inputs": inputs,
            "expected": expected,
            "replies": [
                {
                    "step": f"inspect_{i}",
                    "kind": "host",
                    "outputs": {"result": value.upper()},
                }
                for i, value in enumerate(values)
            ],
        }
    ]
    service, draft, resolution = import_graph(root, graph)
    candidate = service.install_workflow(draft_id=draft, resolution=resolution)
    assert candidate["status"] == "verified"
    service.install_workflow(
        draft_id=draft,
        build_id=candidate["build_id"],
        install_hash=candidate["install_hash"],
    )
    payload = root / "input.json"
    payload.write_text(json.dumps({"inputs": inputs}), encoding="utf-8")
    view = service.run_workflow_sync({"task": "graph_copy", "source": payload})[
        "blueprint"
    ]
    task_ids = [row["id"] for row in view["pending_tasks"]]
    assert len(task_ids) == len(values)
    return service, view["session_id"], task_ids, expected


def read_lines(path):
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def run_batch_cli(root, session_id, path, *options):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "flow_base",
            "--workspace",
            str(root),
            "host-dispatch-batch",
            session_id,
            "--tasks",
            str(path),
            *options,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
        check=False,
    )


def test_cli_previews_and_dispatches_five_tasks_on_one_process(host_batch):
    root, _, journal = host_batch
    service, session_id, task_ids, expected = start_jobs(
        root, ["one", "two", "three", "four", "five"]
    )
    path = root / "tasks.json"

    def set_order(order):
        path.write_text(
            json.dumps({"schema_version": 1, "task_ids": order}), encoding="utf-8"
        )

    start_file = journal.with_suffix(".starts")
    baseline = len(read_lines(start_file))
    set_order(task_ids)
    previewed = run_batch_cli(root, session_id, path)
    assert previewed.returncode == 0, previewed.stdout + previewed.stderr
    preview = json.loads(previewed.stdout)["result"]
    assert preview["batch_status"] == "ready"
    scope = preview["scope_sha256"]
    assert len(read_lines(start_file)) == baseline and not journal.exists()

    set_order(task_ids[::-1])
    denied = run_batch_cli(root, session_id, path, "--execute", "--scope-sha256", scope)
    assert (
        denied.returncode == 2
        and json.loads(denied.stdout)["result"]["batch_status"] == "blocked"
    )
    assert len(read_lines(start_file)) == baseline and not journal.exists()

    set_order(task_ids)
    ran = run_batch_cli(root, session_id, path, "--execute", "--scope-sha256", scope)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    result = json.loads(ran.stdout)["result"]
    assert [item["task_id"] for item in result["ordered_items"]] == task_ids
    assert all(
        row["status"] == "completed" and row["sent"] and row.get("receipt_ref")
        for row in result["ordered_items"]
    )
    assert service.blueprint_task(session_id, "status")["outputs"] == expected
    assert read_lines(journal) == ["one", "two", "three", "four", "five"]
    assert len(read_lines(start_file)) == baseline + 1
    assert json.loads(ran.stderr.splitlines()[-1])["event"] == "batch.closed"

    retry = run_batch_cli(root, session_id, path, "--execute", "--scope-sha256", scope)
    assert retry.returncode == 2 and len(read_lines(journal)) == 5
    assert len(read_lines(start_file)) == baseline + 1


@pytest.mark.parametrize(
    ("fault", "first", "statuses", "calls"),
    [
        (
            "disconnect",
            "one",
            ["completed", "reconcile_required", "not_sent"],
            ["one", "disconnect"],
        ),
        (
            "never_called",
            "drift-after",
            ["completed", "blocked", "not_sent"],
            ["drift-after"],
        ),
    ],
)
def test_batch_preserves_prior_result_and_stops_at_fault(
    host_batch, fault, first, statuses, calls
):
    root, _, journal = host_batch
    service, session_id, task_ids, _ = start_jobs(root, [first, fault, "three"])
    baseline = len(read_lines(journal.with_suffix(".starts")))

    async def run():
        preview = await dispatch_batch(service, session_id, task_ids)
        assert preview["batch_status"] == "ready", preview
        return await dispatch_batch(
            service,
            session_id,
            task_ids,
            execute=True,
            scope_sha256=preview["scope_sha256"],
        )

    result = asyncio.run(run())
    assert result["batch_status"] == "partial", result
    assert [item["status"] for item in result["ordered_items"]] == statuses
    assert result["ordered_items"][0]["receipt_ref"]
    assert read_lines(journal) == calls
    assert len(read_lines(journal.with_suffix(".starts"))) == baseline + 1
    view = WorkflowService(root).blueprint_task(session_id, "status")
    assert (
        view["pending_tasks"][-1]["id"] == task_ids[-1]
        and not view["pending_tasks"][-1]["claimed"]
    )
    if fault == "disconnect":
        assert (
            view["pending_tasks"][0]["id"] == task_ids[1]
            and view["pending_tasks"][0]["claimed"]
        )
        assert result["next_action"] == "reconcile"
    else:
        assert result["blocker"]["code"] == "HOST_TOOL_CONTRACT_CHANGED"


def test_batch_rejects_withdrawn_grant_without_starting_tool(host_batch):
    root, config, journal = host_batch
    service, session_id, task_ids, _ = start_jobs(root, ["one", "two"])
    baseline = len(read_lines(journal.with_suffix(".starts")))
    prospect = asyncio.run(dispatch_batch(service, session_id, task_ids))
    assert prospect["batch_status"] == "ready"
    data = json.loads(config.read_text(encoding="utf-8"))
    del data["sources"]["peer"]["grants"]["echo"]["batch_reuse"]
    config.write_text(json.dumps(data), encoding="utf-8")
    result = asyncio.run(
        dispatch_batch(
            service,
            session_id,
            task_ids,
            execute=True,
            scope_sha256=prospect["scope_sha256"],
        )
    )
    assert result["batch_status"] == "blocked"
    assert not journal.exists()
    assert not any(
        task.get("claimed")
        for task in service.blueprint_task(session_id, "status")["pending_tasks"]
    )
    assert len(read_lines(journal.with_suffix(".starts"))) == baseline


def test_batch_race_with_single_dispatch_cannot_send_twice(host_batch):
    root, _, journal = host_batch
    service, session_id, task_ids, _ = start_jobs(root, ["one", "two"])

    async def race():
        preview = await dispatch_batch(service, session_id, task_ids)
        return await asyncio.gather(
            dispatch_batch(
                service,
                session_id,
                task_ids,
                execute=True,
                scope_sha256=preview["scope_sha256"],
            ),
            dispatch_mcp(service, session_id, task_ids[0]),
            return_exceptions=True,
        )

    batch, _ = asyncio.run(race())
    assert batch["batch_status"] in {"completed", "partial", "blocked"}
    assert read_lines(journal).count("one") == 1
    assert read_lines(journal).count("two") <= 1


def test_batch_rejects_task_from_another_session(host_batch):
    root, _, journal = host_batch
    service, session_id, task_ids, _ = start_jobs(root, ["one", "two"])
    other = service.run_workflow_sync(
        {"task": "graph_copy", "source": root / "input.json"}
    )["blueprint"]
    assert other["session_id"] != session_id
    starts = journal.with_suffix(".starts")
    before = len(read_lines(starts))
    result = asyncio.run(
        dispatch_batch(service, session_id, [task_ids[0], other["pending"]["id"]])
    )
    assert result["batch_status"] == "blocked"
    assert not journal.exists() and len(read_lines(starts)) == before


def test_batch_accepts_sixteen_and_rejects_seventeen(host_batch):
    root, _, journal = host_batch
    values = [f"text{i}" for i in range(16)]
    service, session_id, task_ids, expected = start_jobs(root, values)
    starts = journal.with_suffix(".starts")
    before = len(read_lines(starts))

    async def run():
        with pytest.raises(FlowError):
            await dispatch_batch(service, session_id, task_ids + ["a" * 64])
        preview = await dispatch_batch(service, session_id, task_ids)
        return await dispatch_batch(
            service,
            session_id,
            task_ids,
            execute=True,
            scope_sha256=preview["scope_sha256"],
        )

    result = asyncio.run(run())
    assert result["batch_status"] == "completed"
    assert sorted(read_lines(journal)) == sorted(values)
    assert len(read_lines(starts)) == before + 1
    assert service.blueprint_task(session_id, "status")["outputs"] == expected


def test_cancelled_batch_closes_its_local_subprocess(host_batch):
    root, _, journal = host_batch
    service, session_id, task_ids, _ = start_jobs(root, ["one", "two"])
    starts = journal.with_suffix(".starts")
    initial = len(read_lines(starts))

    async def cancel_after_first():
        preview = await dispatch_batch(service, session_id, task_ids)

        def observe(event):
            if event["event"] == "batch.item_settled" and event["index"] == 1:
                asyncio.current_task().cancel()

        return await dispatch_batch(
            service,
            session_id,
            task_ids,
            execute=True,
            scope_sha256=preview["scope_sha256"],
            on_event=observe,
        )

    result = asyncio.run(cancel_after_first())
    assert result["batch_status"] == "cancelled", result
    assert result["ordered_items"][0]["status"] == "completed"
    assert result["ordered_items"][1]["status"] == "not_sent"
    assert read_lines(journal) == ["one"]
    (child,) = read_lines(starts)[initial:]
    if os.name == "nt":
        import _winapi

        synchronize = 0x00100000
        try:
            handle = _winapi.OpenProcess(synchronize, False, int(child))
        except OSError as exc:
            assert exc.winerror == 87  # The child process no longer exists.
        else:
            try:
                assert (
                    _winapi.WaitForSingleObject(handle, 1000) == _winapi.WAIT_OBJECT_0
                )
            finally:
                _winapi.CloseHandle(handle)
    else:
        with pytest.raises(ProcessLookupError):
            os.kill(int(child), 0)


@pytest.mark.parametrize(
    "body",
    [
        b'{"schema_version":1,"task_ids":[]}',
        b'{"schema_version":true,"task_ids":[]}',
        b'{"schema_version":1,"schema_version":1,"task_ids":[]}',
        b'{"schema_version":1,"task_ids":['
        + (b'"' + b"a" * 64 + b'",') * 2
        + b'"invalid"]}',
        b" " * (16 * 1024 + 1),
    ],
)
def test_batch_rejects_invalid_task_files(tmp_path, body):
    path = tmp_path / "tasks.json"
    path.write_bytes(body)
    with pytest.raises(FlowError) as caught:
        read_batch_tasks(path)
    assert caught.value.code == "INVALID_CONFIGURATION"
