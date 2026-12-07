"""Exercise common steps through Studio, Graph Runtime and the installed delivery path."""

import json
import shutil
import zlib
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest
from flow_base.blueprints.adapter import BlueprintAdapter
from flow_base.blueprints.bundled_skills import load_bundled_skills
from flow_base.blueprints.sessions import Assets
from flow_base.core.run_context import ACTIVE_RUN, RunContext
from flow_base.efficiency.graph import _graph_nodes
from flow_base.graph import documents
from flow_base.graph.base_steps import execute_reconciliation
from flow_base.graph.external import record_observation
from flow_base.graph.session import GraphSession
from flow_base.runtime import FlowError, Runtime, atomic_json, digest, read_json
from flow_base.storage.delivery import prepare_staging
from flow_base.studio import studio_request
from routinekeel_contracts.base_steps import (
    CRITIC,
    DESIGN_KEY,
    DOCUMENT_SEARCH,
    JUDGE,
    RECONCILE_PLAN,
    RECONCILE_RUN,
    REVISER,
    SKILL_LOAD,
    VERSION,
    ReconciliationPlan,
    task_node,
)
from routinekeel_contracts.documa import call_documa
from routinekeel_contracts.errors import StudioError
from routinekeel_contracts.graph_validator import validate_blueprint
from test_graph_builder import data_graph
from test_graph_scheduler import setup
from test_studio_design_contract import approve, finish, install, sketch


def test_named_file_delivery_and_withheld_preview_keep_previous_version_separate(
    tmp_path,
):
    runtime = Runtime(tmp_path / "share_states")
    assets = Assets(runtime)
    source = tmp_path / "evidence.txt"
    source.write_text("previous result", encoding="utf-8")
    reference = assets.store(source)
    token = ACTIVE_RUN.set(RunContext(runtime, "run_first", tmp_path, None))
    adapter = BlueprintAdapter.__new__(BlueprintAdapter)
    adapter.plan_data = {"format": 2, "graph": {"quality_contract": {DESIGN_KEY: 1}}}
    adapter.assets = assets
    terminal = tmp_path / "terminal.json"
    output = tmp_path / "delivery"
    try:
        atomic_json(
            terminal,
            {
                "status": "complete",
                "result_status": "accepted",
                "outputs": {"evidence": reference},
            },
        )
        first = adapter.publish_outputs(terminal, output, None)
    finally:
        ACTIVE_RUN.reset(token)
    artifact = "artifacts/" + reference.removeprefix("asset:")
    assert read_json(output / first["result_delivery"]["link_index"])["outputs"][
        "evidence"
    ]["file_paths"] == [artifact]
    with ZipFile(output / first["result_delivery"]["archive"]) as archive:
        assert archive.read(artifact) == source.read_bytes()

    stage = prepare_staging(output, "run_next")
    atomic_json(terminal, {"status": "waiting"})
    token = ACTIVE_RUN.set(RunContext(runtime, "run_next", tmp_path, None))
    try:
        next_report = adapter.publish_outputs(terminal, stage, None)
    finally:
        ACTIVE_RUN.reset(token)
    assert next_report["graph_delivery_status"] == "withheld"
    assert not list((stage / "artifacts").iterdir())
    assert (output / artifact).read_bytes() == source.read_bytes()
    assert (output / first["result_delivery"]["archive"]).is_file()


def graph_with(inputs, nodes, outputs, sample_input, expected):
    graph = data_graph()
    graph.update(
        inputs={key: {"type": kind} for key, kind in inputs.items()},
        nodes=nodes,
        outputs=outputs,
    )
    graph["quality_contract"] = {
        "success_criteria": ["交付具名結果"],
        "golden_cases": [{"inputs": sample_input, "expected": expected}],
    }
    return graph


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        (
            [{"id": 1, "value": "0.25"}, {"id": 2, "value": "0.25"}],
            ["matched", "matched", "matched"],
        ),
        ([{"id": 1, "value": "0.25"}], ["mismatched", "mismatched", "mismatched"]),
        (
            [{"id": 1, "value": "0.25"}, {"id": 1, "value": "0.25"}],
            ["matched", "matched", "invalid_input"],
        ),
        (
            [{"id": 1, "value": "0.25"}, {"id": 2}],
            ["matched", "invalid_input", "invalid_input"],
        ),
    ],
)
def test_reconciliation_checks_exact_tolerance_count_and_invalid_rows(rows, expected):
    spec = ReconciliationPlan.model_validate(
        {
            "rules": [
                {
                    "id": "count",
                    "operation": "count",
                    "left": "/rows",
                    "right": "/rows",
                },
                {
                    "id": "sum",
                    "operation": "sum",
                    "left": "/rows",
                    "left_field": "/value",
                    "right": "/totals",
                    "tolerance": "0.01",
                },
                {
                    "id": "keyed",
                    "operation": "keyed",
                    "left": "/rows",
                    "left_key": "/id",
                    "left_field": "/value",
                    "right": "/rows",
                    "right_key": "/id",
                    "right_field": "/value",
                },
            ]
        }
    ).model_dump(mode="json")
    plan = {"version": VERSION, "spec": spec, "sha256": digest([VERSION, spec])}
    right = {
        "rows": [{"id": 1, "value": "0.25"}, {"id": 2, "value": "0.25"}],
        "totals": ["0.51"],
    }
    result = execute_reconciliation(plan, {"rows": rows}, right)
    assert [check["status"] for check in result["report"]["checks"]] == expected
    assert result["matched"] == all(status == "matched" for status in expected)
    with pytest.raises(ValueError, match="版本或指紋不符"):
        execute_reconciliation({**plan, "sha256": "changed"}, {"rows": rows}, right)


