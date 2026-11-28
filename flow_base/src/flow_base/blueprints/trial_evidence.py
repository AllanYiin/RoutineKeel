"""Durable storage for a bounded set of independently verified trial artifacts."""

import hashlib
import io
import zipfile
from pathlib import Path

from ..outputs import reject_links
from ..package_updates import MAX_ZIP, _members
from ..runtime import atomic_bytes
from .source import require

EVIDENCE_ARCHIVE = "trial-evidence.zip"
EVIDENCE_MEMBER_LIMIT = 3000


def _members_for_evidence(archive):
    for info, parts in _members(archive, limit=MAX_ZIP, count=EVIDENCE_MEMBER_LIMIT):
        require(not info.is_dir() and len(parts) >= 2 and parts[0].startswith("case-"),
                "試做證據包含無效的案例檔案。")
        yield info, parts


def _materialize(archive, view, *, repair=False):
    # Validate all members and paths before creating any local inspection files.
    files = [(info, view.joinpath(*parts)) for info, parts in _members_for_evidence(archive)]
    for _, target in files:
        reject_links(target)
    for info, target in files:
        raw = archive.read(info)
        if repair:
            if target.is_file() and target.read_bytes() == raw:
                continue
            atomic_bytes(target, raw)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)


def retain_trial_evidence(source, destination, *, repeat=False):
    """Commit the evidence once and materialize the normal per-case inspection paths."""
    source, destination = Path(source), Path(destination)
    reject_links(source)
    reject_links(destination)
    view = destination / "trials"
    reject_links(view)
    require(repeat or not view.exists(), "同一建置的試做證據目錄已存在。")
    files = []
    total = 0
    for item in sorted(source.rglob("*")):
        reject_links(item)
        if item.is_file():
            total += item.stat().st_size
            files.append(item)
            if total > MAX_ZIP or len(files) > EVIDENCE_MEMBER_LIMIT:
                return None  # The existing large-evidence path accepts these artifact sets.
    require(files, "候選試做缺少驗收檔案。")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for item in files:
            archive.write(item, item.relative_to(source).as_posix())
    raw = buffer.getvalue()
    if len(raw) > MAX_ZIP:
        return None
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for _, parts in _members_for_evidence(archive):
            reject_links(view.joinpath(*parts))
        atomic_bytes(destination / EVIDENCE_ARCHIVE, raw)
        _materialize(archive, view)
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def verify_trial_evidence(destination, receipt, *, repair=False):
    """Verify retained evidence and repair its inspection view during authorized writes."""
    destination = Path(destination)
    evidence = destination / EVIDENCE_ARCHIVE
    reject_links(evidence)
    require(evidence.is_file() and evidence.stat().st_size == receipt["bytes"] <= MAX_ZIP,
            "試做證據封裝遺失或大小不符。")
    with evidence.open("rb") as stream:
        raw = stream.read(MAX_ZIP + 1)
    require(len(raw) == receipt["bytes"] and hashlib.sha256(raw).hexdigest() == receipt["sha256"],
            "試做證據封裝的指紋不符。")
    if repair:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            _materialize(archive, destination / "trials", repair=True)
