"""Locate persisted workflow sources and read bounded package declarations."""

import hashlib
import io
import json
import os
import re
import stat
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from .outputs import reject_links
from .package_updates import MAX_ZIP, _members
from .runtime import FlowError
from .workspace import Manifest

WORKFLOW_SOURCES = "workflow_sources"
LEGACY_DRAFT_SOURCES = "blueprint_drafts"
PREFLIGHT_NAME = "workflow.preflight.json"
METADATA_LIMIT = 512 * 1024


def directory(home, source_hash):
    if not isinstance(source_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", source_hash):
        raise FlowError("INVALID_CONFIGURATION", "工作流版本來源指紋無效。")
    folder = home / WORKFLOW_SOURCES / source_hash
    reject_links(folder)
    if not folder.exists():
        legacy = home / LEGACY_DRAFT_SOURCES / source_hash
        if legacy.exists() or legacy.is_symlink():
            reject_links(legacy)
            return legacy
    return folder


def package_metadata(path):
    """Hash the selected ZIP and open only its named, inert metadata members."""
    checked_package_path(path)
    try:
        # Check the opened file rather than relying only on metadata from the path.
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError("Expected a regular file")
        with path.open("rb") as stream:
            initial = os.fstat(stream.fileno())
            if not stat.S_ISREG(initial.st_mode) or not 0 < initial.st_size <= MAX_ZIP:
                raise ValueError("File size outside package limit")
            with ZipFile(stream) as archive:
                files, folders = {}, set()
                for info, parts in _members(archive, limit=MAX_ZIP, count=2048):
                    if info.is_dir() and parts == ["workflows"]:
                        continue
                    prefix = 2 if parts[0] == "workflows" else 1
                    if prefix == 2 and (len(parts) < 2 or not parts[1].startswith("FLOW_")):
                        raise ValueError("Invalid workflow root")
                    folders.add(tuple(parts[:prefix]))
                    if not info.is_dir():
                        name = "/".join(parts[prefix:])
                        if not name:
                            raise ValueError("File missing its workflow directory")
                        files[name] = info
                if len(folders) != 1:
                    raise ValueError("Expected one workflow directory")
                graph = "blueprint.json" in files
                name = "blueprint.json" if graph else "flow.json"
                package = _metadata(archive, files[name])
                declarations = _metadata(archive, files[PREFLIGHT_NAME]) if PREFLIGHT_NAME in files else None
                if graph:
                    identity, format_version = package["workflow"], package.get("blueprint_schema_version", 2)
                else:
                    identity, format_version = package, package.get("schema_version", 1)
                wheel = package.get("package")
                if wheel is not None:
                    if graph or not isinstance(wheel, str) or wheel not in files:
                        raise ValueError("Declared wheel missing")
                    _wheel_metadata(archive, files[wheel], Manifest.model_validate(package))
                elif not graph:
                    from .blueprints.source import REQUIRED

                    if not set(REQUIRED).issubset(files):
                        raise ValueError("Blueprint declarations missing")
                workflow_id, version = identity.get("id"), identity.get("version")
                if (workflow_id is not None and (not isinstance(workflow_id, str)
                        or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,127}", workflow_id))
                        or not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
                        or type(format_version) is not int or format_version < 1):
                    raise ValueError("Invalid workflow identity or format version")
                if not graph and package.get("runtime_api", "0.2") != "0.2":
                    raise ValueError("Unsupported runtime API")
            stream.seek(0)
            checksum = hashlib.sha256()
            remaining = initial.st_size
            while remaining:
                block = stream.read(min(remaining, 1024 * 1024))
                if not block:
                    raise ValueError("Package changed while reading")
                checksum.update(block)
                remaining -= len(block)
            current = path.stat()
            if not os.path.samestat(initial, current) or (initial.st_size, initial.st_mtime_ns) != (
                current.st_size, current.st_mtime_ns,
            ):
                raise ValueError("Package changed while reading")
        return {"sha256": checksum.hexdigest(), "workflow_id": workflow_id, "version": version,
                "format": "graph_blueprint" if graph else "workflow" if wheel else "linear_blueprint",
                "format_version": format_version}, declarations
    except (AttributeError, OSError, KeyError, ValueError, BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise FlowError("WORKFLOW_UPDATE_INVALID", "無法在大小限制內讀取工作流套件的宣告，請重新選取附件。") from exc


def checked_package_path(value):
    path = Path(os.path.abspath(value))
    if path.anchor.startswith(("//", "\\\\")):
        raise FlowError("PERMISSION_DENIED", "預檢需要本機套件檔案。")
    try:
        reject_links(path)
    except (FlowError, OSError) as exc:
        raise FlowError("PERMISSION_DENIED", "預檢附件須位於允許的實際路徑，且不能包含連結。") from exc
    return path


def _metadata(archive, member):
    if member.file_size > METADATA_LIMIT or member.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
        raise ValueError("Metadata exceeds limit")
    with archive.open(member) as stream:
        raw = stream.read(METADATA_LIMIT + 1)
    value = json.loads(raw.decode("utf-8-sig"))
    if len(raw) > METADATA_LIMIT or not isinstance(value, dict):
        raise ValueError("Expected bounded JSON metadata")
    return value


def _wheel_metadata(archive, member, manifest):
    limit = 32 * 1024**2
    if member.file_size > limit or member.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
        raise ValueError("Workflow wheel exceeds its size or compression limit")
    with archive.open(member) as file:
        data = file.read(limit + 1)
    if len(data) > limit or hashlib.sha256(data).hexdigest() != manifest.sha256:
        raise ValueError("Workflow wheel checksum mismatch")
    with ZipFile(io.BytesIO(data)) as wheel:
        module = manifest.python_module
        names = set()
        for info, parts in _members(wheel, limit=limit, count=3000):
            owner = parts[0]
            if owner != module and not (owner.startswith(module + "-") and owner.endswith(".dist-info")):
                raise ValueError("Unexpected workflow wheel namespace")
            if not info.is_dir():
                names.add(info.filename)
        if module + "/adapter.py" not in names:
            raise ValueError("Workflow wheel is missing its Adapter")