def test_studio_reconciliation_plan_reuses_cache_and_delivers_current_result(
    tmp_path, workflow_design_review
):
    nodes = [
        task_node(
            RECONCILE_PLAN,
            "plan",
            {},
            parameters={
                "rules": [
                    {
                        "id": "total",
                        "operation": "sum",
                        "left": "/lines",
                        "left_field": "/value",
                        "right": "/totals",
                        "tolerance": "0.01",
                    },
                    {"id": "code", "left": "/code", "right": "/code"},
                    {
                        "id": "detail",
                        "operation": "keyed",
                        "left": "/lines",
                        "left_key": "/id",
                        "left_field": "/value",
                        "right": "/detail",
                        "right_key": "/key",
                        "right_field": "/amount",
                    },
                ]
            },
        ),
        task_node(
            RECONCILE_RUN,
            "compare",
            {
                "plan": "artifact://plan/plan",
                "left": "input://left",
                "right": "input://right",
            },
        ),
    ]
    inputs = {
        "left": {
            "lines": [{"id": 1, "value": "0.1"}, {"id": 2, "value": "0.2"}],
            "code": "A",
        },
        "right": {
            "totals": ["0.30"],
            "code": "A",
            "detail": [
                {"key": 2, "amount": "0.2"},
                {"key": 1, "amount": "0.1"},
            ],
        },
    }
    graph = graph_with(
        {"left": "object", "right": "object"},
        nodes,
        {"matched": "artifact://compare/matched"},
        inputs,
        {"matched": True},
    )
    draft = sketch(tmp_path, graph)
    assert RECONCILE_PLAN in draft["draft_design"]["base_step_catalog"]["tasks"]
    final = finish(tmp_path, draft, workflow_design_review(draft))
    assert (
        final["design_review"]["base_steps"]["tasks"]["plan"]["capability"]
        == RECONCILE_PLAN
    )
    assert "底座 · 執行勾稽" in final["design_review"]["final_diagram"]
    service = install(tmp_path, approve(tmp_path, final))

    request = tmp_path / "job.json"
    request.write_text(json.dumps({"inputs": inputs}))
    first = service.run_workflow_sync({"task": "graph_copy", "source": request})
    assert first["blueprint"]["outputs"] == {"matched": True}
    output = Path(first["output"])
    delivery = first["result_delivery"]
    assert (
        read_json(output / delivery["link_index"])["outputs"]["matched"]["key"]
        == "matched"
    )
    assert "[具名輸出的 JSON](results.json)" in (output / delivery["links"]).read_text(
        encoding="utf-8"
    )
    with ZipFile(output / delivery["archive"]) as bundle:
        assert set(bundle.namelist()) == {
            "artifacts/results.json",
            "artifacts/result-links.json",
            "artifacts/result-links.md",
        }
        assert json.loads(bundle.read("artifacts/results.json")) == {"matched": True}
    assert service.list_run_artifacts(first["run_id"])

    inputs["right"] = {
        "totals": ["9"],
        "code": "B",
        "detail": [{"key": 3, "amount": "0.2"}],
    }
    request = tmp_path / "next-job.json"
    request.write_text(json.dumps({"inputs": inputs}))
    second = service.run_workflow_sync({"task": "graph_copy", "source": request})[
        "blueprint"
    ]
    assert second["outputs"] == {"matched": False}
    checks = second["nodes"]["compare"]["outputs"]["report"]["checks"]
    assert [row["status"] for row in checks] == [
        "mismatched",
        "mismatched",
        "mismatched",
    ]
    assert checks[-1]["left_only"]["examples"] == [1, 2]
    history = read_json(
        GraphSession(service.workspace.runtime, second["session_id"]).path
    )["history"]
    assert history[0]["evidence"]["kind"] == "local_cache"
    nodes[0]["parameters"]["rules"][0]["tolerance"] = "0.02"
    runtime, plan, bindings = setup(tmp_path, graph)
    revised = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)
    revised_history = read_json(GraphSession(runtime, revised["session_id"]).path)[
        "history"
    ]
    assert revised_history[0]["evidence"]["kind"] == "local_execution"
    assert (
        revised_history[0]["evidence"]["plan_sha256"]
        != history[0]["evidence"]["plan_sha256"]
    )


