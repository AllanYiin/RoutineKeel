"""Durable per-Run JSONL flight recorder with bounded rotation and scan-first reads."""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path
from threading import Lock
from weakref import WeakValueDictionary

from filelock import FileLock, Timeout

from ..diagnostics import redact
from ..runtime import FlowError, atomic_json, sync_file
from .trace import current_span

ATTRIBUTE_KEYS = frozenset({'profile', 'executable_id', 'command_fingerprint', 'cache_key',
                            'artifact_hash', 'status', 'code', 'resource_id', 'duration_ms',
                            'bytes', 'output_layout', 'step_id', 'result_status', 'reason',
                            'child_pid', 'exit_code', 'process_started_at',
                            'peak_rss_bytes', 'merged', 'worker_action', 'requested_device',
                            'observed_device', 'selected_device', 'required_device', 'executed_items', 'cached_items',
                            'device_backend', 'device_precision', 'cache_evidence', 'device_applicability',
                            'fallback_reason', 'worker_performance', 'execution_id',
                            'cache_decision', 'cache_policy', 'cache_key_version',
                            'cache_wait_ms', 'cache_read_ms', 'cache_primary_bytes', 'cache_compute_ms',
                            'operation_kind', 'operation_metrics'})
_PROCESS_MONOTONIC_ORIGIN = time.monotonic()
_EVENT_LOCK_TIMEOUT = 30
_WINDOWS_THREAD_LOCKS = WeakValueDictionary()
_WINDOWS_THREAD_LOCKS_GUARD = Lock()


def _utc():
    return datetime.now(UTC).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


@contextmanager
def _event_lock(path):
    if os.name != 'nt':
        with FileLock(path, timeout=_EVENT_LOCK_TIMEOUT):
            yield
        return

    # Give same-process waiters the thread lock before competing for the Windows file lock.
    deadline = time.monotonic() + _EVENT_LOCK_TIMEOUT
    key = os.path.normcase(os.path.abspath(path))
    with _WINDOWS_THREAD_LOCKS_GUARD:
        lock = _WINDOWS_THREAD_LOCKS.get(key)
        if lock is None:
            lock = _WINDOWS_THREAD_LOCKS[key] = Lock()
    if not lock.acquire(timeout=max(0, deadline - time.monotonic())):
        raise Timeout(str(path))
    try:
        with FileLock(path, timeout=max(0, deadline - time.monotonic())):
            yield
    finally:
        lock.release()


