"""Bounded SQLite observations without opening the product files in SQLite."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, sleep

READ_TIMEOUT = 2.0


def observed_at():
    return datetime.now(UTC).isoformat()


def _sidecar(path, suffix):
    return path.with_name(path.name + suffix)


def _identity(info):
    if not stat.S_ISREG(info.st_mode):
        raise OSError('SQLite source is not a regular file')
    # Windows path stat and handle stat can report different creation/change times.
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns if os.name != 'nt' else None)


def _stamp(path):
    try:
        return _identity(path.lstat())
    except FileNotFoundError:
        return None


def _open_source(path):
    if os.name != 'nt':
        return path.open('rb')

    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    open_file.restype = wintypes.HANDLE
    read_access, share_read_write_delete, open_existing = 0x80000000, 0x7, 3
    open_reparse_point = 0x00200000
    handle = open_file(str(path), read_access, share_read_write_delete, None, open_existing, open_reparse_point, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
    except OSError:
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle(handle)
        raise
    return os.fdopen(descriptor, 'rb')


def _digest(path, expected, output=None):
    result = hashlib.sha256()
    remaining = expected[2]
    with _open_source(path) as handle:
        if _identity(os.fstat(handle.fileno())) != expected:
            raise BlockingIOError('SQLite source was replaced')
        while remaining:
            chunk = handle.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise BlockingIOError('SQLite source was truncated')
            result.update(chunk)
            if output is not None:
                output.write(chunk)
            remaining -= len(chunk)
        if _identity(os.fstat(handle.fileno())) != expected:
            raise BlockingIOError('SQLite source changed while reading')
    return result.digest()


def _capture(source, target):
    wal, shm, journal = (_sidecar(source, suffix) for suffix in ('-wal', '-shm', '-journal'))
    paths = (source, wal, shm, journal)

    def stamps():
        main_file, wal_file, shm_file, journal_file = (_stamp(path) for path in paths)
        # Reader locks and shared-index updates do not change the committed SQLite data.
        return main_file, wal_file, shm_file[:2] if shm_file else None, journal_file

    try:
        before = stamps()
        main, wal_file, shm_file, journal_file = before
        if main is None:
            return {'code': 'DB_BUSY' if any(before[1:]) else 'DB_NOT_INITIALIZED'}
        if journal_file is not None or (shm_file is not None and wal_file is None):
            return {'code': 'DB_BUSY'}
        inputs = ((source, main), (wal, wal_file)) if wal_file is not None else ((source, main),)
        copied = []
        for path, expected in inputs:
            with (target.parent / path.name).open('xb') as output:
                copied.append(_digest(path, expected, output))
        # The main file and WAL must remain stable through copying and re-reading.
        # SQLite rebuilds the disposable WAL index from the copied WAL, if present.
        if (any(_digest(path, expected) != digest for (path, expected), digest in zip(inputs, copied, strict=True))
                or stamps() != before):
            return {'code': 'DB_BUSY'}
        return {'code': None, 'observed_at': observed_at(),
                'wal_bytes': wal_file[2] if wal_file else 0, 'wal_visible': wal_file is not None}
    except (BlockingIOError, FileNotFoundError):
        return {'code': 'DB_BUSY'}
    except OSError as error:
        return {'code': 'DB_BUSY' if getattr(error, 'winerror', None) in (32, 33) else 'DB_READ_UNAVAILABLE'}


def _capture_when_stable(source, target):
    deadline = monotonic() + READ_TIMEOUT * 0.75
    while True:
        result = _capture(source, target)
        if result['code'] != 'DB_BUSY' or monotonic() >= deadline:
            return result
        target.unlink(missing_ok=True)
        _sidecar(target, '-wal').unlink(missing_ok=True)
        sleep(0.025)


@dataclass(frozen=True)
class StateObservation:
    value: object = None
    code: str | None = None
    observed_at: str = field(default_factory=observed_at)
    wal_bytes: int | None = None
    wal_visible: bool | None = None

    def source(self):
        return {'freshness': 'live' if self.code is None else 'unavailable',
                'observed_at': self.observed_at, 'code': self.code}


def capture_state(source, target):
    """Copy a verified point-in-time view into a caller-owned temporary directory."""
    try:
        if _stamp(source) is None and not any(_stamp(_sidecar(source, suffix)) for suffix in ('-wal', '-shm', '-journal')):
            return StateObservation(code='DB_NOT_INITIALIZED')
        # On POSIX, closing an extra descriptor for the original file could drop
        # SQLite locks owned by this process. Copy from a bounded child process.
        process = subprocess.run([sys.executable, '-I', '-B', str(Path(__file__).resolve()), str(source), str(target)],
                                 capture_output=True, check=True, encoding='utf-8', timeout=READ_TIMEOUT)
        return StateObservation(**json.loads(process.stdout))
    except subprocess.TimeoutExpired:
        return StateObservation(code='DB_BUSY')
    except (OSError, subprocess.CalledProcessError, ValueError, TypeError):
        return StateObservation(code='DB_READ_UNAVAILABLE')


def connect_state(target):
    """Open only the private copy, with a bounded read transaction."""
    db = sqlite3.connect(target.as_uri() + '?mode=ro', uri=True, timeout=READ_TIMEOUT)
    deadline = monotonic() + READ_TIMEOUT
    db.row_factory = sqlite3.Row
    db.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
    except sqlite3.Error:
        db.close()
        raise
    return db


def read_state(source, query):
    try:
        with tempfile.TemporaryDirectory(prefix='routinekeel-state-') as directory:
            target = Path(directory) / source.name
            return query_state(target, capture_state(source, target), query)
    except OSError:
        return StateObservation(code='DB_READ_UNAVAILABLE')


def query_state(target, observation, query):
    if observation.code is not None:
        return observation
    try:
        with closing(connect_state(target)) as db:
            return StateObservation(value=query(db), observed_at=observation.observed_at,
                                    wal_bytes=observation.wal_bytes, wal_visible=observation.wal_visible)
    except sqlite3.Error as error:
        code = (error.sqlite_errorcode & 0xff) if hasattr(error, 'sqlite_errorcode') else None
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_INTERRUPT):
            return StateObservation(code='DB_BUSY')
        if code in (sqlite3.SQLITE_ERROR, sqlite3.SQLITE_SCHEMA, sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            return StateObservation(code='SCHEMA_MISMATCH')
        return StateObservation(code='DB_READ_UNAVAILABLE')


if __name__ == '__main__':
    print(json.dumps(_capture_when_stable(Path(sys.argv[1]), Path(sys.argv[2]))))
