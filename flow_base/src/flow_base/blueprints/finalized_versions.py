"""Resolve versioned, verified workflow packages outside the installed catalog."""

import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from ..outputs import reject_links
from ..runtime import FlowError, atomic_bytes, atomic_json, digest, read_json
from . import installer
from .source import require


def _path(workspace, reference):
    path = workspace.runtime.home / "finalized_workflows" / (digest(reference) + ".json")
    reject_links(path)
    return path


def _reserve_locked(path, pending, reference, work_id):
    current = None
    for record in (path, pending):
        if record.is_file():
            item = read_json(record)
            if item["work_id"] != work_id:
                raise FlowError("REVISION_CONFLICT", "此工作流版本已有定稿工作，請使用原工作或提高版本號。",
                                reference=reference)
            if record == path:
                current = item
        elif record == pending and current is None:
            atomic_json(pending, {"work_id": work_id, "reference": reference})
    return current


def reserve(workspace, reference, work_id):
    path = _path(workspace, reference)
    pending = path.with_suffix(".pending")
    reject_links(pending)
    with workspace.runtime.state_lock("finalized-version:" + reference, timeout=10):
        _reserve_locked(path, pending, reference, work_id)


def release_reservation(workspace, reference, work_id):
    path = _path(workspace, reference)
    pending = path.with_suffix(".pending")
    reject_links(pending)
    with workspace.runtime.state_lock("finalized-version:" + reference, timeout=10):
        if pending.is_file() and read_json(pending)["work_id"] == work_id:
            pending.unlink()


def get_version(workspace, reference):
    path = _path(workspace, reference)
    if not path.is_file():
        return None
    item = read_json(path)
    require(item["reference"] == reference, "工作流版本參照不符。")
    return item


def version_records(workspace, workflow_id):
    directory = workspace.runtime.home / "finalized_workflows"
    reject_links(directory)
    for path in sorted(directory.glob("*.json")):
        reject_links(path)
        item = read_json(path)
        if item.get("workflow_id") == workflow_id:
            require(path == _path(workspace, item["reference"]), "定稿清單的版本路徑不符。")
            yield item


def _candidate(workspace, item, *, check_live=True):
    require(re.fullmatch(r"[a-f0-9]{32}", item["build_id"]), "定稿建置記錄無效。")
    folder = installer.draft_dir(workspace, item["draft_id"]) / "builds" / item["build_id"]
    reject_links(folder)
    record, manifest, files, _, archive_sha256, bindings = installer.checked_candidate(
        workspace, folder, item["install_hash"], check_live=check_live
    )
    require(
        record["draft_id"] == item["draft_id"] and record["build_id"] == item["build_id"]
        and archive_sha256 == item["archive_sha256"]
        and f"{manifest.id}@{manifest.version}" == item["reference"],
        "工作流版本與定稿證據不符。",
    )
    return record, manifest, files, bindings


def _check_wheel(folder, name, body):
    reject_links(folder)
    path = folder / name
    reject_links(path)
    require(path.is_file() and path.read_bytes() == body, "本機定稿版本檔案已變更。")


def _materialize_wheel(folder, name, body):
    reject_links(folder)
    if folder.is_dir():
        _check_wheel(folder, name, body)
        return
    with TemporaryDirectory(prefix=".prepare-", dir=folder.parent) as temporary:
        stage = Path(temporary) / "package"
        stage.mkdir()
        atomic_bytes(stage / name, body)
        stage.rename(folder)


def publish(workspace, state, work_id, *, check_live=True):
    candidate = state["candidate"]
    source = read_json(installer.draft_dir(workspace, state["draft_id"]) / "blueprint.json")
    workflow_id, version = candidate["workflow_id"], source["manifest"]["version"]
    reference = f"{workflow_id}@{version}"
    path = _path(workspace, reference)
    pending = path.with_suffix(".pending")
    reject_links(pending)
    item = {
        "reference": reference,
        "workflow_id": workflow_id,
        "version": version,
        "work_id": work_id,
        "draft_id": state["draft_id"],
        **{key: candidate[key] for key in ("build_id", "install_hash", "archive_sha256")},
    }
    with workspace.runtime.state_lock("finalized-version:" + reference, timeout=10):
        current = _reserve_locked(path, pending, reference, work_id)
        if current is not None:
            if current != item:
                raise FlowError("REVISION_CONFLICT", "此工作流版本已定稿，請提高版本號。")
        else:
            record, manifest, files, bindings = _candidate(workspace, item, check_live=check_live)
            binding_path = workspace.runtime.home / "blueprint_bindings" / (record["plan_hash"] + ".json")
            reject_links(binding_path)
            if binding_path.is_file():
                require(read_json(binding_path) == bindings, "定稿版的既有執行綁定不符。")
            else:
                atomic_json(binding_path, bindings)
            path.parent.mkdir(parents=True, exist_ok=True)
            # Installation and sharing read the complete verified candidate archive.
            # Only the wheel is loaded from the version's runtime directory.
            _materialize_wheel(path.with_suffix(""), manifest.package, files[manifest.package])
            atomic_json(path, item)
        reject_links(pending)
        pending.unlink(missing_ok=True)
    return item


def task_for_reference(workspace, reference, *, read_only):
    item = get_version(workspace, reference)
    if item is None:
        return None
    _, manifest, files, _ = _candidate(workspace, item, check_live=not read_only)
    package = _path(workspace, reference).with_suffix("")
    _check_wheel(package, manifest.package, files[manifest.package])

    from ..workspace import Task

    # Keep Run outputs in the workflow tree and keep the verified package in state.
    folder = workspace.workflows_root / ".finalized" / manifest.id / manifest.version
    reject_links(folder)
    task = Task(folder, manifest, package_folder=package)
    task.version_reference = reference
    if read_only:
        require((workspace.runtime.home / "state.sqlite3").is_file(), "找不到工作流定稿目錄。")
        with closing(workspace.runtime.connect()) as db:
            row = db.execute("SELECT flow_id FROM flows WHERE task_id=?", (manifest.id,)).fetchone()
        task.flow_id = row["flow_id"] if row else "flow_" + digest({"task_id": manifest.id})[:32]
        task.flow_id_status = "registered" if row else "provisional"
    else:
        task.flow_id = workspace.runtime.register_flow(
            manifest.id, manifest.version, task.fingerprint, manifest.title, preserve_existing=True
        )
    return task
