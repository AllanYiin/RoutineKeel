"""Persistence helpers for the isolated ASR worker."""

import hashlib
import json
import re
import time
from contextlib import contextmanager, suppress


def observe_progress(write, measurements):
    def observed(path, payload):
        started = time.monotonic_ns()
        write(path, payload)
        measurements["progress_writes"] += 1
        measurements["progress_ms"] += (time.monotonic_ns() - started) / 1_000_000
        if "progress_bytes" in measurements:
            try:
                measurements["progress_bytes"] += path.stat().st_size
            except OSError:
                del measurements["progress_bytes"]

    return observed


def checkpoint_workers(worker_path):
    """Use the previous producer's signature for a reviewed compatible worker."""
    source = worker_path.read_bytes()
    exact = hashlib.sha256(source).hexdigest()
    normalized = hashlib.sha256(source.replace(b"\r\n", b"\n")).hexdigest()
    try:
        catalog = json.loads(worker_path.with_name("recovery_compat.json").read_text(encoding="utf-8"))
        policy = catalog["resume"]
        aliases = policy["accepted_workers"]
        preferred = policy["signature_worker"]
        if (catalog["schema_version"] == 1 and policy["worker_sha256_lf"] == normalized
                and isinstance(aliases, list) and len(aliases) <= 8
                and preferred in aliases and all(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)
                                                 for value in aliases)):
            return tuple(dict.fromkeys((preferred, *aliases, exact)))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return (exact,)


@contextmanager
def legacy_progress(write, path):
    """Publish legacy-shaped snapshots with linear aggregate serialization."""
    latest = None
    published = 0

    def snapshot(payload):
        nonlocal published
        write(path, payload)
        published = len(payload["regions"])

    def update(regions, total):
        nonlocal latest
        completed = len(regions)
        latest = {"regions": regions, "total": total}
        if completed == total or (completed & (completed - 1)) == 0:
            snapshot(latest)

    try:
        yield update
    except BaseException:
        if latest is not None and len(latest["regions"]) != published:
            with suppress(OSError):
                snapshot(latest)
        raise
