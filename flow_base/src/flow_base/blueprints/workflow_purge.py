"""Plan and resume permanent deletion of records owned by one workflow."""

import json
import re
import sqlite3
import stat
from contextlib import ExitStack, closing
from pathlib import Path

from ..outputs import reject_links
from ..package_updates import ensure_no_pending, package_lock, update_root
from ..runtime import FlowError, atomic_bytes, atomic_json, digest, read_json, sha256
from ..studio import studio_request
from .source import require

IDENT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}")
WORKFLOW = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,127}")
DESIGN = re.compile(r"design_[a-f0-9]{32}")
HEX = re.compile(r"[a-f0-9]{64}")
BUSY_RUN = {"created", "queued", "preparing", "running", "publishing", "cancelling"}
TERMINAL_QUEUE = {"succeeded", "failed", "cancelled", "interrupted"}


def _belongs(reference, workflow_id):
    return bool(workflow_id and isinstance(reference, str) and reference.partition("@")[0] == workflow_id)


def _table_names(db):
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _readonly(path):
    reject_links(path)
    con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    return closing(con)


def _read_work(path):
    if not path.is_file():
        return []
    with _readonly(path) as db:
        if "blueprint_completion_revisions" not in _table_names(db):
            return []
        return [json.loads(row[0]) for row in db.execute(
            "SELECT body FROM blueprint_completion_revisions ORDER BY work_id,revision",
        )]


def _select_work(rows, workflow_id, work_id, draft_ids):
    selected = {work_id} if work_id else set()
    for row in rows:
        if _belongs(row.get("workflow_id"), workflow_id) or _belongs(row.get("version_reference"), workflow_id):
            selected.add(row["work_id"])
    while True:
        before = len(selected), len(draft_ids)
        for row in rows:
            refs = {row.get(key) for key in ("source_id", "draft_id", "source_draft_id")}
            origin = (row.get("origin") or {}).get("workflow_design_id")
            if row["work_id"] in selected or origin in selected or refs & draft_ids:
                selected.add(row["work_id"])
                draft_ids.update(value for value in refs if isinstance(value, str) and HEX.fullmatch(value))
        if before == (len(selected), len(draft_ids)):
            break
    return [row for row in rows if row["work_id"] in selected]


def _path(workspace, path):
    require(path.is_absolute() and path.is_relative_to(workspace.root) and ".." not in path.parts,
            "清除目標必須在工作區內。")
    reject_links(path)
    return path


def _fingerprint(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 0x400),
            "清除目標含有連結。")
    require(path.is_dir() or stat.S_ISREG(info.st_mode), "清除目標含有非一般檔案。")
    return [info.st_size, info.st_mtime_ns, path.is_dir()]


def _entry(workspace, path):
    _path(workspace, path)
    if not path.exists():
        return None
    parts = [[".", _fingerprint(path)]]
    if path.is_dir():
        for child in sorted(path.rglob("*")):
            parts.append([child.relative_to(path).as_posix(), _fingerprint(child)])
    return {"path": path.relative_to(workspace.root).as_posix(), "entries": len(parts),
            "fingerprint": digest(parts), "members": parts}


def _iter_records(base, pattern):
    reject_links(base)
    for path in sorted(base.glob(pattern)):
        reject_links(path)
        if path.is_file():
            yield path, read_json(path)


