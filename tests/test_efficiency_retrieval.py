"""Check bounded retrieval and source-bound index provenance."""

import json
import shutil

import pytest
from flow_base.blueprints.sessions import Assets
from flow_base.core.run_context import activate
from flow_base.efficiency.operation_metrics import record_operation
from flow_base.graph import documents
from flow_base.runtime import FlowError, Runtime, digest
from routinekeel_contracts.domain_assets import canonical_json
from test_efficiency_evidence import assessment as assessment  # noqa: PLC0414 - Re-export the pytest fixture.


@pytest.fixture
def indexed_sources(assessment, monkeypatch, tmp_path):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    assets = Assets(context.runtime)
    provider = [tmp_path / "documa.exe", "fixture-version", "a" * 64]
    monkeypatch.setattr(documents, "document_provider", lambda *_: tuple(provider))
    originals = []
    calls = []

    def build(_executable, store, source, version):
        suffix = source.stem
        ir, index = (tmp_path / f"{suffix}.{kind}.json" for kind in ("ir", "index"))
        ir.write_text("document IR " + suffix, encoding="utf-8")
        index.write_text("document context " + suffix, encoding="utf-8")
        return {"version": documents.VERSION, "provider_version": version, "document_id": suffix,
                "source_location_fingerprint": digest(str(source)),
                "ir": store.store(ir), "index": store.store(index)}

    def search(_exe, index, query, **_params):
        calls.append((index.name, query))
        citation = {"blockId": "required", "snippet": "只有本條款保留例外 317。",
                    "sourceSpan": {"page": 2}}
        return {"candidates": [
            {"blockId": "too-long", "snippet": "一般背景" * 1200}, citation, citation,
        ], "route": "graph-first", "graph_used": True}

    monkeypatch.setattr(documents, "_build", build)
    monkeypatch.setattr(documents, "search_document_index", search)
    for letter in "ab":
        path = tmp_path / f"{letter}.html"
        path.write_text(f"<p>{letter}</p>", encoding="utf-8")
        originals.append(assets.store(path))
    with activate(context):
        indexes = documents.index_documents(context.runtime, assets, originals)
    return service, context, assets, indexes, calls, provider


def test_bounded_query_preserves_independent_sources_and_reuses_verified_results(indexed_sources):
    service, context, assets, indexes, calls, _ = indexed_sources
    policy = {"max_evidence_bytes": 1024, "max_evidence_blocks": 3, "minimum_sources": 2, "reuse_query": True}
    with activate(context):
        first = documents.search_indexes(context.runtime, assets, indexes, "例外", **policy)
        repeat = documents.search_indexes(context.runtime, assets, indexes, " 例外 ", **policy)
    assert repeat == first and len(calls) == 2
    assert len(canonical_json(first)) <= 1024
    assert {row["source"] for row in first} == set(indexes)
    assert [row["candidates"] for row in first] == [[{
        "blockId": "required", "snippet": "只有本條款保留例外 317。", "sourceSpan": {"page": 2},
    }]] * 2
    result = service.inspect_efficiency(context.run_id)
    rules = {row["rule_id"]: row for row in result["assessment"]["findings"]}
    assert rules["DATA-01"]["verdict"] == "pass"
    assert rules["DATA-08"]["verdict"] == "pass"
    assert rules["DATA-02"]["evidence"]["observations"][-1]["metrics"]["searches_executed"] == 0
    assert rules["DATA-01"]["evidence"]["observations"][0]["metrics"]["duplicates_removed"] == 2
    with activate(context), pytest.raises(FlowError, match="必要來源"):
        documents.search_indexes(context.runtime, assets, indexes, "例外",
                                 max_evidence_bytes=len(canonical_json(first)) - 10, minimum_sources=2)
    rejected = service.inspect_efficiency(context.run_id)
    assert next(row["verdict"] for row in rejected["assessment"]["findings"] if row["rule_id"] == "DATA-08") == "blocked"


def test_stale_or_misattributed_index_is_refused_before_any_search(indexed_sources):
    service, context, assets, indexes, calls, provider = indexed_sources
    first, second = indexes
    misattributed = {first: {**indexes[first], "index": indexes[second]["index"]}}
    with activate(context), pytest.raises(FlowError, match="重建"):
        documents.search_indexes(context.runtime, assets, misattributed, "例外")
    provider[1] = "changed-provider"
    with activate(context), pytest.raises(FlowError, match="重建"):
        documents.search_indexes(context.runtime, assets, indexes, "例外")
    assert not calls
    rule = next(row for row in service.inspect_efficiency(context.run_id)["assessment"]["findings"]
                if row["rule_id"] == "DATA-03")
    assert rule["verdict"] == "blocked"


