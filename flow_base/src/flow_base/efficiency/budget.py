"""Persistent, cross-process budget reservations for authorized dispatches."""

import json
import sqlite3
import time
from contextlib import closing

from ..runtime import FlowError, canonical, digest

UNITS = ("requests", "tokens", "micro_usd")
_MAX_AMOUNT = 10**15


def configured_limits(runtime, *, run_id=None, node=None):
    """Read optional operator limits for the current operation."""
    path = runtime.home / "settings" / "efficiency-budget.json"
    if not path.exists() and not path.is_symlink():
        return {}
    from ..outputs import reject_links

    reject_links(path)
    try:
        with path.open("rb") as stream:
            data = stream.read(16_385)
        if len(data) > 16_384:
            raise ValueError("budget policy too large")
        policy = json.loads(data)
    except (OSError, ValueError) as error:
        raise FlowError("INVALID_CONFIGURATION", "無法讀取工作區的效率額度設定") from error
    if (not isinstance(policy, dict) or policy.get("schema_version") != 1
            or policy.keys() - {"schema_version", "workspace", "run", "node"}):
        raise FlowError("INVALID_CONFIGURATION", "不支援的效率額度設定格式")
    declared = _limits({scope: policy[scope] for scope in ("workspace", "run", "node") if scope in policy})
    result = {}
    if "workspace" in declared:
        result["workspace"] = declared["workspace"]
    if run_id and "run" in declared:
        result[f"run:{run_id}"] = declared["run"]
    if run_id and node and "node" in declared:
        result[f"node:{digest([run_id, node])}"] = declared["node"]
    return result


def inspect_run_limits(runtime, run_id, *, node=None):
    """Project current limits and unresolved reservations without migrating the workspace."""
    try:
        limits = configured_limits(runtime, run_id=run_id, node=node)
    except FlowError as error:
        return {"coverage": "invalid_configuration", "code": error.code, "scopes": []}
    if not limits:
        return {"coverage": "unset", "scopes": []}
    path = runtime.home / "state.sqlite3"
    if not path.is_file():
        return {"coverage": "unknown", "scopes": []}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("BEGIN")
            scopes = []
            for scope, ceilings in limits.items():
                committed = _committed(db, scope)
                pending = db.execute(
                    """SELECT r.request_key,r.state FROM dispatch_reservation_scopes s
                       JOIN dispatch_reservations r USING(request_key)
                       WHERE s.scope=? AND r.state IN ('reserved','sent','reconcile_required')
                       ORDER BY r.request_key LIMIT 101""",
                    (scope,),
                ).fetchall()
                scopes.append({
                    "scope": scope,
                    "limits": ceilings,
                    "committed": committed,
                    "remaining": {unit: max(0, limit - committed[unit]) if committed[unit] is not None else None
                                  for unit, limit in ceilings.items()},
                    "pending": [{"request_key": key, "state": state} for key, state in pending[:100]],
                    "pending_truncated": len(pending) > 100,
                })
    except sqlite3.Error:
        return {"coverage": "unknown", "scopes": []}
    return {"coverage": "observed", "scopes": scopes}


def inspect_pending_dispatches(runtime, *, cursor=None, limit=100):
    """Read one recovery page including holds from policies that have since changed."""
    if (type(limit) is not int or not 1 <= limit <= 200
            or (cursor is not None and (not isinstance(cursor, str) or not 1 <= len(cursor) <= 256))):
        raise FlowError("INVALID_CONFIGURATION", "請指定有效的待對帳起點及頁面大小")
    path = runtime.home / "state.sqlite3"
    missing = {"coverage": "unknown", "dispatches": [], "next_cursor": None}
    if not path.is_file():
        return missing
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            records = db.execute(
                """SELECT * FROM dispatch_reservations WHERE request_key > ?
                   AND state IN ('reserved','sent','reconcile_required') ORDER BY request_key LIMIT ?""",
                (cursor or "", limit + 1),
            ).fetchall()
            rows = []
            for record in records[:limit]:
                key = record["request_key"]
                scopes = db.execute(
                    "SELECT scope FROM dispatch_reservation_scopes WHERE request_key=? ORDER BY scope", (key,),
                ).fetchall()
                rows.append({
                    "request_key": key,
                    "state": record["state"],
                    "scopes": [scope[0] for scope in scopes],
                    "reserved": {unit: record[f"{unit}_reserved"] for unit in UNITS},
                    "actual": {unit: record[f"{unit}_actual"] for unit in UNITS},
                    "current_receipt": record["current_receipt"],
                })
    except sqlite3.Error:
        return missing
    return {"coverage": "observed", "dispatches": rows,
            "next_cursor": rows[-1]["request_key"] if len(records) > limit else None}