def _pdf(path):
    stream = b"BT /F1 12 Tf 40 80 Td (reconciliation fixture) Tj ET"
    entries = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 150] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    _write_pdf(path, entries)


def _write_pdf(path, entries):
    data = b"%PDF-1.4\n"
    offsets = []
    for number, item in enumerate(entries, 1):
        offsets.append(len(data))
        data += b"%d 0 obj\n" % number + item + b"\nendobj\n"
    xref = len(data)
    size = len(entries) + 1
    data += b"xref\n0 %d\n0000000000 65535 f \n" % size + b"".join(
        b"%010d 00000 n \n" % v for v in offsets
    )
    data += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref)
    path.write_bytes(data)


def _docx(path, text="reconciliation fixture"):
    with ZipFile(path, "w") as doc:
        doc.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        doc.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        doc.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p></w:body></w:document>",
        )


@pytest.fixture
def documa_executable():
    executable = shutil.which("documa")
    if not executable:
        pytest.skip("Documa CLI is not installed")
    return Path(executable)


def _mixed_pdf(path, text):
    from PIL import Image, ImageDraw, ImageFont

    scan = Image.new("RGB", (960, 600), "white")
    draw = ImageDraw.Draw(scan)
    draw.text((70, 145), "SCAN TOKEN RAVEN 742", fill="black", font=ImageFont.load_default(size=48))
    pixels = zlib.compress(scan.tobytes())

    def stream(payload):
        return b"<< /Length %d >>\nstream\n" % len(payload) + payload + b"\nendstream"

    _write_pdf(path, [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 6 0 R 9 0 R] /Count 3 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 480 300] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        stream(b"BT /F1 14 Tf 35 205 Td (" + text.encode("ascii") + b") Tj ET"),
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 480 300] /Resources << /XObject << /Scan 7 0 R >> >> /Contents 8 0 R >>",
        b"<< /Type /XObject /Subtype /Image /Width 960 /Height 600 /ColorSpace /DeviceRGB /BitsPerComponent 8 "
        b"/Filter /FlateDecode /Length %d >>\nstream\n" % len(pixels) + pixels + b"\nendstream",
        stream(b"q 480 0 0 300 0 0 cm /Scan Do Q"),
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 480 300] >>",
    ])


def _pdf_ocr_graph(source):
    inputs = {"pdf": {"$file": source.name}, "query": "RAVEN 742"}
    graph = graph_with(
        {"pdf": "file", "query": "string", "document_indexes": "object"},
        [task_node(DOCUMENT_SEARCH, "search", {"indexes": "input://document_indexes", "query": "input://query"},
                   parameters={"route": "lexical-first", "image_ocr": True, "reuse_query": True})],
        {"results": "artifact://search/matches"}, inputs, {"results": []},
    )
    graph["quality_contract"][DESIGN_KEY] = 1
    return graph, inputs