def _runtime_scope(db, workflow_id, work_ids, graph_hashes, draft_ids, *, historical=False):
    names = _table_names(db)
    selectors = {}

    def add(table, column, values):
        keys = sorted(set(values) - {None})
        if table in names and keys:
            selectors[table] = [column, keys]

    def found(table, fields, condition, values):
        if table not in names or not values:
            return []
        return db.execute(f"SELECT {fields} FROM {table} WHERE {condition} IN (SELECT value FROM json_each(?))",
                          (json.dumps(sorted(values)),)).fetchall()

    flow_ids = {row[0] for row in found("flows", "flow_id", "task_id", {workflow_id} - {None})}
    runs = found("runs", "run_id,status,job_id,output", "flow_id", flow_ids)
    jobs = {row[2] for row in runs if row[2]} | {row[0] for row in found("jobs", "job_id", "flow_id", flow_ids)}
    queue = [row for row in db.execute("SELECT execution_id,workflow_id,status,run_id FROM execution_queue")
             if _belongs(row[1], workflow_id)] if "execution_queue" in names else []
    run_ids = {row[0] for row in runs} | {row[3] for row in queue if row[3]}
    executions = found("run_executions", "run_id,execution_status", "job_id", jobs)
    run_ids.update(row[0] for row in executions)
    if not historical and (any(row[2] not in TERMINAL_QUEUE for row in queue)
            or any(row[1] in BUSY_RUN for row in executions) or any(
        row[1] in BUSY_RUN | {"starting", "waiting"} for row in runs
    )):
        raise FlowError("BUSY", "目標工作流仍有排隊或執行中的工作，請先結束它們。")
    assessments = [row for row in db.execute("SELECT id,workflow,session_id FROM graph_assessments")
                   if _belongs(row[1], workflow_id)] if "graph_assessments" in names else []
    assessment_ids = {row[0] for row in assessments}
    previews = found("graph_previews", "run_id,path", "assessment_id", assessment_ids)
    if "graph_published" in names:
        run_ids.update(row[0] for row in found("graph_published", "run_id", "assessment_id", assessment_ids))
    profiles = {row[0] for row in db.execute("SELECT DISTINCT workflow FROM graph_profiles")
                if _belongs(row[0], workflow_id)} if "graph_profiles" in names else set()
    dispatch = {row[0] for row in found("dispatch_reservation_scopes", "request_key", "scope",
                                       {f"run:{run_id}" for run_id in run_ids})}
    pending_dispatch = found("dispatch_reservations", "state", "request_key", dispatch)
    if not historical and any(row[0] in {"reserved", "sent", "reconcile_required"} for row in pending_dispatch):
        raise FlowError("BUSY", "目標工作流仍有待核對的執行請求。")
    claimed = found("binding_operations", "status", "work_id", work_ids)
    if not historical and any(row[0] in {"claimed", "reconcile_required"} for row in claimed):
        raise FlowError("BUSY", "這個工作仍有已領取的綁定操作，請先完成核對。")
    add("graph_feedback", "assessment_id", assessment_ids)
    add("graph_previews", "run_id", run_ids | {row[0] for row in previews})
    add("graph_published", "run_id", run_ids)
    add("graph_assessments", "id", assessment_ids)
    add("graph_profiles", "workflow", profiles)
    add("binding_operations", "work_id", work_ids)
    add("blueprint_completion_revisions", "work_id", work_ids)
    receipt_ids = {row[0] for row in found("handoff_receipts", "receipt_id", "work_id", work_ids)}
    for label, values in (
        ("flow_id", flow_ids), ("execution_id", {row[0] for row in queue}), ("run_id", run_ids),
    ):
        receipt_ids.update(row[0] for row in found(
            "handoff_receipts", "receipt_id", f"json_extract(evidence_json,'$.{label}')", values,
        ))
    add("handoff_receipts", "receipt_id", receipt_ids)
    add("portable_binding_heads", "graph_hash", graph_hashes)
    add("portable_binding_locks", "graph_hash", graph_hashes)
    add("adapter_qualifications", "graph_hash", graph_hashes)
    add("approved_degraded_blueprints", "blueprint_hash", draft_ids)
    add("execution_queue", "execution_id", {row[0] for row in queue})
    add("requests", "job", jobs | run_ids)
    for table in ("dispatch_reconciliation", "dispatch_reservation_scopes", "dispatch_reservations"):
        add(table, "request_key", dispatch)
    for table in ("deliveries", "artifact_sets", "diagnostics", "event_index", "step_attempts", "run_executions", "runs"):
        add(table, "run_id", run_ids)
    for table in ("jobs", "workflow_revisions", "flows"):
        add(table, "flow_id", flow_ids)
    return selectors, flow_ids, run_ids, {row[2] for row in assessments}, {row[3] for row in runs if row[3]}


def _delete_rows(path, selectors):
    if not selectors or not path.is_file():
        return
    reject_links(path)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("PRAGMA defer_foreign_keys=ON")
            triggers = [(row[0], row[2]) for row in db.execute(
                "SELECT name,tbl_name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'retain_%'",
            ) if row[1] in selectors]
            for name, _ in triggers:
                db.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
            for table, (column, values) in selectors.items():
                db.execute(f"DELETE FROM {table} WHERE {column} IN (SELECT value FROM json_each(?))",
                           (json.dumps(values),))
            for _, sql in triggers:
                db.execute(sql)
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise FlowError("BUSY", "底座資料庫仍有讀取者，請稍後接續清除。")


