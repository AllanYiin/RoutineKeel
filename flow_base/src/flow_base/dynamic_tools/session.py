"""Persist an immutable tool prefix and ordered request history for a trusted host."""

from __future__ import annotations

import hmac
import json
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ..runtime import FlowError
from .contracts import canonical_json, fingerprint


@dataclass(frozen=True)
class SessionOwner:
    """The host process supplies these values outside any model tool arguments."""

    host_session_ref: str
    resume_secret: str = field(repr=False)

    def __post_init__(self):
        if (
            not 1 <= len(self.host_session_ref) <= 128
            or not 32 <= len(self.resume_secret) <= 256
        ):
            raise FlowError("TOOL_SESSION_UNVERIFIED", "需要可信宿主會話及續接憑據。")


@dataclass(frozen=True)
class SnapshotKey:
    session_id: str
    epoch: int


class ToolSessionStore:
    def __init__(self, workspace):
        self.workspace = workspace
        self.runtime = workspace.runtime

    @contextmanager
    def _transaction(self):
        self.runtime.initialize(recover_runs=False)
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _owner_fingerprint(self, owner):
        return fingerprint(
            [str(self.workspace.root), owner.host_session_ref, owner.resume_secret]
        )

    def _bound_snapshot(self, db, owner, key, host_sha256, *, open_only=True):
        row = db.execute(
            "SELECT * FROM tool_session_snapshot WHERE session_id = ? AND epoch = ?",
            (key.session_id, key.epoch),
        ).fetchone()
        if (
            row is None
            or not hmac.compare_digest(
                row["owner_sha256"], self._owner_fingerprint(owner)
            )
            or row["host_sha256"] != host_sha256
            or (open_only and row["closed_at"] is not None)
        ):
            raise FlowError(
                "TOOL_SESSION_UNVERIFIED",
                "無法確認原工作階段，請建立新會話以接續原工作。",
            )
        try:
            if (
                fingerprint(json.loads(row["core_tools_json"]))
                != row["base_schema_sha256"]
            ):
                raise ValueError("core hash")
        except (ValueError, TypeError) as error:
            raise FlowError(
                "TOOL_SESSION_UNVERIFIED", "原工作階段快照已損毀。"
            ) from error
        return row

    def begin(
        self,
        owner,
        host_sha256,
        policy_sha256,
        tools,
        prefix,
        history,
        *,
        replacing=None,
    ):
        with self._transaction() as db:
            key = SnapshotKey(uuid.uuid4().hex, 1)
            if replacing is not None:
                self._bound_snapshot(db, owner, replacing, host_sha256)
                self._close(db, replacing)
                key = SnapshotKey(replacing.session_id, replacing.epoch + 1)
            values = (
                key.session_id,
                key.epoch,
                self._owner_fingerprint(owner),
                host_sha256,
                policy_sha256,
                canonical_json(tools),
                fingerprint(tools),
                fingerprint(prefix),
                len(history),
                fingerprint(history),
                datetime.now(UTC).isoformat(),
            )
            db.execute(
                """INSERT INTO tool_session_snapshot (session_id, epoch, owner_sha256, host_sha256,
                policy_sha256, core_tools_json, base_schema_sha256, prefix_sha256, history_size,
                history_sha256, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                values,
            )
        return key

    def _close(self, db, key):
        active = db.execute(
            """SELECT 1 FROM tool_session_request WHERE session_id = ? AND epoch = ?
                AND state IN ('pending', 'dispatched')""",
            (key.session_id, key.epoch),
        ).fetchone()
        if active is not None:
            raise FlowError(
                "TOOL_APPEND_RECONCILE_REQUIRED", "請先確認前一次工具載入請求的結果。"
            )
        db.execute(
            "UPDATE tool_session_snapshot SET closed_at = ? WHERE session_id = ? AND epoch = ?",
            (datetime.now(UTC).isoformat(), key.session_id, key.epoch),
        )

    def close(self, owner, key, host_sha256):
        with self._transaction() as db:
            self._bound_snapshot(db, owner, key, host_sha256)
            self._close(db, key)

    @staticmethod
    def _append_rows(db, key):
        return db.execute(
            """SELECT a.*, r.state FROM tool_session_append a JOIN tool_session_request r
                      USING (session_id, epoch, request_ref) WHERE a.session_id = ? AND a.epoch = ? ORDER BY a.seq""",
            (key.session_id, key.epoch),
        ).fetchall()

    @staticmethod
    def _validate_chain(snapshot, rows):
        previous = snapshot["base_schema_sha256"]
        for seq, row in enumerate(rows, 1):
            try:
                rendered = json.loads(row["item_json"])
                current = fingerprint(
                    [previous, row["tool_ref"], row["schema_sha256"], rendered]
                )
                if (
                    row["seq"] != seq
                    or row["previous_sha256"] != previous
                    or row["item_sha256"] != current
                ):
                    raise ValueError("append hash")
            except (ValueError, TypeError) as error:
                raise FlowError(
                    "TOOL_SESSION_UNVERIFIED", "無法驗證工具追加順序。"
                ) from error
            previous = current
        return previous

    def prepare(
        self,
        owner,
        key,
        host_sha256,
        policy_sha256,
        request_ref,
        tools,
        prefix,
        history,
        definitions,
        *,
        allow_new_items=True,
    ):
        with self._transaction() as db:
            snapshot = self._bound_snapshot(db, owner, key, host_sha256)
            if (
                snapshot["policy_sha256"] != policy_sha256
                or snapshot["base_schema_sha256"] != fingerprint(tools)
                or snapshot["prefix_sha256"] != fingerprint(prefix)
            ):
                raise FlowError(
                    "TOOL_PREFIX_CHANGED",
                    "工作階段的工具前綴已變更。請以既有固定入口或開新會話。",
                )
            rows = self._append_rows(db, key)
            previous = self._validate_chain(snapshot, rows)
            prior = db.execute(
                """SELECT * FROM tool_session_request WHERE session_id = ? AND epoch = ? AND request_ref = ?""",
                (key.session_id, key.epoch, request_ref),
            ).fetchone()
            incoming_hash = fingerprint([history, definitions])
            if prior is not None:
                if prior["request_sha256"] != incoming_hash:
                    raise FlowError(
                        "IDEMPOTENCY_CONFLICT", "原工具載入請求的內容已變更。"
                    )
                recorded = [
                    json.loads(row["item_json"])
                    for row in rows
                    if row["request_ref"] == request_ref
                ]
                return {"state": prior["state"], "items": recorded}
            if (
                fingerprint(history[: snapshot["history_size"]])
                != snapshot["history_sha256"]
            ):
                raise FlowError(
                    "TOOL_PREFIX_CHANGED",
                    "既有對話內容發生變更，需要重新建立會話快照。",
                )
            active = db.execute(
                """SELECT 1 FROM tool_session_request WHERE session_id = ? AND epoch = ?
                AND state IN ('pending', 'dispatched')""",
                (key.session_id, key.epoch),
            ).fetchone()
            if active:
                raise FlowError(
                    "TOOL_APPEND_RECONCILE_REQUIRED",
                    "請先確認前一次工具載入請求的結果。",
                )
            loaded = {
                row["tool_ref"]: row["schema_sha256"]
                for row in rows
                if row["state"] == "confirmed"
            }
            new = []
            for tool_ref, schema_sha256, item in definitions:
                if tool_ref in loaded:
                    if loaded[tool_ref] != schema_sha256:
                        raise FlowError(
                            "TOOL_PREFIX_CHANGED", "已有相同工具名稱承載不同契約。"
                        )
                    continue
                loaded[tool_ref] = schema_sha256
                new.append((tool_ref, schema_sha256, item))
            if len(new) > 4 or len(loaded) > 16:
                raise FlowError(
                    "TOOL_APPEND_LIMIT", "本次或本會話的新增工具數已達上限。"
                )
            if new and not allow_new_items:
                raise FlowError(
                    "TOOL_APPEND_POSITION_UNSUPPORTED",
                    "此會話位置無法追加工具，請使用固定 MCP 入口。",
                )
            appended = [item for _, _, item in new]
            outgoing = [*history, *appended]
            db.execute(
                """INSERT INTO tool_session_request (session_id, epoch, request_ref, request_sha256,
                history_size, history_sha256, state) VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
                (
                    key.session_id,
                    key.epoch,
                    request_ref,
                    incoming_hash,
                    len(outgoing),
                    fingerprint(outgoing),
                ),
            )
            for seq, (tool_ref, schema_sha256, item) in enumerate(new, len(rows) + 1):
                current = fingerprint([previous, tool_ref, schema_sha256, item])
                db.execute(
                    """INSERT INTO tool_session_append (session_id, epoch, seq, tool_ref, schema_sha256,
                    previous_sha256, item_sha256, item_json, request_ref) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        key.session_id,
                        key.epoch,
                        seq,
                        tool_ref,
                        schema_sha256,
                        previous,
                        current,
                        canonical_json(item),
                        request_ref,
                    ),
                )
                previous = current
            return {"state": "pending", "items": appended}

    def transition(
        self,
        owner,
        key,
        host_sha256,
        request_ref,
        state,
        evidence=None,
        *,
        sent_parts=None,
    ):
        with self._transaction() as db:
            snapshot = self._bound_snapshot(db, owner, key, host_sha256)
            row = db.execute(
                """SELECT * FROM tool_session_request WHERE session_id = ? AND epoch = ? AND request_ref = ?""",
                (key.session_id, key.epoch, request_ref),
            ).fetchone()
            allowed = {
                "dispatched": {"pending"},
                "confirmed": {"dispatched"},
                "rejected": {"pending", "dispatched"},
            }
            evidence_digest = fingerprint(evidence) if evidence is not None else None
            if (
                row is None
                or state not in allowed
                or (state in {"confirmed", "rejected"} and evidence_digest is None)
            ):
                raise FlowError(
                    "TOOL_SESSION_UNVERIFIED", "需要可查證的原請求與載入結果。"
                )
            if row["state"] == state and row["evidence_sha256"] == evidence_digest:
                return False
            if row["state"] not in allowed[state]:
                raise FlowError(
                    "TOOL_APPEND_RECONCILE_REQUIRED",
                    "這次工具載入請求處於其他狀態，請先對帳。",
                )
            if state == "dispatched":
                if sent_parts is None:
                    raise FlowError(
                        "TOOL_SESSION_UNVERIFIED", "需要實際送出的模型請求資料。"
                    )
                tools, prefix, history = sent_parts
                if (
                    snapshot["base_schema_sha256"] != fingerprint(tools)
                    or snapshot["prefix_sha256"] != fingerprint(prefix)
                    or row["history_sha256"] != fingerprint(history)
                ):
                    raise FlowError(
                        "TOOL_PREFIX_CHANGED",
                        "送出前的模型請求與已保存的工具快照不符。",
                    )
                blocked = db.execute(
                    """SELECT a.tool_ref FROM tool_session_append a
                    LEFT JOIN workflow_tool_exposure e ON e.tool_ref = a.tool_ref
                    WHERE a.session_id = ? AND a.epoch = ? AND a.request_ref = ?
                    AND (e.state IS NULL OR e.state != 'enabled') LIMIT 1""",
                    (key.session_id, key.epoch, request_ref),
                ).fetchone()
                if blocked:
                    db.execute(
                        """UPDATE tool_session_request SET state = 'rejected', evidence_sha256 = ?
                        WHERE session_id = ? AND epoch = ? AND request_ref = ?""",
                        (
                            fingerprint(["tool_exposure_revoked", blocked["tool_ref"]]),
                            key.session_id,
                            key.epoch,
                            request_ref,
                        ),
                    )
                    return False
            db.execute(
                """UPDATE tool_session_request SET state = ?, evidence_sha256 = ?
                WHERE session_id = ? AND epoch = ? AND request_ref = ?""",
                (state, evidence_digest, key.session_id, key.epoch, request_ref),
            )
            if state == "confirmed":
                db.execute(
                    """UPDATE tool_session_snapshot SET history_size = ?, history_sha256 = ?
                    WHERE session_id = ? AND epoch = ?""",
                    (
                        row["history_size"],
                        row["history_sha256"],
                        key.session_id,
                        key.epoch,
                    ),
                )
            return True

    def view(self, owner, key, host_sha256):
        def read(db):
            row = self._bound_snapshot(db, owner, key, host_sha256, open_only=False)
            rows = self._append_rows(db, key)
            self._validate_chain(row, rows)
            return {
                "session_id": key.session_id,
                "epoch": key.epoch,
                "base_schema_sha256": row["base_schema_sha256"],
                "closed_at": row["closed_at"],
                "history_size": row["history_size"],
                "appends": [
                    {
                        name: item[name]
                        for name in (
                            "seq",
                            "tool_ref",
                            "schema_sha256",
                            "previous_sha256",
                            "item_sha256",
                            "state",
                        )
                    }
                    for item in rows
                ],
            }

        observation = self.runtime.read_state(read)
        if observation.code is not None:
            raise FlowError("TOOL_SESSION_UNVERIFIED", "目前無法查證原工作階段。")
        return observation.value

    def cache_measurement(self, owner, key, host_sha256, request_ref, evidence):
        def read(db):
            snapshot = self._bound_snapshot(
                db, owner, key, host_sha256, open_only=False
            )
            row = db.execute(
                """SELECT rowid, state, evidence_sha256 FROM tool_session_request
                WHERE session_id = ? AND epoch = ? AND request_ref = ?""",
                (key.session_id, key.epoch, request_ref),
            ).fetchone()
            if (
                row is None
                or row["state"] != "confirmed"
                or row["evidence_sha256"] != fingerprint(evidence)
            ):
                raise FlowError(
                    "TOOL_SESSION_UNVERIFIED", "快取用量須對應已確認的原模型請求。"
                )
            rows = db.execute(
                """SELECT a.item_sha256, a.request_ref FROM tool_session_append a
                JOIN tool_session_request r USING (session_id, epoch, request_ref)
                WHERE a.session_id = ? AND a.epoch = ? AND r.state = 'confirmed' AND r.rowid <= ? ORDER BY a.seq""",
                (key.session_id, key.epoch, row["rowid"]),
            ).fetchall()
            return {
                "tool_schema_hash": fingerprint(
                    [
                        snapshot["base_schema_sha256"],
                        [item["item_sha256"] for item in rows],
                    ]
                ),
                "tool_schema_mutation_count": 0,
                "deferred_tool_load_count": sum(
                    item["request_ref"] == request_ref for item in rows
                ),
            }

        observation = self.runtime.read_state(read)
        if observation.code is not None:
            raise FlowError(
                "TOOL_SESSION_UNVERIFIED", "目前無法查證原模型請求的工具快照。"
            )
        return observation.value
