import json
from collections import Counter
from datetime import datetime
from itertools import combinations, pairwise
from pathlib import Path
from threading import Barrier, Event, Lock, Thread

import pytest
from flow_base.graph import collection_run
from flow_base.graph import session as graph_session
from flow_base.graph.collection_inputs import count_items, item_at
from flow_base.graph.session import GraphSession, graph_progress_page
from flow_base.runtime import FlowError, atomic_json, digest, read_json
from routinekeel_contracts.errors import StudioError
from routinekeel_contracts.graph_validator import validate_blueprint
from test_graph_builder import import_graph
from test_graph_iterations import loop_graph
from test_graph_scheduler import setup


def configured_loop(**execution):
    graph = loop_graph(limit=4)
    graph["graph_contract_version"] = "2.4"
    graph["nodes"][0]["execution"] = {"max_in_flight": 2, **execution}
    return graph


def test_collection_reconciles_finished_child_and_retries_only_the_failed_item(
    tmp_path, monkeypatch
):
    runtime, plan, bindings = setup(tmp_path, configured_loop())
    original = graph_session.pure_builtin_outputs
    commit = collection_run._commit_item
    parallel = Barrier(2, timeout=10)
    calls = Counter()
    lock = Lock()

    def process(tool, values, outputs):
        value = next(iter(values.values()))
        with lock:
            calls[value] += 1
            attempt = calls[value]
        if value in {"a", "b"}:
            parallel.wait()
        if value == "bad" and attempt == 1:
            raise FlowError("CONTROLLED_FAILURE", "測具指定首輪失敗")
        return original(tool, values, outputs)

    def cut_before_parent_commit(*args):
        raise OSError("測具中止父工作提交")

    monkeypatch.setattr(graph_session, "pure_builtin_outputs", process)
    monkeypatch.setattr(collection_run, "_commit_item", cut_before_parent_commit)
    key = "a" * 32
    with pytest.raises(OSError, match="父工作提交"):
        GraphSession.begin(
            runtime,
            plan,
            {"inputs": {"rows": ["a", "b", "bad"]}},
            tmp_path,
            bindings,
            key=key,
        )
    graph = GraphSession(runtime, "job_" + key)
    old = read_json(graph.path)
    assert [row["status"] for row in old["nodes"]["loop"]["loop"]["items"]] == [
        "started",
        "started",
    ]
    assert calls == {"a": 1, "b": 1}

    monkeypatch.setattr(collection_run, "_commit_item", commit)
    failed = graph.interact("next", {})
    snap = read_json(graph.path)
    progress = graph_progress_page(graph.id, snap, {"node_path": "loop", "limit": 2})
    assert failed["status"] == "failed"
    assert progress["progress"]["complete"] == 2
    assert progress["progress"]["failed"] == 1
    assert "items" not in failed["nodes"]["loop"]["loop"]
    next_page = graph_progress_page(
        graph.id,
        snap,
        {"node_path": "loop", "item_cursor": progress["next_item_cursor"]},
    )
    (item,) = next_page["items"]
    assert item["index"] == 2 and item["error"] == "CONTROLLED_FAILURE"
    result = graph.interact(
        "retry",
        {
            "revision": failed["revision"],
            "step": "loop",
            "reason": "測具指定重試",
            "iteration_id": item["id"],
        },
    )
    assert result["outputs"] == {"answer": ["A", "B", "BAD"]}
    assert calls == {"a": 1, "b": 1, "bad": 2}