def _plan(service, workflow_id, work_id, extra_files):
    from routinekeel_contracts.graph_validator import validate_blueprint

    from ..graph.qualification import graph_fingerprint
    from ..workflow_sources import LEGACY_DRAFT_SOURCES, WORKFLOW_SOURCES
    from .completion_delivery import RUNNING, worker_alive
    from .sessions import ASSET, refs

    workspace = service.workspace
    runtime = workspace.runtime
    database = runtime.home / "state.sqlite3"
    rows = _read_work(database)
    if work_id:
        match = next((row for row in reversed(rows) if row["work_id"] == work_id), {})
        workflow_id = match.get("workflow_id") or workflow_id
        require(not workflow_id or WORKFLOW.fullmatch(workflow_id), "設計工作的工作流識別碼無效。")
    paths, draft_ids, graph_hashes, draft_folders = set(), set(), set(), set()
    paths.update(workspace.root / name for name in extra_files)
    if workflow_id:
        guide = _path(workspace, runtime.home / "workflow_guides" / f"{workflow_id}.json")
        manifest = read_json(guide) if guide.is_file() else None
        if isinstance(manifest, dict) and manifest.get("workflow") == workflow_id:
            paths.add(guide)
    for sources in (WORKFLOW_SOURCES, LEGACY_DRAFT_SOURCES):
        for path, source in _iter_records(runtime.home / sources, "*/blueprint.json"):
            if _belongs(source.get("manifest", {}).get("id"), workflow_id) and HEX.fullmatch(path.parent.name):
                draft_ids.add(path.parent.name)
                draft_folders.add(path.parent)
                graph = source.get("graph")
                if graph:
                    model, _ = validate_blueprint(graph)
                    graph_hashes.add(graph_fingerprint(model))
    selected = _select_work(rows, workflow_id, work_id, draft_ids)
    latest = {row["work_id"]: row for row in selected}
    work_ids = set(latest)
    projects = sorted({row["project_id"] for row in selected if row.get("project_id")})
    for row in latest.values():
        if row["status"] in RUNNING or worker_alive(row):
            raise FlowError("BUSY", "目標工作流仍在建置、試做或安裝，請先完成或取消。")
    if (runtime.home / "workflow_studio" / "studio.sqlite3").is_file():
        studio = studio_request(workspace.root, "preview_workflow_purge", {
            "project_ids": projects, "workflow_id": workflow_id,
        })
        projects = studio["project_ids"]
    else:
        studio = None
    selectors, flow_ids, run_ids, session_ids, outputs = {}, set(), set(), set(), set()
    if database.is_file():
        with _readonly(database) as db:
            selectors, flow_ids, run_ids, session_ids, outputs = _runtime_scope(
                db, workflow_id, work_ids, graph_hashes, draft_ids,
            )
            if "portable_binding_locks" in selectors:
                paths.update(runtime.home / "portable_locks" / (row[0] + ".json") for row in db.execute(
                    "SELECT lock_hash FROM portable_binding_locks WHERE graph_hash IN (SELECT value FROM json_each(?))",
                    (json.dumps(sorted(graph_hashes)),),
                ) if HEX.fullmatch(row[0]))
    for folder in draft_folders:
        paths.add(folder)
        for _, record in _iter_records(folder, "builds/*/verification.json"):
            plan_hash = record.get("plan_hash", "")
            archive_hash = record.get("archive_sha256", "")
            if isinstance(plan_hash, str) and HEX.fullmatch(plan_hash):
                paths.add(runtime.home / "blueprint_bindings" / (plan_hash + ".json"))
            if isinstance(archive_hash, str) and HEX.fullmatch(archive_hash):
                paths.add(runtime.home / "graph_upgrade_grants" / (archive_hash + ".json"))
    for extension in ("json", "pending"):
        for path, record in _iter_records(runtime.home / "finalized_workflows", "*." + extension):
            if _belongs(record.get("reference"), workflow_id) or record.get("work_id") in work_ids:
                paths.update((path, path.with_suffix("")))
    for path, record in _iter_records(update_root(workspace), "update_*/record.json"):
        if _belongs(record.get("workflow_id"), workflow_id):
            paths.add(path.parent)
    for path, row in _iter_records(runtime.home / "graph_evolution", "*/revision-*.json"):
        if _belongs(row.get("workflow_id"), workflow_id):
            paths.add(path.parent)
    owned_tokens, retained_tokens = set(), set()
    for path, row in _iter_records(runtime.home / "blueprint_jobs", "job_*/state.json"):
        if _belongs(row.get("plan", {}).get("workflow"), workflow_id) or path.parent.name in session_ids:
            paths.add(path.parent)
            owned_tokens.update(refs(row))
        else:
            retained_tokens.update(refs(row))
    for _, row in _iter_records(runtime.home / "blueprint_profiles", "*.json"):
        retained_tokens.update(refs(row))
    for token in owned_tokens - retained_tokens:
        if match := ASSET.fullmatch(token):
            paths.add(runtime.home / "blueprint_files" / (match[1] + match[2]))
    for path, manifest in _iter_records(runtime.home / "graph_continuations", "*/package/flow.json"):
        if _belongs(manifest.get("id"), workflow_id):
            paths.add(path.parent.parent)
    modified_exports = []
    for work in work_ids:
        if not IDENT.fullmatch(work):
            continue
        paths.add(runtime.logs / "blueprint-completion" / work)
        folder = runtime.home / "workflow_share_receipts" / work
        paths.add(folder)
        for _, receipt in _iter_records(folder, "*.json"):
            file = _path(workspace, Path(receipt["destination"]))
            if file.is_file():
                if file.suffix.casefold() == ".zip" and sha256(file) == receipt["archive_sha256"]:
                    paths.add(file)
                else:
                    modified_exports.append(file.relative_to(workspace.root).as_posix())
    task = workspace.discover(read_only=True).get(workflow_id) if workflow_id else None
    if task:
        paths.add(task.folder)
    if workflow_id:
        paths.add(workspace.workflows_root / ".finalized" / workflow_id)
    for flow_id in flow_ids:
        if IDENT.fullmatch(flow_id):
            paths.add(runtime.logs / flow_id)
    for run_id in run_ids:
        if IDENT.fullmatch(run_id):
            paths.update((runtime.home / "run_specs" / (run_id + ".json"), runtime.logs / "supervisor" / run_id))
    entries = [entry for path in sorted(paths) if (entry := _entry(workspace, path))
               and not any(parent in paths and parent.exists() for parent in path.parents)]
    backups = []
    for path in sorted(runtime.home.glob("state.sqlite3.before-v*.sqlite3")):
        with _readonly(path) as db:
            scoped, *_ = _runtime_scope(db, workflow_id, work_ids, graph_hashes, draft_ids, historical=True)
            relevant = {table: target for table, target in scoped.items() if db.execute(
                f"SELECT 1 FROM {table} WHERE {target[0]} IN (SELECT value FROM json_each(?)) LIMIT 1",
                (json.dumps(target[1]),),
            ).fetchone()}
        if relevant:
            checksum = _path(workspace, path.with_name(path.name + ".sha256"))
            current = sha256(path)
            require(checksum.is_file() and checksum.read_text(encoding="ascii").strip() == current,
                    "該工作流的底座備份 checksum 不符。")
            backups.append({"name": path.name, "sha256": current, "selectors": relevant})
    scope = {
        "workspace": str(workspace.root), "workflow_id": workflow_id, "design_work_id": work_id,
        "work_revisions": {key: value["revision"] for key, value in latest.items()},
        "studio": studio, "project_ids": projects, "runtime_rows": selectors, "backups": backups,
        "managed_paths": entries, "modified_exports": sorted(set(modified_exports)),
        "outputs_outside_managed_paths": sorted(value for value in outputs if not any(
            Path(value).is_relative_to(path) for path in paths if path.is_dir())),
        "confirmation": f"永久清除 {workflow_id or work_id}",
    }
    return {**scope, "scope_hash": digest(scope)}


