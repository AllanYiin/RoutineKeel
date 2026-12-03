"""Transactional, forward-only SQLite schema migrations."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from . import (
    v001,
    v002,
    v003,
    v004,
    v005,
    v006,
    v007,
    v008,
    v009,
    v010,
    v011,
    v012,
    v013,
)

MIGRATIONS = (v001, v002, v003, v004, v005, v006, v007, v008, v009, v010, v011, v012, v013)


def _tables(db):
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _backup(db, path: Path, target_version: int):
    """Use SQLite backup API so a WAL database is captured consistently."""
    destination = path.with_name(path.name + f'.before-v{target_version:03}.sqlite3')
    temporary = destination.with_name(destination.name + '.tmp')
    checksum_path = destination.with_name(destination.name + '.sha256')
    if destination.exists():
        raise RuntimeError(f'Migration backup already exists: {destination}')
    try:
        with closing(sqlite3.connect(temporary)) as copy:
            db.backup(copy)
            if copy.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Migration backup failed integrity check')
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    checksum = hashlib.sha256(destination.read_bytes()).hexdigest()
    checksum_path.write_text(checksum + '\n', encoding='ascii')
    return destination, checksum


def migrate(db: sqlite3.Connection, path: Path, *, existed: bool):
    """Caller holds state.initialize.lock; a failed migration leaves no partial schema."""
    from ...runtime import FlowError

    version = db.execute('PRAGMA user_version').fetchone()[0]
    latest = MIGRATIONS[-1].VERSION
    required_tables = v001.NEW_TABLES | (v005.TABLES if latest >= 5 else set())
    if latest >= 6:
        required_tables |= v006.TABLES
    if latest >= 7:
        required_tables |= v007.TABLES
    if latest >= 8:
        required_tables |= v008.TABLES
    if latest >= 9:
        required_tables |= v009.TABLES
    if latest >= 10:
        required_tables |= v010.TABLES
    if latest >= 11:
        required_tables |= v011.TABLES
    if latest >= 12:
        required_tables |= v012.TABLES
    if latest >= 13:
        required_tables |= v013.TABLES
    if version > latest:
        raise FlowError('SCHEMA_TOO_NEW', '資料庫由較新版底座建立；請使用相容版本', schema_version=version, supported=latest)
    tables = _tables(db)
    for name, required in v001.LEGACY_COLUMNS.items():
        if name in tables:
            actual = {row[1] for row in db.execute(f'PRAGMA table_info({name})')}
            if not required <= actual:
                raise FlowError('SCHEMA_MISMATCH', '既有資料表欄位與相容基線不符', table=name, missing=sorted(required - actual))
    if version and 'schema_migrations' not in tables:
        raise FlowError('SCHEMA_MISMATCH', '資料庫版本標記與遷移紀錄不一致', schema_version=version)
    if 'schema_migrations' in tables:
        records = {row[0]: row[1] for row in db.execute('SELECT version, checksum FROM schema_migrations')}
        if any(item > latest for item in records):
            raise FlowError('SCHEMA_TOO_NEW', '資料庫包含未支援的遷移版本', supported=latest)
        for migration in MIGRATIONS:
            if migration.VERSION in records and records[migration.VERSION] != migration.CHECKSUM:
                raise FlowError('SCHEMA_MISMATCH', '資料庫遷移 checksum 不一致', schema_version=migration.VERSION)
        if version != max(records, default=0):
            raise FlowError('SCHEMA_MISMATCH', '資料庫版本標記與遷移紀錄不一致', schema_version=version)
    if version == latest:
        missing = required_tables - tables
        if missing:
            raise FlowError('SCHEMA_MISMATCH', '已標記升級的資料庫缺少必要資料表', missing=sorted(missing))
        extra = {row[1] for row in db.execute('PRAGMA table_info(run_executions)')}
        if not {'idempotency_key', 'supervisor_pid', 'supervisor_started_at', 'heartbeat_at'} <= extra:
            raise FlowError('SCHEMA_MISMATCH', '已標記升級的資料庫缺少認領欄位')
        artifact_columns = {row[1] for row in db.execute('PRAGMA table_info(artifact_sets)')}
        if not {'step_attempt_id', 'cache_key'} <= artifact_columns:
            raise FlowError('SCHEMA_MISMATCH', '已標記升級的資料庫缺少 ArtifactSet 關聯欄位')
        queue_columns = {row[1] for row in db.execute('PRAGMA table_info(execution_queue)')}
        if not {'execution_id', 'workflow_id', 'execution_spec_hash', 'status', 'run_id'} <= queue_columns:
            raise FlowError('SCHEMA_MISMATCH', '已標記升級的資料庫缺少任務佇列欄位')
        return

    # Do not overwrite a previous recovery point. An old backup remains usable
    # after a failed attempt, and the transaction below is safe to retry.
    if existed and tables:
        target_version = version + 1
        backup = path.with_name(path.name + f'.before-v{target_version:03}.sqlite3')
        checksum_file = backup.with_name(backup.name + '.sha256')
        if backup.exists():
            if not checksum_file.exists() or hashlib.sha256(backup.read_bytes()).hexdigest() != checksum_file.read_text(encoding='ascii').strip():
                raise FlowError('SCHEMA_BACKUP_INVALID', '既有遷移備份的 checksum 不符，拒絕繼續升級')
        else:
            _backup(db, path, target_version)
    try:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)')
        for migration in MIGRATIONS:
            if migration.VERSION > version:
                migration.apply(db)
                db.execute('INSERT INTO schema_migrations(version, applied_at, checksum) VALUES(?,?,?)',
                           (migration.VERSION, datetime.now(UTC).isoformat(), migration.CHECKSUM))
                db.execute(f'PRAGMA user_version={migration.VERSION}')
        missing = required_tables - _tables(db)
        if missing:
            raise FlowError('SCHEMA_MISMATCH', '遷移未建立必要資料表', missing=sorted(missing))
        db.commit()
    except BaseException:
        db.rollback()
        raise
