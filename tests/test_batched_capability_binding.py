import asyncio
import json
from contextlib import asynccontextmanager
from threading import Event, Lock
from types import SimpleNamespace

import pytest
from flow_base.adapters import host_inventory
from flow_base.adapters.a2a_fixture import (
    fixture_task_scope,
    inspect_fixture_card,
    observe_fixture_task,
)
from flow_base.blueprints import completion_preparation
from flow_base.blueprints.binding_operations import BindingOperation, BindingOperations
from flow_base.blueprints.binding_options import batch_summary
from flow_base.blueprints.completion import _gap_scope
from flow_base.graph import portable, toolchain_plan
from flow_base.runtime import FlowError, Runtime

from tools.benchmark_binding_preflight import ENABLE, SWITCH, fixture, workspace


@pytest.fixture(autouse=True)
def enable_batch(monkeypatch):
    monkeypatch.setenv(ENABLE, "1")
    monkeypatch.delenv(SWITCH, raising=False)


def test_readiness_observes_local_adapters_once_per_round(tmp_path, monkeypatch):
    scan = portable._read_installed_local_tools
    reads = []

    def inspect(entries):
        reads.append(entries)
        return scan(entries)

    monkeypatch.setattr(portable, "_read_installed_local_tools", inspect)
    monkeypatch.delenv(ENABLE)
    assert not portable.binding_batch_enabled()
    monkeypatch.setenv(ENABLE, "1")
    for count in (1, 8, 32):
        with workspace(tmp_path, fixture(count)) as (service, draft):
            monkeypatch.setenv(SWITCH, "1")
            before = service.resolve_blueprint_capabilities(draft, offline=True)
            assert len(reads) == count
            reads.clear()
            monkeypatch.delenv(SWITCH)
            after = service.resolve_blueprint_capabilities(draft, offline=True)
            assert len(reads) == 1
            for field in (
                "status",
                "gaps",
                "bindings",
                "fingerprint",
                "portable_decisions",
            ):
                assert before[field] == after[field]
            service.resolve_blueprint_capabilities(draft, offline=True)
            assert len(reads) == 2
            reads.clear()


def test_mcp_source_round_keeps_partial_pages_and_independent_sources(
    tmp_path, monkeypatch
):
    class Tool:
        name = "inspect"

        def model_dump(self, **kwargs):
            return {"inputSchema": {"type": "object"}}

    async def observe():
        during_alpha, during_beta = asyncio.Event(), asyncio.Event()
        pages = {"alpha": [], "beta": [], "partial": []}

        class Client:
            server_info = SimpleNamespace(name="server", version="1")

            def __init__(self, name):
                self.name = name

            async def list_tools(self, *, cursor, cache_mode):
                pages[self.name].append(cursor)
                assert cache_mode == "bypass"
                if self.name == "alpha" and cursor is None:
                    during_alpha.set()
                    await asyncio.wait_for(during_beta.wait(), 3)
                if self.name == "beta":
                    during_beta.set()
                    await asyncio.wait_for(during_alpha.wait(), 3)
                    return SimpleNamespace(tools=[Tool()], next_cursor=None)
                if self.name == "partial" and cursor == "second":
                    raise TimeoutError
                cursors = {None: "second", "second": "third", "third": None}
                return SimpleNamespace(
                    tools=[Tool()] if cursor is None else [],
                    next_cursor=cursors[cursor],
                )

        @asynccontextmanager
        async def client(source, directory, *, read_timeout_seconds):
            yield Client(source["command"])

        monkeypatch.delenv(SWITCH, raising=False)
        monkeypatch.setattr(host_inventory, "source_client", client)
        sources = {
            name: {
                "command": name,
                "grants": {"inspect": {"allowed": True}},
                "routes": {"inspect": f"{name}.inspect"},
            }
            for name in pages
        }
        inventory = await host_inventory._observe_sources(sources, tmp_path)
        assert pages == {
            "alpha": [None, "second", "third"],
            "beta": [None],
            "partial": [None, "second"],
        }
        assert inventory["source_observations"]["partial"] == {
            "status": "partial",
            "tool_count": 1,
        }
        assert inventory["source_observations"]["alpha"] == {
            "status": "current",
            "tool_count": 1,
        }
        assert inventory["observation_metrics"] == {
            "source_refreshes": 3,
            "list_requests": 6,
            "source_reuses": 0,
        }
        assert (
            len({record["receipt_id"] for record in inventory["tools"].values()}) == 3
        )
        assert set(inventory["tools"]) == {f"{name}.inspect" for name in pages}

    asyncio.run(observe())


