"""The MCP-facing catalog exposes only its workspace's verified workflow versions."""

import asyncio
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from flow_base.core.service import WorkflowService
from flow_base.dynamic_tools.contracts import canonical_json
from flow_base.runtime import FlowError
from flow_base.storage import migrations
from mcp import Client, StdioServerParameters
from test_graph_builder import data_graph, import_graph
from test_workspace import cli


def _install_test_graph(workspace, workflow_id="graph_alpha", *, source=None):
    source = data_graph() if source is None else source
    source["workflow"]["id"] = workflow_id
    service, draft, resolution = import_graph(workspace, source)
    built = service.install_workflow(draft_id=draft, resolution=resolution)
    assert built["status"] == "verified"
    installed = service.install_workflow(
        draft_id=draft, build_id=built["build_id"], install_hash=built["install_hash"]
    )
    assert installed["status"] == "installed"
    folder = service.workspace.task(workflow_id, read_only=True).folder
    manifest_path = folder / "flow.json"
    return manifest_path, json.loads(manifest_path.read_text(encoding="utf-8"))


def _copy_test_graph(package, workspace):
    target = WorkflowService(workspace).workspace.workflows_root / package.name
    shutil.copytree(package, target)
    path = target / "flow.json"
    return path, json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def graph_alpha_package(tmp_path_factory):
    manifest, _ = _install_test_graph(tmp_path_factory.mktemp("graph-alpha-package"))
    return manifest.parent


@pytest.fixture
def installed_graph_alpha(workspace, graph_alpha_package):
    return _copy_test_graph(graph_alpha_package, workspace)


def _write_manifest(path, manifest):
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def _enable(registry, reference):
    preview = registry.preview(reference)
    return registry.enable(
        reference,
        preview["contract_sha256"],
        preview["record_version"],
        "local-fixture",
    )


def test_contract_reproducible_without_loading_adapter(workspace, installed_graph_alpha):
    registry = WorkflowService(workspace).workflow_tools
    path, manifest = installed_graph_alpha
    reference = f"graph_alpha@{manifest['version']}"
    expected = registry.preview(reference)
    for iteration in range(20):
        names = list(manifest)
        offset = iteration % len(names)
        _write_manifest(
            path, {key: manifest[key] for key in names[offset:] + names[:offset]}
        )
        assert registry.preview(reference) == expected
    assert expected["input_schema"]["required"] == ["source"]
    assert expected["input_schema"]["additionalProperties"] is False
    assert registry.search()["items"] == []
    manifest["title"] = "新版公開標題"
    _write_manifest(path, manifest)
    updated = registry.preview(reference)
    assert updated["tool_ref"] != expected["tool_ref"]
    assert updated["contract_sha256"] != expected["contract_sha256"]


def test_exposure_is_version_bound_and_recovers_same_workspace(workspace, tmp_path, installed_graph_alpha):
    service = WorkflowService(workspace)
    registry = service.workflow_tools
    path, original = installed_graph_alpha
    reference = f"graph_alpha@{original['version']}"
    enabled = _enable(registry, reference)
    tool_ref = enabled["tool_ref"]
    assert registry.search(query="graph_alpha")["items"][0]["tool_ref"] == tool_ref
    assert (
        registry.describe(tool_ref)["contract_sha256"]
        == registry.preview(reference)["contract_sha256"]
    )
    assert (
        WorkflowService(workspace).workflow_tools.search()["items"]
        == registry.search()["items"]
    )
    other = tmp_path / "separate-workspace"
    other.mkdir()
    with pytest.raises(FlowError, match="找不到"):
        WorkflowService(other).workflow_tools.describe(tool_ref)
    assert not (other / "share_states").exists()

    _write_manifest(path, {**original, "version": "3.9.9"})
    assert registry.search()["items"] == []
    assert not registry.list_exposures()["items"][0]["available"]
    with pytest.raises(FlowError, match="找不到"):
        registry.describe(tool_ref)
    _write_manifest(path, original)
    assert registry.search()["items"][0]["tool_ref"] == tool_ref

    disabled = registry.deactivate(tool_ref, enabled["record_version"], "local-fixture")
    assert disabled["registry_revision"] > enabled["registry_revision"]
    assert registry.search()["items"] == []
    with pytest.raises(FlowError) as stale:
        registry.deactivate(tool_ref, enabled["record_version"], "local-fixture")
    assert stale.value.code == "REVISION_CONFLICT"
    removed = registry.deactivate(
        tool_ref, disabled["record_version"], "local-fixture", remove=True
    )
    assert removed["state"] == "removed"
    assert registry.preview(reference)["state"] == "removed"
    with pytest.raises(FlowError, match="已封存"):
        _enable(registry, reference)


def test_preflight_detects_tampered_package_and_masks_catalog_details(workspace, installed_graph_alpha):
    registry = WorkflowService(workspace).workflow_tools
    path, manifest = installed_graph_alpha
    manifest["description"] = "PRIVATE_DO_NOT_EXPOSE https://example.invalid/path"
    _write_manifest(path, manifest)
    reference = f"graph_alpha@{manifest['version']}"
    ref = _enable(registry, reference)["tool_ref"]
    assert "PRIVATE_DO_NOT_EXPOSE" not in canonical_json(registry.describe(ref))
    assert "PRIVATE_DO_NOT_EXPOSE" not in canonical_json(registry.search())
    wheel = path.parent / manifest["package"]
    with wheel.open("ab") as stream:
        stream.write(b"changed wheel")
    assert registry.search()["items"] == []
    with pytest.raises(FlowError) as invalid:
        registry.preview(reference)
    assert invalid.value.code == "TASK_INTEGRITY"


