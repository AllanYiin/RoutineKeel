"""Compare model routes using matching cases and already settled Graph receipts."""

import re
import sqlite3
from contextlib import closing
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..blueprints.sessions import Assets
from ..blueprints.source import require
from ..graph.external import receipt_path
from ..runtime import FlowError, canonical, digest, read_json
from .assessment import assessment_result
from .children import observed_children
from .deterministic import _actual_content


class RoutingCase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    inputs: dict
    config: dict = Field(default_factory=dict)
    expected: dict


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    strategy: Literal["direct", "tiered", "escalation"]
    runs: dict[str, list[str]]


class RoutingComparison(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    node: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    cases: list[RoutingCase] = Field(min_length=2, max_length=20)
    routes: list[Route] = Field(min_length=2, max_length=12)


_RUN = re.compile(r"run_[a-f0-9]{32}")
_FINGERPRINT = re.compile(r"[a-f0-9]{64}")


def _count(value):
    return type(value) is int and value >= 0


def _settled_receipt(workspace, saved, session_id, node):
    key = saved["request_key"]
    require(isinstance(key, str) and _FINGERPRINT.fullmatch(key), "模型路由缺少有效的請求指紋。")
    path = receipt_path(workspace.root, key)
    require(path.is_file() and path.stat().st_size <= 8_000_000, "保留證據中缺少模型回執。")
    receipt = read_json(path)
    scope_hash = receipt.get("scope_hash")
    require(isinstance(scope_hash, str) and _FINGERPRINT.fullmatch(scope_hash)
            and digest([session_id, node, saved["attempt"], scope_hash]) == key
            and receipt.get("key") == key and digest(receipt.get("outputs")) == receipt.get("outputs_hash")
            and receipt.get("outcome") == saved["outcome"]
            and digest(receipt.get("provider_receipt")) == saved.get("receipt_fingerprint")
            and observed_children(receipt.get("efficiency_usage")) == saved.get("usage"),
            "模型回執與原領取範圍或已保存的用量證據不符。")
    usage = receipt.get("usage") or {}
    rounds = saved["usage"]["local_model_rounds"]
    require(len(rounds) == 1 and rounds[0]["settlement_state"] == "final"
            and usage.get("model_calls") == 1 and type(usage.get("model_calls")) is int
            and type(usage.get("cost_micro_usd")) is int and usage["cost_micro_usd"] == 0
            and _count(usage.get("prompt_tokens")) and _count(usage.get("completion_tokens"))
            and usage["prompt_tokens"] == rounds[0]["units"]["input_total"]
            and usage["completion_tokens"] == rounds[0]["units"]["output"],
            "模型請求用量尚未完整結算。")
    return {"request_key": key, "receipt_fingerprint": saved["receipt_fingerprint"],
            "outcome": saved["outcome"], "input_tokens": usage["prompt_tokens"],
            "output_tokens": usage["completion_tokens"], "cost_micro_usd": usage["cost_micro_usd"],
            "output_fingerprint": receipt["outputs_hash"]}


def _observed_run(workspace, run_id, node):
    from ..adapters.host_model import model_profile
    from ..graph.session import GraphSession
    from .graph import _MAX_SNAPSHOT_BYTES, _read_state

    runtime = workspace.runtime
    session = GraphSession(runtime, "job_" + run_id[4:])
    root = (runtime.home / "blueprint_jobs").resolve()
    require(root.is_relative_to(runtime.home.resolve()), "模型路由只能讀取本工作區的 Run。")
    state, _ = _read_state(root, session.id, _MAX_SNAPSHOT_BYTES)
    plan, bindings = state.get("plan", {}), state.get("bindings", {})
    require(state.get("run_id") == run_id and state.get("session_id") == session.id and not state.get("owner_session")
            and not state.get("offline") and not state.get("lineage") and not state.get("efficiency_external_truncated")
            and digest(plan) == state.get("plan_hash") and digest(plan.get("graph")) == plan.get("graph_hash")
            and digest(bindings) == plan.get("bindings_hash") and digest(state.get("inputs")) == state.get("inputs_hash"),
            "找不到完整且同範圍的模型 Run 證據。")
    binding = bindings.get(node, {})
    profile = model_profile(binding.get("model_profile"))
    require(not profile.get("tool_mode")
            and binding.get("provider") == "desktop_host" and binding.get("network") is False
            and binding.get("side_effect") == "none" and not binding.get("permissions")
            and (binding.get("resources") or {}).get("model_calls") == 1
            and (binding.get("resources") or {}).get("cost_micro_usd") == 0
            and all(item["kind"] == "task" for item in plan["graph"]["nodes"])
            and all(not item.get("model_profile") and not (item.get("resources") or {}).get("model_calls")
                    for key, item in bindings.items() if key != node),
            "模型路由需使用相同流程合約的具名本機單次模型步驟。")
    view = session.view(state)
    rows = state.get("efficiency_external") or []
    record = state["nodes"].get(node, {})
    attempt = record.get("attempt")
    require(view["status"] in ("complete", "failed") and not view.get("pending_tasks") and _count(attempt) and 0 < attempt <= 128
            and all(row.get("node") == node and row.get("graph_session_id") == session.id
                    and type(row.get("attempt")) is int and row.get("outcome") in ("succeeded", "failed") for row in rows)
            and sorted(row["attempt"] for row in rows) == list(range(1, attempt + 1)),
            "模型路由需提供已停止且各次嘗試皆有完整回執的 Run。")
    requests = [_settled_receipt(workspace, row, session.id, node) for row in sorted(rows, key=lambda row: row["attempt"])]
    require(len({row["request_key"] for row in requests}) == len(requests), "同一請求不可重複計入。")
    require(record.get("status") != "succeeded" or record.get("outputs_hash") == requests[-1]["output_fingerprint"],
            "模型回執輸出與已保存的節點結果不符。")
    graph = plan["graph"]
    comparable_graph = {**graph, "workflow": {key: value for key, value in graph["workflow"].items()
                                           if key not in ("id", "version", "revision")}}
    return {
        "run_id": run_id,
        "workflow_reference": plan["workflow"] + "@" + plan["version"],
        "scope": digest([comparable_graph, profile.get("instructions"), {
            **bindings, node: {key: value for key, value in binding.items()
                               if key not in ("model_profile", "fingerprint", "receipt_id")},
        }]),
        "model_fingerprint": digest([profile["provider"], profile["digest"]]),
        "input_fingerprint": digest([_actual_content(Assets(runtime), state["inputs"]), state.get("config", {})]),
        "output_fingerprint": digest(view["outputs"]) if view["status"] == "complete" else None,
        "eligible_result": view["status"] == "complete" and view.get("result_status") in (None, "processed", "accepted"),
        "requests": requests,
    }


def _route_result(route, attempts, cases):
    completed, seen, models = [], set(), set()
    for case in cases.values():
        attempt_ids = route.runs[case["id"]]
        require(not seen.intersection(attempt_ids) and len(attempt_ids) == len(set(attempt_ids)),
                "同一路由不得重複計入 Run。")
        seen.update(attempt_ids)
        observed = []
        for run_id in attempt_ids:
            run = attempts[run_id]
            require(run["input_fingerprint"] == case["input_fingerprint"], "Run 的輸入或設定與獨立案例不一致。")
            qualified = run["eligible_result"] and run["output_fingerprint"] == case["expected_fingerprint"]
            observed.append({key: value for key, value in run.items() if key not in ("scope", "eligible_result")} | {
                "qualified": qualified,
            })
            models.add(run["model_fingerprint"])
        require(not any(row["qualified"] for row in observed[:-1])
                and len({row["model_fingerprint"] for row in observed}) == len(observed),
                "升級必須由未達標的輸出觸發，且每次升級使用不同模型。")
        completed.append({**case, "attempts": observed, "qualified": observed[-1]["qualified"]})
    has_escalation = any(len(row["attempts"]) > 1 for row in completed)
    require(
        route.strategy == "direct" and not has_escalation and len(models) == 1
        or route.strategy == "tiered" and not has_escalation and len(models) > 1
        or route.strategy == "escalation" and has_escalation,
        "路由標示與實際模型試做不符。",
    )
    requests = [request for row in completed for run in row["attempts"] for request in run["requests"]]
    total = {key: sum(item[key] for item in requests) for key in ("input_tokens", "output_tokens", "cost_micro_usd")}
    qualified = sum(row["qualified"] for row in completed)
    return {"id": route.id, "strategy": route.strategy, "cases": completed, "qualified_deliveries": qualified,
            "model_requests": len(requests), **total,
            "quality_passed": qualified == len(completed),
            "cost_per_qualified_delivery": {"cost_micro_usd": total["cost_micro_usd"], "deliveries": qualified}
            if qualified else None}


def inspect_model_routing(workspace, specification):
    from ..evolution.comparison import case_content

    try:
        require(len(canonical(specification).encode()) <= 2 * 1024**2, "模型路由比較案例過大。")
        comparison = RoutingComparison.model_validate(specification)
    except (ValidationError, ValueError, TypeError) as exc:
        raise FlowError("INVALID_CONFIGURATION", "模型路由比較案例或 Run 對應格式不符。") from exc
    cases = {case.id: {"id": case.id,
                      "input_fingerprint": digest([case_content(workspace.root, case.inputs), case.config]),
                      "expected_fingerprint": digest(case.expected)} for case in comparison.cases}
    require(len(cases) == len(comparison.cases) and len({row["input_fingerprint"] for row in cases.values()}) == len(cases)
            and len({route.id for route in comparison.routes}) == len(comparison.routes)
            and any(route.strategy == "direct" for route in comparison.routes),
            "模型路由須含直接基線及同一批不重複的獨立案例。")
    require(all(route.runs.keys() == cases.keys() and all(1 <= len(ids) <= 4 for ids in route.runs.values())
                for route in comparison.routes), "各路由須涵蓋同一品質集，每案限一至四筆 Run。")
    run_ids = {run_id for route in comparison.routes for ids in route.runs.values() for run_id in ids}
    require(len(run_ids) <= 160 and all(_RUN.fullmatch(run_id) for run_id in run_ids), "模型路由 Run 識別碼或筆數不符。")
    sorted_ids = sorted(run_ids)
    database = workspace.runtime.home / "state.sqlite3"
    require(database.is_file(), "找不到本工作區的 Run 登記紀錄。")
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            placeholders = ",".join("?" for _ in sorted_ids)
            registered = {row[0] for row in db.execute(f"SELECT run_id FROM runs WHERE run_id IN ({placeholders})", sorted_ids)}
    except sqlite3.Error as exc:
        raise FlowError("INVALID_CONFIGURATION", "無法核對本工作區的 Run 登記紀錄。") from exc
    require(registered == run_ids, "有模型路由 Run 未在本工作區登記。")
    attempts = {run_id: _observed_run(workspace, run_id, comparison.node) for run_id in sorted_ids}
    require(len({row["scope"] for row in attempts.values()}) == 1, "模型路由的工作流、資料範圍或非模型綁定不同。")
    routes = [_route_result(route, attempts, cases) for route in comparison.routes]
    require(len({row["model_fingerprint"] for row in attempts.values()}) >= 2, "至少須有兩個實際觀測的模型版本。")
    qualified = [row for row in routes if row["quality_passed"]]
    lowest = min((row["cost_micro_usd"] for row in qualified), default=None)
    result = {"scope": "recorded_local_model_routing", "comparison_mode": "receipt_recomposition",
              "node_path": comparison.node, "quality_set_fingerprint": digest(cases), "routes": routes,
              "lowest_cost_qualified_routes": [row["id"] for row in qualified if row["cost_micro_usd"] == lowest]}
    verdict = "blocked" if not qualified else "warning" if len(qualified) != len(routes) else "pass"
    result["assessment"] = assessment_result({"node_path": comparison.node}, digest(result), [
        {"rule_id": "LLM-03", "rule_version": 1, "scope": result["scope"], "verdict": verdict,
         "evidence": {"quality_set_fingerprint": result["quality_set_fingerprint"],
                      "qualified_routes": [row["id"] for row in qualified],
                      "lowest_cost_qualified_routes": result["lowest_cost_qualified_routes"]}},
    ])
    return result