def test_pdf_ocr_uses_a_separate_index_and_cites_the_original_scan_page(tmp_path, documa_executable, monkeypatch):
    from routinekeel_contracts import documa

    source = tmp_path / "mixed.pdf"
    _mixed_pdf(source, "NATIVE ANCHOR 317, retain the original text.")
    graph, inputs = _pdf_ocr_graph(source)
    runtime, plan, bindings = setup(tmp_path, graph)
    calls = []
    invoke = documa.call_documa
    worker = documa._ocr_worker
    executable, version, _ = documa.document_provider(tmp_path, tmp_path)
    selective = documa.selective_pdf_ocr_provider(executable, version, tmp_path)

    def counted(executable, *args, **kwargs):
        if "--ocr" in args:
            calls.append("whole_document")
        return invoke(executable, *args, **kwargs)

    def counted_worker(python, action, *args, **kwargs):
        if action == "recognize":
            calls.append("selected_pages")
            assert json.loads(args[-1]) == [2]
        return worker(python, action, *args, **kwargs)

    monkeypatch.setattr(documa, "call_documa", counted)
    monkeypatch.setattr(documa, "_ocr_worker", counted_worker)
    with monkeypatch.context() as legacy:
        legacy.setattr(documents, "selective_pdf_ocr_provider", lambda *_: None)
        previous = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)
    assert previous["status"] == "complete"
    old_result, = previous["outputs"]["results"]
    assert old_result["ocr"]["full_page_ocr"] == 2 and old_result["ocr"]["other_pages_ocr"] == 1
    native, = previous["document_indexes"].values()
    stored_ir = Assets(runtime).resolve(native["ir"])
    before = stored_ir.read_bytes()

    view = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)
    assert view["status"] == "complete", view["nodes"]
    result, = view["outputs"]["results"]
    assert view["document_indexes"] == previous["document_indexes"] and stored_ir.read_bytes() == before
    assert result["ocr"] == {"mode": "image_ocr", "pages": 3, "native_pages": 1, "scan_candidates": 1,
                            "full_page_ocr": 1 if selective else 2, "native_pages_ocr": 0,
                            "other_pages_ocr": 0 if selective else 1, "scan_pages_read": 1,
                            "low_confidence_pages": 0, "image_ocr": 0,
                            **({"strategy": "selected_pages"} if selective else {})}
    assert result["index"] != native["index"]
    if selective:
        assert result["index"] != old_result["index"]
    citation = next(row for row in result["candidates"] if "RAVEN 742" in row["snippet"])
    assert citation["sourceSpan"]["pageRefs"] == [2] and citation["sourceSpan"]["bboxRefs"]

    repeated = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)
    assert repeated["outputs"] == view["outputs"]
    assert calls == (["whole_document", "selected_pages"] if selective else ["whole_document"])
    with monkeypatch.context() as legacy:
        legacy.setattr(documents, "selective_pdf_ocr_provider", lambda *_: None)
        restored = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)
    assert restored["outputs"] == previous["outputs"]
    native_results, = documents.search_indexes(runtime, Assets(runtime), view["document_indexes"], "NATIVE ANCHOR")
    assert native_results["index"] == native["index"] and "ocr" not in native_results
    assert any("NATIVE ANCHOR" in row["snippet"] for row in native_results["candidates"])

    project = studio_request(tmp_path, "create", {"name": "混合 PDF", "task": "保留掃描頁引用"})
    attached = studio_request(tmp_path, "attach", {"project_id": project["project_id"],
                              "expected_revision": project["revision"], "path": str(source)})
    query = {"project_id": project["project_id"], "source_id": attached["source_id"],
             "version": attached["version"], "relative": source.name, "query": "RAVEN 742", "route": "lexical-first"}
    studio_found = studio_request(tmp_path, "search_document", {**query, "image_ocr": True})
    assert studio_found["ocr"] == result["ocr"]
    assert any("RAVEN 742" in row["snippet"] and row["sourceSpan"]["pageRefs"] == [2]
               for row in studio_found["candidates"])
    original = studio_request(tmp_path, "search_document", {**query, "query": "NATIVE ANCHOR"})
    assert "ocr" not in original and any("NATIVE ANCHOR" in row["snippet"] for row in original["candidates"])


def test_documa_ocr_selection_skips_native_only_and_rejects_replaced_original_text(tmp_path, documa_executable, monkeypatch):
    from routinekeel_contracts import documa

    native_only = tmp_path / "native.pdf"
    _pdf(native_only)
    raw_dir = tmp_path / "native"
    raw_dir.mkdir()
    _, ir, _ = documa.build_document_index(documa_executable, native_only, raw_dir)
    with monkeypatch.context() as control:
        control.setattr(documa, "call_documa", lambda *_args, **_kw: pytest.fail("native-only OCR ran"))
        candidate, receipt = documa.build_pdf_ocr_candidate(documa_executable, native_only, ir, raw_dir)
    assert candidate is None and receipt["mode"] == "native_only" and receipt["full_page_ocr"] == 0

    sparse = tmp_path / "sparse.pdf"
    _mixed_pdf(sparse, "N")
    runtime = Runtime(tmp_path / "share_states")
    assets = Assets(runtime)
    indexes = documents.index_documents(runtime, assets, [assets.store(sparse)])
    with monkeypatch.context() as legacy:
        legacy.setattr(documents, "selective_pdf_ocr_provider", lambda *_: None)
        with pytest.raises(FlowError, match="已保留原始文件索引") as error:
            documents.search_indexes(runtime, assets, indexes, "RAVEN 742", image_ocr=True)
    assert error.value.code == "DOCUMENT_OCR_INCOMPLETE"
    executable, version, _ = documa.document_provider(tmp_path, tmp_path)
    if documa.selective_pdf_ocr_provider(executable, version, tmp_path):
        found, = documents.search_indexes(runtime, assets, indexes, "RAVEN 742", image_ocr=True)
        assert found["ocr"]["full_page_ocr"] == 1 and found["ocr"]["native_pages_ocr"] == 0
        assert found["candidates"][0]["sourceSpan"]["pageRefs"] == [2]
    assert documents.index_documents(runtime, assets, list(indexes)) == indexes