def test_collection_cancellation_stops_new_items_and_drains_known_inflight(
    tmp_path, monkeypatch
):
    runtime, plan, bindings = setup(tmp_path, configured_loop(max_in_flight=1))
    entered, release = Event(), Event()
    original = graph_session.pure_builtin_outputs
    calls = []
    result = []

    def process(tool, values, outputs):
        calls.append(next(iter(values.values())))
        entered.set()
        assert release.wait(10)
        return original(tool, values, outputs)

    monkeypatch.setattr(graph_session, "pure_builtin_outputs", process)
    key = "b" * 32
    worker = Thread(
        target=lambda: result.append(
            GraphSession.begin(
                runtime,
                plan,
                {"inputs": {"rows": ["a", "b"]}},
                tmp_path,
                bindings,
                key=key,
            )
        )
    )
    worker.start()
    try:
        assert entered.wait(10)
        graph = GraphSession(runtime, "job_" + key)
        active = graph.interact("status", {})
        assert (
            graph.interact("cancel", {"revision": active["revision"]})["status"]
            == "cancel_requested"
        )
    finally:
        release.set()
        worker.join(10)
    assert not worker.is_alive() and result[0]["status"] == "cancelled"
    assert calls == ["a"]
    items = read_json(graph.path)["nodes"]["loop"]["loop"]["items"]
    assert len(items) == 1 and items[0]["status"] == "complete"


def test_collection_profile_requires_new_graph_version_and_preserves_legacy_dump():
    graph = configured_loop()
    live, _ = validate_blueprint(graph)
    assert live.nodes[0].execution.max_in_flight == 2
    graph["graph_contract_version"] = "2.3"
    with pytest.raises(StudioError, match="Graph 2.4"):
        validate_blueprint(graph)
    graph["nodes"][0].pop("execution")
    legacy, _ = validate_blueprint(graph)
    assert "execution" not in legacy.model_dump(mode="json")["nodes"][0]


def test_collection_limit_applies_to_automatic_retry_starts(tmp_path, monkeypatch):
    runtime, plan, bindings = setup(tmp_path, configured_loop(starts_per_minute=300))
    original = graph_session.pure_builtin_outputs
    calls = Counter()

    def process(tool, values, outputs):
        value = next(iter(values.values()))
        calls[value] += 1
        if value == "a" and calls[value] == 1:
            raise TimeoutError("測具暫時逾時")
        return original(tool, values, outputs)

    monkeypatch.setattr(graph_session, "pure_builtin_outputs", process)
    result = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": ["a", "b"]}}, tmp_path, bindings
    )
    assert result["outputs"] == {"answer": ["A", "B"]}
    assert calls == {"a": 2, "b": 1}
    state = read_json(GraphSession(runtime, result["session_id"]).path)
    starts = [row for row in state["audit"] if row["event"] == "iteration_started"]
    assert len({row["attempt_id"] for row in starts}) == 3
    times = [datetime.fromisoformat(row["timestamp_utc"]) for row in starts]
    assert all((b - a).total_seconds() >= 0.199 for a, b in pairwise(times))
    assert state["nodes"]["loop"]["loop"]["spent"]["work"] == 3


def test_collection_insufficient_preflight_budget_claims_nothing(tmp_path):
    graph = configured_loop()
    graph["nodes"][0]["limits"]["max_work"] = 1
    runtime, plan, bindings = setup(tmp_path, graph)
    result = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": ["a", "b"]}}, tmp_path, bindings
    )
    assert result["status"] == "failed"
    assert result["nodes"]["loop"]["error"] == "RESOURCE_LIMIT"
    state = read_json(GraphSession(runtime, result["session_id"]).path)
    assert not any(row["event"] == "iteration_started" for row in state["audit"])