def test_verified_graph_projection_and_catalog_cursor(workspace, installed_graph_alpha):
    registry = WorkflowService(workspace).workflow_tools
    _, manifest = installed_graph_alpha
    copier_ref = _enable(registry, f"graph_alpha@{manifest['version']}")["tool_ref"]
    _install_test_graph(workspace, "graph_copy")
    graph = registry.preview("graph_copy@1.0.0")
    assert graph["source_contract"]["kind"] == "graph_request_json"
    assert graph["source_contract"]["ports"]["text"]["type"] == "string"
    enabled = _enable(registry, "graph_copy@1.0.0")
    first = registry.search(limit=1)
    assert first["items"][0]["tool_ref"] == copier_ref
    cursor = first["next_cursor"]
    second = registry.search(limit=1, cursor=cursor)
    assert second["items"][0]["tool_ref"] == graph["tool_ref"]
    with pytest.raises(FlowError) as altered:
        registry.search(limit=1, cursor="x" + cursor)
    assert altered.value.code == "INVALID_CONFIGURATION"
    registry.deactivate(graph["tool_ref"], enabled["record_version"], "local-fixture")
    with pytest.raises(FlowError) as changed:
        registry.search(limit=1, cursor=cursor)
    assert changed.value.code == "TOOL_CATALOG_CHANGED"


def test_v011_backups_restore_previous_workspace_version(tmp_path, monkeypatch):
    runtime = WorkflowService(tmp_path).workspace.runtime
    with monkeypatch.context() as prior:
        prior.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:10])
        runtime.initialize(recover_runs=False)
    runtime.initialize(recover_runs=False)
    backup = runtime.home / "state.sqlite3.before-v011.sqlite3"
    assert (
        backup.with_name(backup.name + ".sha256").read_text().strip()
        == hashlib.sha256(backup.read_bytes()).hexdigest()
    )
    with (
        closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as original,
        closing(sqlite3.connect(tmp_path / "restored.sqlite3")) as restored,
    ):
        original.backup(restored)
        assert restored.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert restored.execute("PRAGMA user_version").fetchone()[0] == 10
    with closing(runtime.connect()) as current:
        assert (
            current.execute("PRAGMA user_version").fetchone()[0]
            == migrations.MIGRATIONS[-1].VERSION
        )
        assert (
            current.execute("SELECT revision FROM workflow_tool_catalog").fetchone()[0]
            == 0
        )


def test_concurrent_operator_processes_cannot_apply_same_exposure_twice(workspace, installed_graph_alpha):
    registry = WorkflowService(workspace).workflow_tools
    _, manifest = installed_graph_alpha
    reference = f"graph_alpha@{manifest['version']}"
    preview = registry.preview(reference)
    command = [
        sys.executable,
        "-B",
        "-m",
        "flow_base",
        "--workspace",
        str(workspace),
        "workflow-tools",
        "enable",
        reference,
        "--contract-sha256",
        preview["contract_sha256"],
        "--record-version",
        "0",
    ]

    def enable():
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        return json.loads(completed.stdout)

    with ThreadPoolExecutor(max_workers=2) as operators:
        attempts = list(operators.map(lambda _: enable(), range(2)))
    accepted = [attempt["result"] for attempt in attempts if attempt["ok"]]
    rejected = [attempt["error"]["code"] for attempt in attempts if not attempt["ok"]]
    assert len(accepted) == len(rejected) == 1
    assert accepted[0]["record_version"] == accepted[0]["registry_revision"] == 1
    assert rejected[0] in {"BUSY", "REVISION_CONFLICT"}
    assert registry.preview(reference)["record_version"] == 1


def test_stdio_and_cli_explore_current_registry_without_prefix_mutation(workspace, installed_graph_alpha):
    _, manifest = installed_graph_alpha
    reference = f"graph_alpha@{manifest['version']}"
    preview = cli(workspace, "workflow-tools", "preview", reference)["result"]

    async def exercise():
        args = ["-B", "-m", "flow_base", "--workspace", str(workspace), "mcp-stdio"]
        async with Client(
            StdioServerParameters(command=sys.executable, args=args)
        ) as legacy:
            names = [item.name for item in (await legacy.list_tools()).tools]
            assert "search_workflow_tools" not in names
        async with Client(
            StdioServerParameters(
                command=sys.executable, args=[*args, "--workflow-tools"]
            )
        ) as client:
            before = (await client.list_tools(cache_mode="refresh")).model_dump(
                mode="json", exclude_none=True
            )
            assert len(before["tools"]) == len(names) + 4
            search_before = await client.call_tool("search_workflow_tools", {})
            assert json.loads(search_before.content[0].text)["result"]["items"] == []
            enabled = await asyncio.to_thread(
                cli,
                workspace,
                "workflow-tools",
                "enable",
                reference,
                "--contract-sha256",
                preview["contract_sha256"],
                "--record-version",
                0,
            )
            search_after = await client.call_tool(
                "search_workflow_tools", {"query": "graph_alpha"}
            )
            assert (
                json.loads(search_after.content[0].text)["result"]["items"][0][
                    "tool_ref"
                ]
                == preview["tool_ref"]
            )
            await asyncio.to_thread(
                cli,
                workspace,
                "workflow-tools",
                "disable",
                preview["tool_ref"],
                "--record-version",
                enabled["result"]["record_version"],
            )
            stale = await client.call_tool(
                "describe_workflow_tool", {"tool_ref": preview["tool_ref"]}
            )
            assert (
                json.loads(stale.content[0].text)["error"]["code"] == "TOOL_NOT_FOUND"
            )
            assert (await client.list_tools(cache_mode="refresh")).model_dump(
                mode="json", exclude_none=True
            ) == before

    asyncio.run(exercise())
