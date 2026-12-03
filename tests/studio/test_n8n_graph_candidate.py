import json
import zipfile
from pathlib import Path

import pytest
from flow_base.core.service import WorkflowService
from flow_base.runtime import FlowError, read_json
from workflow_studio.contracts import StudioError
from workflow_studio.imports.n8n_graph import compile_graph

_FIXTURE = Path(__file__).parents[1] / "fixtures/n8n/single-item-if.json"


@pytest.mark.parametrize(
    ("choice", "route", "score"), [("yes", "true", 7), ("YES", "false", 0)]
)
def test_candidate_build_and_installed_runtime_preserve_selected_arm(
    tmp_path, monkeypatch, choice, route, score
):
    raw = json.loads(_FIXTURE.read_bytes())
    raw["nodes"][1]["parameters"]["assignments"]["assignments"][0]["value"] = choice
    graph = compile_graph(
        json.dumps(raw).encode(),
        workflow_id="n8n_fixture",
        golden_cases=[
            {"inputs": {}, "expected": {"result": {"score": score}}},
        ],
    )
    with zipfile.ZipFile(tmp_path / "source.zip", "w") as bundle:
        bundle.writestr("graph/blueprint.json", json.dumps(graph))
    service = WorkflowService(tmp_path)
    imported = service.install_workflow(archive=tmp_path / "source.zip")["draft_id"]
    resolved = service.resolve_blueprint_capabilities(imported, offline=True)
    candidate = service.install_workflow(
        draft_id=imported,
        resolution={"capability_fingerprint": resolved["fingerprint"]},
    )
    assert candidate["status"] == "verified"
    assert service.workspace.discover(read_only=True) == {}
    install = {
        "draft_id": imported,
        "build_id": candidate["build_id"],
        "install_hash": candidate["install_hash"],
    }
    if route == "true":
        monkeypatch.setenv("ROUTINEKEEL_N8N_MAPPING_V1_DISABLED", "1")
        with pytest.raises(FlowError) as disabled:
            service.install_workflow(**install)
        assert disabled.value.code == "IMPORT_DISABLED"
        monkeypatch.delenv("ROUTINEKEEL_N8N_MAPPING_V1_DISABLED")
    service.install_workflow(**install)
    if route == "true":
        monkeypatch.setenv("ROUTINEKEEL_N8N_MAPPING_V1_DISABLED", "1")
        assert service.install_workflow(**install)["status"] == "already_installed"
    request = tmp_path / "input.json"
    request.write_text('{"inputs": {}}', encoding="utf-8")
    run = service.run_workflow_sync({"task": "n8n_fixture", "source": request})
    result = run["blueprint"]
    assert result["outputs"] == {"result": {"score": score}}
    assert (
        read_json(Path(run["output"]) / "artifacts/results.json") == result["outputs"]
    )
    (control,) = [node for node in graph["nodes"] if node["kind"] == "switch"]
    assert result["nodes"][control["id"]]["selected_route"] == route
    assert sum(node["status"] == "skipped" for node in result["nodes"].values()) == 1


def test_candidate_rejects_effect_unknown_fanout_and_replaced_mapping(tmp_path):
    raw = json.loads(_FIXTURE.read_bytes())
    raw["nodes"][1]["type"] = "n8n-nodes-base.code"
    with pytest.raises(StudioError, match="受阻"):
        compile_graph(
            json.dumps(raw).encode(), workflow_id="n8n_fixture", golden_cases=[]
        )
    raw = json.loads(_FIXTURE.read_bytes())
    raw["connections"]["If"]["main"] = [
        [*raw["connections"]["If"]["main"][0], *raw["connections"]["If"]["main"][1]]
    ]
    with pytest.raises(StudioError, match="受阻"):
        compile_graph(
            json.dumps(raw).encode(), workflow_id="n8n_fixture", golden_cases=[]
        )
    graph = compile_graph(
        _FIXTURE.read_bytes(), workflow_id="n8n_fixture", golden_cases=[]
    )
    graph["nodes"][0]["parameters"]["fields"]["message"] = {
        "type": "string",
        "field": "unbound",
    }
    from flow_base.graph.capabilities import resolve_graph

    report = resolve_graph(graph, tmp_path, offline=True)
    (blocked,) = report["gaps"]
    assert (
        blocked["node"] == graph["nodes"][0]["id"]
        and blocked["code"] == "GRAPH_UNSUPPORTED"
    )
