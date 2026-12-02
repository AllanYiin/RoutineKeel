"""Versioned handoff receipts in the database that owns the change."""
import hashlib

VERSION = 10
TABLES = {'handoff_receipts'}
STATEMENTS = (
    """CREATE TABLE handoff_receipts (
        receipt_id TEXT PRIMARY KEY,
        schema_version INTEGER NOT NULL CHECK(schema_version = 1),
        issuer TEXT NOT NULL,
        stage TEXT NOT NULL,
        operation_key TEXT NOT NULL,
        input_sha256 TEXT NOT NULL CHECK(length(input_sha256) = 64),
        work_id TEXT,
        status TEXT NOT NULL CHECK(status IN ('intent','committed','superseded')),
        created_at TEXT NOT NULL,
        parent_receipt_ids_json TEXT NOT NULL,
        evidence_json TEXT NOT NULL,
        UNIQUE(issuer, stage, operation_key, status)
    )""",
    'CREATE INDEX handoff_receipts_work ON handoff_receipts(work_id, created_at, receipt_id)',
)
CHECKSUM = hashlib.sha256('\n'.join(STATEMENTS).encode()).hexdigest()


def apply(db):
    for statement in STATEMENTS:
        db.execute(statement)
