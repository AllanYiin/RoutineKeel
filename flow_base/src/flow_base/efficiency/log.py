"""Bounded, read-only projection of retained Run logs."""

import json

_SEGMENTS = 8
_SEGMENT_BYTES = 1_000_000


def retained_events(folder, stem, run_id, names):
    segments = sorted(folder.glob(f"{stem}.[0-9][0-9][0-9][0-9][0-9][0-9].jsonl"))
    current = folder / f"{stem}.jsonl"
    manifest = folder / f"{stem}_manifest.json"
    before, bad_manifest = _read_file(manifest, 65_536, optional=True)
    partial = bad_manifest or len(segments) > _SEGMENTS
    if before:
        try:
            partial |= json.loads(before).get("truncated") is True
        except (AttributeError, ValueError):
            partial = True
    retained, ids = [], set()
    for path in (*segments[-_SEGMENTS:], current):
        body, unreadable = _read_file(path, _SEGMENT_BYTES, optional=path == current)
        partial |= unreadable
        for line in body.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                partial = True
                continue
            if not isinstance(event, dict):
                partial = True
                continue
            name = event.get("event")
            if not isinstance(name, str):
                partial = True
                continue
            if name in ("log_truncated", "recorder.truncated"):
                partial = True
            if name not in names or event.get("run_id") != run_id:
                continue
            event_id = event.get("event_id")
            if isinstance(event_id, str):
                if event_id in ids:
                    continue
                ids.add(event_id)
            retained.append(event)
    after, bad_manifest = _read_file(manifest, 65_536, optional=True)
    return retained, partial or bad_manifest or before != after


def _read_file(path, limit, *, optional):
    try:
        if path.resolve().parent != path.parent:
            return b"", True
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        return (data, False) if len(data) <= limit else (b"", True)
    except FileNotFoundError:
        return b"", not optional
    except (OSError, RuntimeError):
        return b"", True