def test_binding_ready_work_uses_a_free_slot_before_the_slowest_job_finishes(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(SWITCH, raising=False)
    store = BindingOperations(Runtime(tmp_path / "share_states"), "fixture-work")
    long = BindingOperation("qualify", "slow")
    first = BindingOperation("prepare", "first", resource_key="shared")
    second = BindingOperation("prepare", "second", resource_key="shared")
    dependent = BindingOperation("qualify", "dependent", dependencies=(first.id,))
    release = Event()
    entered = Lock()
    completed = []

    def slow():
        assert release.wait(5), "ready work was held behind the long-running operation"
        return {"finished": "slow"}

    def shared(name):
        assert entered.acquire(blocking=False), (
            "operations sharing one resource overlapped"
        )
        try:
            completed.append(name)
            return {"finished": name}
        finally:
            entered.release()

    def unblock():
        assert "first" in completed
        release.set()
        return {"finished": "dependent"}

    jobs = [
        (long, slow, bool),
        (dependent, unblock, bool),
        (first, lambda: shared("first"), bool),
        (second, lambda: shared("second"), bool),
    ]
    assert set(store.run(jobs, slots=2)) == {operation.id for operation, _, _ in jobs}
    assert completed == ["first", "second"]


def test_two_gaps_share_one_preparation_and_receipt_check(tmp_path, monkeypatch):
    recipe = SimpleNamespace(tool="fixture", id="fixture-recipe")
    reads, installations = [], []
    evidence = {"requirement": "fixture-recipe"}

    def prepare(*args):
        installations.append(args)
        return evidence

    def read(*args):
        reads.append(args)
        return evidence if installations else None

    monkeypatch.setattr(
        completion_preparation,
        "host_inventory_path",
        lambda _: tmp_path / "catalog.json",
    )
    monkeypatch.setattr(
        completion_preparation,
        "capability_observation",
        lambda _: ({"fixture": {}}, {"status": "current"}),
    )
    monkeypatch.setattr(
        completion_preparation,
        "preparation_candidates",
        lambda *_: {
            "shared-preparation": (SimpleNamespace(ref="fixture@1.0.0"), recipe)
        },
    )
    monkeypatch.setattr(completion_preparation, "_prepare_authorized", prepare)
    monkeypatch.setattr(completion_preparation, "read_preparation", read)
    with workspace(tmp_path, fixture(2)) as (service, draft):
        state = {
            "work_id": "fixture-preparation",
            "draft_id": draft,
            "gaps": [
                {"kind": "capability", "location": f"copy_{n}", "candidates": []}
                for n in range(2)
            ],
            "offline": True,
        }
        ready = completion_preparation.prepare_missing_adapters(
            service, state, lambda _: None
        )
        assert len(installations) == len(reads) == 1
        assert set(ready["preparations"]) == {"copy_0", "copy_1"}
        assert all(
            detail["receipt"] == evidence for detail in ready["preparations"].values()
        )
        assert (
            completion_preparation.prepare_missing_adapters(
                service, ready, lambda _: None
            )
            == ready
        )
        assert len(installations) == 1 and len(reads) == 2


def test_mcp_configuration_change_refreshes_only_affected_source(tmp_path, monkeypatch):
    calls = []
    config = tmp_path / "sources.json"
    cache = tmp_path / "inventory.json"

    class Client:
        server_info = SimpleNamespace(name="server", version="1")

        async def list_tools(self, *, cursor, cache_mode):
            tool = SimpleNamespace(
                name="inspect",
                model_dump=lambda **_: {"inputSchema": {"type": "object"}},
            )
            return SimpleNamespace(tools=[tool], next_cursor=None)

    @asynccontextmanager
    async def client(source, directory, *, read_timeout_seconds):
        calls.append(source["command"])
        yield Client()

    monkeypatch.delenv(SWITCH, raising=False)
    monkeypatch.setattr(host_inventory, "source_client", client)
    sources = {
        key: {
            "command": str(tmp_path / f"{key}.exe"),
            "grants": {"inspect": {"allowed": True}},
            "routes": {"inspect": f"{key}.inspect"},
        }
        for key in ("first", "second")
    }
    config.write_text(json.dumps({"version": 1, "sources": sources}), encoding="utf-8")
    original = host_inventory.refresh_configured_inventory(config, cache)
    assert len(calls) == 2
    sources["first"]["args"] = ["new-profile"]
    config.write_text(json.dumps({"version": 1, "sources": sources}), encoding="utf-8")
    current = host_inventory.refresh_configured_inventory(config, cache)
    assert calls[2:] == [sources["first"]["command"]]
    assert current["tools"]["second.inspect"] == original["tools"]["second.inspect"]
    assert (
        current["tools"]["first.inspect"]["receipt_id"]
        != original["tools"]["first.inspect"]["receipt_id"]
    )
    assert current["observation_metrics"] == {
        "source_refreshes": 1,
        "list_requests": 1,
        "source_reuses": 1,
    }
    assert host_inventory.refresh_configured_inventory(config, cache)[
        "observation_metrics"
    ] == {
        "source_refreshes": 0,
        "list_requests": 0,
        "source_reuses": 2,
    }


def test_binding_review_scope_survives_unrelated_inventory_changes(monkeypatch):
    monkeypatch.delenv(SWITCH, raising=False)
    state = {"work_id": "fixture", "draft_id": "draft"}
    first = {
        "kind": "capability",
        "location": "first",
        "candidates": [{"adapter": "first@1", "allowed": True}],
        "observation": {"id": "original"},
        "candidate_rejections": [],
        "toolchain_planning": {
            "observation_id": "original",
            "plans": [{"plan_id": "pinned"}],
        },
    }
    second = {"kind": "capability", "location": "second", "candidates": []}
    original = _gap_scope(state, "global-before", first)
    changed_inventory = {
        **first,
        "observation": {"id": "changed"},
        "candidate_rejections": [{"adapter": "different@1"}],
        "toolchain_planning": {
            "observation_id": "changed",
            "plans": [{"plan_id": "pinned"}],
        },
    }
    assert _gap_scope(state, "global-after", changed_inventory) == original
    revoked = {
        **changed_inventory,
        "candidates": [{"adapter": "first@1", "allowed": False}],
    }
    assert _gap_scope(state, "global-after", revoked) != original
    assert _gap_scope({**state, "work_id": "other"}, "global-before", first) != original
    summary = batch_summary(
        {"qualified": [], "tool_selection": [{"node": "first"}], "automatic_work": []},
        [first, second],
        {"prepared": {}},
    )
    assert summary == {
        "ready": 1,
        "needs_selection": 1,
        "automatic_work": 0,
        "needs_evidence": 1,
        "display_text": "1 項已就緒，1 項待確認，0 項可接續，1 項待補。",
    }


def test_selection_round_shares_runtime_proofs_and_keeps_toolchain_snapshots_distinct(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(SWITCH, raising=False)
    runtime_reads, toolchain_reads = [], []

    def inspect(entries, tool, distribution, version):
        runtime_reads.append((tool, distribution, version))
        return ("entry", len(runtime_reads))

    def collect(workspace, inventory, *, include_pending):
        toolchain_reads.append((workspace, inventory, include_pending))
        yield (inventory["scope"], include_pending)

    monkeypatch.setattr(portable, "_inspect_entry", inspect)
    monkeypatch.setattr(toolchain_plan, "_observed_tools", collect)
    adapter = SimpleNamespace(
        locus="local_runtime",
        tool="fixture",
        distribution="package",
        provider_version="1",
    )
    current, other = {"scope": "current"}, {"scope": "other"}
    with portable.binding_inventory():
        assert (
            portable.local_entry(adapter)
            == portable.local_entry(adapter)
            == ("entry", 1)
        )
        assert list(toolchain_plan.observed_tools(tmp_path, current)) == [
            ("current", False)
        ]
        assert list(toolchain_plan.observed_tools(tmp_path, current)) == [
            ("current", False)
        ]
        assert list(toolchain_plan.observed_tools(tmp_path, other)) == [
            ("other", False)
        ]
        assert list(
            toolchain_plan.observed_tools(tmp_path, current, include_pending=True)
        ) == [("current", True)]
        assert len(toolchain_reads) == 3
    with portable.binding_inventory():
        assert portable.local_entry(adapter) == ("entry", 2)
        assert list(toolchain_plan.observed_tools(tmp_path, current)) == [
            ("current", False)
        ]
    assert len(toolchain_reads) == 4


def test_synthetic_a2a_card_links_each_skill_and_reconciles_the_original_task():
    card = {
        "supportedInterfaces": [
            {"url": "https://fixture.test/agent", "protocolVersion": "1.0"}
        ],
        "skills": [{"id": "proofread"}, {"id": "check-formats"}],
    }
    expected = {
        "source_id": "fixture",
        "endpoint": "https://fixture.test/agent",
        "protocol_version": "1.0",
    }
    agent = inspect_fixture_card(card, **expected)
    assert agent.skills == ("proofread", "check-formats")
    with pytest.raises(FlowError, match="端點或版本"):
        inspect_fixture_card(card, **{**expected, "protocol_version": "other"})
    scope = fixture_task_scope(
        agent,
        skill_id="proofread",
        operation_id="original-operation",
        permission_scope_hash="approved-fixture",
    )
    assert (
        fixture_task_scope(
            agent,
            skill_id="check-formats",
            operation_id="original-operation",
            permission_scope_hash="approved-fixture",
        )
        != scope
    )
    task_id = "fixture-task"
    for state, checked, next_action in (
        ("TASK_STATE_SUBMITTED", "pending", "get_task"),
        ("TASK_STATE_WORKING", "running", "get_task"),
        ("TASK_STATE_INPUT_REQUIRED", "needs_input", "provide_input"),
        ("TASK_STATE_AUTH_REQUIRED", "needs_authorization", "request_authorization"),
        ("TASK_STATE_CANCELED", "cancelled", None),
    ):
        view = observe_fixture_task(
            scope,
            task_id,
            {
                "scope_hash": scope,
                "task": {"id": task_id, "status": {"state": state}},
            },
        )
        assert (view["status"], view["next_action"], view["task_id"]) == (
            checked,
            next_action,
            task_id,
        )
    unknown = observe_fixture_task(scope, task_id, None)
    assert unknown["status"] == "reconcile_required" and unknown["task_id"] == task_id
    assert unknown["next_action"] == "get_task"
    finished = {
        "scope_hash": scope,
        "task": {
            "id": task_id,
            "status": {"state": "TASK_STATE_COMPLETED"},
            "artifacts": [
                {
                    "artifactId": "fixture-result",
                    "parts": [{"text": "Synthetic answer"}],
                }
            ],
        },
    }
    assert observe_fixture_task(scope, task_id, finished)["artifacts_sha256"]
    with pytest.raises(FlowError, match="原任務或已核對的範圍"):
        observe_fixture_task("revoked-scope", task_id, finished)