def test_map_pages_only_the_ordered_committed_prefix(tmp_path, monkeypatch):
    runtime, plan, bindings = setup(tmp_path, configured_loop(mode="map"))
    release_first, committed_second = Event(), Event()
    process = graph_session.pure_builtin_outputs
    commit = collection_run._commit_item
    outcome = []

    def process_delayed(tool, values, outputs):
        if next(iter(values.values())) == "a":
            assert release_first.wait(10)
        return process(tool, values, outputs)

    def observe(*args):
        commit(*args)
        if args[-2]["index"] == 1:
            committed_second.set()

    monkeypatch.setattr(graph_session, "pure_builtin_outputs", process_delayed)
    monkeypatch.setattr(collection_run, "_commit_item", observe)
    key = "c" * 32
    driver = Thread(
        target=lambda: outcome.append(
            GraphSession.begin(
                runtime,
                plan,
                {"inputs": {"rows": ["a", "b"]}},
                tmp_path,
                bindings,
                key=key,
            )
        )
    )
    driver.start()
    graph = GraphSession(runtime, "job_" + key)
    try:
        assert committed_second.wait(10)
        page = graph_progress_page(
            graph.id,
            read_json(graph.path),
            {"node_path": "loop", "result_cursor": None},
        )
        assert page["items"] == [] and not page["is_terminal"]
    finally:
        release_first.set()
        driver.join(10)
    assert outcome[0]["outputs"] == {"answer": ["A", "B"]}
    resume = {
        "node_path": "loop",
        "result_cursor": page["next_result_cursor"],
        "limit": 1,
    }
    snapshot = read_json(graph.path)
    first = graph_progress_page(graph.id, snapshot, resume)
    assert first["items"][0]["value"] == "A" and first["has_more"]
    follow = {**resume, "result_cursor": first["next_result_cursor"]}
    second = graph_progress_page(graph.id, snapshot, follow)
    assert second["items"][0]["value"] == "B" and not second["has_more"]
    assert second == graph_progress_page(graph.id, snapshot, follow)
    with pytest.raises(FlowError, match="結果游標已失效"):
        graph_progress_page("job_" + "d" * 32, snapshot, follow)


def _object_items(graph):
    node = graph["nodes"][0]
    port = {"type": "object"}
    array = {"type": "array", "items": port}
    graph["inputs"]["rows"] = array
    node["outputs"]["results"] = array
    node["body"]["inputs"]["item"] = port
    return node, port


def test_filter_retains_duplicates_and_separates_false_from_failure(tmp_path):
    graph = configured_loop(mode="filter")
    node, port = _object_items(graph)
    node["on_item_failure"] = "collect_errors"
    node["body"]["nodes"][0].update(
        capability="data.predicate",
        inputs={"value": {"source": "input://item", "port": port}},
        outputs={"result": {"type": "boolean"}},
        parameters={
            "predicate": {
                "source": "input://value",
                "field": "score",
                "field_type": "integer",
                "op": "greater_than",
                "value": 0,
            }
        },
    )
    node["body"]["outputs"] = {"result": "artifact://work/result"}
    runtime, plan, bindings = setup(tmp_path, graph)
    rows = [{"score": 2}, {"score": 0}, {}, {"score": 2}]
    outcome = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": rows}}, tmp_path, bindings
    )
    progress = outcome["step_progress"]["collections"]["loop"]
    assert outcome["outputs"] == {"answer": [rows[0], rows[3]]}
    assert (progress["retained"], progress["excluded"], progress["failed"]) == (2, 1, 1)


def test_keyed_output_preserves_array_and_rejects_duplicate_keys_before_launch(
    tmp_path,
):
    graph = configured_loop(output_key="key")
    node, port = _object_items(graph)
    node["outputs"]["results_by_key"] = {"type": "object"}
    graph["outputs"]["keyed"] = "artifact://loop/results_by_key"
    node["body"]["nodes"][0].update(
        capability="json.identity",
        inputs={"source": {"source": "input://item", "port": port}},
        outputs={"value": port},
    )
    runtime, plan, bindings = setup(tmp_path, graph)
    rows = [{"key": "b", "text": "B"}, {"key": "a", "text": "A"}]
    result = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": rows}}, tmp_path, bindings
    )
    assert result["outputs"] == {"answer": rows, "keyed": {"b": rows[0], "a": rows[1]}}
    rejected = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": [rows[0], rows[0]]}}, tmp_path, bindings
    )
    assert rejected["nodes"]["loop"]["error"] == "COLLECTION_INVALID_KEY"
    assert rejected["step_progress"]["collections"]["loop"]["unstarted"] == 2


