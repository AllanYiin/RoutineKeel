"""Schema upgrade protects legacy data and is safe to retry."""
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from flow_base.runtime import FlowError, Runtime
from flow_base.storage.migrations import MIGRATIONS, v001, v002, v003


def _legacy(home):
    home.mkdir()
    with sqlite3.connect(home / 'state.sqlite3') as db:
        for statement in v001.STATEMENTS[:6]:
            db.execute(statement)
        db.execute("INSERT INTO flows VALUES('flow_old','task','0.1.0','hash','Title',1,1)")
        db.execute("INSERT INTO runs VALUES('run_old','flow_old','job_old','complete','input','output',1,2,NULL)")
        db.execute("INSERT INTO steps VALUES('key','done','artifact','hash',1)")
        db.execute("INSERT INTO requests VALUES('req','job_old','key',1,1,'done','receipt',1)")


def test_empty_database_initializes_once(tmp_path):
    runtime = Runtime(tmp_path / 'share_states')
    runtime.initialize()
    runtime.initialize()
    with runtime.connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == MIGRATIONS[-1].VERSION
        assert db.execute('SELECT version,checksum FROM schema_migrations').fetchall()[0]['checksum'] == v001.CHECKSUM
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'


def test_v010_preserves_legacy_queue_row_without_inventing_receipts(tmp_path, monkeypatch):
    from flow_base.core.queue import QueueStore
    from flow_base.storage import migrations

    runtime = Runtime(tmp_path / 'share_states')
    execution_id = 'execution_' + '1' * 32
    with monkeypatch.context() as earlier:
        earlier.setattr(migrations, 'MIGRATIONS', MIGRATIONS[:9])
        runtime.initialize()
        with closing(runtime.connect()) as db, db:
            db.execute("INSERT INTO execution_queue(execution_id,workflow_id,flow_id,source,output,overrides_json,offline,"
                       "execution_spec_hash,idempotency_key,status,submitted_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (execution_id, 'fixture', 'flow_fixture', 'source', 'output', '{}', 1, 'spec', 'prior',
                        'queued', '2026-01-01T00:00:00+00:00'))

    runtime.initialize()
    backup = runtime.home / 'state.sqlite3.before-v010.sqlite3'
    assert backup.with_name(backup.name + '.sha256').read_text().strip() == hashlib.sha256(backup.read_bytes()).hexdigest()
    with (closing(sqlite3.connect(backup.as_uri() + '?mode=ro', uri=True)) as original,
          closing(sqlite3.connect(tmp_path / 'v9-restored.sqlite3')) as restored):
        original.backup(restored)
        assert restored.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert restored.execute('PRAGMA user_version').fetchone()[0] == 9
        assert restored.execute('SELECT execution_id FROM execution_queue').fetchone()[0] == execution_id

    replay = QueueStore(runtime).submit(workflow_id='fixture', flow_id='flow_fixture', source='source',
                                        output='output', overrides={}, offline=True, spec_hash='spec', idempotency_key='prior')
    assert replay['execution_id'] == execution_id and replay['receipt_id'] is None
    with closing(runtime.connect()) as db:
        assert db.execute('SELECT count(*) FROM handoff_receipts').fetchone()[0] == 0


def test_completion_migration_preserves_prior_database_and_restores(tmp_path, monkeypatch):
    from flow_base.storage import migrations

    runtime = Runtime(tmp_path / "share_states")
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:6])
        runtime.register_flow("copy", "1.0.0", "binding", "Copy")
    runtime = Runtime(runtime.home)
    runtime.initialize()
    backup = runtime.home / "state.sqlite3.before-v007.sqlite3"
    assert backup.with_name(backup.name + ".sha256").read_text().strip() == hashlib.sha256(backup.read_bytes()).hexdigest()
    restored = tmp_path / "restore.sqlite3"
    with sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True) as original, sqlite3.connect(restored) as copy:
        original.backup(copy)
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert copy.execute("PRAGMA user_version").fetchone()[0] == 6
        assert copy.execute("SELECT task_id FROM flows").fetchone()[0] == "copy"
    with runtime.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == MIGRATIONS[-1].VERSION
        assert db.execute("SELECT task_id FROM flows").fetchone()[0] == "copy"
        assert db.execute("SELECT count(*) FROM blueprint_completion_revisions").fetchone()[0] == 0


