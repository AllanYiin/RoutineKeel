"""Preview and restore a verified chain of installed workflow package versions."""

from ..package_updates import (
    _file_state,
    _idle,
    _receipt,
    _recover,
    _restore,
    ensure_no_pending,
    package_lock,
    safe_path,
    update_root,
)
from ..runtime import FlowError, atomic_json, digest, read_json, sha256
from ..workspace import Manifest
from .source import require


def _journal(workspace):
    return safe_path(workspace, update_root(workspace) / "rollback-chain.json")


def _scope(workspace, workflow_id, target_version):
    ensure_no_pending(workspace)
    task = workspace.discover(read_only=True).get(workflow_id)
    require(task is not None, "找不到已安裝的工作流。")
    version = task.manifest.version
    require(target_version != version, "工作流已使用所指定的版本。")
    target = task.folder
    recorded = []
    for path in sorted(update_root(workspace).glob("update_*/record.json")):
        note = read_json(safe_path(workspace, path))
        if note.get("workflow_id") == workflow_id and note.get("folder") == target.name and note.get("status") == "applied":
            recorded.append(note)
    changes, chain, seen = {}, [], set()

    def observed(name):
        if name not in changes:
            changes[name] = _file_state(workspace, target / name)
        return (changes[name] or {}).get("sha256")

    while version != target_version:
        current_hash = observed("flow.json")
        candidates = [row for row in recorded if row["to_version"] == version
                      and row["files"]["flow.json"]["after"]["sha256"] == current_hash]
        if not candidates:
            break
        require(len(candidates) == 1 and candidates[0]["update_id"] not in seen, "回退收據存在歧義或循環。")
        folder, record = _receipt(workspace, candidates[0]["update_id"])
        seen.add(record["update_id"])
        before_manifest = safe_path(workspace, folder / "before" / "flow.json")
        after_manifest = safe_path(workspace, folder / "after" / "flow.json")
        older = Manifest.model_validate_json(before_manifest.read_bytes())
        newer = Manifest.model_validate_json(after_manifest.read_bytes())
        require(older.id == newer.id == workflow_id and older.version == record["from_version"]
                and newer.version == version and older.python_module == newer.python_module,
                "回退的前後套件與工作流不符。")
        if observed(newer.package) != newer.sha256 or any(
            observed(name) != (entry["after"] or {}).get("sha256") for name, entry in record["files"].items()
        ):
            raise FlowError("WORKFLOW_UPDATE_CONFLICT", "套件檔案已被後續修改，無法使用這筆回退收據。")
        changes.update({name: entry["before"] for name, entry in record["files"].items()})
        require(observed(older.package) == older.sha256, "回退目標的舊版 wheel 遺失或已變更。")
        chain.append({"update_id": record["update_id"], "from_version": version, "to_version": older.version,
                      "receipt_hash": digest(record), "restored_manifest_sha256": observed("flow.json"),
                      "files": sorted(record["files"])})
        version = older.version
        if target_version is None:
            break
    require(chain and (target_version is None or version == target_version), "找不到通往指定舊版的可驗證更新備份。")
    scope = {
        "workspace": str(workspace.root), "folder": target.name, "workflow_id": workflow_id,
        "from_version": task.manifest.version, "to_version": version, "updates": chain,
        "preserved": ["settings.json", "outputs/", "share_states/", "share_logs/", "package_cache"],
        "confirmation": f"回退 {workflow_id}@{version}",
    }
    return {**scope, "scope_hash": digest(scope)}


def manage_rollback(workspace, operation, payload):
    fields = {"workflow_id", "target_version"}
    workflow_id = payload.get("workflow_id")
    target_version = payload.get("target_version")
    require(isinstance(workflow_id, str) and workflow_id.strip() and
            (target_version is None or isinstance(target_version, str) and target_version.strip()),
            "請指定已安裝的工作流與選用的目標舊版。")
    require(set(payload) <= (fields if operation == "preview_rollback" else fields | {"scope_hash", "user_text"}),
            "回退參數不符。")
    journal = _journal(workspace)
    selector = [workflow_id, target_version]
    with package_lock(workspace):
        pending = read_json(journal) if journal.is_file() else None
        if pending:
            require(pending["selector"] == selector, "另一筆版本回退尚未完成。")
        plan = pending["plan"] if pending else _scope(workspace, workflow_id, target_version)
        if operation == "preview_rollback":
            return plan
        if payload.get("scope_hash") != plan["scope_hash"] or payload.get("user_text") != plan["confirmation"]:
            raise FlowError("REVISION_CONFLICT", "回退範圍或確認內容不符，請重新預覽。")
        _idle(workspace)
        if pending is None:
            atomic_json(journal, {"selector": selector, "plan": plan})
        # The existing package transaction recovers its last incomplete single-step write.
        staged = safe_path(workspace, update_root(workspace) / "pending.json")
        if staged.exists():
            require(read_json(staged)["update_id"] in {step["update_id"] for step in plan["updates"]},
                    "待復原的套件交易不屬於本次回退。")
        _recover(workspace)
        target = safe_path(workspace, workspace.workflows_root / plan["folder"])
        for step in plan["updates"]:
            _, row = _receipt(workspace, step["update_id"])
            if row["status"] == "rolled_back":
                continue
            require(row["status"] == "applied" and digest(row) == step["receipt_hash"], "回退收據已變更。")
            _restore(workspace, step["update_id"])
            require(sha256(target / "flow.json") == step["restored_manifest_sha256"], "回退後版本指紋不符。")
        manifest = safe_path(workspace, target / "flow.json")
        final = Manifest.model_validate_json(manifest.read_bytes())
        wheel = safe_path(workspace, target / final.package)
        require(final.id == workflow_id and final.version == plan["to_version"] and sha256(wheel) == final.sha256
                and sha256(manifest) == plan["updates"][-1]["restored_manifest_sha256"],
                "舊版尚未回復到指定的套件狀態。")
        journal.unlink()
        return {"status": "rolled_back", "workflow_id": workflow_id, "from_version": plan["from_version"],
                "version": final.version, "updates": [step["update_id"] for step in plan["updates"]],
                "restart_required": True}
