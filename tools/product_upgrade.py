"""Inspect the exact data scope of a local RoutineKeel product upgrade."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import zipfile
from contextlib import ExitStack, closing, contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from queue import Empty, Queue
from threading import Thread
from uuid import uuid4

STATE_ROOTS = (
    Path("flow_base/share_states"), Path("share_states"), Path("workflow_studio/share_states"),
)
TARGET_STATE = STATE_ROOTS[0]
UPGRADE_STATE = TARGET_STATE / "product/upgrades"
ACTIVE_PRODUCT = TARGET_STATE / "product/active.json"
PENDING_UPGRADE = TARGET_STATE / "product/pending-upgrade.json"
DEFINITION_TARGETS = (TARGET_STATE / "state.sqlite3", TARGET_STATE / "workflow_sources")
SQLITE_FILES = {"state.sqlite3", "studio.sqlite3"}
TEMPORARY_STATE = {
    "base-creating", "base-environment", "bootstrap", "bootstrap.lock", "launcher", "locks",
    "packages", "plugins", "product", "python", "retired_envs", "studio-environment.json",
    "studio-bootstrap.lock", "retired-environments",
}
WORKFLOW_ID = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,127}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
ACTIVE_RUNS = {"created", "queued", "preparing", "running", "publishing", "cancelling"}
FINAL_QUEUE = {"succeeded", "failed", "cancelled", "interrupted"}
ACTIVE_WORK = {"preparing", "qualifying", "trial_queued", "trialing", "installing"}
COMPATIBILITY_READER_VERSION = 1
COMPATIBILITY_FIELDS = {
    "runtime_schema", "studio_schema", "contract_version", "workflow_package_format", "min_reader_version",
}


class UpgradeScopeMismatch(ValueError):
    def __init__(self, message, next_action):
        super().__init__(message)
        self.next_action = next_action


def digest(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def upgrade_receipt(plan, stage, status, *, input_sha256=None, parent=None):
    return {"schema_version": 1, "receipt_id": "receipt_" + uuid4().hex,
            "issuer": "product", "stage": stage, "status": status, "operation_key": plan["upgrade_id"],
            "input_sha256": input_sha256 or plan["scope_hash"], "created_at": datetime.now(UTC).isoformat(),
            "parent_receipt_ids": [parent["receipt_id"]] if parent else [],
            "upgrade_id": plan["upgrade_id"], "package_sha256": plan["product_sha256"]}


def safe_path(root, relative):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Upgrade path is outside its workspace: {relative}")
    current = root
    for part in path.parts:
        current /= part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise ValueError(f"Upgrade path contains a link: {relative}")
    return current


def workspace_root(path):
    root = Path(os.path.abspath(path.expanduser()))
    for directory in (root, *root.parents):
        if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
            raise ValueError(f"Upgrade workspace contains a link: {directory}")
    if not root.is_dir():
        raise ValueError(f"Upgrade workspace must be a local directory: {root}")
    return root


def sqlite_inventory(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError(f"SQLite integrity check failed: {path.name}")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )}
        fingerprint = hashlib.sha256(str(version).encode("ascii"))
        for line in db.iterdump():
            fingerprint.update(line.encode("utf-8") + b"\n")
        busy = []
        if "run_executions" in tables:
            busy.extend(row[0] for row in db.execute(
                "SELECT run_id, execution_status FROM run_executions"
            ) if row[1] in ACTIVE_RUNS)
        if "execution_queue" in tables:
            busy.extend(row[0] for row in db.execute(
                "SELECT execution_id, status FROM execution_queue"
            ) if row[1] not in FINAL_QUEUE)
        if "blueprint_completion_revisions" in tables:
            rows = db.execute(
                "SELECT r.work_id,r.body FROM blueprint_completion_revisions r "
                "WHERE r.revision=(SELECT MAX(v.revision) FROM blueprint_completion_revisions v "
                "WHERE v.work_id=r.work_id)"
            )
            busy.extend(key for key, body in rows if json.loads(body).get("status") in ACTIVE_WORK)
        return {"kind": "sqlite", "sha256": fingerprint.hexdigest(),
                "version": version, "busy": sorted(set(busy)), "bytes": path.stat().st_size}


def inspect_path(root, relative):
    path = safe_path(root, relative)
    if path.is_file():
        if path.name in SQLITE_FILES:
            return sqlite_inventory(path)
        with path.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        return {"kind": "file", "sha256": checksum, "bytes": path.stat().st_size}
    if path.is_dir():
        entries = [
            (child.name, inspect_path(root, child.relative_to(root)))
            for child in sorted(path.iterdir()) if not child.name.endswith(("-wal", "-shm"))
        ]
        return {"kind": "directory",
                "sha256": digest([(name, item["kind"], item["sha256"]) for name, item in entries]),
                "bytes": sum(item["bytes"] for _, item in entries)}
    if path.exists():
        raise ValueError(f"Unsupported upgrade item: {relative}")
    return None


def state_entries(source):
    for relative in STATE_ROOTS:
        root = safe_path(source, relative)
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if (entry.name in TEMPORARY_STATE
                    or entry.name.endswith(("-wal", "-shm", ".lock"))):
                continue
            old = entry.relative_to(source)
            if entry.name == "blueprint_drafts":
                yield old, TARGET_STATE / "workflow_sources"
            elif entry.name == "studio.sqlite3":
                yield old, TARGET_STATE / "workflow_studio" / entry.name
            elif entry.name == "workflow_studio" and entry.is_dir():
                for member in sorted(safe_path(source, old).iterdir()):
                    if not member.name.endswith(("-wal", "-shm", ".lock")):
                        yield member.relative_to(source), TARGET_STATE / "workflow_studio" / member.name
            else:
                yield old, TARGET_STATE / entry.name


def workspace_entries(source):
    for path in ("workflows", "shares", "fixtures"):
        if safe_path(source, Path(path)).exists():
            yield Path(path), Path(path)
    for path in (Path("flow_base/share_logs"), Path("share_logs"), Path("workflow_studio/share_logs")):
        if safe_path(source, path).is_dir():
            for item in sorted(safe_path(source, path).iterdir()):
                if item.name == "launcher" and safe_path(source, item.relative_to(source)).is_dir():
                    for launch_log in sorted(item.iterdir()):
                        yield launch_log.relative_to(source), Path("flow_base/share_logs/launcher") / launch_log.name
                else:
                    yield item.relative_to(source), Path("flow_base/share_logs") / item.name
    if not safe_path(source, Path("workflows")).is_dir():
        for folder in sorted(source.iterdir()):
            if (not folder.name.startswith(".") and not folder.is_symlink()
                    and (folder / "flow.json").is_file()):
                yield folder.relative_to(source), Path("workflows") / folder.name


def is_source_archive(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            return False
        for info in archive.infolist():
            name = PurePosixPath(info.filename)
            if (name.is_absolute() or ".." in name.parts or "\\" in info.filename or ":" in info.filename
                    or stat.S_ISLNK(info.external_attr >> 16)):
                return False
        return any(
            name.endswith(("/blueprint.json", "/workflow.definition.json"))
            or name in {"blueprint.json", "workflow.definition.json"} for name in names
        )


def recognized_archive(source, relative):
    if relative.suffix != ".zip":
        return False
    try:
        return is_source_archive(safe_path(source, relative))
    except (OSError, ValueError, zipfile.BadZipFile):
        return False


def archive_reference(path):
    with zipfile.ZipFile(path) as archive:
        for basename in ("blueprint.json", "flow.json"):
            for name in archive.namelist():
                if PurePosixPath(name).name != basename:
                    continue
                try:
                    document = json.loads(archive.read(name))
                    identity = document.get("workflow", {}) if basename == "blueprint.json" else document
                    workflow, version = identity.get("id"), identity.get("version")
                except (AttributeError, TypeError, ValueError):
                    continue
                if (isinstance(workflow, str) and WORKFLOW_ID.fullmatch(workflow)
                        and isinstance(version, str) and VERSION.fullmatch(version)):
                    return f"{workflow}@{version}"
    return None


def legacy_sources(source):
    root = safe_path(source, Path("blueprints"))
    if not root.exists():
        return [], [], []
    if not root.is_dir():
        return [], [], [root.name]
    mappings, archives, unknown = [], [], []
    for group in sorted(root.iterdir()):
        relative = group.relative_to(source)
        if recognized_archive(source, relative):
            archives.append(relative)
        elif group.name == "adapters" and safe_path(source, relative).is_dir():
            for member in sorted(group.iterdir()):
                origin = member.relative_to(source)
                if WORKFLOW_ID.fullmatch(member.name) and safe_path(source, origin).is_dir():
                    # Preserve development material without importing it as a workflow or installing wheels.
                    mappings.append((origin, TARGET_STATE / "legacy_adapter_sources" / member.name))
                else:
                    unknown.append(origin.as_posix())
        elif group.name == "binding-guides" and safe_path(source, relative).is_dir():
            for member in sorted(group.iterdir()):
                origin = member.relative_to(source)
                if member.suffix == ".json" and WORKFLOW_ID.fullmatch(member.stem):
                    guide = safe_path(source, origin)
                    try:
                        data = json.loads(guide.read_bytes())
                        if data.get("workflow") == member.stem and data.get("version") == 1:
                            mappings.append((origin, TARGET_STATE / "workflow_guides" / member.name))
                            continue
                    except (AttributeError, OSError, ValueError):
                        pass
                elif WORKFLOW_ID.fullmatch(member.name) and safe_path(source, origin).is_dir():
                    mappings.append((origin, TARGET_STATE / "workflow_guides" / member.name))
                    continue
                unknown.append(origin.as_posix())
        elif WORKFLOW_ID.fullmatch(group.name) and safe_path(source, relative).is_dir():
            for member in sorted(group.iterdir()):
                origin = member.relative_to(source)
                if member.suffix == ".lock" and safe_path(source, origin).stat().st_size == 0:
                    continue
                if recognized_archive(source, origin):
                    archives.append(origin)
                    continue
                unknown.append(origin.as_posix())
        else:
            unknown.append(relative.as_posix())
    return mappings, archives, unknown


def compatibility_fields(value):
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != COMPATIBILITY_FIELDS
            or any(type(value[name]) is not int or value[name] < 1
                   for name in COMPATIBILITY_FIELDS - {"contract_version"})
            or not isinstance(value["contract_version"], str) or len(value["contract_version"]) > 48
            or not VERSION.fullmatch(value["contract_version"])):
        raise ValueError("Invalid product compatibility declaration")
    return value


def source_compatibility(source):
    manifest = safe_path(source, "product/routinekeel-product.json")
    if not manifest.exists():
        manifest = safe_path(source, "routinekeel-product.json")
    if not manifest.exists():
        return None
    if not manifest.is_file():
        raise ValueError("Product manifest must be a regular file")
    with manifest.open("rb") as stream:
        raw = stream.read(512 * 1024 + 1)
    if len(raw) > 512 * 1024:
        raise ValueError("Product manifest exceeds its size limit")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError("Expected a product manifest object")
    return compatibility_fields(data.get("compatibility"))


def version_parts(value):
    return tuple(map(int, value.split(".")))


def compatibility_issues(source, target):
    issues = []
    for role, info in (("source", source), ("target", target)):
        if info is not None and info["min_reader_version"] > COMPATIBILITY_READER_VERSION:
            issues.append({"code": "UPGRADE_READER_TOO_OLD", "role": role, "field": "min_reader_version",
                           "observed": info["min_reader_version"], "supported": COMPATIBILITY_READER_VERSION,
                           "next_action": "upgrade with a newer RoutineKeel package"})
    if source is not None and target is not None:
        for field in sorted(COMPATIBILITY_FIELDS - {"min_reader_version"}):
            ordering = version_parts if field == "contract_version" else int
            if ordering(source[field]) > ordering(target[field]):
                issues.append({"code": "UPGRADE_COMPATIBILITY_MISMATCH", "role": "source", "field": field,
                               "observed": source[field], "supported": target[field],
                               "next_action": "upgrade with a same or newer RoutineKeel package"})
    return issues


def preview(target, source, bundle_digest, *, compatibility=None):
    source, target = workspace_root(source), workspace_root(target)
    if source != target and (source.is_relative_to(target) or target.is_relative_to(source)):
        raise ValueError("Use separate workspaces or upgrade the current workspace in place")
    supported, observed = compatibility_fields(compatibility), source_compatibility(source)
    issues = compatibility_issues(observed, supported)
    if issues:
        report = {"schema_version": 1, "source_workspace": str(source), "target_workspace": str(target),
                  "product_sha256": bundle_digest, "compatibility": {"source": observed, "target": supported},
                  "mappings": [], "definitions": [], "issues": issues}
        scope_hash = digest(report)
        return {"upgrade_id": "upgrade_" + scope_hash[:24], "scope_hash": scope_hash, "status": "blocked", **report}
    maps, archives, unknown = legacy_sources(source)
    issues.extend({"code": "UNRECOGNIZED_SOURCE", "source": name} for name in unknown)
    mappings = []
    seen = {}
    for old, new in sorted([*state_entries(source), *workspace_entries(source), *maps]):
        same = source == target and old == new
        if same and old.name not in SQLITE_FILES:
            continue
        before = inspect_path(source, old)
        current = before if same else inspect_path(target, new)
        if before is None:
            continue
        if supported is not None and old.name in SQLITE_FILES:
            field = "studio_schema" if old.name == "studio.sqlite3" else "runtime_schema"
            observations = ((before, old),) if same else ((before, old), (current, new))
            for state, relative in observations:
                if state and state["kind"] == "sqlite" and state["version"] > supported[field]:
                    issues.append({"code": "UPGRADE_COMPATIBILITY_MISMATCH", "field": field,
                                   "path": relative.as_posix(), "observed": state["version"],
                                   "supported": supported[field],
                                   "next_action": "upgrade with a same or newer RoutineKeel package"})
        if any(record and record.get("busy") for record in (before, current)):
            issues.append({"code": "WORKSPACE_BUSY", "source": old.as_posix(), "target": new.as_posix()})
        existing = seen.setdefault(new, before["sha256"])
        empty_target = current and current["kind"] == "directory" and current["sha256"] == digest([])
        if existing != before["sha256"] or (
            current and not empty_target and current["sha256"] != before["sha256"]
        ):
            issues.append({"code": "DATA_CONFLICT", "source": old.as_posix(), "target": new.as_posix()})
        mappings.append({
            "source": old.as_posix(), "target": new.as_posix(),
            "source_state": before, "target_state": current, "in_place": same,
        })
    definitions = []
    references = {}
    for path in archives:
        source_state = inspect_path(source, path)
        reference = archive_reference(safe_path(source, path))
        if reference is None:
            issues.append({"code": "UNRECOGNIZED_SOURCE", "source": path.as_posix()})
        elif references.setdefault(reference, source_state["sha256"]) != source_state["sha256"]:
            issues.append({"code": "VERSION_CONFLICT", "source": path.as_posix(), "reference": reference})
        definitions.append({"source": path.as_posix(), "reference": reference, **source_state})
    plan = {
        "schema_version": 1, "source_workspace": str(source), "target_workspace": str(target),
        "product_sha256": bundle_digest, "mappings": mappings, "definitions": definitions,
        "legacy_root": inspect_path(source, "blueprints"),
        "definition_targets": {path.as_posix(): inspect_path(target, path)
                               for path in DEFINITION_TARGETS} if definitions else {},
        "issues": issues,
    }
    if supported is not None or observed is not None:
        plan["compatibility"] = {"source": observed, "target": supported}
    while True:
        scope_hash = digest(plan)
        upgrade_id = "upgrade_" + scope_hash[:24]
        prior = read_optional(upgrade_directory(target, upgrade_id) / "journal.json")
        if not prior or prior["status"] != "rolled_back":
            return {"upgrade_id": upgrade_id, "scope_hash": scope_hash,
                    "status": "blocked" if issues else "preview", **plan}
        plan = {**plan, "after_rollback": upgrade_id}


def write_json(path, data):
    temporary = path.with_name(path.name + "." + uuid4().hex)
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def sqlite_backup(source, destination):
    uri = source.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as original, closing(sqlite3.connect(destination)) as copy:
        original.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError(f"Upgrade backup failed integrity check: {source.name}")


def copy_entry(source, relative, destination):
    path = safe_path(source, relative)
    if path.is_dir():
        destination.mkdir()
        for child in sorted(path.iterdir()):
            if not child.name.endswith(("-wal", "-shm")):
                copy_entry(source, child.relative_to(source), destination / child.name)
    elif path.name in SQLITE_FILES:
        sqlite_backup(path, destination)
    else:
        shutil.copy2(path, destination)


def state_matches(actual, expected):
    if actual is None or expected is None:
        return actual is expected
    return (actual["kind"], actual["sha256"]) == (expected["kind"], expected["sha256"])


def upgrade_directory(root, upgrade_id):
    if not re.fullmatch(r"upgrade_[a-f0-9]{24}", upgrade_id):
        raise ValueError("Invalid upgrade identifier")
    return safe_path(root, UPGRADE_STATE / upgrade_id)


def prepare_data(root, plan, *, import_definitions=None):
    """Copy and verify the staged workspace without changing currently used data."""
    if plan["status"] != "preview" or plan["issues"]:
        raise ValueError("Upgrade preview still has unresolved items")
    source = workspace_root(Path(plan["source_workspace"]))
    planned_bytes = sum(row["source_state"]["bytes"] for row in plan["mappings"])
    planned_bytes += sum(row["bytes"] for row in plan["definitions"])
    if planned_bytes > shutil.disk_usage(root).free:
        raise OSError("The product workspace has insufficient space for the verified upgrade copy")
    folder = upgrade_directory(root, plan["upgrade_id"])
    folder.mkdir(parents=True, exist_ok=True)
    journal = folder / "journal.json"
    if journal.is_file():
        saved = json.loads(journal.read_text(encoding="utf-8"))
        if saved["plan"] != plan:
            raise ValueError("Upgrade scope conflicts with its saved journal")
        if saved["status"] != "staging":
            return saved
    else:
        saved = {"status": "staging", "plan": plan,
                 "apply_intent": upgrade_receipt(plan, "product_upgrade.apply", "intent")}
        write_json(journal, saved)

    # A resumed, incomplete copy uses a separate shadow. Keep any previous
    # partial copy for diagnostics without touching current user data.
    shadow = folder / ("shadow-" + uuid4().hex[:12])
    shadow.mkdir()
    publications = {}
    retirements = {}
    for row in plan["mappings"]:
        origin, target = row["source"], row["target"]
        if not state_matches(inspect_path(source, origin), row["source_state"]):
            raise ValueError(f"Upgrade source changed after preview: {origin}")
        if target not in publications:
            destination = shadow / target
            destination.parent.mkdir(parents=True, exist_ok=True)
            copy_entry(source, origin, destination)
            if not state_matches(inspect_path(shadow, target), row["source_state"]):
                raise ValueError(f"Upgrade backup did not verify: {origin}")
            publications[target] = {"target": target, "before": row["target_state"]}
        if source == root and origin != target and not origin.startswith("blueprints/"):
            retirements[origin] = row["source_state"]

    definitions = []
    for row in plan["definitions"]:
        origin = row["source"]
        if not state_matches(inspect_path(source, origin), row):
            raise ValueError(f"Workflow definition changed after preview: {origin}")
        source_record = TARGET_STATE / "workflow_sources" / row["sha256"] / "source.zip"
        staged_source = safe_path(shadow, source_record)
        active_source = safe_path(root, source_record)
        known = staged_source if staged_source.is_file() else active_source
        known_state = inspect_path(known.parent, known.name)
        if known_state and known_state["sha256"] == row["sha256"]:
            definitions.append({"source": origin, "source_sha256": row["sha256"], "status": "retained"})
        else:
            if import_definitions is None:
                raise ValueError(f"Workflow definition needs validation through the product: {origin}")
            for target, before in plan["definition_targets"].items():
                if target not in publications:
                    if not state_matches(inspect_path(root, target), before):
                        raise ValueError(f"Product data changed after preview: {target}")
                    if before is not None:
                        (shadow / target).parent.mkdir(parents=True, exist_ok=True)
                        copy_entry(root, target, shadow / target)
                    publications[target] = {"target": target, "before": before}
            incoming = shadow / "legacy-imports" / (row["sha256"] + ".zip")
            incoming.parent.mkdir(exist_ok=True)
            if not incoming.exists():
                copy_entry(source, origin, incoming)
            definitions.append(import_definitions(shadow, incoming, row))
    if source == root and safe_path(source, "blueprints").is_dir():
        retirements["blueprints"] = plan["legacy_root"]
    completed = {
        **saved, "status": "staged", "shadow": shadow.name,
        "publications": [{**entry, "after": inspect_path(shadow, name)}
                         for name, entry in sorted(publications.items())],
        "retirements": dict(sorted(retirements.items())), "definitions": definitions,
    }
    write_json(journal, completed)
    return completed


def move(source, target):
    if target.exists() or target.is_symlink():
        raise ValueError(f"Upgrade cannot overwrite: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(source, target)


def move_database_sidecars(root, path, saved):
    if path.name not in SQLITE_FILES:
        return
    for suffix in ("-wal", "-shm"):
        current = safe_path(root, path.with_name(path.name + suffix).relative_to(root))
        backup = safe_path(root, saved.with_name(saved.name + suffix).relative_to(root))
        if current.exists():
            move(current, backup)


def publish_data(root, record):
    folder = upgrade_directory(root, record["plan"]["upgrade_id"])
    journal = folder / "journal.json"
    if record["status"] in {"data_ready", "applied"}:
        return record
    if record["status"] not in {"staged", "publishing"}:
        raise ValueError("Upgrade data is not staged")
    record = {**record, "status": "publishing"}
    write_json(journal, record)
    for action in record["publications"]:
        name = action["target"]
        target = safe_path(root, name)
        previous = safe_path(root, folder.relative_to(root) / "before" / name)
        staged = safe_path(root, folder.relative_to(root) / record["shadow"] / name)
        if staged.exists():
            if target.exists():
                if not state_matches(inspect_path(root, name), action["before"]):
                    raise ValueError(f"Product data changed during upgrade: {name}")
                move_database_sidecars(root, target, previous)
                move(target, previous)
            elif action["before"] is not None and not previous.exists():
                raise ValueError(f"Original product data is missing: {name}")
            move(staged, target)
        if not state_matches(inspect_path(root, name), action["after"]):
            raise ValueError(f"Published product data did not verify: {name}")
    for name, expected in record["retirements"].items():
        origin = safe_path(root, name)
        retired = safe_path(root, folder.relative_to(root) / "retired" / name)
        if origin.exists():
            if not state_matches(inspect_path(root, name), expected):
                raise ValueError(f"Legacy data changed during upgrade: {name}")
            move_database_sidecars(root, origin, retired)
            move(origin, retired)
        elif not retired.exists():
            raise ValueError(f"Archived upgrade source is missing: {name}")
    record = {**record, "status": "data_ready"}
    write_json(journal, record)
    return record


def rollback_data(root, record):
    folder = upgrade_directory(root, record["plan"]["upgrade_id"])
    journal = folder / "journal.json"
    if record["status"] == "rolled_back":
        return record
    if record["status"] in {"staging", "staged"}:
        record = {**record, "status": "rolled_back"}
        write_json(journal, record)
        return record
    if record["status"] not in {"publishing", "data_ready", "applied", "rolling_back"}:
        raise ValueError("No published upgrade data to roll back")
    record = {**record, "status": "rolling_back"}
    write_json(journal, record)
    for name in reversed(record["retirements"]):
        origin = safe_path(root, name)
        retired = safe_path(root, folder.relative_to(root) / "retired" / name)
        if retired.exists():
            move(retired, origin)
        move_database_sidecars(root, retired, origin)
    for action in reversed(record["publications"]):
        name = action["target"]
        target = safe_path(root, name)
        previous = safe_path(root, folder.relative_to(root) / "before" / name)
        staged = safe_path(root, folder.relative_to(root) / record["shadow"] / name)
        retained = safe_path(root, folder.relative_to(root) / "after" / name)
        if target.exists() and (previous.exists() or (action["before"] is None and not staged.exists())):
            move_database_sidecars(root, target, retained)
            move(target, retained)
        if previous.exists():
            move(previous, target)
        move_database_sidecars(root, previous, target)
        if not state_matches(inspect_path(root, name), action["before"]):
            raise ValueError(f"Restored product data did not verify: {name}")
    record = {**record, "status": "rolled_back"}
    write_json(journal, record)
    return record


def import_definition(python, shadow, archive, row):
    (shadow / "workflows").mkdir(exist_ok=True)
    payload = archive.with_suffix(".json")
    write_json(payload, {
        "archive": str(archive), "archive_sha256": row["sha256"],
        "request_id": "product-upgrade:" + row["sha256"], "intent": "build",
    })
    command = [str(python), "-I", "-X", "utf8", "-m", "flow_base", "--workspace", str(shadow),
               "workflow-design"]
    result = subprocess.run(
        [*command, "import_workflow", "--payload", str(payload)],
        capture_output=True, encoding="utf-8", check=False, timeout=120,
    )
    if result.returncode:
        raise ValueError(f"Workflow definition failed validation: {row['source']}. {result.stdout}")
    imported = json.loads(result.stdout)["result"]
    with_status = subprocess.run(
        [*command, "status", "--work-id", imported["work_id"]],
        capture_output=True, encoding="utf-8", check=True, timeout=120,
    )
    checked = json.loads(with_status.stdout)["result"]
    if checked["revision"] != imported["revision"]:
        raise ValueError(f"Imported workflow could not be reopened: {row['source']}")
    return {"source": row["source"], "source_sha256": row["sha256"], "status": "imported",
            "work_id": checked["work_id"]}


def verify_workspace(python, root):
    # The public CLI stays blocked until the upgrade receipt is committed.
    check = (
        "import json, sys; from flow_base.core.service import WorkflowService; "
        "print(json.dumps({'workflow_count': len(WorkflowService(sys.argv[1]).list_workflows())}))"
    )
    response = subprocess.run(
        [str(python), "-I", "-X", "utf8", "-c", check, str(root)],
        capture_output=True, encoding="utf-8", check=False, timeout=120,
    )
    if response.returncode:
        raise ValueError(f"Product could not read the upgraded workflow catalog: {response.stderr}")
    return json.loads(response.stdout)


def read_optional(path):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


@contextmanager
def workspace_locks(root):
    from filelock import FileLock

    with ExitStack() as stack:
        for relative in STATE_ROOTS:
            home = safe_path(root, relative)
            if not home.is_dir():
                continue
            stack.enter_context(FileLock(safe_path(root, relative / "workflow-packages.lock"), timeout=0))
            locks = safe_path(root, relative / "locks")
            locks.mkdir(exist_ok=True)
            for key in ("execution-queue-worker", "workflow-design-management"):
                name = digest(key) + ".lock"
                stack.enter_context(FileLock(safe_path(root, relative / "locks" / name), timeout=0))
        yield


def hold_workspace_locks(root):
    with workspace_locks(workspace_root(root)):
        print("locked", flush=True)
        sys.stdin.read()


@contextmanager
def workspace_lock(python, root):
    # The prepared product interpreter supplies the same FileLock as Runtime.
    with subprocess.Popen(
        [str(python), "-I", "-X", "utf8", str(Path(__file__)), "--hold-locks", str(root)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
    ) as process:
        signals = Queue(maxsize=1)
        reader = Thread(target=lambda: signals.put(process.stdout.readline().strip()), daemon=True)
        reader.start()
        try:
            try:
                signal = signals.get(timeout=120)
            except Empty as exc:
                raise RuntimeError("Timed out acquiring workspace maintenance locks") from exc
            if signal != "locked":
                raise RuntimeError("Workspace maintenance locks are busy or unavailable")
            yield
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            reader.join(timeout=5)


def ready_python(root, environment):
    generation = environment["ready"]["generation"]
    if not isinstance(generation, str) or not re.fullmatch(r"[0-9a-f]{16}", generation):
        raise ValueError("Invalid prepared product generation")
    virtual = safe_path(root, ACTIVE_PRODUCT.parent / "venvs" / generation / ".venv")
    python = virtual / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    safe_path(root, python.parent.relative_to(root))
    if str(python) != environment["python"] or not python.is_file():
        raise ValueError("The prepared product environment is missing")
    return python


def apply_upgrade(root, source, bundle_digest, scope_hash, prepare_product, *, compatibility=None):
    if not re.fullmatch(r"[a-f0-9]{64}", scope_hash):
        raise UpgradeScopeMismatch("Apply requires the scope hash from the upgrade preview", "upgrade preview")
    upgrade_id = "upgrade_" + scope_hash[:24]
    folder = upgrade_directory(root, upgrade_id)
    journal = folder / "journal.json"
    pending = safe_path(root, PENDING_UPGRADE)
    pending_record = read_optional(pending)
    if pending_record and pending_record.get("upgrade_id") != upgrade_id:
        raise ValueError("Another upgrade is pending")
    if pending_record and pending_record.get("operation") == "rollback":
        raise ValueError("Resume the approved rollback before applying an upgrade")
    record = read_optional(journal)
    if compatibility_issues(source_compatibility(workspace_root(source)), compatibility_fields(compatibility)):
        raise UpgradeScopeMismatch("Incompatible product metadata; review the upgrade preview", "upgrade preview")
    plan = record["plan"] if record else preview(root, source, bundle_digest, compatibility=compatibility)
    if (plan["scope_hash"] != scope_hash or plan["product_sha256"] != bundle_digest
            or plan["source_workspace"] != str(workspace_root(source))):
        raise UpgradeScopeMismatch("Upgrade scope changed; prepare a new preview", "upgrade preview")
    if plan["issues"]:
        raise ValueError("Resolve the issues from the upgrade preview before applying")
    if record and record["status"] == "applied":
        pending.unlink(missing_ok=True)
        return record
    if record and record["status"] in {"rolling_back", "rolled_back"}:
        raise ValueError("A rolled back upgrade requires a new preview")
    folder.mkdir(parents=True, exist_ok=True)
    if record is None:
        write_json(journal, {"status": "staging", "plan": plan,
                             "apply_intent": upgrade_receipt(plan, "product_upgrade.apply", "intent")})
    write_json(pending, {"upgrade_id": upgrade_id, "operation": "apply"})
    environment_path = folder / "environment.json"
    environment = read_optional(environment_path)
    if environment is None:
        before = read_optional(safe_path(root, ACTIVE_PRODUCT))
        python, ready = prepare_product()
        environment = {"before": before, "ready": ready, "python": str(python)}
        write_json(environment_path, environment)
    python = ready_python(root, environment)
    with workspace_lock(python, root):
        if (read_optional(journal)["status"] == "staging"
                and preview(root, source, bundle_digest, compatibility=compatibility) != plan):
            raise ValueError("Workspace data changed before applying the upgrade")
        staged = prepare_data(root, plan, import_definitions=lambda shadow, archive, row:
                              import_definition(python, shadow, archive, row))
        published = publish_data(root, staged)
        verification = verify_workspace(python, root)
        active = safe_path(root, ACTIVE_PRODUCT)
        if read_optional(active) != environment["ready"]:
            write_json(active, environment["ready"])
        applied = {
            **published, "status": "applied", "environment": environment["ready"],
            "verification": verification,
            "applied_receipt": upgrade_receipt(plan, "product_upgrade.apply", "committed",
                                               parent=published.get("apply_intent")),
        }
        write_json(journal, applied)
        pending.unlink(missing_ok=True)
        return applied


def upgrade_status(root, upgrade_id):
    folder = upgrade_directory(root, upgrade_id)
    record = read_optional(safe_path(root, folder.relative_to(root) / "journal.json"))
    if record is None:
        raise ValueError("Upgrade journal does not exist")
    if record["status"] in {"staging", "staged", "publishing", "data_ready", "applied"}:
        publications = record.get("publications", [])
        current = {row["target"]: inspect_path(root, row["target"]) for row in publications}
        changes = [row["target"] for row in publications
                   if not state_matches(current[row["target"]], row["after"])]
        scope = digest([upgrade_id, current, record["status"]])
        busy = [item for entry in current.values() if entry for item in entry.get("busy", [])]
        return {**record, "changed_since_upgrade": changes, "rollback_scope_hash": scope,
                "rollback_blockers": busy}
    return record


def rollback_upgrade(root, upgrade_id, scope_hash):
    folder = upgrade_directory(root, upgrade_id)
    journal = folder / "journal.json"
    pending = safe_path(root, PENDING_UPGRADE)
    pending_record = read_optional(pending)
    if pending_record and pending_record.get("upgrade_id") != upgrade_id:
        raise ValueError("Another upgrade is pending")
    record = read_optional(journal)
    environment = read_optional(folder / "environment.json") or {}
    if record is None:
        raise ValueError("Upgrade journal does not exist")
    locks = workspace_lock(ready_python(root, environment), root) if environment else nullcontext()
    with locks:
        current = upgrade_status(root, upgrade_id)
        approved = current.get("approved_rollback_scope") or current.get("rollback_scope_hash")
        if not approved or scope_hash != approved:
            raise UpgradeScopeMismatch("Review current upgrade status and confirm the rollback scope", "upgrade status")
        if current.get("rollback_blockers"):
            raise ValueError("Stop the active workspace runs before rolling back")
        if record.get("rollback_receipt") and record["status"] == "rolled_back":
            pending.unlink(missing_ok=True)
            return record
        write_json(pending, {"upgrade_id": upgrade_id, "operation": "rollback"})
        record = {**record, "approved_rollback_scope": approved}
        if "rollback_intent" not in record:
            record["rollback_intent"] = upgrade_receipt(
                record["plan"], "product_upgrade.rollback", "intent", input_sha256=approved,
                parent=record.get("applied_receipt") or record.get("apply_intent"),
            )
        write_json(journal, record)
        result = rollback_data(root, record)
        active = safe_path(root, ACTIVE_PRODUCT)
        if environment.get("before") is not None:
            if read_optional(active) != environment["before"]:
                write_json(active, environment["before"])
        elif environment and active.exists():
            move(active, folder / "after-product.json")
        result = {**result, "rollback_receipt": upgrade_receipt(
            record["plan"], "product_upgrade.rollback", "committed", input_sha256=approved,
            parent=record["rollback_intent"],
        )}
        write_json(journal, result)
        pending.unlink(missing_ok=True)
        return result


def dispatch(root, bundle_digest, arguments, *, prepare_product=None, mutation_lock=None, compatibility=None):
    parser = argparse.ArgumentParser(prog="RoutineKeel upgrade")
    commands = parser.add_subparsers(dest="operation", required=True)
    inspect = commands.add_parser("preview")
    inspect.add_argument("--source", type=Path, default=root)
    apply = commands.add_parser("apply")
    apply.add_argument("--source", type=Path, default=root)
    apply.add_argument("--scope-hash", required=True)
    status = commands.add_parser("status")
    status.add_argument("--upgrade-id", required=True)
    rollback = commands.add_parser("rollback")
    rollback.add_argument("--upgrade-id", required=True)
    rollback.add_argument("--scope-hash", required=True)
    args = parser.parse_args(arguments)
    if args.operation == "preview":
        return preview(root, args.source, bundle_digest, compatibility=compatibility)
    if args.operation == "status":
        return upgrade_status(root, args.upgrade_id)
    if prepare_product is None or mutation_lock is None:
        raise ValueError("Use the product launcher to apply or roll back an upgrade")
    with mutation_lock():
        if args.operation == "apply":
            return apply_upgrade(root, args.source, bundle_digest, args.scope_hash, prepare_product,
                                 compatibility=compatibility)
        return rollback_upgrade(root, args.upgrade_id, args.scope_hash)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--hold-locks":
        raise SystemExit("Use the product launcher for workspace upgrades")
    hold_workspace_locks(Path(sys.argv[2]))