def _combination_graph(size):
    graph = configured_loop(mode="combinations", combination_size=size)
    node = graph["nodes"][0]
    item = graph["inputs"]["rows"]
    node["outputs"]["results"] = {"type": "array", "items": item}
    node["body"]["inputs"]["item"] = item
    node["body"]["nodes"][0].update(
        capability="json.identity",
        inputs={"source": {"source": "input://item", "port": item}},
        outputs={"value": item},
    )
    return graph


def test_combinations_match_reference_positions_and_reject_overexpansion(tmp_path):
    for size in range(8):
        for take in range(size + 2):
            source = list(range(size))
            plan = {"mode": "combinations", "combination_size": take}
            oracle = list(combinations(source, take))
            assert count_items(plan, source) == len(oracle)
            assert [
                tuple(item_at(plan, source, i)[1]) for i in range(len(oracle))
            ] == oracle

    runtime, plan, bindings = setup(tmp_path, _combination_graph(2))
    view = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": ["a", "a", "b"]}}, tmp_path, bindings
    )
    assert view["outputs"]["answer"] == [["a", "a"], ["a", "b"], ["a", "b"]]
    snapshot = read_json(GraphSession(runtime, view["session_id"]).path)
    page = graph_progress_page(view["session_id"], snapshot, {"node_path": "loop"})
    assert [row["combination_indices"] for row in page["items"]] == [
        [0, 1],
        [0, 2],
        [1, 2],
    ]
    rejected = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": ["a", "a", "b", "c"]}}, tmp_path, bindings
    )
    assert rejected["nodes"]["loop"]["error"] == "MAX_ITEMS"
    state = read_json(GraphSession(runtime, rejected["session_id"]).path)
    assert state["nodes"]["loop"]["loop"]["items"] == []


def test_branch_runs_all_named_children_and_retries_only_the_selected_failure(
    tmp_path, monkeypatch
):
    graph = configured_loop(
        mode="branch", branches=["uppercase", "copy"], starts_per_minute=300
    )
    node = graph["nodes"][0]
    base = node["body"]["nodes"][0]
    node["body"]["nodes"] = [
        {**base, "id": "copy_text", "capability": "text.copy"},
        base,
    ]
    node["body"]["outputs"] = {
        "copy": "artifact://copy_text/value",
        "uppercase": "artifact://work/value",
    }
    node["outputs"]["results"] = {"type": "array", "items": {"type": "object"}}
    node["on_item_failure"] = "collect_errors"
    runtime, plan, bindings = setup(tmp_path, graph)
    calls = Counter()
    process = graph_session.pure_builtin_outputs

    def run_branch(tool, values, outputs):
        value = next(iter(values.values()))
        calls[tool, value] += 1
        if tool == "text.upper" and value == "a" and calls[tool, value] == 1:
            raise FlowError("CONTROLLED_FAILURE", "指定一個分支首輪失敗")
        return process(tool, values, outputs)

    monkeypatch.setattr(graph_session, "pure_builtin_outputs", run_branch)
    result = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": ["a", "b"]}}, tmp_path, bindings
    )
    graph = GraphSession(runtime, result["session_id"])
    state = read_json(graph.path)
    page = graph_progress_page(graph.id, state, {"node_path": "loop"})
    first, second = page["items"]
    assert first["branches"]["uppercase"]["status"] == "failed"
    assert first["branches"]["copy"]["status"] == "complete"
    assert result["outputs"]["answer"][0]["value"] == {"copy": "a"}
    assert result["outputs"]["answer"][1]["value"] == {"uppercase": "B", "copy": "b"}
    starts = [row for row in state["audit"] if row["event"] == "iteration_started"]
    assert len(starts) == 4
    for item in (first, second):
        assert [
            row["branch_alias"] for row in starts if row["iteration_id"] == item["id"]
        ] == ["uppercase", "copy"]
    stamps = [datetime.fromisoformat(row["timestamp_utc"]) for row in starts]
    assert all((b - a).total_seconds() >= 0.199 for a, b in pairwise(stamps))
    state["nodes"]["loop"]["loop"]["next_eligible_at"] = collection_run.time() + 0.5
    atomic_json(graph.path, state)
    recovered = graph.interact(
        "retry",
        {
            "step": "loop",
            "reason": "重試失敗分支",
            "revision": digest(state),
            "iteration_id": first["id"],
            "branch_alias": "uppercase",
        },
    )
    assert recovered["outputs"]["answer"][0]["value"] == {"uppercase": "A", "copy": "a"}
    assert calls == {
        ("text.upper", "a"): 2,
        ("text.copy", "a"): 1,
        ("text.upper", "b"): 1,
        ("text.copy", "b"): 1,
    }