@pytest.mark.parametrize(("defect", "mode"), [
    ("low_confidence", "scan_unresolved"),
    ("changed_bbox", "native_changed"),
    ("outside_scope", "scan_unresolved"),
])
def test_selected_pdf_ocr_rejects_unverified_page_results(tmp_path, monkeypatch, defect, mode):
    from routinekeel_contracts import documa

    source = tmp_path / "mixed.pdf"
    native = tmp_path / "native.json"
    pages = [
        {"page_number": 1, "images": [], "blocks": [
            {"id": "p1", "bbox": [0, 0, 20, 10], "text": {"raw_text": "original"}},
        ]},
        {"page_number": 2, "images": [{}], "blocks": []},
        {"page_number": 3, "images": [], "blocks": []},
    ]
    document = {"id": "fixture", "source_name": str(source), "pages": pages}
    native.write_text(json.dumps(document), encoding="utf-8")
    original = native.read_bytes()

    def recognize(_python, action, _cli, _version, _fingerprint, source_arg, ir, output, selected, *, directory):
        assert action == "recognize" and ir == native and source_arg == source and json.loads(selected) == [2]
        pages[1]["blocks"] = [{"id": "p2-ocr", "bbox": [5, 5, 15, 15], "text": {"raw_text": "scan evidence"}}]
        report = [{"page": 2, "mode": "full-page", "blocks_created": 1}]
        if defect == "low_confidence":
            pages[1]["metadata"] = {"ocr_low_confidence": True}
        if defect == "changed_bbox":
            pages[0]["blocks"][0]["bbox"] = [0, 0, 21, 10]
        if defect == "outside_scope":
            report.append({"page": 3, "mode": "full-page", "blocks_created": 0})
        output.write_text(json.dumps(document), encoding="utf-8")
        return {"document_id": "fixture", "ocr": {"pages": report}}

    monkeypatch.setattr(documa, "_ocr_worker", recognize)
    monkeypatch.setattr(documa, "call_documa", lambda *_args, **_kwargs: pytest.fail("rejected OCR reached Documa CLI"))
    selective = documa.SelectivePdfOcr(tmp_path / "python", "0.9.0", "a" * 64, "b" * 64)
    candidate, receipt = documa.build_pdf_ocr_candidate(tmp_path / "documa", source, native, tmp_path, selective=selective)
    assert candidate is None and receipt["mode"] == mode and native.read_bytes() == original
    if defect == "low_confidence":
        assert receipt["low_confidence_pages"] == 1 and receipt["scan_pages_read"] == 0
    with pytest.raises(StudioError) as error:
        documa.require_complete_pdf_ocr(receipt)
    assert error.value.code == "DOCUMENT_OCR_INCOMPLETE"