def test_binding_operations_migration_keeps_v007_completion_revisions(tmp_path, monkeypatch):
    from flow_base.storage import migrations

    runtime = Runtime(tmp_path / "share_states")
    with monkeypatch.context() as previous:
        previous.setattr(migrations, "MIGRATIONS", MIGRATIONS[:7])
        runtime.initialize()
        with runtime.connect() as db:
            db.execute("INSERT INTO blueprint_completion_revisions VALUES ('work', 1, 'request', 'hash', '{}')")
    Runtime(runtime.home).initialize()
    backup = runtime.home / "state.sqlite3.before-v008.sqlite3"
    assert backup.with_name(backup.name + ".sha256").read_text().strip() == hashlib.sha256(backup.read_bytes()).hexdigest()
    restored = tmp_path / "restored-v007.sqlite3"
    with sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True) as original, sqlite3.connect(restored) as copy:
        original.backup(copy)
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert copy.execute("PRAGMA user_version").fetchone()[0] == 7
        assert copy.execute("SELECT work_id FROM blueprint_completion_revisions").fetchone()[0] == "work"
    with runtime.connect() as db:
        assert db.execute("SELECT work_id FROM blueprint_completion_revisions").fetchone()[0] == "work"
        assert db.execute("SELECT count(*) FROM binding_operations").fetchone()[0] == 0


def test_legacy_upgrade_keeps_rows_and_backup(tmp_path):
    home = tmp_path / 'share_states'
    _legacy(home)
    runtime = Runtime(home)
    runtime.initialize()
    backup = home / 'state.sqlite3.before-v001.sqlite3'
    assert backup.exists()
    assert (home / 'state.sqlite3.before-v001.sqlite3.sha256').read_text().strip() == hashlib.sha256(backup.read_bytes()).hexdigest()
    with sqlite3.connect(backup) as old:
        assert old.execute('SELECT status FROM runs').fetchone()[0] == 'complete'
        assert old.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    with runtime.connect() as db:
        assert db.execute('SELECT status FROM runs').fetchone()[0] == 'complete'
        assert tuple(db.execute('SELECT original_status,inferred_execution_status FROM legacy_run_status').fetchone()) == ('complete', 'succeeded')
        assert db.execute('SELECT response FROM requests').fetchone()[0] == 'receipt'
        assert db.execute('SELECT artifact FROM steps').fetchone()[0] == 'artifact'
        assert db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('jobs','run_executions','step_attempts','artifact_sets','deliveries','diagnostics','event_index','workflow_revisions')").fetchone()[0] == 8
    runtime.initialize()
    assert len(list(home.glob('*.before-v001.sqlite3'))) == 1


def test_verified_preupgrade_backup_restores_legacy_database(tmp_path):
    home = tmp_path / 'share_states'
    _legacy(home)
    Runtime(home).initialize()
    backup = home / 'state.sqlite3.before-v001.sqlite3'
    checksum = (home / 'state.sqlite3.before-v001.sqlite3.sha256').read_text().strip()
    assert hashlib.sha256(backup.read_bytes()).hexdigest() == checksum
    restored = tmp_path / 'restored.sqlite3'
    with sqlite3.connect(backup.as_uri() + '?mode=ro', uri=True) as source, sqlite3.connect(restored) as target:
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            source.execute("UPDATE runs SET status='changed'")
        source.backup(target)
        assert target.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert target.execute('PRAGMA user_version').fetchone()[0] == 0
        assert target.execute('SELECT status FROM runs').fetchone()[0] == 'complete'
        assert target.execute('SELECT response FROM requests').fetchone()[0] == 'receipt'
    assert hashlib.sha256(backup.read_bytes()).hexdigest() == checksum


def test_failed_migration_rolls_back_then_retries(tmp_path, monkeypatch):
    home = tmp_path / 'share_states'
    _legacy(home)
    runtime = Runtime(home)
    original = v001.apply

    def fail(db):
        original(db)
        raise RuntimeError('injected failure')

    monkeypatch.setattr(v001, 'apply', fail)
    with pytest.raises(RuntimeError, match='injected'):
        runtime.initialize()
    with sqlite3.connect(home / 'state.sqlite3') as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 0
        assert 'jobs' not in {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert db.execute('SELECT status FROM runs').fetchone()[0] == 'complete'
    monkeypatch.setattr(v001, 'apply', original)
    runtime.initialize()
    assert runtime.history()[0]['run_id'] == 'run_old'


def test_two_initializers_share_one_migration(tmp_path):
    home = tmp_path / 'share_states'
    _legacy(home)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: Runtime(home).initialize(), range(2)))
    with Runtime(home).connect() as db:
        assert db.execute('SELECT count(*) FROM schema_migrations').fetchone()[0] == len(MIGRATIONS)
        assert db.execute('SELECT count(*) FROM runs').fetchone()[0] == 1


def test_unknown_schema_refuses_write(tmp_path):
    home = tmp_path / 'share_states'
    home.mkdir()
    with sqlite3.connect(home / 'state.sqlite3') as db:
        db.execute('PRAGMA user_version=99')
    with pytest.raises(FlowError) as error:
        Runtime(home).initialize()
    assert error.value.code == 'SCHEMA_TOO_NEW'


