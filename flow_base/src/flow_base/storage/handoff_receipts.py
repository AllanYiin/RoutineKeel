"""Append receipts within the source operation's own SQLite transaction."""
from datetime import UTC, datetime
from uuid import uuid4

from ..runtime import FlowError, canonical


def committed_receipt(db, *, issuer, stage, operation_key):
    return db.execute("SELECT receipt_id,input_sha256 FROM handoff_receipts "
                      "WHERE issuer=? AND stage=? AND operation_key=? AND status='committed'",
                      (issuer, stage, operation_key)).fetchone()


def receipt(db, *, issuer, stage, operation_key, status):
    return db.execute("SELECT receipt_id,input_sha256,evidence_json FROM handoff_receipts "
                      "WHERE issuer=? AND stage=? AND operation_key=? AND status=?",
                      (issuer, stage, operation_key, status)).fetchone()


def append_receipt(db, *, issuer, stage, operation_key, input_sha256, status, evidence,
                   work_id=None, parent_receipt_ids=()):
    if not db.in_transaction:
        raise RuntimeError('Handoff receipts require the authority transaction')
    identity = issuer, stage, operation_key
    parents = canonical(list(parent_receipt_ids))
    encoded = canonical(evidence)
    previous = db.execute('SELECT receipt_id,input_sha256,work_id,status,parent_receipt_ids_json,evidence_json '
                          'FROM handoff_receipts WHERE issuer=? AND stage=? AND operation_key=?', identity).fetchall()
    if any(row['input_sha256'] != input_sha256 or row['work_id'] != work_id for row in previous):
        raise FlowError('IDEMPOTENCY_CONFLICT', '相同收據操作鍵的輸入或工作身分不同')
    existing = next((row for row in previous if row['status'] == status), None)
    if existing is not None:
        if (existing['parent_receipt_ids_json'], existing['evidence_json']) != (parents, encoded):
            raise FlowError('STATE_CONFLICT', '操作的既有收據證據不同')
        return existing['receipt_id']
    receipt_id = 'receipt_' + uuid4().hex
    now = datetime.now(UTC).isoformat()
    db.execute('INSERT INTO handoff_receipts(receipt_id,schema_version,issuer,stage,operation_key,input_sha256,work_id,'
               'status,created_at,parent_receipt_ids_json,evidence_json) VALUES(?,1,?,?,?,?,?,?,?,?,?)',
               (receipt_id, *identity, input_sha256, work_id, status, now, parents, encoded))
    return receipt_id