def test_documa_indexes_pdf_and_docx_and_searches_in_runtime_and_studio(
    tmp_path, documa_executable, monkeypatch
):
    real_build = documents._build
    real_search = documents.search_document_index
    parsed = []
    searched = []

    def observe_build(executable, assets, source, version):
        parsed.append(source.suffix)
        return real_build(executable, assets, source, version)

    def observe_search(executable, index, query, **kwargs):
        searched.append(index.name)
        return real_search(executable, index, query, **kwargs)

    monkeypatch.setattr(documents, "_build", observe_build)
    monkeypatch.setattr(documents, "search_document_index", observe_search)
    _pdf(tmp_path / "example.pdf")
    _docx(tmp_path / "example.docx")
    inputs = {
        "pdf": {"$file": "example.pdf"},
        "office": {"$file": "example.docx"},
        "query": "reconciliation",
    }
    graph = graph_with(
        {
            "pdf": "file",
            "office": "file",
            "query": "string",
            "document_indexes": "object",
        },
        [
            task_node(
                DOCUMENT_SEARCH,
                "search",
                {"indexes": "input://document_indexes", "query": "input://query"},
                parameters={"route": "graph-first", "max_evidence_blocks": 2,
                            "max_evidence_bytes": 4_096, "minimum_sources": 2, "reuse_query": True},
            )
        ],
        {"results": "artifact://search/matches"},
        inputs,
        {"results": []},
    )
    graph["quality_contract"][DESIGN_KEY] = 1
    runtime, plan, bindings = setup(tmp_path, graph)
    view = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)
    assert view["status"] == "complete", view
    assert len(view["document_indexes"]) == 2
    assert {Path(token[6:]).suffix for token in view["document_indexes"]} == {
        ".docx",
        ".pdf",
    }
    for result in view["outputs"]["results"]:
        assert result["route"] == "graph-first" and result["graph_used"]
        assert len(result["candidates"]) == 1 and result["candidates"][0]["blockId"]
        assert any(
            "reconciliation" in row.get("snippet", "") for row in result["candidates"]
        )
    assert (
        GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)[
            "document_indexes"
        ]
        == view["document_indexes"]
    )
    assert sorted(parsed) == [".docx", ".pdf"]
    assert len(searched) == 2
    with pytest.raises(FlowError, match="底座派生"):
        GraphSession.begin(
            runtime,
            plan,
            {"inputs": {**inputs, "document_indexes": {}}},
            tmp_path,
            bindings,
        )

    project = studio_request(
        tmp_path, "create", {"name": "文件索引", "task": "查詢文件"}
    )
    attached = studio_request(
        tmp_path,
        "attach",
        {
            "project_id": project["project_id"],
            "expected_revision": project["revision"],
            "path": str(tmp_path / "example.docx"),
        },
    )
    assert attached["preview"]["files"][0]["documa"]["relation_count"] > 0
    found = studio_request(
        tmp_path,
        "search_document",
        {
            "project_id": project["project_id"],
            "source_id": attached["source_id"],
            "version": attached["version"],
            "relative": "example.docx",
            "query": "reconciliation",
        },
    )
    assert found["candidates"] and found["candidates"][0]["blockId"]

    _docx(tmp_path / "example.docx", "reconciliation updated figures")
    revised = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)
    assert sorted(parsed) == [".docx", ".docx", ".pdf"]
    assert len(searched) == 3
    assert set(revised["document_indexes"]) != set(view["document_indexes"])
    assert any(
        "updated figures" in row.get("snippet", "")
        for match in revised["outputs"]["results"]
        for row in match["candidates"]
    )
    assert any("fixture" in row.get("snippet", "") for row in found["candidates"])


def test_reusable_document_evidence_collapses_identical_sources_and_preserves_no_hit(tmp_path, documa_executable, monkeypatch):
    example = Path(__file__).parents[1] / "docs/specs/paradoxism-integration/document-evidence-blueprint.json"
    graph = json.loads(example.read_text(encoding="utf-8"))
    graph["quality_contract"][DESIGN_KEY] = 1
    primary = tmp_path / "original.docx"
    duplicate = tmp_path / "duplicate.docx"
    _docx(primary, "reconciliation verifies invoice records")
    duplicate.write_bytes(primary.read_bytes())
    inputs = {"document": {"$file": primary.name}, "corroboration": {"$file": duplicate.name},
              "query": "reconciliation"}
    graph["quality_contract"]["golden_cases"] = [{"inputs": inputs, "expected": {"evidence": []}}]
    monkeypatch.setenv("ROUTINEKEEL_DOCUMA", str(documa_executable))
    runtime, plan, bindings = setup(tmp_path, graph)
    view = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings, offline=True)
    assert len(view["document_indexes"]) == 1
    result, = view["outputs"]["evidence"]
    assert result["source"] and result["document_id"] and result["candidates"][0]["blockId"]
    assert "reconciliation" in result["candidates"][0]["snippet"]
    missing = GraphSession.begin(runtime, plan, {"inputs": {**inputs, "query": "qzsunrelatedvpxxx"}},
                                 tmp_path, bindings, offline=True)
    assert not any(item["candidates"] for item in missing["outputs"]["evidence"])