def _accumulate_graph(operation, **execution):
    graph = configured_loop(mode="accumulate", **{"max_in_flight": 1, **execution})
    node = graph["nodes"][0]
    port = {"type": "integer"}
    array = {"type": "array", "items": port}
    graph["inputs"]["rows"] = array
    node["outputs"]["results"] = array
    node["body"]["inputs"] = {"item": port, "accumulator": port}
    node["body"]["outputs"] = {"result": "artifact://work/result"}
    node["body"]["nodes"][0].update(
        capability="data.combine",
        parameters={"operation": operation},
        inputs={
            "left": {"source": "input://accumulator", "port": port},
            "right": {"source": "input://item", "port": port},
        },
        outputs={"result": port},
    )
    return graph


def test_accumulate_left_fold_retries_at_the_last_complete_prefix(
    tmp_path, monkeypatch
):
    runtime, plan, bindings = setup(tmp_path, _accumulate_graph("subtract"))
    combine = graph_session.combine
    calls = Counter()

    def fail_one(operation, left, right):
        calls[right] += 1
        if right == 3 and calls[right] == 1:
            raise FlowError("CONTROLLED_FAILURE", "故意中斷前綴運算")
        return combine(operation, left, right)

    monkeypatch.setattr(graph_session, "combine", fail_one)
    inputs = {"inputs": {"rows": [9, 2, 3, 4]}}
    result = GraphSession.begin(runtime, plan, inputs, tmp_path, bindings)
    graph = GraphSession(runtime, result["session_id"])
    assert calls == {2: 1, 3: 1} and result["status"] == "failed"
    retired = read_json(graph.path)["nodes"]["loop"]["loop"]["items"]
    assert retired[0]["seed"] and retired[0]["attempt"] == 0
    assert retired[2]["previous_hash"] == retired[1]["result_hash"]
    result = graph.interact(
        "retry",
        {
            "step": "loop",
            "iteration_id": retired[2]["id"],
            "reason": "續算測具",
            "revision": result["revision"],
        },
    )
    assert result["outputs"] == {"answer": [9, 7, 4, 0]}
    assert calls == {2: 1, 3: 2, 4: 1}
    assert GraphSession.begin(
        runtime, plan, {"inputs": {"rows": []}}, tmp_path, bindings
    )["outputs"] == {"answer": []}


def test_integer_prefix_blocks_match_ordered_reference_and_reject_overflow(
    tmp_path, monkeypatch
):
    runtime, plan, bindings = setup(
        tmp_path, _accumulate_graph("add", accumulation="integer_sum", max_in_flight=2)
    )
    sum_prefix = graph_session.integer_prefix_sum
    simultaneous = Barrier(2, timeout=10)
    seen = []

    def observe(values):
        seen.append(values)
        simultaneous.wait()
        return sum_prefix(values)

    monkeypatch.setattr(graph_session, "integer_prefix_sum", observe)
    view = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": [-3, 4, -1, 2]}}, tmp_path, bindings
    )
    assert view["outputs"] == {"answer": [-3, 1, 0, 2]}
    assert sorted(seen) == [[-3, 4], [-1, 2]]
    rejected = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": [2**53 - 1, -1]}}, tmp_path, bindings
    )
    assert rejected["nodes"]["loop"]["error"] == "COLLECTION_VALUE_LIMIT"
    assert len(seen) == 2


