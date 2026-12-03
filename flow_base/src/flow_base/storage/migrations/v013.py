"""Content-free measurements for model prompt cache observations."""

import hashlib

VERSION = 13
TABLES = {"prompt_cache_evidence", "prompt_cache_daily"}
STATEMENTS = (
    """CREATE TABLE prompt_cache_evidence (
        source_scope TEXT NOT NULL,
        request_sha256 TEXT NOT NULL,
        session_id TEXT,
        epoch INTEGER,
        strategy TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        evidence_json TEXT NOT NULL,
        PRIMARY KEY (source_scope, request_sha256)
    )""",
    "CREATE INDEX prompt_cache_evidence_time ON prompt_cache_evidence (observed_at)",
    "CREATE INDEX prompt_cache_evidence_session ON prompt_cache_evidence (session_id, observed_at)",
    """CREATE TABLE prompt_cache_daily (
        day TEXT NOT NULL,
        source_scope TEXT NOT NULL,
        strategy TEXT NOT NULL,
        request_count INTEGER NOT NULL,
        known_usage_count INTEGER NOT NULL,
        input_total INTEGER NOT NULL,
        cache_read INTEGER NOT NULL,
        PRIMARY KEY (day, source_scope, strategy)
    )""",
)
CHECKSUM = hashlib.sha256("\n".join(STATEMENTS).encode()).hexdigest()


def apply(db):
    for statement in STATEMENTS:
        db.execute(statement)