def test_documa_is_required_for_document_inputs_only(tmp_path, monkeypatch):
    monkeypatch.setenv("ROUTINEKEEL_DOCUMA", str(tmp_path / "missing-documa.exe"))
    _pdf(tmp_path / "example.pdf")
    graph = graph_with(
        {"document": "file", "query": "string", "document_indexes": "object"},
        [
            task_node(
                DOCUMENT_SEARCH,
                "search",
                {"indexes": "input://document_indexes", "query": "input://query"},
            )
        ],
        {"results": "artifact://search/matches"},
        {"query": "fixture"},
        {"results": []},
    )
    graph["inputs"]["document"]["required"] = False
    graph["quality_contract"][DESIGN_KEY] = VERSION
    runtime, plan, bindings = setup(tmp_path, graph)
    without_document = GraphSession.begin(
        runtime, plan, {"inputs": {"query": "fixture"}}, tmp_path, bindings
    )
    assert without_document["outputs"] == {"results": []}
    with pytest.raises(FlowError) as missing:
        GraphSession.begin(
            runtime,
            plan,
            {"inputs": {"query": "fixture", "document": {"$file": "example.pdf"}}},
            tmp_path,
            bindings,
        )
    assert missing.value.code == "DOCUMA_UNAVAILABLE"


def test_documa_graph_skill_loader_is_shared_by_studio_and_runtime(
    tmp_path, documa_executable, monkeypatch
):
    monkeypatch.delenv("ROUTINEKEEL_DOCUMA_SKILL_STORE", raising=False)
    task = "Run reconciliation for an invoice ledger"
    assert (
        studio_request(tmp_path, "load_skills", {"task": task})["code"]
        == "SKILL_CONFIG_MISSING"
    )
    catalog = tmp_path / "trusted-skills"
    skill = catalog / "invoice-check"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: invoice-check\ndescription: Reconcile an invoice ledger.\n---\n\n"
        "# Invoice check\n\n## Workflow\n\nCompare the totals before delivery.\n",
        encoding="utf-8",
    )
    (skill / "skill_lifecycle.yaml").write_text(
        "dependencies:\n  skills: [test:ledger-rules]\n"
    )
    dependency = catalog / "ledger-rules"
    dependency.mkdir()
    (dependency / "SKILL.md").write_text(
        "---\nname: ledger-rules\ndescription: Requirements for source-ledger checks.\n---\n\n"
        "# Ledger rules\n\nUse the declared tolerance.\n",
        encoding="utf-8",
    )
    store = tmp_path / "documa-store"
    call_documa(
        documa_executable,
        "skills",
        "root-add",
        "test",
        catalog,
        "--store-dir",
        store,
        directory=tmp_path,
    )
    call_documa(
        documa_executable, "skills", "sync", "--store-dir", store, directory=tmp_path
    )
    monkeypatch.setenv("ROUTINEKEEL_DOCUMA_SKILL_STORE", str(store))
    selected = studio_request(
        tmp_path, "load_skills", {"task": task, "skill_names": ["test:invoice-check"]}
    )
    assert (
        selected["status"] == "ok"
        and selected["graph_trace"]
        and selected["provenance"]
    ), selected
    graph = graph_with(
        {"task": "string"},
        [
            task_node(
                SKILL_LOAD,
                "load",
                {"task": "input://task"},
                parameters={"skill_names": ["test:invoice-check"]},
            )
        ],
        {"skill": "artifact://load/bundle"},
        {"task": task},
        {"skill": {"status": "ok"}},
    )
    runtime, plan, bindings = setup(tmp_path, graph)
    result = GraphSession.begin(
        runtime, plan, {"inputs": {"task": task}}, tmp_path, bindings
    )
    assert (
        result["outputs"]["skill"]["rendered_skill_md"] == selected["rendered_skill_md"]
    )


def test_bundled_v1_skills_use_documa_dependency_graph(tmp_path, documa_executable):
    plan = {"steps": [{"title": "Review an invoice", "skills": ["review"]}]}
    load_bundled_skills(
        tmp_path,
        plan,
        {"skills": {"skills": [{"id": "review", "uses": ["rules"]}, {"id": "rules"}]}},
        {
            "skills/review/SKILL.md": b"# Review\n\nReview the invoice.\n",
            "skills/rules/SKILL.md": b"# Policy\n\nVerify the invoice totals.\n",
        },
    )
    rendered = plan["steps"][0]["skill_text"]
    assert set(rendered) == {"review", "rules"}
    assert "Verify the invoice totals." in rendered["review"]


def _model_reply(session, view, outputs):
    task = view["pending"]
    claimed = session.interact(
        "claim", {"revision": view["revision"], "task_id": task["id"]}
    )
    assert claimed["dispatch"]["instructions"]
    partial = session.interact(
        "stream_delta",
        {
            "revision": claimed["revision"],
            "task_id": task["id"],
            "sequence": 0,
            "text": "Fixture model output",
        },
    )
    record_observation(
        session.runtime.workspace_root,
        task["idempotency_key"],
        task["scope_hash"],
        "model-fixture",
        "succeeded",
        outputs,
        usage={"cost_micro_usd": 0, "model_calls": 1},
        stream={
            "count": 1,
            "completed": True,
            "hash": partial["pending"]["stream_hash"],
        },
    )
    return session.interact(
        "reconcile", {"revision": partial["revision"], "task_id": task["id"]}
    )


