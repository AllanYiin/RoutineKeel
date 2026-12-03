"""Local catalog discovery and operator-controlled workflow tool exposure."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import re
import stat
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from ..outputs import reject_links
from ..package_updates import ensure_no_pending, package_lock, update_root
from ..runtime import FlowError, read_json, sha256
from ..workspace import Manifest
from .contracts import TOOL_REFERENCE, canonical_json, compile_installed, fingerprint

_SHA256 = re.compile(r"[a-f0-9]{64}")


def check_exposure(db, authority):
    """Use the caller's transaction to order current authority and dispatch."""
    row = db.execute(
        """SELECT state, record_version, contract_sha256 FROM workflow_tool_exposure
                       WHERE tool_ref = ?""",
        (authority["tool_ref"],),
    ).fetchone()
    if row is None or tuple(row) != (
        "enabled",
        authority["record_version"],
        authority["contract_sha256"],
    ):
        raise FlowError(
            "TOOL_AUTHORIZATION_REVOKED", "此工作流工具的執行授權已變更，請重新檢查。"
        )


def _read_catalog(db):
    if db.execute("PRAGMA user_version").fetchone()[0] < 11:
        return 0, b"", []
    catalog = db.execute(
        "SELECT revision, cursor_key FROM workflow_tool_catalog WHERE singleton = 1"
    ).fetchone()
    if catalog is None:
        raise FlowError("SCHEMA_MISMATCH", "工作流工具清冊缺少版本紀錄。")
    rows = db.execute(
        "SELECT * FROM workflow_tool_exposure ORDER BY workflow_id, tool_ref"
    )
    return catalog["revision"], catalog["cursor_key"], list(rows)


def _decode_contract(row):
    try:
        loaded = json.loads(row["contract_json"])
        stored_hash = loaded.pop("contract_sha256")
        if (stored_hash, loaded["tool_ref"], fingerprint(loaded)) != (
            row["contract_sha256"],
            row["tool_ref"],
            row["contract_sha256"],
        ):
            raise ValueError("contract hash")
        return {**loaded, "contract_sha256": stored_hash}
    except (KeyError, ValueError, TypeError, AttributeError) as error:
        raise FlowError(
            "TOOL_CONTRACT_STALE", "工作流工具契約無法查證。請重新檢查已安裝版本。"
        ) from error


