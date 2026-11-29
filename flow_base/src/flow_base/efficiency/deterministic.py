"""Qualify narrow deterministic replacements using settled runs of the original."""

import re

from routinekeel_contracts.graph import GraphPort
from routinekeel_contracts.graph_validator import compatible

from ..blueprints.sessions import Assets, refs
from ..blueprints.source import require
from ..outputs import reject_links
from ..runtime import digest, read_json

BUILTIN_REPAIRS = {
    "replace_text_copy": "text.copy",
    "replace_text_upper": "text.upper",
    "replace_json_identity": "json.identity",
}
_RUN = re.compile(r"run_[a-f0-9]{32}")


def deterministic_options(node, binding):
    profile = binding.get("model_profile") or {}
    resources = binding.get("resources") or {}
    if (node.get("kind") != "task" or node.get("side_effect") != "none" or node.get("permissions")
            or node.get("parameters") or node.get("capability_requirement") or binding.get("provider") != "desktop_host"
            or binding.get("side_effect") != "none" or binding.get("network") is not False
            or binding.get("permissions") or binding.get("permission_scope") or not profile
            or profile.get("tool_mode") or resources.get("model_calls") != 1 or resources.get("cost_micro_usd") != 0
            or len(node.get("inputs", {})) != 1 or len(node.get("outputs", {})) != 1):
        return []
    source = GraphPort.model_validate(next(iter(node["inputs"].values()))["port"])
    target = GraphPort.model_validate(next(iter(node["outputs"].values())))
    if not source.required or not target.required or not compatible(source, target):
        return []
    return list(BUILTIN_REPAIRS) if source.type == "string" else ["replace_json_identity"]


def without_model_replies(cases, node):
    cleaned = []
    for case in cases:
        replies = case.get("replies", [])
        require(isinstance(replies, list) and all(
            isinstance(reply, dict) and reply.get("step") == node
            and reply.get("kind") in {"host", "external", "authorize_external"}
            for reply in replies
        ), "確定性替代比較只可移除指定模型步驟的模擬回覆。")
        cleaned.append({key: value for key, value in case.items() if key != "replies"})
    return cleaned


def baseline_run(workspace, run_id, policy):
    from ..graph.session import GraphSession

    require(isinstance(run_id, str) and _RUN.fullmatch(run_id), "請提供已完成的原版執行 ID。")
    runtime = workspace.runtime
    session = GraphSession(runtime, "job_" + run_id[4:])
    reject_links(session.path)
    require(session.path.is_file(), "找不到指定的原版執行。")
    state = read_json(session.path)
    plan = state["plan"]
    require(state.get("run_id") == run_id and not state.get("owner_session")
            and plan.get("source_hash") == policy["base_source_hash"] and plan.get("version") == policy["base_version"]
            and plan.get("workflow") == policy["workflow_id"] and digest(plan) == state.get("plan_hash")
            and digest(state["bindings"]) == policy["bindings_hash"], "原版執行與已驗證的版本或綁定不符。")
    view = session.view(state)
    require(view["status"] == "complete" and not view.get("pending_tasks")
            and view.get("result_status") not in {"blocked", "rejected"}, "原版執行尚未完成或未通過品質檢查。")
    node = policy["node_path"]
    record = state["nodes"].get(node, {})
    usage = record.get("usage") or {}
    rows = [row for row in state.get("efficiency_external", [])
            if row.get("graph_session_id") == session.id and row.get("node") == node
            and row.get("attempt") == record.get("attempt") and row.get("outcome") == "succeeded"]
    rounds = (rows[0].get("usage") or {}).get("local_model_rounds", []) if len(rows) == 1 else []
    require(record.get("status") == "succeeded" and usage.get("model_calls") == 1 and usage.get("cost_micro_usd") == 0
            and len(rounds) == 1 and rounds[0].get("settlement_state") == "final"
            and type(rounds[0]["units"].get("input_total")) is int and type(rounds[0]["units"].get("output")) is int,
            "原版缺少可核對的本機模型用量及完成回執。")
    assets = Assets(runtime)
    persisted_inputs = _actual_content(assets, state["inputs"])
    proof = {"run_id": run_id, "request_key": rows[0]["request_key"], "receipt_fingerprint": rows[0]["receipt_fingerprint"],
             "input_hash": digest([persisted_inputs, state.get("config", {})]), "output_hash": digest(view["outputs"]),
             "input_tokens": rounds[0]["units"]["input_total"], "output_tokens": rounds[0]["units"]["output"],
             "model_calls": 1, "cost_micro_usd": 0}
    require(all(re.fullmatch(r"[a-f0-9]{64}", proof[key] or "") for key in ("request_key", "receipt_fingerprint")),
            "原版回執缺少可驗證的指紋。")
    return proof


def _actual_content(assets, value):
    if isinstance(value, dict):
        return {key: _actual_content(assets, item) for key, item in value.items()}
    if isinstance(value, list):
        return [_actual_content(assets, item) for item in value]
    if isinstance(value, str) and value in refs(value):
        assets.resolve(value)
        return {"$file_sha256": value[6:70]}
    return value


def match_recorded_runs(workspace, policy, cases, run_ids):
    from ..evolution.comparison import case_content

    require(isinstance(run_ids, list) and len(run_ids) == len(cases)
            and all(isinstance(run_id, str) and _RUN.fullmatch(run_id) for run_id in run_ids)
            and len(set(run_ids)) == len(run_ids), "每個固定、變更及未見案例須對應一筆獨立的原版執行。")
    actual = [baseline_run(workspace, run_id, policy) for run_id in run_ids]
    found = {receipt["input_hash"]: receipt for receipt in actual}
    expected = {digest([case_content(workspace.root, case["inputs"]), case.get("config", {})]): digest(case["expected"])
                for case in cases}
    require(len(expected) == len(cases) and found.keys() == expected.keys(), "原版執行的實際輸入或設定與比較案例不符。")
    exact = all(found[key]["output_hash"] == output for key, output in expected.items())
    return {"coverage": "recorded_model_runs", "baseline_runs": actual,
            "baseline_model_calls": sum(row["model_calls"] for row in actual),
            "baseline_quality_passed": exact}


def recorded_comparison(baseline, cases, candidate):
    exact = (candidate["passed"] and candidate.get("model_calls") == 0
             and candidate.get("output_hashes") == [digest(case["expected"]) for case in cases])
    return {**baseline, "status": "observed" if baseline["baseline_quality_passed"] and exact else "quality_mismatch",
            "candidate_quality_passed": exact, "candidate_model_calls": candidate.get("model_calls")}
