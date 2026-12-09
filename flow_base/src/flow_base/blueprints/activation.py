"""Version-bound activation for an installed, capability-deferred blueprint."""

import json
import sqlite3
from contextlib import closing

from ..outputs import reject_links
from ..runtime import atomic_json, digest, read_json
from ..storage.handoff_receipts import append_receipt, receipt
from .source import require


def _path(runtime, installed_plan):
    path = runtime.home / "blueprint_activations" / (digest(installed_plan) + ".json")
    reject_links(path)
    return path


def _scope(installed_plan):
    return {"issuer": "runtime", "stage": "package.activate", "operation_key": digest(installed_plan)}


def _same_source(installed_plan, execution_plan):
    return (execution_plan.get("format") == 2 and not execution_plan.get("pending_bindings")
            and all(execution_plan.get(key) == installed_plan[key]
                    for key in ("workflow", "version", "source_hash", "graph_hash", "graph")))


def read_activation(runtime, installed_plan):
    """An interrupted write is inert until its runtime receipt is committed."""
    path = _path(runtime, installed_plan)
    database = runtime.home / "state.sqlite3"
    if not path.is_file() or not database.is_file():
        return None
    if hasattr(runtime, "read_state"):
        observed = runtime.read_state(lambda db: receipt(db, **_scope(installed_plan), status="committed"))
        if observed.code is not None:
            return None
        committed = observed.value
    else:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            committed = receipt(db, **_scope(installed_plan), status="committed")
    if committed is None:
        return None
    plan = read_json(path)
    evidence = json.loads(committed["evidence_json"])
    require(digest(plan) == evidence["execution_plan_hash"] and _same_source(installed_plan, plan),
            "執行資格收據與已安裝的流程來源不符。")
    return plan


def activate(runtime, installed_plan, execution_plan, bindings, *, installation, candidate):
    require(installed_plan.get("pending_bindings") is True and _same_source(installed_plan, execution_plan)
            and execution_plan.get("bindings_hash") == digest(bindings),
            "執行計畫與已安裝的流程來源或綁定不符。")
    path = _path(runtime, installed_plan)
    plan_hash = digest(execution_plan)
    bindings_path = runtime.home / "blueprint_bindings" / (plan_hash + ".json")
    reject_links(bindings_path)
    handoff = installation["handoff_receipt"]
    scope = _scope(installed_plan)
    evidence = {
        "installed_plan_hash": scope["operation_key"], "execution_plan_hash": plan_hash,
        "source_hash": installed_plan["source_hash"], "bindings_hash": execution_plan["bindings_hash"],
        "candidate_sha256": candidate["archive_sha256"], "installation_receipt_id": handoff["receipt_id"],
    }
    with runtime.state_lock("blueprint-activation:" + scope["operation_key"], timeout=10):
        with closing(runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            recorded = receipt(db, **scope, status="committed")
            if recorded:
                require(json.loads(recorded["evidence_json"]) == evidence and path.is_file()
                        and read_json(path) == execution_plan and bindings_path.is_file()
                        and read_json(bindings_path) == bindings, "原執行資格已改變或無法對帳。")
                return recorded["receipt_id"]
            intent = append_receipt(db, **scope, status="intent", input_sha256=digest(evidence),
                                    work_id=handoff["work_id"], evidence=evidence)
        if bindings_path.is_file():
            require(read_json(bindings_path) == bindings, "已鎖定的執行綁定與候選不同。")
        else:
            atomic_json(bindings_path, bindings)
        atomic_json(path, execution_plan)
        with closing(runtime.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return append_receipt(db, **scope, status="committed", input_sha256=digest(evidence),
                                  work_id=handoff["work_id"], parent_receipt_ids=[intent], evidence=evidence)
