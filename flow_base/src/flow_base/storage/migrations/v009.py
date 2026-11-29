"""Atomic dispatch reservations and immutable reconciliation records."""

import hashlib

VERSION = 9
TABLES = {"dispatch_reservations", "dispatch_reservation_scopes", "dispatch_reconciliation"}
STATEMENTS = (
    """CREATE TABLE dispatch_reservations (
        request_key TEXT PRIMARY KEY,
        request_fingerprint TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('reserved','sent','reconcile_required','settled','released')),
        requests_reserved INTEGER CHECK(requests_reserved >= 0),
        tokens_reserved INTEGER CHECK(tokens_reserved >= 0),
        micro_usd_reserved INTEGER CHECK(micro_usd_reserved >= 0),
        requests_actual INTEGER CHECK(requests_actual >= 0),
        tokens_actual INTEGER CHECK(tokens_actual >= 0),
        micro_usd_actual INTEGER CHECK(micro_usd_actual >= 0),
        current_receipt TEXT
    )""",
    """CREATE TABLE dispatch_reservation_scopes (
        scope TEXT NOT NULL,
        request_key TEXT NOT NULL REFERENCES dispatch_reservations(request_key),
        PRIMARY KEY(scope, request_key)
    )""",
    """CREATE TABLE dispatch_reconciliation (
        sequence INTEGER PRIMARY KEY,
        request_key TEXT NOT NULL REFERENCES dispatch_reservations(request_key),
        state TEXT NOT NULL,
        evidence_ref TEXT,
        usage_json TEXT,
        recorded_at REAL NOT NULL
    )""",
    "CREATE INDEX dispatch_reconciliation_requests ON dispatch_reconciliation(request_key, sequence)",
)
CHECKSUM = hashlib.sha256("\n".join(STATEMENTS).encode()).hexdigest()


def apply(db):
    for statement in STATEMENTS:
        db.execute(statement)
