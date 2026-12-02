"""Exercise committed WAL and reader/writer races without touching the source files."""
import hashlib
import os
import sqlite3
from contextlib import closing

from flow_base.storage import readonly


def file_evidence(root, *, ignore_locked_index=False):
    return {path.relative_to(root).as_posix(): (hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None)
            for path in root.rglob('*') if not (ignore_locked_index and path.name.endswith('-shm'))}


def test_readonly_observes_committed_but_not_uncommitted_wal(tmp_path):
    source = tmp_path / 'state.sqlite3'
    with closing(sqlite3.connect(source)) as writer:
        writer.execute('PRAGMA journal_mode=WAL')
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute('CREATE TABLE state(value INTEGER)')
        writer.execute('INSERT INTO state VALUES (42)')
        writer.commit()
        writer.execute('INSERT INTO state VALUES (73)')
        # SQLite takes mandatory byte-range locks in -shm on Windows during a write.
        before = file_evidence(tmp_path, ignore_locked_index=True)
        result = readonly.read_state(source, lambda db: db.execute('SELECT value FROM state').fetchone()[0])
        assert result.source()['freshness'] == 'live'
        assert result.value == 42 and result.wal_visible and result.wal_bytes > 0
        assert file_evidence(tmp_path, ignore_locked_index=True) == before

    before = file_evidence(tmp_path)
    result = readonly.read_state(source, lambda db: db.execute('SELECT value FROM state').fetchone()[0])
    assert result.value == 42 and result.wal_visible is False
    assert file_evidence(tmp_path) == before


def test_readonly_resolves_disappearing_wal_without_opening_stale_main(tmp_path, monkeypatch):
    original = tmp_path / 'original'
    original.mkdir()
    source = original / 'state.sqlite3'
    target = tmp_path / source.name
    with closing(sqlite3.connect(source)) as writer:
        writer.execute('PRAGMA journal_mode=WAL')
        writer.execute('CREATE TABLE state(value INTEGER)')
        writer.execute('INSERT INTO state VALUES (42)')
        writer.commit()
        digest = readonly._digest

        def close_before_wal(path, stamp, output=None):
            if path.name.endswith('-wal') and output is not None:
                writer.close()
            return digest(path, stamp, output)

        monkeypatch.setattr(readonly, '_digest', close_before_wal)
        assert readonly._capture(source, target) == {'code': 'DB_BUSY'}

    before = file_evidence(original)
    assert set(before) == {'state.sqlite3'}
    assert readonly.read_state(source, lambda db: db.execute('SELECT value FROM state').fetchone()[0]).value == 42
    assert file_evidence(original) == before


def test_readonly_recovers_private_wal_index_without_creating_source_shm(tmp_path):
    source = tmp_path / 'original.sqlite3'
    orphan = tmp_path / 'read-only'
    orphan.mkdir()
    copy = orphan / 'state.sqlite3'
    with closing(sqlite3.connect(source)) as writer:
        writer.execute('PRAGMA journal_mode=WAL')
        writer.execute('CREATE TABLE state(value INTEGER)')
        writer.execute('INSERT INTO state VALUES (42)')
        writer.commit()
        copy.write_bytes(source.read_bytes())
        (orphan / 'state.sqlite3-wal').write_bytes((tmp_path / 'original.sqlite3-wal').read_bytes())

    os.chmod(orphan, 0o555)
    try:
        before = file_evidence(orphan)
        result = readonly.read_state(copy, lambda db: db.execute('SELECT value FROM state').fetchone()[0])
        assert result.value == 42 and result.wal_visible
        assert file_evidence(orphan) == before
    finally:
        os.chmod(orphan, 0o755)


def test_readonly_marks_denied_source_unavailable(tmp_path, monkeypatch):
    source = tmp_path / 'state.sqlite3'
    with closing(sqlite3.connect(source)) as writer:
        writer.execute('CREATE TABLE state(value INTEGER)')
    before = source.read_bytes()
    target = tmp_path / 'capture'
    target.mkdir()

    def denied(_path):
        raise PermissionError('test authority denies opening database')

    monkeypatch.setattr(readonly, '_open_source', denied)
    assert readonly._capture(source, target / source.name) == {'code': 'DB_READ_UNAVAILABLE'}
    assert source.read_bytes() == before
