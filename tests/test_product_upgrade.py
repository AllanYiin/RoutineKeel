import json
import os
import sqlite3
import sys
import zipfile
from contextlib import closing, nullcontext
from pathlib import Path

import pytest
from filelock import FileLock, Timeout


@pytest.fixture
def upgrade(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    import product_upgrade

    return product_upgrade


def state_database(path, *, run="run_fixture", status="succeeded"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 9")
        db.execute("CREATE TABLE run_executions(run_id TEXT PRIMARY KEY, execution_status TEXT)")
        db.execute("INSERT INTO run_executions VALUES (?, ?)", (run, status))
        db.commit()


@pytest.mark.parametrize("field,value", [("min_reader_version", 2), ("runtime_schema", 11), ("studio_schema", 22),
                                          ("workflow_package_format", 2), ("contract_version", "2.0.0")])
def test_upgrade_preflight_blocks_newer_product_before_inventory_or_mutation(upgrade, tmp_path, monkeypatch, field, value):
    source, target = tmp_path / "old", tmp_path / "new"
    source.mkdir()
    target.mkdir()
    compatibility = {"runtime_schema": 10, "studio_schema": 21, "contract_version": "1.0.0",
                     "workflow_package_format": 1, "min_reader_version": 1}
    (source / "routinekeel-product.json").write_text(json.dumps({
        "compatibility": {**compatibility, field: value},
    }), encoding="utf-8")

    def unexpected(*args, **kwargs):
        pytest.fail("Incompatible upgrade reached inventory or environment preparation")

    monkeypatch.setattr(upgrade, "legacy_sources", unexpected)
    result = upgrade.preview(target, source, "manifest", compatibility=compatibility)
    assert result["status"] == "blocked" and result["issues"][0]["field"] == field
    with pytest.raises(upgrade.UpgradeScopeMismatch):
        upgrade.apply_upgrade(target, source, "manifest", result["scope_hash"], unexpected,
                              compatibility=compatibility)
    assert list(target.iterdir()) == []


def test_upgrade_preflight_reads_schema_from_legacy_workspace_without_manifest(upgrade, tmp_path):
    source, target = tmp_path / "old", tmp_path / "new"
    target.mkdir()
    path = source / "flow_base/share_states/state.sqlite3"
    state_database(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version = 11")
    compatibility = {"runtime_schema": 10, "studio_schema": 21, "contract_version": "1.0.0",
                     "workflow_package_format": 1, "min_reader_version": 1}
    before = path.read_bytes()
    result = upgrade.preview(target, source, "manifest", compatibility=compatibility)
    assert result["status"] == "blocked"
    assert result["compatibility"] == {"source": None, "target": compatibility}
    assert [item["field"] for item in result["issues"]] == ["runtime_schema"]
    assert path.read_bytes() == before and list(target.iterdir()) == []


def test_preview_maps_legacy_sources_and_keeps_workspaces_read_only(upgrade, tmp_path):
    source, target = tmp_path / "old", tmp_path / "new"
    target.mkdir()
    (target / "workflows").mkdir()
    state_database(source / "workflow_studio/share_states/state.sqlite3")
    sources = source / "workflow_studio/share_states/blueprint_drafts"
    sources.mkdir()
    (sources / "fixture.txt").write_text("retained source")
    (source / "workflows/copy").mkdir(parents=True)
    (source / "workflows/copy/flow.json").write_text("{}")
    guides = source / "blueprints/binding-guides"
    guides.mkdir(parents=True)
    (guides / "copy.json").write_text(json.dumps({"workflow": "copy", "version": 1}))
    adapter = source / "blueprints/adapters/short-video"
    adapter.mkdir(parents=True)
    (adapter / "module.py").write_bytes(b"raise RuntimeError('must never be executed during upgrade')")
    archive = source / "blueprints/copy/version.zip"
    archive.parent.mkdir()
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("graph/blueprint.json", json.dumps({"workflow": {"id": "copy", "version": "1.0.0"}}))

    before = {path.relative_to(tmp_path) for path in tmp_path.rglob("*")}
    plan = upgrade.preview(target, source, "manifest")
    assert plan["status"] == "preview"
    assert {row["target"] for row in plan["mappings"]} == {
        "flow_base/share_states/state.sqlite3", "flow_base/share_states/workflow_sources",
        "flow_base/share_states/workflow_guides/copy.json", "flow_base/share_states/legacy_adapter_sources/short-video",
        "workflows",
    }
    assert [row["source"] for row in plan["definitions"]] == ["blueprints/copy/version.zip"]
    assert plan == upgrade.preview(target, source, "manifest")
    assert {path.relative_to(tmp_path) for path in tmp_path.rglob("*")} == before


def test_preview_detects_conflicting_archive_versions(upgrade, tmp_path):
    source, target = tmp_path / "old", tmp_path / "new"
    target.mkdir()
    (source / "blueprints").mkdir(parents=True)
    for name in ("first", "second"):
        with zipfile.ZipFile(source / "blueprints" / (name + ".zip"), "w") as package:
            package.writestr("blueprint.json", json.dumps({
                "workflow": {"id": "copy", "version": "1.0.0"}, "test": name,
            }))
    plan = upgrade.preview(target, source, "manifest")
    assert plan["status"] == "blocked"
    assert [issue["code"] for issue in plan["issues"]] == ["VERSION_CONFLICT"]


def test_preview_keeps_individual_launcher_logs_from_both_workspaces(upgrade, tmp_path):
    source, target = tmp_path / "old", tmp_path / "new"
    source_logs = source / "flow_base/share_logs/launcher"
    target_logs = target / "flow_base/share_logs/launcher"
    source_logs.mkdir(parents=True)
    target_logs.mkdir(parents=True)
    (source_logs / "launch_old.log").write_text("historical")
    launched = target_logs / "launch_new.log"
    launched.write_text("product prepare")

    plan = upgrade.preview(target, source, "manifest")
    assert plan["status"] == "preview"
    assert [row["target"] for row in plan["mappings"]] == [
        "flow_base/share_logs/launcher/launch_old.log",
    ]
    staged = upgrade.prepare_data(target, plan)
    # A new launch for application is outside the individual old-log scope.
    launched.write_text("product prepare and preview")
    completed = upgrade.publish_data(target, staged)
    assert (target_logs / "launch_old.log").read_text() == "historical"
    upgrade.rollback_data(target, completed)
    assert launched.read_text() == "product prepare and preview"
    assert not (target_logs / "launch_old.log").exists()


def test_preview_lists_conflicting_state_active_runs_and_unrecognized_legacy_data(upgrade, tmp_path):
    source, target = tmp_path / "old", tmp_path / "new"
    target.mkdir()
    state_database(source / "share_states/state.sqlite3", status="running")
    state_database(source / "flow_base/share_states/state.sqlite3", run="run_other")
    private = source / "blueprints/private-notes.txt"
    private.parent.mkdir()
    private.write_text("do not relocate this")
    plan = upgrade.preview(target, source, "manifest")
    assert plan["status"] == "blocked"
    assert {issue["code"] for issue in plan["issues"]} == {
        "DATA_CONFLICT", "UNRECOGNIZED_SOURCE", "WORKSPACE_BUSY",
    }
    assert private.read_text() == "do not relocate this"
    assert list(target.iterdir()) == []


def test_preview_snapshots_canonical_database_and_rejects_nested_products(upgrade, tmp_path):
    state_database(tmp_path / "flow_base/share_states/state.sqlite3")
    plan = upgrade.preview(tmp_path, tmp_path, "manifest")
    assert plan["status"] == "preview"
    database, = plan["mappings"]
    assert database["in_place"] and database["target_state"] == database["source_state"]
    nested = tmp_path / "copy"
    nested.mkdir()
    with pytest.raises(ValueError, match="separate workspaces"):
        upgrade.preview(nested, tmp_path, "manifest")


def test_upgrade_publish_and_rollback_keep_both_database_histories(upgrade, tmp_path):
    old_database = tmp_path / "share_states/state.sqlite3"
    state_database(old_database)
    guide = tmp_path / "blueprints/binding-guides/copy.json"
    guide.parent.mkdir(parents=True)
    guide.write_text(json.dumps({"workflow": "copy", "version": 1}))
    adapter = tmp_path / "blueprints/adapters/short-video/clip.py"
    adapter.parent.mkdir(parents=True)
    adapter_bytes = b"raise RuntimeError('preserved source only')"
    adapter.write_bytes(adapter_bytes)
    migrated = tmp_path / "flow_base/share_states/legacy_adapter_sources/short-video/clip.py"
    plan = upgrade.preview(tmp_path, tmp_path, "manifest")
    staged = upgrade.prepare_data(tmp_path, plan)
    target = tmp_path / "flow_base/share_states/state.sqlite3"
    assert old_database.is_file() and not target.exists()

    completed = upgrade.publish_data(tmp_path, staged)
    assert completed["status"] == "data_ready"
    assert not old_database.exists() and target.is_file()
    assert not (tmp_path / "blueprints").exists()
    assert migrated.read_bytes() == adapter_bytes
    with closing(sqlite3.connect(target)) as db:
        db.execute("INSERT INTO run_executions VALUES (?, ?)", ("new_run", "succeeded"))
        db.commit()

    restored = upgrade.rollback_data(tmp_path, completed)
    assert restored["status"] == "rolled_back"
    assert old_database.is_file() and guide.is_file() and not target.exists()
    assert adapter.read_bytes() == adapter_bytes and not migrated.exists()
    with closing(sqlite3.connect(old_database)) as db:
        assert db.execute("SELECT run_id FROM run_executions").fetchall() == [("run_fixture",)]
    retained = upgrade.upgrade_directory(tmp_path, plan["upgrade_id"]) / "after/flow_base/share_states/state.sqlite3"
    with closing(sqlite3.connect(retained)) as db:
        assert {row[0] for row in db.execute("SELECT run_id FROM run_executions")} == {"run_fixture", "new_run"}
    assert upgrade.rollback_data(tmp_path, restored) == restored


def test_upgrade_publish_resumes_after_backup_rename(upgrade, tmp_path, monkeypatch):
    database = tmp_path / "flow_base/share_states/state.sqlite3"
    state_database(database)
    plan = upgrade.preview(tmp_path, tmp_path, "manifest")
    staged = upgrade.prepare_data(tmp_path, plan)
    original_move = upgrade.move

    def interrupt(source, destination):
        if destination == database and staged["shadow"] in source.parts:
            raise OSError("interrupted after backing up the active database")
        original_move(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(upgrade, "move", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            upgrade.publish_data(tmp_path, staged)
    folder = upgrade.upgrade_directory(tmp_path, plan["upgrade_id"])
    record = json.loads((folder / "journal.json").read_text(encoding="utf-8"))
    assert record["status"] == "publishing" and not database.exists()
    assert (folder / "before/flow_base/share_states/state.sqlite3").is_file()
    published = upgrade.publish_data(tmp_path, record)
    assert database.is_file() and published["status"] == "data_ready"
    assert upgrade.rollback_data(tmp_path, published)["status"] == "rolled_back"


@pytest.mark.parametrize("interruption", [None, "before_activation", "after_activation", "after_commit"])
def test_upgrade_requires_current_scope_and_keeps_original_source(upgrade, tmp_path, monkeypatch, interruption):
    source, target = tmp_path / "old", tmp_path / "new"
    target.mkdir()
    old_database = source / "flow_base/share_states/state.sqlite3"
    state_database(old_database)
    generation = "a" * 16
    virtual = target / upgrade.ACTIVE_PRODUCT.parent / "venvs" / generation / ".venv"
    python = virtual / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    prepared = []
    monkeypatch.setattr(upgrade, "verify_workspace", lambda interpreter, workspace: {"workflow_count": 0})
    monkeypatch.setattr(upgrade, "workspace_lock", lambda interpreter, workspace: nullcontext())

    def prepare():
        prepared.append(True)
        python.parent.mkdir(parents=True, exist_ok=True)
        python.touch()
        return python, {"generation": generation, "ready": True}

    def command(*arguments):
        return upgrade.dispatch(target, "manifest", arguments, prepare_product=prepare, mutation_lock=nullcontext)

    plan = command("preview", "--source", str(source))
    with pytest.raises(ValueError, match="scope changed"):
        command("apply", "--source", str(source), "--scope-hash", "0" * 64)
    assert not prepared
    apply = ("apply", "--source", str(source), "--scope-hash", plan["scope_hash"])
    if interruption:
        active = target / upgrade.ACTIVE_PRODUCT
        journal = upgrade.upgrade_directory(target, plan["upgrade_id"]) / "journal.json"
        write_json = upgrade.write_json

        def interrupted_write(path, data):
            if ((interruption == "before_activation" and path == active)
                    or (interruption == "after_activation" and path == journal and data["status"] == "applied")):
                raise OSError("interrupted activation")
            write_json(path, data)
            if interruption == "after_commit" and path == journal and data["status"] == "applied":
                raise OSError("interrupted activation")

        with monkeypatch.context() as failure:
            failure.setattr(upgrade, "write_json", interrupted_write)
            with pytest.raises(OSError, match="interrupted activation"):
                command(*apply)
        expected = "applied" if interruption == "after_commit" else "data_ready"
        assert command("status", "--upgrade-id", plan["upgrade_id"])["status"] == expected
        assert active.exists() == (interruption != "before_activation")
        assert (target / upgrade.PENDING_UPGRADE).is_file()

    applied = command(*apply)
    assert applied["status"] == "applied" and old_database.is_file()
    assert (target / upgrade.ACTIVE_PRODUCT).is_file()
    assert not (target / upgrade.PENDING_UPGRADE).exists()
    assert command(*apply) == applied
    assert prepared == [True]
    assert applied["applied_receipt"]["parent_receipt_ids"] == [applied["apply_intent"]["receipt_id"]]

    status = command("status", "--upgrade-id", plan["upgrade_id"])
    with pytest.raises(ValueError, match="rollback scope"):
        command("rollback", "--upgrade-id", plan["upgrade_id"], "--scope-hash", plan["scope_hash"])
    rollback = ("rollback", "--upgrade-id", plan["upgrade_id"], "--scope-hash", status["rollback_scope_hash"])
    write_json = upgrade.write_json

    def stop_after_rollback_marker(path, data):
        write_json(path, data)
        if path == target / upgrade.PENDING_UPGRADE and data.get("operation") == "rollback":
            raise OSError("rollback intent saved")

    with monkeypatch.context() as failure:
        failure.setattr(upgrade, "write_json", stop_after_rollback_marker)
        with pytest.raises(OSError, match="rollback intent saved"):
            command(*rollback)
    with pytest.raises(ValueError, match="approved rollback"):
        command(*apply)
    rolled_back = command(*rollback)
    assert rolled_back["status"] == "rolled_back"
    assert rolled_back["rollback_receipt"]["parent_receipt_ids"] == [rolled_back["rollback_intent"]["receipt_id"]]
    assert command(*rollback) == rolled_back
    assert old_database.is_file() and not (target / upgrade.ACTIVE_PRODUCT).exists()
    assert command("preview", "--source", str(source))["upgrade_id"] != plan["upgrade_id"]


def test_upgrade_maintenance_lock_excludes_existing_package_writer(upgrade, tmp_path):
    home = tmp_path / "flow_base/share_states"
    home.mkdir(parents=True)
    with (
        FileLock(home / "workflow-packages.lock"),
        pytest.raises(Timeout),
        upgrade.workspace_locks(tmp_path),
    ):
        pytest.fail("Upgrade overlapped the existing package writer")


def test_upgrade_maintenance_lock_excludes_second_process_and_releases(upgrade, tmp_path):
    (tmp_path / "flow_base/share_states").mkdir(parents=True)
    with (
        upgrade.workspace_lock(Path(sys.executable), tmp_path),
        pytest.raises(RuntimeError, match="locks are busy"),
        upgrade.workspace_lock(Path(sys.executable), tmp_path),
    ):
        pytest.fail("Two processes acquired the same maintenance locks")
    with upgrade.workspace_lock(Path(sys.executable), tmp_path):
        assert (tmp_path / "flow_base/share_states/workflow-packages.lock").is_file()