class DispatchBudget:
    """Own the reservation through send or reconciliation, including interrupted processes."""

    def __init__(self, runtime):
        self.runtime = runtime
        runtime.initialize()

    def reserve(self, key, limits, bounds):
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return self.reserve_in_transaction(db, key, limits, bounds)

    @staticmethod
    def reserve_in_transaction(db, key, limits, bounds):
        """Join the caller's immediate transaction when another ledger is updated with it."""
        if not isinstance(key, str) or not 1 <= len(key) <= 256 or not limits:
            raise FlowError("INVALID_CONFIGURATION", "額度預留需要請求識別碼及有界作用域")
        units = _amounts(bounds)
        normalized = _limits(limits)
        fingerprint = digest([sorted(normalized), units])
        current = _get(db, key)
        if current:
            if current["request_fingerprint"] != fingerprint:
                raise FlowError("IDEMPOTENCY_CONFLICT", "同一派送識別碼的額度範圍或上界已變更")
            return current["state"]
        for scope, maximums in normalized.items():
            used = _committed(db, scope)
            for name, ceiling in maximums.items():
                estimate, committed = units[name], used[name]
                if estimate is None or committed is None:
                    raise FlowError("BUDGET_EXHAUSTED", "此派送缺少可核對的硬額度上界",
                                    scope=scope, unit=name, reason="unknown_upper_bound")
                if committed + estimate > ceiling:
                    raise FlowError("BUDGET_EXHAUSTED", "此派送將超過已核准的共用額度",
                                    scope=scope, unit=name, remaining=max(0, ceiling - committed))
        db.execute(
            """INSERT INTO dispatch_reservations (
                request_key,request_fingerprint,state,requests_reserved,tokens_reserved,micro_usd_reserved
            ) VALUES(?,?,'reserved',?,?,?)""",
            (key, fingerprint, *(units[name] for name in UNITS)),
        )
        db.executemany("INSERT INTO dispatch_reservation_scopes VALUES (?,?)", ((scope, key) for scope in normalized))
        _audit(db, key, "reserved", usage=units)
        return "reserved"

    def begin_send(self, key, *, limits=None):
        """Claim the only send before handing the operation to its transport."""
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return self.begin_send_in_transaction(db, key, limits=limits)

    @staticmethod
    def begin_send_in_transaction(db, key, *, limits=None):
        current = _required(db, key)
        if current["state"] != "reserved":
            return False
        if limits is not None:
            active = _limits(limits)
            reserved = {row[0] for row in db.execute(
                "SELECT scope FROM dispatch_reservation_scopes WHERE request_key=?", (key,),
            )}
            if reserved != set(active):
                raise FlowError("STATE_CONFLICT", "派送前的額度作用域已變更，請重新確認預留")
            for scope, maximums in active.items():
                used = _committed(db, scope)
                for name, ceiling in maximums.items():
                    if used[name] is None or used[name] > ceiling:
                        raise FlowError("BUDGET_EXHAUSTED", "派送前的共用額度已不足", scope=scope, unit=name)
        db.execute("UPDATE dispatch_reservations SET state='sent' WHERE request_key=?", (key,))
        _audit(db, key, "sent")
        return True

    def require_reconciliation(self, key):
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute(
                "UPDATE dispatch_reservations SET state='reconcile_required' WHERE request_key=? AND state='sent'",
                (key,),
            ).rowcount
            if changed:
                _audit(db, key, "reconcile_required")
            return bool(changed)

    def settle(self, key, reference, usage, *, supersedes=None):
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return self.settle_in_transaction(db, key, reference, usage, supersedes=supersedes)

    @staticmethod
    def settle_in_transaction(db, key, reference, usage, *, supersedes=None):
        amounts = _amounts(usage)
        reference = _receipt_id(reference)
        current = _required(db, key)
        expected = current["current_receipt"]
        if current["state"] not in ("sent", "reconcile_required", "settled"):
            raise FlowError("STATE_CONFLICT", "結算回執與派送狀態不符")
        if expected == reference:
            if any(current[f"{name}_actual"] != amounts[name] for name in UNITS):
                raise FlowError("IDEMPOTENCY_CONFLICT", "相同結算回執的用量不同")
            return reference
        earlier = db.execute(
            """SELECT usage_json FROM dispatch_reconciliation
               WHERE request_key=? AND state='settled' AND evidence_ref=?""", (key, reference),
        ).fetchone()
        if earlier:
            if earlier[0] != canonical(amounts):
                raise FlowError("IDEMPOTENCY_CONFLICT", "重播的結算回執與已保存證據不符")
            return expected
        if supersedes != expected:
            raise FlowError("STATE_CONFLICT", "結算回執與派送狀態或原回執不符")
        pending = any(current[f"{name}_reserved"] is not None and amounts[name] is None for name in UNITS)
        state = "reconcile_required" if pending else "settled"
        db.execute(
            """UPDATE dispatch_reservations SET state=?, current_receipt=?,
               requests_actual=?, tokens_actual=?, micro_usd_actual=? WHERE request_key=?""",
            (state, reference, *(amounts[name] for name in UNITS), key),
        )
        _audit(db, key, "settled", reference=reference, usage=amounts)
        return reference

    def release_unsent(self, key, reference, *, reconciled=False):
        """Release an unsent reservation or one with an authoritative no-dispatch receipt."""
        reference = _receipt_id(reference)
        with closing(self.runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = _required(db, key)
            if current["state"] == "released" and current["current_receipt"] == reference:
                return
            eligible = current["state"] == "reserved" or (
                reconciled is True and current["state"] in ("sent", "reconcile_required")
                and current["current_receipt"] is None
            )
            if not eligible:
                raise FlowError("STATE_CONFLICT", "送出結果未確認，無法釋出額度")
            db.execute("UPDATE dispatch_reservations SET state='released', current_receipt=? WHERE request_key=?",
                       (reference, key))
            _audit(db, key, "released", reference=reference)

    def committed(self, scope):
        with closing(self.runtime.connect()) as db:
            return _committed(db, scope)

    def state(self, key):
        with closing(self.runtime.connect()) as db:
            return _required(db, key)["state"]

    def pending(self):
        """List held reservations without modifying uncertain or interrupted work."""
        with closing(self.runtime.connect()) as db:
            return [dict(row) for row in db.execute(
                """SELECT * FROM dispatch_reservations
                   WHERE state IN ('reserved','sent','reconcile_required') ORDER BY request_key""",
            )]


def _amounts(values):
    if not isinstance(values, dict) or values.keys() - set(UNITS):
        raise FlowError("INVALID_CONFIGURATION", "額度單位無效")
    result = {name: values.get(name) for name in UNITS}
    if any(value is not None and (type(value) is not int or not 0 <= value <= _MAX_AMOUNT)
           for value in result.values()):
        raise FlowError("INVALID_CONFIGURATION", "額度數值須在整數上限內")
    return result


def _limits(limits):
    if not isinstance(limits, dict):
        raise FlowError("INVALID_CONFIGURATION", "額度限制須為作用域與上界對應")
    result = {}
    for scope, maximums in limits.items():
        declared = {name: amount for name, amount in _amounts(maximums).items() if amount is not None}
        if not isinstance(scope, str) or not 1 <= len(scope) <= 256 or not declared:
            raise FlowError("INVALID_CONFIGURATION", "額度作用域須有可執行的上界")
        result[scope] = declared
    return result


def _get(db, key):
    return db.execute("SELECT * FROM dispatch_reservations WHERE request_key=?", (key,)).fetchone()


def _required(db, key):
    row = _get(db, key)
    if row is None:
        raise FlowError("STATE_CONFLICT", "找不到此派送的原額度預留")
    return row


def _committed(db, scope):
    projections = []
    for name in UNITS:
        bound = f"COALESCE(r.{name}_actual,r.{name}_reserved)"
        projections.append(f"CASE WHEN COUNT(*) = COUNT({bound}) THEN COALESCE(SUM({bound}),0) END")
    row = db.execute(
        f"""SELECT {','.join(projections)} FROM dispatch_reservation_scopes s
            JOIN dispatch_reservations r USING(request_key) WHERE s.scope=? AND r.state <> 'released'""",
        (scope,),
    ).fetchone()
    return dict(zip(UNITS, row, strict=True))


def _receipt_id(reference):
    if not isinstance(reference, str) or not 1 <= len(reference) <= 1024:
        raise FlowError("INVALID_CONFIGURATION", "需要可追溯的實際回執")
    return digest(reference)


def _audit(db, key, state, *, reference=None, usage=None):
    db.execute(
        "INSERT INTO dispatch_reconciliation(request_key,state,evidence_ref,usage_json,recorded_at) VALUES(?,?,?,?,?)",
        (key, state, reference, canonical(usage) if usage is not None else None, time.time()),
    )