class EventRecorder:
    def __init__(self, runtime, run_id, logdir, *, max_bytes=1_000_000, max_segments=8):
        if max_bytes < 1024 or max_segments < 1:
            raise ValueError('Event retention requires at least 1024 bytes and one segment')
        self.runtime = runtime
        self.run_id = run_id
        self.logdir = Path(logdir)
        self.max_bytes = max_bytes
        self.max_segments = max_segments
        self.started = _PROCESS_MONOTONIC_ORIGIN

    def _files(self):
        segments = sorted(self.logdir.glob('flight.[0-9][0-9][0-9][0-9][0-9][0-9].jsonl'))
        current = self.logdir / 'flight.jsonl'
        return segments + ([current] if current.exists() else [])

    def _index(self, payload, file_name, offset):
        if self.runtime is None:
            return
        try:
            with closing(self.runtime.connect()) as db, db:
                db.execute('INSERT INTO event_index(event_id,run_id,step_attempt_id,event_type,timestamp_utc,file_path,offset_bytes) VALUES(?,?,?,?,?,?,?) ON CONFLICT(event_id) DO UPDATE SET file_path=excluded.file_path,offset_bytes=excluded.offset_bytes',
                           (payload['event_id'], self.run_id, payload.get('step_attempt_id'),
                            payload['name'], payload['timestamp_utc'], file_name, offset))
        except sqlite3.Error:
            # The fsynced JSONL is authoritative; rebuild_index repairs this.
            pass

    def _write(self, payload, path):
        line = (json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')
        offset = path.stat().st_size if path.exists() else 0
        with path.open('ab') as output:
            output.write(line)
            sync_file(output, path)
        self._index(payload, path.name, offset)

    def _rotate(self, incoming):
        current = self.logdir / 'flight.jsonl'
        if not current.exists() or current.stat().st_size + incoming <= self.max_bytes:
            return
        segments = sorted(self.logdir.glob('flight.[0-9][0-9][0-9][0-9][0-9][0-9].jsonl'))
        last = max((int(path.stem.split('.')[1]) for path in segments), default=0)
        rotated = self.logdir / f'flight.{last+1:06}.jsonl'
        os.replace(current, rotated)
        if self.runtime is not None:
            try:
                with closing(self.runtime.connect()) as db, db:
                    db.execute('UPDATE event_index SET file_path=? WHERE run_id=? AND file_path=?',
                               (rotated.name, self.run_id, current.name))
            except sqlite3.Error:
                pass
        segments.append(rotated)
        dropped = 0
        while len(segments) > self.max_segments:
            oldest = segments.pop(0)
            oldest.unlink()
            dropped += 1
            if self.runtime is not None:
                try:
                    with closing(self.runtime.connect()) as db, db:
                        db.execute('DELETE FROM event_index WHERE run_id=? AND file_path=?', (self.run_id, oldest.name))
                except sqlite3.Error:
                    pass
        manifest_path = self.logdir / 'flight_manifest.json'
        was_truncated = False
        if manifest_path.exists():
            try:
                was_truncated = bool(json.loads(manifest_path.read_text(encoding='utf-8')).get('truncated'))
            except (OSError, ValueError):
                pass
        if dropped:
            marker = self._envelope('recorder.truncated', 'WARNING', {'reason': 'retention_limit'})
            marker_size = len((json.dumps(marker, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8'))
            if marker_size + incoming <= self.max_bytes:
                self._write(marker, current)
        try:
            atomic_json(manifest_path,
                        {'schema_version': '1.0', 'current': current.name,
                         'segments': [path.name for path in segments], 'truncated': was_truncated or bool(dropped)})
        except OSError:
            pass

    def _envelope(self, name, severity, attributes, *, step_attempt_id=None, span_id=None, parent_span_id=None):
        from ..core.run_context import current
        run = current(self.runtime) if self.runtime is not None else current()
        if run is not None and run.run_id != self.run_id:
            run = None
        active_span = current_span()
        safe = {key: redact(value) for key, value in attributes.items() if key in ATTRIBUTE_KEYS}
        safe = {key: value[:256] if isinstance(value, str) else value for key, value in safe.items()}
        graph_node = active_span.graph_node if run and active_span else None
        return {'schema_version': '1.0', 'event_id': 'evt_' + uuid.uuid4().hex,
                'timestamp_utc': _utc(), 'elapsed_ms': int((time.monotonic()-self.started)*1000),
                'run_id': self.run_id,
                'step_attempt_id': step_attempt_id or (run.attempt_id if run else None),
                'span_id': span_id or (active_span.span_id if active_span else (run.span_id if run else None)),
                'parent_span_id': parent_span_id or (active_span.parent_span_id if active_span else (run.parent_span_id if run else None)),
                'process_id': os.getpid(), 'severity': severity, 'name': name,
                'event': name, 'attributes': safe,
                **({'graph_session_id': graph_node[0], 'graph_node_id': graph_node[1],
                    'graph_attempt': graph_node[2]} if graph_node else {})}

    def record(self, name, *, severity='INFO', attributes=None, step_attempt_id=None,
               span_id=None, parent_span_id=None):
        payload = self._envelope(name, severity, attributes or {}, step_attempt_id=step_attempt_id,
                                 span_id=span_id, parent_span_id=parent_span_id)
        self.append(payload)
        return payload

    def append_legacy(self, payload):
        safe = redact(payload)
        self.logdir.mkdir(parents=True, exist_ok=True)
        line = (json.dumps(safe, ensure_ascii=False) + '\n').encode('utf-8')
        if len(line) > self.max_bytes:
            raise FlowError('EVENT_TOO_LARGE', '生命週期事件超過本機紀錄大小上限')
        try:
            with _event_lock(self.logdir / 'events.lock'):
                current = self.logdir / 'events.jsonl'
                if current.exists() and current.stat().st_size + len(line) > self.max_bytes:
                    segments = sorted(self.logdir.glob('events.[0-9][0-9][0-9][0-9][0-9][0-9].jsonl'))
                    last = max((int(path.stem.split('.')[1]) for path in segments), default=0)
                    rotated = self.logdir / f'events.{last+1:06}.jsonl'
                    os.replace(current, rotated)
                    segments.append(rotated)
                    dropped = 0
                    while len(segments) > self.max_segments:
                        segments.pop(0).unlink()
                        dropped += 1
                    marker = b'{"event":"log_truncated","reason":"retention_limit"}\n'
                    if dropped and len(marker) + len(line) <= self.max_bytes:
                        with current.open('ab') as marker_file:
                            marker_file.write(marker)
                            sync_file(marker_file, current)
                    atomic_json(self.logdir / 'events_manifest.json',
                                {'current': current.name, 'segments': [path.name for path in segments],
                                 'truncated': bool(dropped)})
                with current.open('ab') as output:
                    output.write(line)
                    sync_file(output, current)
        except (OSError, Timeout) as exc:
            raise FlowError('EVENT_PERSIST_FAILED', '既有生命週期事件無法落盤') from exc
        return safe

    def append(self, payload):
        self.logdir.mkdir(parents=True, exist_ok=True)
        line_size = len(json.dumps(payload, ensure_ascii=False).encode('utf-8')) + 1
        if line_size > self.max_bytes:
            raise FlowError('EVENT_TOO_LARGE', '事件超過本機紀錄大小上限', name=payload.get('name'))
        try:
            with _event_lock(self.logdir / 'flight.lock'):
                self._rotate(line_size)
                self._write(payload, self.logdir / 'flight.jsonl')
                try:
                    manifest = self.logdir / 'flight_manifest.json'
                    if not manifest.exists():
                        atomic_json(manifest, {'schema_version': '1.0', 'current': 'flight.jsonl',
                                               'segments': [], 'truncated': False})
                    atomic_json(self.logdir / 'flight_checkpoint.json',
                                {'event_id': payload['event_id'], 'name': payload['name'],
                                 'timestamp_utc': payload['timestamp_utc']})
                except OSError:
                    pass
        except Timeout as exc:
            raise FlowError('EVENT_LOCK_TIMEOUT', '事件寫入鎖逾時，操作尚未開始', name=payload.get('name')) from exc
        except OSError as exc:
            raise FlowError('EVENT_PERSIST_FAILED', '關鍵事件無法在操作前落盤', name=payload.get('name')) from exc

    def read(self, *, cursor=None, limit=100):
        """Read persisted JSONL using a verified seek hint or an existing event ID."""
        if not self.logdir.exists():
            return self._read_unlocked(cursor=cursor, limit=limit)
        with _event_lock(self.logdir / 'flight.lock'):
            return self._read_unlocked(cursor=cursor, limit=limit)

    def _read_unlocked(self, *, cursor=None, limit=100):
        if limit < 1:
            raise ValueError('limit must be positive')
        paths = self._files()
        records = self._records(paths)
        event_id = cursor
        missing_cursor = False
        position = None
        if isinstance(cursor, dict):
            if (cursor.keys() != {'run_id', 'event_id', 'segment', 'offset'} or cursor['run_id'] != self.run_id
                    or not isinstance(cursor['event_id'], str) or not isinstance(cursor['segment'], str)
                    or type(cursor['offset']) is not int or cursor['offset'] < 0):
                raise FlowError('INVALID_CONFIGURATION', '事件游標不屬於目前 Run 或格式無效')
            event_id = cursor['event_id']
            position = self._verify_position(paths, cursor)
            if position is not None:
                index, offset = position
                records = self._records(paths[index:], offset=offset)
        if event_id is not None and position is None and not any(
            item.get('event_id') == event_id for item, _, _ in records
        ):
            missing_cursor = True
            records = self._records(paths)
        page = list(islice(records, limit + 1))
        records.close()
        selected = page[:limit]
        manifest = self.logdir / 'flight_manifest.json'
        try:
            rotated_away = bool(json.loads(manifest.read_text(encoding='utf-8')).get('truncated')) if manifest.exists() else False
        except (OSError, ValueError):
            rotated_away = False
        next_id = None if missing_cursor else event_id
        next_position = cursor if isinstance(cursor, dict) and not missing_cursor else None
        if selected:
            last, segment, offset = selected[-1]
            next_id = last.get('event_id')
            next_position = {'run_id': self.run_id, 'event_id': next_id, 'segment': segment, 'offset': offset}
        return {'events': [item for item, _, _ in selected], 'next_cursor': next_id,
                'next_position': next_position, 'has_more': len(page) > limit,
                'truncated': rotated_away or missing_cursor, 'reset_required': missing_cursor}

    @staticmethod
    def _decode_event(raw):
        try:
            item = json.loads(raw)
        except (ValueError, UnicodeError):
            return None
        return item if isinstance(item, dict) else None

    def _records(self, paths, *, offset=0):
        for index, path in enumerate(paths):
            with path.open('rb') as source:
                if index == 0 and offset:
                    source.seek(offset)
                while True:
                    start = source.tell()
                    raw = source.readline()
                    if not raw:
                        break
                    item = self._decode_event(raw)
                    if item is not None:
                        yield item, path.name, start

    def _verify_position(self, paths, cursor):
        for index, path in enumerate(paths):
            if path.name != cursor['segment'] or cursor['offset'] >= path.stat().st_size:
                continue
            with path.open('rb') as source:
                source.seek(cursor['offset'])
                item = self._decode_event(source.readline())
                if item is not None and item.get('event_id') == cursor['event_id'] and item.get('run_id') == self.run_id:
                    return index, source.tell()
        # Rotation can move a cursor to a new segment. Find the durable ID rather than skipping forward.
        return None

    def rebuild_index(self):
        if not self.logdir.exists():
            return 0
        with _event_lock(self.logdir / 'flight.lock'):
            return self._rebuild_index_unlocked()

    def _rebuild_index_unlocked(self):
        count = 0
        if self.runtime is None:
            return count
        for path in self._files():
            with path.open('rb') as source:
                while True:
                    offset = source.tell()
                    raw = source.readline()
                    if not raw:
                        break
                    try:
                        payload = json.loads(raw)
                    except (ValueError, UnicodeError):
                        continue
                    if payload.get('event_id') and payload.get('name') and payload.get('timestamp_utc'):
                        self._index(payload, path.name, offset)
                        count += 1
        return count
