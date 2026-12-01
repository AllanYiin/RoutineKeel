"""Permanent, scoped removal through the Studio project service."""

import hashlib
import json
import re
import shutil
import sqlite3
import stat
from contextlib import closing

from routinekeel_contracts.domain_assets import content_hash

from ..contracts import StudioError

PROJECT = re.compile(r"project_[0-9a-f]{32}")
PROJECT_TABLES = (
    "studio_handoff_receipts",
    "studio_release_handoff_receipts",
    "studio_release_reconciliations",
    "studio_releases",
    "studio_approvals",
    "studio_build_reviews",
    "studio_verifications",
    "studio_builds",
    "studio_events",
    "studio_llm_calls",
    "studio_evidence_graphs",
    "studio_test_cases",
    "studio_evidence_decisions",
    "studio_pattern_extractions",
    "studio_guided_sessions",
    "studio_project_settings",
    "studio_revisions",
    "studio_sources",
    "studio_interviews",
    "studio_projects",
)
RELATED = {
    "studio_interview_revisions": "session_id IN (SELECT session_id FROM studio_interviews WHERE project_id IN ({ids}))",
    "studio_source_versions": "source_id IN (SELECT source_id FROM studio_sources WHERE project_id IN ({ids}))",
}


def _check_path(path):
    for item in (path, *path.parents):
        if item.exists() or item.is_symlink():
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise StudioError("PURGE_UNSAFE_PATH", "Studio 清除範圍包含檔案連結。")


def _rows(db, ids):
    slots = ",".join("?" for _ in ids)
    if not ids:
        return []
    return [
        dict(row)
        for row in db.execute(
            f"SELECT project_id,version,status FROM studio_projects WHERE project_id IN ({slots}) ORDER BY project_id",
            ids,
        )
    ]


def preview(studio, project_ids, workflow_id=None):
    if not isinstance(project_ids, list) or any(
        not isinstance(p, str) or not PROJECT.fullmatch(p) for p in project_ids
    ):
        raise StudioError("INPUT_INVALID", "請指定合法的 Studio 專案識別碼。")
    db = studio.repository.connection
    ids = set(project_ids)
    if workflow_id:
        ids.update(
            row[0]
            for row in db.execute(
                "SELECT project_id FROM studio_revisions WHERE json_extract(ir_json,'$.workflow.id')=? "
                "UNION SELECT i.project_id FROM studio_interviews i JOIN studio_interview_revisions r USING(session_id) "
                "WHERE json_extract(r.snapshot_json,'$.blueprint_proposal.graph.workflow.id')=?",
                (workflow_id, workflow_id),
            )
        )
    rows = _rows(db, sorted(ids))
    root = studio.repository.root
    for row in rows:
        _check_path(root / "projects" / row["project_id"])
    backups = []
    for path in sorted((root / "backups").glob("before-v*.sqlite3")):
        _check_path(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as copy:
            copy.row_factory = sqlite3.Row
            has_projects = copy.execute(
                "SELECT 1 FROM sqlite_master WHERE name='studio_projects'"
            ).fetchone()
            if has_projects and _rows(copy, sorted(ids)):
                metadata = path.with_suffix(".json")
                _check_path(metadata)
                checksum = hashlib.sha256(path.read_bytes()).hexdigest()
                if (
                    not metadata.is_file()
                    or json.loads(metadata.read_text(encoding="utf-8")).get("sha256") != checksum
                ):
                    raise StudioError("BACKUP_INVALID", "此專案的 Studio 備份指紋不符。")
                backups.append({"name": path.name, "sha256": checksum})
    scope = {
        "studio_root": str(root),
        "projects": rows,
        "project_ids": sorted(ids),
        "backups": backups,
    }
    return {**scope, "scope_hash": content_hash(scope)}


def _delete(db, ids):
    if not ids:
        return
    slots = ",".join("?" for _ in ids)
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    target = {**RELATED, **{name: "project_id IN ({ids})" for name in PROJECT_TABLES}}
    triggers = [
        (row[0], row[2])
        for row in db.execute(
            "SELECT name,tbl_name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'retain_%'"
        )
        if row[1] in target
    ]
    db.execute("PRAGMA secure_delete=ON")
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("PRAGMA defer_foreign_keys=ON")
        for name, _ in triggers:
            db.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
        blobs = set()
        if "studio_source_versions" in tables:
            clause = RELATED["studio_source_versions"].format(ids=slots)
            for row in db.execute(
                f"SELECT content_hash,manifest_json FROM studio_source_versions WHERE {clause}", ids
            ):
                blobs.add(row[0])
                blobs.update(
                    item[0]
                    for item in db.execute(
                        "SELECT value FROM json_tree(?) WHERE type='text' AND length(value)=64",
                        (row[1],),
                    )
                )
        for table, where in target.items():
            if table in tables:
                db.execute(f"DELETE FROM {table} WHERE {where.format(ids=slots)}", ids)
        for fingerprint in blobs:
            db.execute(
                """DELETE FROM studio_source_blobs WHERE sha256=? AND NOT EXISTS (
                SELECT 1 FROM studio_source_versions v WHERE v.content_hash=? OR EXISTS (
                    SELECT 1 FROM json_tree(v.manifest_json) WHERE value=?))""",
                (fingerprint, fingerprint, fingerprint),
            )
        for _, sql in triggers:
            db.execute(sql)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
        raise StudioError("STORAGE_BUSY", "Studio 資料庫仍有讀取者，請稍後接續清除。")


def purge(studio, project_ids, scope_hash, user_text):
    plan = preview(studio, project_ids)
    if user_text != "永久清除指定的工作流專案" or scope_hash != plan["scope_hash"]:
        raise StudioError("REVISION_CONFLICT", "Studio 清除範圍已變更，請重新預覽。")
    root = studio.repository.root
    for record in plan["backups"]:
        path = root / "backups" / record["name"]
        _check_path(path)
        metadata = path.with_suffix(".json")
        _check_path(metadata)
        note = json.loads(metadata.read_text(encoding="utf-8"))
        if (
            note["sha256"] != record["sha256"]
            or hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]
        ):
            raise StudioError("BACKUP_INVALID", "Studio 備份指紋已變更。")
        with closing(sqlite3.connect(path)) as backup:
            backup.execute("PRAGMA foreign_keys=ON")
            _delete(backup, plan["project_ids"])
        note["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        metadata.write_text(json.dumps(note), encoding="utf-8")
    for project_id in plan["project_ids"]:
        path = root / "projects" / project_id
        _check_path(path)
        if path.exists():
            for entry in path.rglob("*"):
                _check_path(entry)
            shutil.rmtree(path)
    _delete(studio.repository.connection, plan["project_ids"])
    return {"purged_projects": len(plan["projects"]), "redacted_backups": len(plan["backups"])}
