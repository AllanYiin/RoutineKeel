import json

from flow_base.core.service import WorkflowService
from test_workflow_design import _approval, _change, _confirm_draft, _wait
from workflow_studio.imports.paradoxism import preview_source


def test_paradoxism_static_import_modes_and_no_module_execution(tmp_path):
    samples = {
        "foreach": ("str", "str", "PForEach(str.upper, rows)"),
        "map": ("str", "str", "list(PMap(str.upper, rows))"),
        "filter": ("int", "int", "PFilter(lambda item: item > 0, rows)"),
        "combinations": ("int", "list[int]", "PCombinations(tuple, rows, 2)"),
        "branch": (
            "str",
            "dict",
            'PBranch([str.upper, str], rows, output_type="list")',
        ),
        "accumulate": ("int", "int", "PAccumulate(operator.sub, rows)"),
    }
    target = tmp_path / "sample.py"
    for mode, (element, result, expression) in samples.items():
        target.write_text(
            f"import operator\n\ndef workflow(rows: list[{element}]) -> list[{result}]:\n"
            f"    return {expression}\n",
            encoding="utf-8",
        )
        observed = preview_source(tmp_path, target.name)
        assert observed["status"] == "review_required", observed
        assert (
            observed["nodes"][0]["mode"] == mode and observed["nodes"][0]["line"] == 3
        )
    marker = tmp_path / "only_if_executed"
    target.write_text(f"open({str(marker)!r}, 'w').write('marker')\n", encoding="utf-8")
    rejected = preview_source(tmp_path, target.name)
    assert rejected["status"] == "blocked" and rejected["issues"][0]["line"] == 1
    assert not marker.exists()
    target.write_text(
        "def workflow(rows: list[str]) -> list[str]:\n"
        "    return PForEach(str.upper, rows, max_workers=2, max_workers=4)\n",
        encoding="utf-8",
    )
    duplicate = preview_source(tmp_path, target.name)
    assert (
        duplicate["status"] == "blocked" and "重複" in duplicate["issues"][0]["message"]
    )


def test_paradoxism_import_reaches_reviewed_install_and_run(
    tmp_path, workflow_design_review
):
    source = tmp_path / "collection.py"
    source.write_text(
        "from paradoxism.base.loop import PForEach\n\n"
        "def normalize(rows: list[str]) -> list[str]:\n"
        '    """大寫文字。"""\n'
        "    return PForEach(str.upper, rows, max_workers=2)\n",
        encoding="utf-8",
    )
    service = WorkflowService(tmp_path)
    preview = service.workflow_design(
        "preview_import_source",
        payload={
            "format": "paradoxism",
            "path": source.name,
            "request_id": "paradoxism-preview",
        },
    )
    assert preview["status"] == "review_required" and not preview["executable"]
    opened = service.workflow_design(
        "apply_import_source",
        payload={
            "import_id": preview["import_id"],
            "report_sha256": preview["report_sha256"],
            "expected_revision": preview["revision"],
            "request_id": "paradoxism-open",
        },
    )
    work_id = opened["work_id"]
    case = {"inputs": {"rows": ["b", "a"]}, "expected": {"result": ["B", "A"]}}
    draft = service.workflow_design(
        "prepare_imported_source",
        work_id,
        {
            "expected_revision": opened["design_revision"],
            "request_id": "paradoxism-prepare",
            "report_sha256": preview["report_sha256"],
            "workflow_id": "paradoxism_reviewed",
            "design": {"rules": "逐筆將文字轉成大寫，依輸入順序交付。"},
            "success_criteria": ["按輸入次序產生大寫結果"],
            "golden_cases": [case],
        },
    )
    assert draft["source_import"]["source_sha256"] == preview["source_sha256"]
    assert (
        preview["redacted_preview"]["nodes"][0]["line"] == 3
        and service.list_workflows() == []
    )
    checked = _confirm_draft(service, draft)
    final = _change(
        service, checked, "review", review=workflow_design_review(checked["proposal"])
    )
    service.workflow_design("submit_for_finalization", work_id, _approval(final))
    built = _wait(service, work_id)
    assert built["status"] == "finalized", built
    scope = service.workflow_design("preview_install", work_id)
    installed = _change(
        service, built, "install", scope_hash=scope["scope_hash"], user_text="是"
    )
    assert installed["finalization"]["installation"]["status"] == "installed"
    request = tmp_path / "input.json"
    request.write_text(json.dumps({"inputs": case["inputs"]}), encoding="utf-8")
    run = service.run_workflow_sync({"task": "paradoxism_reviewed", "source": request})
    assert run["blueprint"]["outputs"] == case["expected"]