def _remove_entry(workspace, row):
    path = _path(workspace, workspace.root / row["path"])
    runtime = workspace.runtime.home
    protected = [workspace.root, workspace.workflows_root, runtime, workspace.runtime.logs]
    protected.extend(runtime / name for name in ("packages", "environments", "python", "resources", "bootstrap"))
    require(not any(path == root or (root.parent == runtime and path.is_relative_to(root)) for root in protected),
            "清除範圍碰到工作區或共用套件快取。")
    actual = _entry(workspace, path)
    if actual is None:
        return
    confirmed = dict(row["members"])
    for name, found in actual["members"]:
        approved = confirmed.get(name)
        require(approved and (found == approved or found[2] and approved[2]),
                "清除範圍內有新增或修改的檔案。")
    # Remove only the approved entries, so a new file created during deletion is not swept up.
    for name, (_, _, directory) in reversed(actual["members"]):
        entry = _path(workspace, path / name)
        if directory:
            entry.rmdir()
        else:
            require(_fingerprint(entry) == confirmed[name], "確認後檔案已更新。")
            entry.unlink()


def _erase(service, plan):
    workspace = service.workspace
    runtime = workspace.runtime
    if plan["studio"]:
        studio = studio_request(workspace.root, "preview_workflow_purge", {"project_ids": plan["project_ids"]})
        require(all(row in plan["studio"]["projects"] for row in studio["projects"])
                and all(row in plan["studio"]["backups"] for row in studio["backups"]),
                "Studio 專案或備份在確認後已更新。")
        studio_request(workspace.root, "purge_workflow_projects", {
            "project_ids": plan["project_ids"], "scope_hash": studio["scope_hash"],
            "user_text": "永久清除指定的工作流專案",
        })
    for record in plan["backups"]:
        path = _path(workspace, runtime.home / record["name"])
        checksum = _path(workspace, path.with_name(path.name + ".sha256"))
        before = sha256(path)
        require(checksum.read_text(encoding="ascii").strip() == before, "底座備份 checksum 不符。")
        _delete_rows(path, record["selectors"])
        atomic_bytes(checksum, (sha256(path) + "\n").encode("ascii"))
    for row in plan["managed_paths"]:
        _remove_entry(workspace, row)
    _delete_rows(runtime.home / "state.sqlite3", plan["runtime_rows"])


