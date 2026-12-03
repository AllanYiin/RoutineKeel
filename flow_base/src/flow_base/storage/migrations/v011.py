"""Workspace-scoped workflow tool exposure and catalog cursor state."""

import hashlib

VERSION = 11
TABLES = {"workflow_tool_catalog", "workflow_tool_exposure"}
STATEMENTS = (
    """CREATE TABLE workflow_tool_catalog (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
        cursor_key BLOB NOT NULL CHECK (length(cursor_key) = 32)
    )""",
    "INSERT INTO workflow_tool_catalog (singleton, cursor_key) VALUES (1, randomblob(32))",
    """CREATE TABLE workflow_tool_exposure (
        tool_ref TEXT PRIMARY KEY,
        workflow_id TEXT NOT NULL,
        workflow_version TEXT NOT NULL,
        contract_revision TEXT NOT NULL,
        contract_sha256 TEXT NOT NULL,
        manifest_sha256 TEXT NOT NULL,
        folder_name TEXT NOT NULL,
        contract_json TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('enabled', 'disabled', 'removed')),
        record_version INTEGER NOT NULL CHECK (record_version > 0),
        actor_ref TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (workflow_id, workflow_version, contract_revision)
    )""",
    "CREATE INDEX workflow_tool_exposure_state_id ON workflow_tool_exposure (state, workflow_id, tool_ref)",
)
CHECKSUM = hashlib.sha256("\n".join(STATEMENTS).encode()).hexdigest()


def apply(db):
    for statement in STATEMENTS:
        db.execute(statement)
