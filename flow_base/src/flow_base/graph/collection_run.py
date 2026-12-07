"""Drive explicitly configured collection nodes outside the parent checkpoint lock."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextvars import copy_context
from time import monotonic, sleep, time

from ..blueprints.sessions import refs
from ..blueprints.source import require
from ..runtime import FlowError, digest, read_json
from .collection_arithmetic import check_integer_sum, merge_prefix_blocks
from .collection_branches import (
    active_work,
    branch_for_retry,
    next_branch,
    prepare_branches,
    update_branch_item,
)
from .collection_inputs import count_items, item_at
from .collection_policy import admissible_binding, collection_enabled, effective_slots
from .iterations import bounded_failure, merged_meter, upper_cost

_METER = ("work", "model_calls", "cost_micro_usd")
_TRANSIENT_CHILD_ERRORS = {"BUSY", "TimeoutError"}


def _child_plan(state, key):
    prefix = key + "/"
    bindings = {
        path[len(prefix) :]: binding
        for path, binding in state["bindings"].items()
        if path.startswith(prefix)
    }
    require(
        all(admissible_binding(item) for item in bindings.values()),
        "集合子圖包含不合格的執行綁定",
    )
    return state["plan"]["children"][key], bindings


def prepare_collection(session, state, node, values):
    key = node["id"]
    record = state["nodes"][key]
    child, bindings = _child_plan(state, key)
    execution = node["execution"]
    loop = {
        "execution": execution["mode"],
        "epoch": record["attempt"],
        "started": time(),
        "index": 0,
        "items": [],
        "inputs_hash": digest(values),
        "total": len(values),
        "spent": dict.fromkeys(_METER, 0),
        "max_in_flight": effective_slots(execution),
    }
    record["loop"] = loop
    bound = upper_cost(child, bindings)
    if len(values) > node["max_items"]:
        return bounded_failure(session, state, node, "MAX_ITEMS")
    total = count_items(execution, values)
    if total > node["max_items"]:
        loop["expansion_bound"] = node["max_items"]
        return bounded_failure(session, state, node, "MAX_ITEMS")
    chargeable = total
    if (
        loop["execution"] == "accumulate"
        and execution.get("accumulation") != "integer_sum"
    ):
        loop["sequential_accumulation"] = True
        if values:
            seed = _new_item(session, node, values, loop, 0)
            seed.update(
                status="complete",
                result=values[0],
                result_hash=seed["input_hash"],
                seed=True,
            )
            loop["items"].append(seed)
            loop["index"] = 1
            chargeable -= 1
    elif execution.get("accumulation") == "integer_sum":
        check_integer_sum(values)
        if total:
            slots = loop["max_in_flight"]
            width = (total + slots - 1) // slots
            loop.update(block_size=width, source_count=total)
            total = chargeable = (total + width - 1) // width
            block = child["prefix_block"]
            bound = upper_cost(block["plan"], block["bindings"])
    loop["total"] = total
    if field := execution.get("output_key"):
        keys = [item.get(field) for item in values]
        if any(not isinstance(key, str) or not key.strip() for key in keys) or len(
            set(keys)
        ) != len(keys):
            raise FlowError(
                "COLLECTION_INVALID_KEY", "具名集合成果需要非空且不重複的來源鍵。"
            )
        loop["output_keys"] = keys
    if any(
        chargeable * upper > node["limits"]["max_" + field]
        for field, upper in bound.items()
    ):
        return bounded_failure(session, state, node, "RESOURCE_LIMIT")
    session.checkpoint(
        state,
        key,
        "collection_ready",
        total=total,
        max_in_flight=loop["max_in_flight"],
    )


def active_collection(view):
    return next(
        (
            key
            for key, record in view.get("nodes", {}).items()
            if record["status"] == "running" and record.get("loop", {}).get("execution")
        ),
        None,
    )


def collection_has_inflight(state):
    return any(
        item["status"] == "started"
        for record in state["nodes"].values()
        if (loop := record.get("loop", {})).get("execution")
        for item in loop["items"]
    )


def collection_progress(loop):
    counts = {
        name: 0
        for name in (
            "started",
            "ready",
            "complete",
            "failed",
            "cancelled",
            "retry_wait",
        )
    }
    for item in loop["items"]:
        name = "retry_wait" if "retry_at" in item else item["status"]
        counts[name] += 1
    filtered = {}
    if loop["execution"] == "filter":
        filtered["retained"] = sum(
            item.get("result") is True
            for item in loop["items"]
            if item["status"] == "complete"
        )
        filtered["excluded"] = counts["complete"] - filtered["retained"]
    return {
        "mode": loop["execution"],
        "total": loop["total"],
        "unstarted": loop["total"] - len(loop["items"]),
        "max_in_flight": loop["max_in_flight"],
        **counts,
        **filtered,
        **({"source_count": loop["source_count"]} if "source_count" in loop else {}),
    }


def collection_items_page(session_id, state, node_id, cursor, limit):
    record = state["nodes"].get(node_id, {}) if isinstance(node_id, str) else {}
    loop = record.get("loop", {})
    require(loop.get("execution"), "找不到本工作中的集合節點")
    scope = digest([session_id, state["plan_hash"], node_id, loop["epoch"]])
    start = 0
    if cursor is not None:
        require(
            isinstance(cursor, dict)
            and cursor.keys() == {"scope", "offset"}
            and cursor["scope"] == scope
            and type(cursor["offset"]) is int
            and 0 <= cursor["offset"] <= len(loop["items"]),
            "集合項目游標已失效",
        )
        start = cursor["offset"]
    stop = min(start + limit, len(loop["items"]))
    return {
        "session_id": session_id,
        "node_path": node_id,
        "progress": collection_progress(loop),
        "items": [_item_summary(item) for item in loop["items"][start:stop]],
        "next_item_cursor": {"scope": scope, "offset": stop},
        "has_more": stop < len(loop["items"]),
    }


def _item_summary(item):
    status = {
        name: item[name]
        for name in (
            "id",
            "index",
            "status",
            "attempt",
            "error",
            "diagnostic",
            "combination_indices",
        )
        if name in item
    }
    if "branches" in item:
        status["branches"] = {
            alias: {
                field: branch[field]
                for field in ("status", "attempt", "error")
                if field in branch
            }
            for alias, branch in item["branches"].items()
        }
    return status


def collection_results_page(session_id, state, node_id, cursor, limit):
    record = state["nodes"].get(node_id, {}) if isinstance(node_id, str) else {}
    loop = record.get("loop", {})
    require(loop.get("execution") == "map", "只有逐項轉換提供分頁的集合結果")
    scope = digest(
        [
            session_id,
            state["plan_hash"],
            node_id,
            loop["epoch"],
            loop.get("result_revision", 0),
        ]
    )
    entries = loop["items"]
    committed = next(
        (
            i
            for i, row in enumerate(entries)
            if row["status"] == "started" or "retry_at" in row
        ),
        len(entries),
    )
    offset, watermark = 0, committed
    if cursor is not None:
        require(
            isinstance(cursor, dict)
            and set(cursor) == {"scope", "offset", "watermark"}
            and cursor["scope"] == scope
            and type(cursor["offset"]) is int,
            "逐項轉換的結果游標已失效",
        )
        offset = cursor["offset"]
        watermark = committed if cursor["watermark"] is None else cursor["watermark"]
        require(
            type(watermark) is int and 0 <= offset <= watermark <= committed,
            "逐項轉換的結果游標越界",
        )
    stop = min(offset + limit, watermark)
    items = []
    for item in entries[offset:stop]:
        row = {
            name: item[name]
            for name in ("id", "index", "status", "error")
            if name in item
        }
        if item["status"] == "complete":
            require(digest(item["result"]) == item["result_hash"], "集合子成果指紋不符")
            row["value"] = item["result"]
        items.append(row)
    return {
        "session_id": session_id,
        "node_path": node_id,
        "items": items,
        "committed_through": watermark,
        "is_terminal": record["status"] in {"succeeded", "failed", "cancelled"},
        "next_result_cursor": {
            "scope": scope,
            "offset": stop,
            "watermark": watermark if stop < watermark else None,
        },
        "has_more": stop < watermark,
    }


def request_item_retry(record, execution, item_id, branch_alias=None):
    loop = record["loop"]
    candidates = [
        item
        for item in loop["items"]
        if item["status"] == "failed" and (item_id is None or item["id"] == item_id)
    ]
    require(len(candidates) == 1, "請指定一個已失敗的集合項目")
    item = candidates[0]
    require(branch_alias is None or "branches" in item, "此集合項目沒有具名分支")
    work = branch_for_retry(item, branch_alias) if "branches" in item else item
    require(work["attempt"] < execution["max_attempts"], "集合項目已達總嘗試上限")
    work["retry_at"] = time()
    if work is not item:
        item["status"] = "ready"
    loop["index"] = _finished_items(loop)
    loop["result_revision"] = loop.get("result_revision", 0) + 1
    loop.pop("stop_reason", None)
    record.pop("error", None)
    record.pop("iteration_stop", None)
    record.update(status="running")


def _remaining(loop, bound, limits):
    in_flight = [
        active_work(item) for item in loop["items"] if item["status"] == "started"
    ]
    for field, upper in bound.items():
        remaining = limits["max_" + field] - loop["spent"][field]
        if upper > remaining:
            return "exhausted"
        if upper + sum(item["reserved"][field] for item in in_flight) > remaining:
            return "reserved"
    return "available"


def _ready_item(items, aliases, now):
    for item in items:
        if aliases is None and item.get("retry_at", float("inf")) <= now:
            return item, None
        if aliases is not None and item["status"] == "ready":
            alias = next_branch(item, aliases)
            require(alias is not None, "集合項目的分支檢查點不符")
            if item["branches"][alias].get("retry_at", 0) <= now:
                return item, alias
    return None, aliases[0] if aliases is not None else None


def _new_item(session, node, values, loop, index):
    execution = node["execution"]
    value, positions = item_at(
        execution, values, index, block_size=loop.get("block_size")
    )
    input_hash = digest(value)
    identity_fields = [session.id, node["id"], loop["epoch"], index, input_hash]
    extra = {}
    if index and loop.get("sequential_accumulation"):
        previous = loop["items"][index - 1]
        require(previous["status"] == "complete", "須先取得前一筆累計結果")
        extra["previous_hash"] = previous["result_hash"]
        identity_fields.append(previous["result_hash"])
    identity = digest(identity_fields)
    if positions is not None:
        extra["combination_indices"] = positions
    item = {
        "id": identity,
        "index": index,
        "input_hash": input_hash,
        "child_session": "job_" + identity[:32],
        "attempt": 0,
        **extra,
    }
    if aliases := execution.get("branches"):
        prepare_branches(item, aliases)
    return item


def _reserve_item(session, state, node, values, loop, bounds, now, in_flight):
    execution = node["execution"]
    aliases = execution.get("branches")
    choose, alias = _ready_item(loop["items"], aliases, now)
    if choose is None and len(loop["items"]) == loop["total"]:
        return None
    bound = bounds[alias]
    budget = _remaining(loop, bound, node["limits"])
    if budget == "exhausted":
        loop["stop_reason"] = "RESOURCE_LIMIT"
        session.checkpoint(
            state, node["id"], "collection_dispatch_stopped", reason="RESOURCE_LIMIT"
        )
    if budget != "available":
        return None
    if choose is None:
        if (
            loop.get("sequential_accumulation")
            and loop["items"][-1]["status"] != "complete"
        ):
            return None
        choose = _new_item(session, node, values, loop, len(loop["items"]))
        loop["items"].append(choose)
    if alias is not None:
        choose["active_branch"] = alias
    work = active_work(choose)
    work.pop("retry_at", None)
    choose.pop("diagnostic", None)
    choose.pop("error", None)
    work.pop("error", None)
    work.update(status="started", attempt=work["attempt"] + 1, reserved=bound)
    work["attempt_id"] = digest([work["id"], work["attempt"]])
    choose["status"] = "started"
    if alias is not None:
        choose["attempt"] += 1
    if execution.get("starts_per_minute"):
        loop["next_eligible_at"] = now + 60 / execution["starts_per_minute"]
    loop["peak_in_flight"] = max(loop.get("peak_in_flight", 0), in_flight)
    session.checkpoint(
        state,
        node["id"],
        "iteration_started",
        iteration_id=choose["id"],
        index=choose["index"],
        attempt_id=work["attempt_id"],
        **({"branch_alias": alias} if alias is not None else {}),
    )
    return choose


def _execute_item(session, state, node, child, bindings, item, source, stop):
    from .session import GraphSession

    loop = state["nodes"][node["id"]]["loop"]
    value, positions = item_at(
        node["execution"], source, item["index"], block_size=loop.get("block_size")
    )
    require(
        digest(value) == item["input_hash"]
        and positions == item.get("combination_indices"),
        "集合項目輸入指紋已變更",
    )
    stop = stop or (session.folder / "cancel-request.json").is_file()
    request = {"inputs": {"item": value}}
    if "previous_hash" in item:
        previous = loop["items"][item["index"] - 1]
        require(
            digest(previous["result"]) == item["previous_hash"],
            "前一筆累計結果指紋不符",
        )
        request["inputs"]["accumulator"] = previous["result"]
    work = active_work(item)
    nested = GraphSession(session.runtime, work["child_session"])
    if nested.path.is_file():
        snapshot = read_json(nested.path)
        require(
            snapshot["plan_hash"] == digest(child)
            and digest(snapshot["bindings"]) == child["bindings_hash"]
            and snapshot["request_hash"] == digest(request)
            and snapshot.get("owner_session") == session.id,
            "集合子工作指紋不符",
        )
        if stop:
            view = nested.view(snapshot)
            if view["status"] not in {"complete", "failed", "cancelled"}:
                view = nested.interact(
                    "cancel",
                    {"revision": view["revision"], "request_id": work["attempt_id"]},
                )
        elif work["attempt"] > 1 and work["attempt_id"] not in snapshot.get(
            "requests", {}
        ):
            failed = [
                key
                for key, record in snapshot["nodes"].items()
                if record["status"] == "failed"
            ]
            require(len(failed) == 1, "集合子工作須有一個可定位的失敗節點")
            view = nested.interact(
                "retry",
                {
                    "revision": digest(snapshot),
                    "request_id": work["attempt_id"],
                    "step": failed[0],
                    "reason": "重試集合項目的失敗節點",
                },
            )
        else:
            view = nested.interact("next", {})
    elif stop:
        return {"status": "cancelled", "nodes": {}}
    else:
        require(work["attempt"] == 1, "缺少集合項目的原工作檢查點")
        view = GraphSession.begin(
            session.runtime,
            child,
            request,
            session.runtime.workspace_root,
            bindings,
            key=work["id"][:32],
            owner_session=session.id,
            offline=state.get("offline", False),
            known_assets=set(refs(value)),
        )
    require(
        view["status"] in {"complete", "failed", "cancelled"}
        and not view["pending_tasks"],
        "集合子工作尚未終結，須先核對原工作",
    )
    return view


def _commit_item(session, state, node, loop, item, view):
    work = active_work(item)
    measured = merged_meter(view["nodes"])
    prior = work.get("usage", {})
    require(
        all(0 <= measured[f] - prior.get(f, 0) <= work["reserved"][f] for f in _METER),
        "集合子工作用量與預留不符",
    )
    for field in _METER:
        loop["spent"][field] += measured[field] - prior.get(field, 0)
    work.update(status=view["status"], usage=measured)
    item.pop("diagnostic", None)
    if view["status"] == "complete":
        work["result"] = view["outputs"]["result"]
        work["result_hash"] = digest(work["result"])
    elif view["status"] == "failed":
        errors = [
            row.get("error")
            for row in view["nodes"].values()
            if row["status"] == "failed"
        ]
        work["error"] = errors[0] if len(errors) == 1 else "CHILD_FAILED"
        strict = (
            state["plan"]["graph"]["quality_contract"]
            .get("execution_review", {})
            .get("mode")
            == "stop_on_error"
        )
        if "WORKFLOW_CHECK_FAILED" in errors or "REVIEW_DECLINED" in errors:
            loop["stop_reason"] = "WORKFLOW_CHECK_FAILED"
        elif (
            work["error"] in _TRANSIENT_CHILD_ERRORS
            and node["execution"].get("retry_transient", True)
            and work["attempt"] < node["execution"]["max_attempts"]
        ):
            work["retry_at"] = time() + node["execution"]["retry_delay_seconds"]
        elif strict or node["on_item_failure"] != "collect_errors":
            loop.setdefault("stop_reason", "CHILD_FAILED")
    if aliases := node["execution"].get("branches"):
        update_branch_item(item, aliases, bool(loop.get("stop_reason")))
    loop["index"] = _finished_items(loop)
    session.checkpoint(
        state,
        node["id"],
        "iteration_finished",
        iteration_id=item["id"],
        index=item["index"],
        attempt_id=work["attempt_id"],
        outcome=work["status"],
        **({"branch_alias": item["active_branch"]} if "active_branch" in item else {}),
    )


def _finished_items(loop):
    return sum(
        row["status"] in {"complete", "failed", "cancelled"} and "retry_at" not in row
        for row in loop["items"]
    )


def _finish_collection(session, state, node, loop):
    if session.cancellation(state):
        return session.view(state)
    if reason := loop.get("stop_reason"):
        bounded_failure(session, state, node, reason)
    else:
        items = loop["items"]
        for item in items:
            if "result_hash" in item:
                require(
                    digest(item["result"]) == item["result_hash"], "集合子成果指紋不符"
                )
        if loop["execution"] == "filter":
            original = session.value(state, node["items"])
            values = [
                original[item["index"]]
                for item in items
                if item["status"] == "complete" and item["result"] is True
            ]
        elif node["on_item_failure"] == "collect_errors":
            values = [
                {
                    "item_id": item["id"],
                    "status": item["status"],
                    "value": item.get("result"),
                }
                for item in items
            ]
        elif "block_size" in loop:
            values = merge_prefix_blocks([item["result"] for item in items])
        else:
            values = [item["result"] for item in items]
        outputs = {"results": values}
        if "output_keys" in loop:
            outputs["results_by_key"] = dict(
                zip(loop["output_keys"], values, strict=True)
            )
        session.complete_node(
            state,
            node,
            outputs,
            {"kind": loop["execution"], "count": loop["index"]},
        )
    return session.advance(state)


def _drive_node(session, key, pool):
    pending = {}
    unverified = set()
    local_deadline = None
    local_eligible_at = 0
    while True:
        with session.runtime.state_lock("blueprint:" + session.id, timeout=10):
            state = read_json(session.path)
            record = state["nodes"][key]
            if record["status"] != "running":
                return session.view(state)
            node = next(
                node for node in state["plan"]["graph"]["nodes"] if node["id"] == key
            )
            loop = record["loop"]
            values = session.value(state, node["items"])
            require(digest(values) == loop["inputs_hash"], "集合來源指紋不符")
            child, bindings = _child_plan(state, key)
            units = {
                alias: (plan, {step: bindings[step] for step in plan["order"]})
                for alias, plan in child.get("branches", {}).items()
            }
            if "block_size" in loop:
                block = child["prefix_block"]
                units = {None: (block["plan"], block["bindings"])}
            elif not units:
                units = {None: (child, bindings)}
            for index, future in list(pending.items()):
                if not future.done():
                    continue
                del pending[index]
                item = loop["items"][index]
                try:
                    view = future.result()
                except (FlowError, OSError, ValueError) as error:
                    unverified.add(index)
                    item["diagnostic"] = getattr(error, "code", type(error).__name__)
                    session.checkpoint(
                        state,
                        key,
                        "iteration_reconcile_required",
                        iteration_id=item["id"],
                    )
                else:
                    _commit_item(session, state, node, loop, item, view)
            now = time()
            cancelled = (session.folder / "cancel-request.json").is_file()
            deadline = loop["started"] + node["limits"]["timeout_seconds"]
            if local_deadline is None:
                local_deadline = monotonic() + max(0, deadline - now)
            if (
                now >= deadline or monotonic() >= local_deadline
            ) and "stop_reason" not in loop:
                loop["stop_reason"] = "TIME_LIMIT"
                session.checkpoint(
                    state, key, "collection_dispatch_stopped", reason="TIME_LIMIT"
                )
            paused = not collection_enabled()
            stopped = cancelled or bool(loop.get("stop_reason"))
            slots = min(loop["max_in_flight"], effective_slots(node["execution"]))
            tasks = [
                item
                for item in loop["items"]
                if item["status"] == "started"
                and item["index"] not in pending
                and item["index"] not in unverified
            ]
            tasks = tasks[: max(0, slots - len(pending))]
            if paused and not stopped:
                tasks = []
            recovering = len(tasks)
            recover_stopped = stopped
            bounds = {
                alias: upper_cost(plan, unit_bindings)
                for alias, (plan, unit_bindings) in units.items()
            }
            while (
                not (stopped or paused or unverified)
                and len(tasks) + len(pending) < slots
            ):
                now = time()
                if (
                    now < loop.get("next_eligible_at", 0)
                    or monotonic() < local_eligible_at
                ):
                    break
                item = _reserve_item(
                    session, state, node, values, loop, bounds, now, len(tasks) + len(pending) + 1
                )
                if item is None:
                    stopped = bool(loop.get("stop_reason"))
                    break
                tasks.append(item)
                if rate := node["execution"].get("starts_per_minute"):
                    local_eligible_at = monotonic() + 60 / rate
            if not tasks and not pending:
                if unverified:
                    return {
                        **session.view(state),
                        "code": "COLLECTION_RECONCILE_REQUIRED",
                        "next_action": "next",
                    }
                if stopped or loop["index"] == loop["total"]:
                    return _finish_collection(session, state, node, loop)
                if paused:
                    return {
                        **session.view(state),
                        "code": "COLLECTION_PAUSED",
                        "next_action": "next",
                    }
            for index, item in enumerate(tasks):
                unit_plan, unit_bindings = units[item.get("active_branch")]
                pending[item["index"]] = pool.submit(
                    copy_context().run,
                    _execute_item,
                    session,
                    state,
                    node,
                    unit_plan,
                    unit_bindings,
                    item,
                    values,
                    index < recovering and recover_stopped,
                )
        if pending:
            wait(pending.values(), timeout=0.05, return_when=FIRST_COMPLETED)
        else:
            sleep(0.05)


def drive_collections(session, view):
    if active_collection(view) is None:
        return view
    entered = False
    try:
        with session.runtime.state_lock(
            "graph-collection-driver:" + session.id, timeout=0
        ):
            entered = True
            with ThreadPoolExecutor(max_workers=4) as pool:
                while (key := active_collection(view)) is not None and not view.get(
                    "code"
                ):
                    view = _drive_node(session, key, pool)
    except FlowError as error:
        if entered or error.code != "BUSY":
            raise
        return session.view(read_json(session.path))
    return view
