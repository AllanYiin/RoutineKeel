import json
from pathlib import Path

import pytest
from workflow_studio.contracts import StudioError
from workflow_studio.imports.n8n import (
    MAX_BYTES,
    MAX_EDGES,
    MAX_NODES,
    preview_n8n,
    preview_source,
)


@pytest.fixture
def source():
    return json.loads((Path(__file__).parents[1] / "fixtures/n8n/single-item-if.json").read_bytes())


def preview(source):
    return preview_n8n(json.dumps(source).encode())


def test_supported_candidate_maps_branches_but_cannot_run(source):
    result = preview(source)
    assert result["status"] == "review_required"
    assert result["executable"] is False and result["issues"] == []
    assert len(result["nodes"]) == 5
    diagram = result["diagram"]
    assert diagram.startswith("flowchart TD\n")
    assert "classDef workflowStep fill:#dbeafe,stroke:#1d4ed8," in diagram
    assert '(["手動啟動"]):::workflowStep' in diagram
    assert '["設定欄位"]:::workflowStep' in diagram
    assert '{"單筆條件"}:::workflowStep' in diagram
    assert '-->|"符合"|' in diagram and '-->|"不符合"|' in diagram
    branches = [
        (edge["source_output"], edge["source_connection_index"], edge["label"])
        for edge in result["edges"][-2:]
    ]
    assert branches == [(0, 0, "符合"), (1, 0, "不符合")]
    assert result["nodes"][1]["source_pointer"] == "/nodes/1"


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        (lambda d: d["nodes"][1].update(typeVersion=999), "IMPORT_UNSUPPORTED_VERSION"),
        (lambda d: d["nodes"][2].update(disabled=True), "IMPORT_RUNTIME_OVERRIDE"),
        (
            lambda d: d["connections"]["Manual"]["main"][0][0].update(node="missing"),
            "IMPORT_UNSUPPORTED_CONNECTION",
        ),
        (
            lambda d: d["nodes"][1]["parameters"]["assignments"]["assignments"][0].update(
                type="number", value=4
            ),
            "IMPORT_UNSUPPORTED_SEMANTIC",
        ),
        (
            lambda d: d["connections"].update(
                Accept={"main": [[{"node": "Manual", "type": "main", "index": 0}]]}
            ),
            "IMPORT_UNREACHABLE_NODE",
        ),
    ],
)
def test_static_losses_are_blocking(source, patch, code):
    patch(source)
    result = preview(source)
    assert result["status"] == "blocked" and result["executable"] is False
    assert code in {issue["code"] for issue in result["issues"]}


def test_nested_source_secrets_and_executable_expressions_are_never_echoed(source):
    node = source["nodes"][1]
    node["credentials"] = {
        "external": {"id": "fake-secret-credentials", "name": "fake-client-token"}
    }
    node["parameters"]["assignments"]["assignments"][0]["value"] = (
        "={{ process.env['sentinel-source-code'] }}"
    )
    source["pinData"] = {"rejected": "absolute-and-secret-C:/private/file"}
    source["nodes"][4]["type"] = "n8n-nodes-base.code"
    result = preview(source)
    assert {item["code"] for item in result["issues"]} == {
        "IMPORT_EXTERNAL_BINDING",
        "IMPORT_UNSUPPORTED_NODE",
        "IMPORT_UNSUPPORTED_PARAMETERS",
        "IMPORT_SOURCE_STATE",
    }
    encoded = json.dumps(result)
    for private in (
        "fake-secret",
        "fake-client",
        "sentinel-source-code",
        "C:/private",
        "n8n-nodes-base.code",
    ):
        assert private not in encoded


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"", "IMPORT_SOURCE_INVALID"),
        (b'{"nodes": [], "nodes": []}', "IMPORT_SOURCE_INVALID"),
        (b'{"nodes": NaN}', "IMPORT_SOURCE_INVALID"),
        (
            b'{"value":' + b"[null," * 65 + b"{}" + b"]" * 65 + b"}",
            "IMPORT_SOURCE_LIMIT",
        ),
        (b" " * (MAX_BYTES + 1), "IMPORT_SOURCE_LIMIT"),
    ],
)
def test_rejects_invalid_or_unbounded_sources(data, code):
    with pytest.raises(StudioError) as error:
        preview_n8n(data)
    assert error.value.code == code


def test_duplicate_names_and_path_escape_are_rejected(source, tmp_path):
    source["nodes"][1]["name"] = source["nodes"][0]["name"]
    with pytest.raises(StudioError, match="重複"):
        preview(source)
    with pytest.raises(StudioError, match="相對路徑"):
        preview_source(tmp_path, "../private.json")


def test_limits_count_raw_nodes_and_edges(source):
    nodes = {**source, "nodes": [{}] * (MAX_NODES + 1)}
    linked = source["connections"]["Manual"]["main"][0]
    source["connections"]["Manual"]["main"][0] = linked * (MAX_EDGES + 1)
    for document in (nodes, source):
        with pytest.raises(StudioError) as error:
            preview(document)
        assert error.value.code == "IMPORT_SOURCE_LIMIT"


def test_source_link_is_not_followed(source, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "source.json").write_text(json.dumps(source), encoding="utf-8")
    try:
        (workspace / "linked").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("OS requires privileges for directory symlinks")
    with pytest.raises(StudioError, match="連結"):
        preview_source(workspace, "linked/source.json")