def test_all_collection_modes_install_and_publish_one_ordered_result(tmp_path):
    graph = configured_loop()
    graph["nodes"] = []
    graph["inputs"] = {}
    graph["outputs"] = {}
    inputs, expected = {}, {}

    filter_graph = configured_loop(mode="filter")
    filter_node = filter_graph["nodes"][0]
    boolean = {"type": "boolean"}
    array = {"type": "array", "items": boolean}
    filter_graph["inputs"]["rows"] = array
    filter_node["outputs"]["results"] = array
    filter_node["body"]["inputs"]["item"] = boolean
    filter_node["body"]["nodes"][0].update(
        capability="json.identity",
        outputs={"value": boolean},
        inputs={"source": {"source": "input://item", "port": boolean}},
    )

    branch_graph = configured_loop(mode="branch", branches=["transformed"])
    branch_node = branch_graph["nodes"][0]
    branch_node["body"]["outputs"] = {"transformed": "artifact://work/value"}
    branch_node["outputs"]["results"] = {"type": "array", "items": {"type": "object"}}

    modes = (
        ("each", configured_loop(), ["b", "a"], ["B", "A"]),
        ("map_values", configured_loop(mode="map"), ["b", "a"], ["B", "A"]),
        ("filter_values", filter_graph, [False, True, False, True], [True, True]),
        (
            "pairs",
            _combination_graph(2),
            ["a", "b", "c"],
            [["a", "b"], ["a", "c"], ["b", "c"]],
        ),
        (
            "branch_values",
            branch_graph,
            ["a", "b"],
            [{"transformed": "A"}, {"transformed": "B"}],
        ),
        (
            "prefix",
            _accumulate_graph("add", accumulation="integer_sum", max_in_flight=2),
            [2, 3, 5],
            [2, 5, 10],
        ),
    )
    for name, source, rows, answer in modes:
        graph["inputs"][name] = source["inputs"]["rows"]
        node = source["nodes"][0]
        graph["nodes"].append({**node, "id": name, "items": f"input://{name}"})
        graph["outputs"][name] = f"artifact://{name}/results"
        inputs[name], expected[name] = rows, answer
    graph["quality_contract"] = {
        "golden_cases": [{"inputs": inputs, "expected": expected}],
        "evaluators": [
            {
                "id": name,
                "evaluator": "equals",
                "version": "1",
                "output": name,
                "expected": value,
            }
            for name, value in expected.items()
        ],
        "required_checks": list(expected),
    }

    service, draft_id, resolution = import_graph(tmp_path, graph)
    built = service.install_workflow(draft_id=draft_id, resolution=resolution)
    assert built["status"] == "verified" and built["validation"]["status"] == "PASS"
    assert (
        service.install_workflow(
            draft_id=draft_id,
            build_id=built["build_id"],
            install_hash=built["install_hash"],
        )["status"]
        == "installed"
    )
    request = tmp_path / "collection-input.json"
    request.write_text(json.dumps({"inputs": inputs}), encoding="utf-8")
    result = service.run_workflow_sync(
        {"task": graph["workflow"]["id"], "source": request}
    )
    published = Path(result["output"]) / "artifacts" / "results.json"
    assert (
        result["result_status"] == "accepted"
        and result["delivery_status"] == "published"
    )
    assert result["blueprint"]["outputs"] == expected
    assert json.loads(published.read_text(encoding="utf-8")) == expected
    request.write_text(
        json.dumps({"inputs": {**inputs, "each": ["wrong"]}}), encoding="utf-8"
    )
    rejected = service.run_workflow_sync(
        {
            "task": graph["workflow"]["id"],
            "source": request,
            "output": tmp_path / "isolated-rejected-output",
        }
    )
    assert (
        rejected["result_status"] == "rejected"
        and rejected["delivery_status"] == "withheld"
    )
    assert json.loads(published.read_text(encoding="utf-8")) == expected
