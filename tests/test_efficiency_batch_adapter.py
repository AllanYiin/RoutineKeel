"""Case 05 and the local, safely retryable slice of cases 07–08."""

import importlib
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest


@pytest.fixture
def adapter(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "capability_packs/data_adapter/src"))
    return importlib.import_module("routinekeel_data_adapter.batch")


def items(count):
    return [{"item_id": f"item-{index:03d}", "source": f"Straße 中文 {index}"} for index in range(count)]


@pytest.mark.parametrize("count", [0, 1, 100])
def test_batch_preserves_order_and_unicode_output(adapter, count):
    payload = items(count)
    output = adapter.uppercase({"items": payload}, {})
    assert output["results"] == [
        {"item_id": row["item_id"], "status": "succeeded", "result": row["source"].upper()} for row in payload
    ]
    assert output["batch_receipt"]["submitted"] == output["batch_receipt"]["executed"] == count


def test_sequence_replacement_preserves_original_large_scalar_and_count_limit(adapter):
    text = "中文straße" * 9000
    assert len(text.encode("utf-8")) > 65_536
    receipt = adapter.uppercase_sequence({"items": [text]}, {"max_items": 1, "timeout_seconds": 10})
    assert receipt["results"] == [text.upper()]
    with pytest.raises(ValueError, match="item limit"):
        adapter.uppercase_sequence({"items": ["one", "two"]}, {"max_items": 1, "timeout_seconds": 10})


def test_batch_rejects_duplicate_ids_before_creating_checkpoints(adapter, monkeypatch, tmp_path):
    payload = items(2)
    payload[1]["item_id"] = payload[0]["item_id"]
    checkpoint = tmp_path / "uncreated"
    monkeypatch.setattr(adapter, "_transform", lambda _: pytest.fail("invalid input crossed the execution boundary"))
    with pytest.raises(ValueError, match="distinct"):
        adapter.uppercase({"items": payload}, {}, checkpoint_dir=checkpoint)
    assert not checkpoint.exists()


def test_batch_reuses_98_confirmed_items_and_retries_only_two_temporary_failures(adapter, monkeypatch, tmp_path):
    payload = items(100)
    retry_values = {payload[index]["source"] for index in (8, 90)}
    failures = set(retry_values)
    calls = []

    def flaky(source):
        calls.append(source)
        if source in failures:
            failures.remove(source)
            raise OSError("test-time local fault")
        return source.upper()

    monkeypatch.setattr(adapter, "_transform", flaky)
    first = adapter.uppercase({"items": payload}, {}, checkpoint_dir=tmp_path)
    assert first["batch_receipt"]["succeeded"] == 98
    assert [(row["item_id"], row["retryable"]) for row in first["results"] if row["status"] == "failed"] == [
        (payload[8]["item_id"], True), (payload[90]["item_id"], True),
    ]
    calls.clear()
    second = adapter.uppercase({"items": payload}, {}, checkpoint_dir=tmp_path)
    assert second["batch_receipt"]["succeeded"] == 100
    assert second["batch_receipt"]["reused"] == 98 and second["batch_receipt"]["executed"] == 2
    assert set(calls) == retry_values
    changed = [{**payload[0], "source": "changed"}, *payload[1:]]
    final = adapter.uppercase({"items": changed}, {}, checkpoint_dir=tmp_path)
    assert final["batch_receipt"]["reused"] == 99 and final["results"][0]["result"] == "CHANGED"


def test_cancelled_batch_keeps_confirmed_item_and_rejects_invalid_items_independently(adapter, monkeypatch, tmp_path):
    payload = items(3)
    payload[1]["source"] = 3
    cancelled = Event()
    calls = []

    def stop_after_first(source):
        calls.append(source)
        cancelled.set()
        return source.upper()

    monkeypatch.setattr(adapter, "_transform", stop_after_first)
    first = adapter.uppercase({"items": payload}, {}, checkpoint_dir=tmp_path,
                              cancel_requested=cancelled.is_set)
    assert [row["status"] for row in first["results"]] == ["succeeded", "cancelled", "cancelled"]
    assert calls == [payload[0]["source"]]
    second = adapter.uppercase({"items": payload}, {}, checkpoint_dir=tmp_path)
    assert calls == [payload[0]["source"], payload[2]["source"]]
    assert second["batch_receipt"]["reused"] == 1
    assert second["results"][1] == {"item_id": payload[1]["item_id"], "status": "failed",
                                    "code": "invalid_source", "retryable": False}


def test_corrupt_checkpoint_is_recomputed_instead_of_returned_as_an_item_receipt(adapter, tmp_path):
    payload = items(1)
    first = adapter.uppercase({"items": payload}, {}, checkpoint_dir=tmp_path)
    checkpoint, = tmp_path.glob("*.json")
    checkpoint.write_bytes(b'{"result":"forged"}')
    retried = adapter.uppercase({"items": payload}, {}, checkpoint_dir=tmp_path)
    assert retried["batch_receipt"]["executed"] == 1
    assert retried["results"] == first["results"]


def test_batch_items_with_individual_approval_data_stay_outside_local_execution(adapter, monkeypatch):
    payload = items(2)
    payload[0]["requires_review"] = True
    calls = []

    def transform(source):
        calls.append(source)
        return source.upper()

    monkeypatch.setattr(adapter, "_transform", transform)
    outcome = adapter.uppercase({"items": payload}, {})
    assert calls == [payload[1]["source"]]
    assert [item["status"] for item in outcome["results"]] == ["failed", "succeeded"]
    assert outcome["results"][0]["retryable"] is False


def test_graph_cancellation_reaches_the_local_adapter_between_items(adapter, tmp_path, monkeypatch):
    from flow_base.graph import qualification
    from flow_base.graph.session import GraphSession
    from flow_base.runtime import Runtime, atomic_json

    runtime = Runtime(tmp_path / "share_states")
    session = GraphSession(runtime, "job_" + "a" * 32)
    descriptor = json.loads(Path(adapter.__file__).with_name("batch.adapters.json").read_text(encoding="utf-8"))
    spec = descriptor["routinekeel.text_upper_batch"]
    entry = SimpleNamespace(load=lambda: adapter.uppercase)
    monkeypatch.setattr(qualification, "local_entry", lambda _: (entry, "fixture-binding"))
    node = {"id": "batch", "kind": "task", "capability": "text.upper_batch",
            "inputs": {"items": {"source": "input://items", "port": spec["inputs"]["items"]}},
            "outputs": spec["outputs"]}
    state = {"plan_hash": "fixture", "plan": {"graph": {"quality_contract": {}}}, "history": [], "audit": [],
             "pending_tasks": {}, "nodes": {"batch": {"attempt": 0}}, "inputs": {"items": items(3)},
             "bindings": {"batch": {"provider": "portable_local", "portable_adapter": spec,
                                    "implementation_hash": "fixture-binding", "qualification_receipt": "fixture"}}}

    def transform(source):
        atomic_json(session.folder / "cancel-request.json", {"id": "cancel", "plan_hash": state["plan_hash"]})
        return source.upper()

    monkeypatch.setattr(adapter, "_transform", transform)
    session.execute(state, node)
    assert state["cancelled"] is True
    outputs = state["nodes"]["batch"]["outputs"]
    assert outputs["batch_receipt"]["executed"] == 1
    assert [row["status"] for row in outputs["results"]] == ["succeeded", "cancelled", "cancelled"]