def test_evidence_budget_reserves_a_whole_block_for_each_required_source(indexed_sources, monkeypatch):
    _, context, assets, indexes, _, _ = indexed_sources
    first, second = sorted(indexes)
    long_block = {"blockId": "long", "snippet": "a" * 290}
    first_short = {"blockId": "first", "snippet": "可用引文"}
    second_short = {"blockId": "second", "snippet": "必要的獨立引文"}
    candidates = {assets.resolve(indexes[first]["index"]): [long_block, first_short],
                  assets.resolve(indexes[second]["index"]): [second_short]}
    monkeypatch.setattr(documents, "search_document_index", lambda _exe, path, *_args, **_opts: {
        "candidates": candidates[path], "route": "lexical-first", "graph_used": False,
    })

    reference = documents.search_indexes(context.runtime, assets, indexes, "查詢")
    budget = len(canonical_json([{**reference[0], "candidates": [long_block]},
                                 {**reference[1], "candidates": []}]))
    selected = documents.search_indexes(context.runtime, assets, indexes, "查詢", max_evidence_blocks=2,
                                        max_evidence_bytes=budget, minimum_sources=2)
    assert [row["candidates"] for row in selected] == [[first_short], [second_short]]
    assert len(canonical_json(selected)) <= budget


def test_query_observation_detects_no_new_evidence_under_same_source_scope(indexed_sources):
    service, context, assets, indexes, calls, _ = indexed_sources
    with activate(context):
        documents.search_indexes(context.runtime, assets, indexes, "第一次", max_evidence_blocks=2)
        documents.search_indexes(context.runtime, assets, indexes, "第二次", max_evidence_blocks=2)
    assert len(calls) == 4
    rule = next(row for row in service.inspect_efficiency(context.run_id)["assessment"]["findings"]
                if row["rule_id"] == "DATA-02")
    assert rule["verdict"] == "warning"
    first, second = rule["evidence"]["observations"]
    assert first["metrics"]["query_fingerprint"] != second["metrics"]["query_fingerprint"]


def test_relocated_workspace_rebuilds_indexes_with_current_source_locations(indexed_sources, tmp_path):
    _, context, assets, indexes, calls, _ = indexed_sources
    moved = Runtime(tmp_path / "relocated" / "share_states")
    moved_assets = Assets(moved)
    for path in assets.root.iterdir():
        shutil.copyfile(path, moved_assets.root / path.name)
    shutil.copytree(context.runtime.home / "base_step_cache", moved.home / "base_step_cache")

    with pytest.raises(FlowError, match="重建"):
        documents.search_indexes(moved, moved_assets, indexes, "例外")
    assert calls == []

    rebuilt = documents.index_documents(moved, moved_assets, list(indexes))
    assert rebuilt.keys() == indexes.keys()
    assert all(rebuilt[token]["source_location_fingerprint"] != indexes[token]["source_location_fingerprint"]
               for token in indexes)
    results = documents.search_indexes(moved, moved_assets, rebuilt, "例外", max_evidence_blocks=2, minimum_sources=2)
    assert {row["source"] for row in results if row["candidates"]} == set(indexes)
    assert documents.index_documents(context.runtime, assets, list(indexes)) == indexes


def test_legacy_index_uses_verified_original_locator(indexed_sources, monkeypatch, tmp_path):
    _, context, assets, indexes, calls, provider = indexed_sources
    old_build = documents._build
    provider[1] = "legacy-fixture-version"

    def legacy_build(exe, store, source, version):
        record = old_build(exe, store, source, version)
        record.pop("source_location_fingerprint")
        index = tmp_path / "legacy.context.json"
        index.write_text(json.dumps({"metadata": {"sourceName": str(source)}}), encoding="utf-8")
        record["index"] = store.store(index)
        return record

    monkeypatch.setattr(documents, "_build", legacy_build)
    legacy = documents.index_documents(context.runtime, assets, list(indexes))
    monkeypatch.setattr(documents, "_build", lambda *_: pytest.fail("legacy index needlessly rebuilt"))
    assert documents.index_documents(context.runtime, assets, list(legacy)) == legacy
    assert len(documents.search_indexes(context.runtime, assets, legacy, "例外")) == len(legacy)
    assert len(calls) == len(legacy)


@pytest.mark.parametrize(("metrics", "verdict"), [
    ({"mode": "native_only", "pages": 3, "native_pages": 3, "full_page_ocr": 0}, "pass"),
    ({"mode": "image_ocr", "scan_candidates": 1, "scan_pages_read": 1, "other_pages_ocr": 0}, "pass"),
    ({"mode": "image_ocr", "scan_candidates": 1, "scan_pages_read": 1, "other_pages_ocr": 1}, "warning"),
    ({"mode": "native_changed", "native_pages_ocr": 1}, "blocked"),
    ({"mode": "scan_unresolved", "scan_candidates": 1, "low_confidence_pages": 1}, "blocked"),
    ({"full_page_ocr": 1}, "needs_evidence"),
])
def test_ocr_assessment_classifies_observed_native_and_scan_coverage(assessment, metrics, verdict):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    with activate(context):
        record_operation(context.runtime, "document_ocr", {**metrics, "private_text": "omit"})
    report = service.inspect_efficiency(context.run_id)
    rule = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "DATA-04")
    assert rule["verdict"] == verdict
    observation, = rule["evidence"]["observations"]
    assert observation["metrics"] == metrics
