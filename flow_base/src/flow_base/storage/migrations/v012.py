"""Ordered model-facing tool snapshots for RoutineKeel-owned requests."""

import hashlib

VERSION = 12
TABLES = {"tool_session_snapshot", "tool_session_request", "tool_session_append"}
STATEMENTS = (
    """CREATE TABLE tool_session_snapshot (
        session_id TEXT NOT NULL,
        epoch INTEGER NOT NULL CHECK (epoch > 0),
        owner_sha256 TEXT NOT NULL,
        host_sha256 TEXT NOT NULL,
        policy_sha256 TEXT NOT NULL,
        core_tools_json TEXT NOT NULL,
        base_schema_sha256 TEXT NOT NULL,
        prefix_sha256 TEXT NOT NULL,
        history_size INTEGER NOT NULL CHECK (history_size >= 0),
        history_sha256 TEXT NOT NULL,
        created_at TEXT NOT NULL,
        closed_at TEXT,
        PRIMARY KEY (session_id, epoch)
    )""",
    """CREATE TABLE tool_session_request (
        session_id TEXT NOT NULL,
        epoch INTEGER NOT NULL,
        request_ref TEXT NOT NULL,
        request_sha256 TEXT NOT NULL,
        history_size INTEGER NOT NULL,
        history_sha256 TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('pending', 'dispatched', 'confirmed', 'rejected')),
        evidence_sha256 TEXT,
        PRIMARY KEY (session_id, epoch, request_ref),
        FOREIGN KEY (session_id, epoch) REFERENCES tool_session_snapshot (session_id, epoch)
    )""",
    """CREATE UNIQUE INDEX tool_session_one_inflight ON tool_session_request (session_id, epoch)
        WHERE state IN ('pending', 'dispatched')""",
    """CREATE TABLE tool_session_append (
        session_id TEXT NOT NULL,
        epoch INTEGER NOT NULL,
        seq INTEGER NOT NULL CHECK (seq > 0),
        tool_ref TEXT NOT NULL,
        schema_sha256 TEXT NOT NULL,
        previous_sha256 TEXT NOT NULL,
        item_sha256 TEXT NOT NULL,
        item_json TEXT NOT NULL,
        request_ref TEXT NOT NULL,
        PRIMARY KEY (session_id, epoch, seq),
        FOREIGN KEY (session_id, epoch, request_ref)
            REFERENCES tool_session_request (session_id, epoch, request_ref)
    )""",
    "CREATE INDEX tool_session_append_ref ON tool_session_append (session_id, epoch, tool_ref)",
)
CHECKSUM = hashlib.sha256("\n".join(STATEMENTS).encode()).hexdigest()


def apply(db):
    for statement in STATEMENTS:
        db.execute(statement)