def _plain_stat(path, expected_type):
    info = path.stat(follow_symlinks=False)
    if (
        expected_type(info.st_mode)
        and not getattr(info, "st_file_attributes", 0)
        & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        return info
    return None


def _current_folder(workspace, row):
    name = row["folder_name"]
    if not name or Path(name).name != name or name in {".", ".."}:
        return None
    folder = workspace.workflows_root / name
    try:
        manifest_file = folder / "flow.json"
        if _plain_stat(folder, stat.S_ISDIR) is None:
            return None
        manifest_stat = _plain_stat(manifest_file, stat.S_ISREG)
        if manifest_stat is None or manifest_stat.st_size > 128 * 1024:
            return None
        manifest = Manifest.model_validate(read_json(manifest_file))
        if (
            manifest.id,
            manifest.version,
            fingerprint(manifest.model_dump(mode="json")),
        ) != (row["workflow_id"], row["workflow_version"], row["manifest_sha256"]):
            return None
        wheel = folder / manifest.package
        wheel_stat = _plain_stat(wheel, stat.S_ISREG)
        if (
            wheel_stat is not None
            and wheel_stat.st_size <= 32 * 1024**2
            and sha256(wheel) == manifest.sha256
        ):
            return folder
    except (FlowError, KeyError, OSError, ValidationError, ValueError):
        return None
    return None


def _cursor(key, payload):
    body = canonical_json(payload).encode("utf-8")
    return (
        base64.urlsafe_b64encode(hmac.digest(key, body, "sha256") + body)
        .decode("ascii")
        .rstrip("=")
    )


def _cursor_start(key, cursor, claims):
    if cursor is None:
        return 0
    if not key or not isinstance(cursor, str) or len(cursor) > 768:
        raise FlowError("INVALID_CONFIGURATION", "工作流工具清冊游標無效。")
    try:
        decoded = base64.b64decode(
            cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True
        )
        signature, body = decoded[:32], decoded[32:]
        if not hmac.compare_digest(signature, hmac.digest(key, body, "sha256")):
            raise ValueError("signature")
        saved = json.loads(body)
        start = saved.pop("start")
        if type(start) is not int or start < 1:
            raise ValueError("position")
    except (
        binascii.Error,
        UnicodeError,
        TypeError,
        AttributeError,
        ValueError,
        KeyError,
    ) as error:
        raise FlowError("INVALID_CONFIGURATION", "工作流工具清冊游標無效。") from error
    if saved != claims:
        raise FlowError(
            "TOOL_CATALOG_CHANGED", "工具清冊或查詢已變更，請從第一頁重新查詢。"
        )
    return start


class WorkflowToolRegistry:
    """The Workspace owns scope even when a caller supplies an arbitrary tool reference."""

    def __init__(self, workspace):
        self.workspace = workspace
        self.runtime = workspace.runtime

    def _read(self):
        observation = self.runtime.read_state(_read_catalog)
        if observation.code == "DB_NOT_INITIALIZED":
            return 0, b"", []
        if observation.code is not None:
            raise FlowError(
                observation.code, "目前無法查證工作流工具清冊，請稍後重查。"
            )
        return observation.value

    def preview(self, reference):
        _, contract = compile_installed(self.workspace, reference)
        _, _, rows = self._read()
        matched = next(
            (row for row in rows if row["tool_ref"] == contract["tool_ref"]), None
        )
        return {
            **contract,
            "state": matched["state"] if matched else "unregistered",
            "record_version": matched["record_version"] if matched else 0,
        }

    def list_exposures(self):
        reject_links(self.workspace.workflows_root)
        revision, _, rows = self._read()
        return {
            "registry_revision": revision,
            "items": [
                {
                    "tool_ref": row["tool_ref"],
                    "workflow_id": row["workflow_id"],
                    "version": row["workflow_version"],
                    "state": row["state"],
                    "record_version": row["record_version"],
                    "available": row["state"] == "enabled"
                    and _current_folder(self.workspace, row) is not None,
                }
                for row in rows
            ],
        }

    def search(self, query=None, cursor=None, limit=10):
        if (query is not None and (not isinstance(query, str) or len(query) > 128)) or (
            type(limit) is not int or not 1 <= limit <= 25
        ):
            raise FlowError("INVALID_CONFIGURATION", "請檢查查詢字元數及頁面大小。")
        query = (query or "").strip().casefold()
        ensure_no_pending(self.workspace)
        reject_links(self.workspace.workflows_root)
        revision, key, rows = self._read()
        enabled = [row for row in rows if row["state"] == "enabled"]
        # Package updates publish a pending pointer under this directory. Keep a
        # cursor tied to that generation without reading every wheel on each page.
        updates = update_root(self.workspace)
        try:
            package_generation = updates.stat().st_mtime_ns
        except FileNotFoundError:
            package_generation = None
        view_hash = fingerprint(
            [package_generation, [row["tool_ref"] for row in enabled]]
        )
        claims = {
            "workspace": fingerprint(str(self.workspace.root)),
            "revision": revision,
            "view": view_hash,
            "query": query,
            "limit": limit,
        }
        start = _cursor_start(key, cursor, claims)
        end = start
        items = []
        for row in enabled[start:]:
            end += 1
            contract = _decode_contract(row)
            if query and not any(
                query in contract[field].casefold()
                for field in (
                    "tool_ref",
                    "display_name",
                    "workflow_version",
                    "workflow_id",
                )
            ):
                continue
            if _current_folder(self.workspace, row) is None:
                continue
            items.append(
                {
                    "tool_ref": row["tool_ref"],
                    "title": contract["display_name"],
                    "version": contract["workflow_version"],
                    "availability": "available",
                }
            )
            if len(items) == limit:
                break
        result = {
            "registry_revision": revision,
            "catalog_sha256": view_hash,
            "items": items,
        }
        if end < len(enabled):
            result["next_cursor"] = _cursor(key, {**claims, "start": end})
        return result

    def visible_contracts(self):
        ensure_no_pending(self.workspace)
        reject_links(self.workspace.workflows_root)
        revision, key, rows = self._read()
        contracts = [
            _decode_contract(row)
            for row in rows
            if row["state"] == "enabled"
            and _current_folder(self.workspace, row) is not None
        ]
        return revision, key, contracts

    def describe(self, tool_ref):
        contract, _ = self.invocation_contract(tool_ref)
        return {**contract, "blockers": [], "eligibility": "requires_preflight"}

    def invocation_contract(self, tool_ref):
        ensure_no_pending(self.workspace)
        reject_links(self.workspace.workflows_root)
        _, _, rows = self._read()
        row = next(
            (
                row
                for row in rows
                if row["state"] == "enabled" and row["tool_ref"] == tool_ref
            ),
            None,
        )
        if row is None or _current_folder(self.workspace, row) is None:
            raise FlowError("TOOL_NOT_FOUND", "找不到可用的工作流工具。")
        _, current = compile_installed(
            self.workspace, f"{row['workflow_id']}@{row['workflow_version']}"
        )
        if current != _decode_contract(row):
            raise FlowError(
                "TOOL_CONTRACT_STALE", "工作流工具版本已變更。請重新查看可用流程。"
            )
        return current, row["record_version"]

    def enable(self, reference, expected_sha256, expected_record_version, actor_ref):
        if (
            not isinstance(expected_sha256, str)
            or not _SHA256.fullmatch(expected_sha256)
            or type(expected_record_version) is not int
            or expected_record_version < 0
        ):
            raise FlowError(
                "INVALID_CONFIGURATION", "請先預覽工具，提供所見的契約指紋與清冊版次。"
            )
        with package_lock(self.workspace):
            ensure_no_pending(self.workspace)
            task, contract = compile_installed(self.workspace, reference)
            if contract["contract_sha256"] != expected_sha256:
                raise FlowError(
                    "TOOL_CONTRACT_STALE", "目前契約與預覽不同，請重新檢查。"
                )
            self.runtime.initialize(recover_runs=False)
            with closing(self.runtime.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT * FROM workflow_tool_exposure WHERE tool_ref = ?",
                    (contract["tool_ref"],),
                ).fetchone()
                if row is not None and row["contract_sha256"] != expected_sha256:
                    raise FlowError(
                        "TOOL_CONTRACT_STALE", "工作流工具識別已被不同契約使用。"
                    )
                self._check_revision(row, expected_record_version)
                if row is None:
                    now = datetime.now(UTC).isoformat()
                    db.execute(
                        """INSERT INTO workflow_tool_exposure (
                        tool_ref, workflow_id, workflow_version, contract_revision, contract_sha256,
                        manifest_sha256, folder_name, contract_json, state, record_version, actor_ref,
                        created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'enabled', 1, ?, ?, ?)""",
                        (
                            contract["tool_ref"],
                            contract["workflow_id"],
                            contract["workflow_version"],
                            contract["contract_rev"],
                            expected_sha256,
                            fingerprint(task.manifest.model_dump(mode="json")),
                            task.folder.name,
                            canonical_json(contract),
                            actor_ref,
                            now,
                            now,
                        ),
                    )
                    db.execute(
                        "UPDATE workflow_tool_catalog SET revision = revision + 1 WHERE singleton = 1"
                    )
                    return self._result(db, contract["tool_ref"], "enabled", 1)
                return self._transition(db, row, "enabled", actor_ref)

    def deactivate(self, tool_ref, expected_record_version, actor_ref, *, remove=False):
        if (
            not isinstance(tool_ref, str)
            or not TOOL_REFERENCE.fullmatch(tool_ref)
            or type(expected_record_version) is not int
            or expected_record_version < 1
        ):
            raise FlowError("INVALID_CONFIGURATION", "請提供工具識別與所見的清冊版次。")
        with package_lock(self.workspace):
            ensure_no_pending(self.workspace)
            self.runtime.initialize(recover_runs=False)
            with closing(self.runtime.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT * FROM workflow_tool_exposure WHERE tool_ref = ?",
                    (tool_ref,),
                ).fetchone()
                if row is None:
                    raise FlowError("TOOL_NOT_FOUND", "找不到工作區的工具登錄。")
                self._check_revision(row, expected_record_version)
                return self._transition(
                    db, row, "removed" if remove else "disabled", actor_ref
                )

    @staticmethod
    def _check_revision(row, expected_record_version):
        actual = row["record_version"] if row is not None else 0
        if actual != expected_record_version:
            raise FlowError(
                "REVISION_CONFLICT", "工具清冊版次已變更，請重新查看後再提交。"
            )

    @staticmethod
    def _result(db, tool_ref, state, record_version):
        revision = db.execute(
            "SELECT revision FROM workflow_tool_catalog WHERE singleton = 1"
        ).fetchone()[0]
        return {
            "tool_ref": tool_ref,
            "state": state,
            "record_version": record_version,
            "registry_revision": revision,
        }

    def _transition(self, db, row, state, actor_ref):
        version = row["record_version"]
        if row["state"] == "removed" and state != "removed":
            raise FlowError(
                "TOOL_CONTRACT_STALE", "此工具登錄已封存，請啟用新契約版本。"
            )
        if row["state"] != state:
            version += 1
            db.execute(
                """UPDATE workflow_tool_exposure SET state = ?, record_version = ?, actor_ref = ?, updated_at = ?
                WHERE tool_ref = ?""",
                (
                    state,
                    version,
                    actor_ref,
                    datetime.now(UTC).isoformat(),
                    row["tool_ref"],
                ),
            )
            db.execute(
                "UPDATE workflow_tool_catalog SET revision = revision + 1 WHERE singleton = 1"
            )
        return self._result(db, row["tool_ref"], state, version)