def _extra_files(workspace, values):
    require(isinstance(values, list) and len(values) <= 100 and all(isinstance(name, str) for name in values),
            "附帶檔案須為工作區內逐一指定的檔案。")
    result = set()
    for name in values:
        file = Path(name)
        path = _path(workspace, file if file.is_absolute() else workspace.root / file)
        relative = path.relative_to(workspace.root)
        require(len(relative.parts) >= 2 and relative.parts[0] in {"fixtures", "shares"}
                and (not path.exists() or path.is_file()), "附帶檔案須位於 fixtures 或 shares。")
        result.add(relative.as_posix())
    return sorted(result)


def _public(plan):
    return {**plan, "managed_paths": [{key: value for key, value in row.items() if key != "members"}
                                      for row in plan["managed_paths"]]}


def manage_purge(service, operation, work_id, body):
    workflow_id = body.get("workflow_id")
    require((work_id is None and isinstance(workflow_id, str) and WORKFLOW.fullmatch(workflow_id)) or
            (workflow_id is None and isinstance(work_id, str) and DESIGN.fullmatch(work_id)),
            "請指定一個工作流識別碼或設計工作識別碼。")
    fields = {"workflow_id", "extra_files"}
    require(set(body) <= (fields if operation == "preview_purge" else fields | {"scope_hash", "user_text"}),
            "清除參數不符。")
    workspace = service.workspace
    runtime = workspace.runtime
    extra_files = _extra_files(workspace, body.get("extra_files", []))
    selector = [workflow_id, work_id, extra_files]
    journal = _path(workspace, runtime.home / "workflow_purge_pending.json")
    if operation == "preview_purge":
        if journal.is_file():
            pending = read_json(journal)
            require(pending["selector"] == selector, "請先接續尚未完成的工作流清除。")
            return _public(pending["plan"])
        return _public(_plan(service, workflow_id, work_id, extra_files))
    plan = read_json(journal)["plan"] if journal.is_file() else _plan(service, workflow_id, work_id, extra_files)
    require(body.get("scope_hash") == plan["scope_hash"] and body.get("user_text") == plan["confirmation"],
            "請根據目前預覽明確確認永久清除。")
    with ExitStack() as locks:
        for key in sorted(plan["work_revisions"]):
            if key.startswith("completion_"):
                locks.enter_context(runtime.state_lock("blueprint-binding-drive:" + key, timeout=1))
                locks.enter_context(runtime.state_lock("blueprint-completion:" + key, timeout=1))
        locks.enter_context(package_lock(workspace))
        ensure_no_pending(workspace)
        if journal.is_file():
            require(read_json(journal) == {"selector": selector, "plan": plan}, "待清除範圍已變更。")
        else:
            require(_plan(service, workflow_id, work_id, extra_files)["scope_hash"] == plan["scope_hash"],
                    "清除範圍已變更，請重新預覽。")
            atomic_json(journal, {"selector": selector, "plan": plan})
        _erase(service, plan)
        journal.unlink()
    return {"status": "purged", "workflow_id": plan["workflow_id"], "projects": len(plan["project_ids"]),
            "paths_removed": len(plan["managed_paths"]), "modified_exports": plan["modified_exports"],
            "outputs_outside_managed_paths": plan["outputs_outside_managed_paths"], "package_cache": "retained"}