def test_mismatched_legacy_schema_refuses_upgrade(tmp_path):
    home = tmp_path / 'share_states'
    home.mkdir()
    with sqlite3.connect(home / 'state.sqlite3') as db:
        db.execute('CREATE TABLE runs(run_id TEXT PRIMARY KEY)')
    with pytest.raises(FlowError) as error:
        Runtime(home).initialize()
    assert error.value.code == 'SCHEMA_MISMATCH'
    assert not (home / 'state.sqlite3.before-v001.sqlite3').exists()


def test_marked_schema_missing_new_table_refuses_use(tmp_path):
    runtime = Runtime(tmp_path / 'share_states')
    runtime.initialize()
    with runtime.connect() as db:
        db.execute('DROP TABLE diagnostics')
    with pytest.raises(FlowError) as error:
        runtime.initialize()
    assert error.value.code == 'SCHEMA_MISMATCH'


def test_v001_database_upgrades_to_latest_with_own_backup(tmp_path):
    home = tmp_path / 'share_states'
    home.mkdir()
    database = home / 'state.sqlite3'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)')
        v001.apply(db)
        db.execute('INSERT INTO schema_migrations VALUES(1,?,?)', ('2026-01-01', v001.CHECKSUM))
        db.execute('PRAGMA user_version=1')
        db.execute("INSERT INTO flows VALUES('flow_old','task','0.1.0','hash','Title',1,1)")
    runtime = Runtime(home)
    runtime.initialize()
    backup = home / 'state.sqlite3.before-v002.sqlite3'
    assert backup.is_file()
    with sqlite3.connect(backup) as old:
        assert old.execute('PRAGMA user_version').fetchone()[0] == 1
    with runtime.connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == MIGRATIONS[-1].VERSION
        assert db.execute('SELECT count(*) FROM flows').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM schema_migrations').fetchone()[0] == len(MIGRATIONS)


def test_v002_upgrade_keeps_legacy_and_adds_artifact_links(tmp_path):
    home = tmp_path / 'share_states'
    home.mkdir()
    database = home / 'state.sqlite3'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)')
        v001.apply(db)
        v002.apply(db)
        db.execute('INSERT INTO schema_migrations VALUES(1,?,?)', ('2026-01-01', v001.CHECKSUM))
        db.execute('INSERT INTO schema_migrations VALUES(2,?,?)', ('2026-01-02', v002.CHECKSUM))
        db.execute('PRAGMA user_version=2')
        db.execute("INSERT INTO flows VALUES('flow_old','task','0.1.0','hash','Title',1,1)")
    runtime = Runtime(home)
    runtime.initialize()
    with sqlite3.connect(home / 'state.sqlite3.before-v003.sqlite3') as old:
        assert old.execute('PRAGMA user_version').fetchone()[0] == 2
    with runtime.connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == MIGRATIONS[-1].VERSION
        assert db.execute('SELECT count(*) FROM flows').fetchone()[0] == 1
        assert {'step_attempt_id', 'cache_key'} <= {row[1] for row in db.execute('PRAGMA table_info(artifact_sets)')}


def test_v003_upgrade_adds_queue_without_rewriting_existing_runs(tmp_path):
    home = tmp_path / 'share_states'
    home.mkdir()
    database = home / 'state.sqlite3'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)')
        v001.apply(db)
        v002.apply(db)
        v003.apply(db)
        for migration in (v001, v002, v003):
            db.execute('INSERT INTO schema_migrations VALUES(?,?,?)',
                       (migration.VERSION, '2026-01-01', migration.CHECKSUM))
        db.execute('PRAGMA user_version=3')
        db.execute("INSERT INTO flows VALUES('flow_old','task','0.1.0','hash','Title',1,1)")
        db.execute("INSERT INTO runs VALUES('run_old','flow_old','job_old','complete','input','output',1,2,NULL)")
    Runtime(home).initialize()
    backup = home / 'state.sqlite3.before-v004.sqlite3'
    assert backup.is_file()
    with sqlite3.connect(backup) as old:
        assert old.execute('PRAGMA user_version').fetchone()[0] == 3
        assert old.execute('SELECT status FROM runs').fetchone()[0] == 'complete'
    with Runtime(home).connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == MIGRATIONS[-1].VERSION
        assert db.execute('SELECT status FROM runs').fetchone()[0] == 'complete'
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='execution_queue'").fetchone()


def test_marked_v004_without_queue_table_refuses_use(tmp_path):
    runtime = Runtime(tmp_path / 'share_states')
    runtime.initialize()
    with runtime.connect() as db:
        db.execute('DROP TABLE execution_queue')
    with pytest.raises(FlowError) as error:
        runtime.initialize()
    assert error.value.code == 'SCHEMA_MISMATCH'