@pytest.mark.parametrize(
    ("passed", "invalid_step", "bad_output", "failure_code"),
    [
        (False, None, None, None),
        (True, None, None, None),
        (True, "judge", ["missing named output"], "MODEL_OUTPUT_INVALID"),
        (True, "judge", {"verdict": {"passed": True}}, "MODEL_REVIEW_INVALID"),
        (False, "revise", {"candidate": ["wrong type"]}, "MODEL_REVISION_INVALID"),
    ],
    ids=[
        "revise-and-accept",
        "accept-without-revision",
        "invalid-ports",
        "invalid-review",
        "invalid-revision",
    ],
)
def test_model_critic_revise_and_judge_use_host_receipts(
    tmp_path, desktop_test_catalog, passed, invalid_step, bad_output, failure_code
):
    judging = {"candidate": "input://candidate", "rubric": "input://rubric"}
    revising = {
        "candidate": "input://candidate",
        "critique": "artifact://critic/critique",
    }
    nodes = [
        task_node(CRITIC, "critic", judging),
        task_node(REVISER, "revise", revising),
        task_node(
            JUDGE, "judge", {**judging, "candidate": "artifact://revise/candidate"}
        ),
    ]
    inputs = {"candidate": "Original text", "rubric": {"must_include": "Details"}}
    graph = graph_with(
        {"candidate": "json", "rubric": "object"},
        nodes,
        {"verdict": "artifact://judge/verdict"},
        inputs,
        {"verdict": {"passed": True}},
    )
    wrong = task_node(REVISER, "revise", {**revising, "critique": "input://rubric"})
    wrong["depends_on"] = ["critic"]
    bad = {**graph, "nodes": [nodes[0], wrong, nodes[2]]}
    with pytest.raises(StudioError, match="批評者輸出"):
        validate_blueprint(bad)
    catalog = read_json(desktop_test_catalog)
    record = catalog["tools"]["test-sink"]
    for node in nodes:
        capability = node["capability"]
        catalog["tools"][capability] = {
            **record,
            "tool": capability,
            "permissions": [],
            "side_effect": "none",
            "inputs": {key: binding["port"] for key, binding in node["inputs"].items()},
            "outputs": node["outputs"],
            "resources": {"model_calls": 1, "cost_micro_usd": 0},
        }
    desktop_test_catalog.write_text(json.dumps(catalog))
    runtime, plan, bindings = setup(tmp_path, graph)
    initial = GraphSession.begin(runtime, plan, {"inputs": inputs}, tmp_path, bindings)
    session = GraphSession(runtime, initial["session_id"])
    assert initial["pending"]["step"] == "critic"
    view = _model_reply(
        session,
        initial,
        {
            "critique": {
                "passed": passed,
                "rationale": "Review rubric",
                "findings": [] if passed else ["Add detail"],
            }
        },
    )
    if not passed:
        assert view["pending"]["step"] == "revise"
        if invalid_step == "revise":
            failed = _model_reply(session, view, bad_output)
            assert failed["nodes"]["judge"]["status"] == "pending"
            assert failed["status"] == "failed" and not failed["pending_tasks"]
            assert failed["nodes"]["revise"]["error"] == failure_code
            assert failed["nodes"]["revise"]["receipt"] == "model-fixture"
            return
        view = _model_reply(session, view, {"candidate": "Revised text with details"})
    assert view["pending"]["step"] == "judge"
    rows, _ = _graph_nodes(read_json(session.path), session.id, "")
    revision = next(row for row in rows if row["node_path"] == "revise")
    if passed:
        assert revision["model_short_circuit"] == {
            "reason": "revision_not_required", "model_capable_steps": 1, "model_calls": 0,
        }
    else:
        assert "model_short_circuit" not in revision
    assert view["pending"]["inputs"]["candidate"] == (
        "Original text" if passed else "Revised text with details"
    )
    final = _model_reply(
        session,
        view,
        bad_output
        if invalid_step == "judge"
        else {"verdict": {"passed": True, "rationale": "Rubric met", "findings": []}},
    )
    if failure_code:
        assert final["status"] == "failed" and not final["pending_tasks"]
        assert final["nodes"]["judge"]["error"] == failure_code
        assert final["nodes"]["judge"]["receipt"] == "model-fixture"
    else:
        assert final["outputs"]["verdict"]["passed"] is True
