"""Build a plan from validated graph symbols and independently resolved contracts."""

from routinekeel_contracts.execution_review import child_execution_review
from routinekeel_contracts.graph import COLLECTION_PREFIX_SUM
from routinekeel_contracts.graph_trials import trial_case_gaps
from routinekeel_contracts.graph_validator import validate_blueprint
from routinekeel_contracts.references import parse_reference
from routinekeel_contracts.skill_files import SKILL_BUNDLE

from ..blueprints.bundled_skills import load_reviewed_skill_entries
from ..blueprints.source import require
from ..runtime import FlowError, digest
from .capabilities import resolve_graph
from .production_provenance import (
    production_binding_gaps,
    require_production_binding,
    requires_design_review,
)
from .records import check_source_import
from .runtime_environment import (
    basic_verification,
    binding_environment,
    runtime_mismatch,
)


def verify_pattern_admission(graph, workspace):
    provenance = graph["provenance"]
    compositions = provenance.get("pattern_compositions", [])
    if compositions:
        from ..studio import studio_request

        receipt = studio_request(workspace, "verify_pattern_admission", {
            "compositions": compositions, "rehearsal": provenance.get("pattern_rehearsal"),
        })
        require(receipt.get("verified") is True, "缺少目前有效的 Pattern 與 Pack 資格。")


def preflight_graph(graph, workspace, *, offline=False, planning_search=None, tool_snapshot=None,
                    defer_case_acceptance=False):
    environment = binding_environment(workspace)
    if environment["status"] == "mismatch":
        return {
            "status": "blocked", "build_status": "blocked", "bindings": {},
            "gaps": [runtime_mismatch(environment)], "build_gaps": [],
            "binding_environment": environment, "fingerprint": environment["runtime_id"],
        }
    resolved = resolve_graph(graph, workspace, offline=offline, planning_search=planning_search,
                             require_model_measurement=not defer_case_acceptance, tool_snapshot=tool_snapshot)
    cases = graph["quality_contract"].get("golden_cases")
    build_gaps = trial_case_gaps(cases, graph["outputs"])
    if requires_design_review(graph):
        build_gaps.append({"code": "PRODUCTION_DESIGN_REVIEW_REQUIRED",
                           "reason": "正式製作的來源與成片審查條件須隨本版工作流重新確認。"})
    build_gaps.extend(production_binding_gaps(graph, resolved["bindings"]))
    from .collection_policy import collection_build_paused

    if collection_build_paused(graph):
        build_gaps.append({"code": "COLLECTION_PAUSED", "reason": "集合執行已停用新派送。"})
    admission_failed = False
    for stage, check in (("source_import", check_source_import),
                         ("pattern_admission", lambda candidate: verify_pattern_admission(candidate, workspace))):
        try:
            check(graph)
        except FlowError as error:
            build_gaps.append({"code": error.code, "reason": str(error), "stage": stage})
            admission_failed = True
    build_gaps.extend(
        {"code": "GRAPH_UNSUPPORTED", "node": key, "reason": "Graph Builder 尚未支援此原生能力。"}
        for key, binding in resolved["bindings"].items()
        if binding["provider"] == "native"
    )
    toolchains = {
        row["node"]: row["toolchain_planning"] for row in resolved.get("portable_decisions", [])
        if "toolchain_planning" in row
    }
    return {
        **resolved,
        "binding_environment": environment,
        "basic_verification": basic_verification(workspace, graph, resolved, environment),
        "status": "blocked" if admission_failed else resolved["status"],
        "build_status": "blocked" if resolved["gaps"] or build_gaps else "ready",
        "build_gaps": build_gaps,
        **({"toolchain_planning": toolchains} if toolchains else {}),
    }


def build_graph(source, requested, cases, workspace, *, attachments=None, coverage=None, offline=False,
                deferred_acceptance=None, pending_bindings=False):
    from .collection_policy import collection_build_paused

    graph = source["graph"]
    if collection_build_paused(graph):
        raise FlowError("COLLECTION_PAUSED", "集合執行已停用新派送。")
    check_source_import(graph)
    if requires_design_review(graph):
        raise FlowError("PRODUCTION_DESIGN_REVIEW_REQUIRED", "正式製作的來源與成片審查條件尚未由本版設計核准。")
    environment = binding_environment(workspace)
    if environment["status"] == "mismatch":
        gap = runtime_mismatch(environment)
        raise FlowError(gap["code"], gap["reason"], expected_python=gap["expected_python"],
                        actual_python=gap["actual_python"])
    verify_pattern_admission(graph, workspace)
    if pending_bindings:
        from routinekeel_contracts.pattern_composition import graph_task_paths

        shape, _ = validate_blueprint(graph)
        pending = {node: {"provider": "awaiting_binding"} for node in graph_task_paths(shape)}
        plan = {"format": 2, "workflow": graph["workflow"]["id"], "version": graph["workflow"]["version"],
                "source_hash": source["source_hash"], "graph_hash": digest(graph), "graph": graph,
                "bindings_hash": digest(pending), "pending_bindings": True}
        return plan, graph, {"bindings": pending}, []
    resolved = resolve_graph(
        graph, workspace, offline=offline, require_model_measurement=deferred_acceptance is None
    )
    require(
        resolved["status"] == "ready",
        "有未綁定的能力：" + str([g["node"] for g in resolved["gaps"]]),
    )
    require(
        requested == {"capability_fingerprint": resolved["fingerprint"]},
        "請先取得目前能力清單並綁定相同指紋",
    )
    required = graph["quality_contract"].get("golden_cases")
    if coverage is not None and deferred_acceptance is None:
        from ..blueprints.completion_cases import trial_cases

        required = trial_cases(workspace, graph, coverage)
    locks = {
        binding["lock_hash"] for binding in resolved["bindings"].values() if "lock_hash" in binding
    }
    if locks:
        from .locking import read_lock
        from .qualification import graph_fingerprint

        shape, _ = validate_blueprint(graph)
        require(len(locks) == 1, "建置僅能使用已確認的單一環境鎖定。")
        authority = read_lock(workspace, graph_fingerprint(shape), lock_hash=next(iter(locks)))
        require(
            authority and authority[0].blueprint_hash == source["source_hash"],
            "環境鎖定屬於另一份藍圖版本，請重新驗證。",
        )
    if deferred_acceptance is None:
        require(isinstance(required, list) and required, "藍圖須附成功條件與驗收案例")
        if cases is None:
            cases = required
        require(
            isinstance(cases, list) and all(c in cases for c in required), "不可省略已確認的驗收案例"
        )
    else:
        cases = []
    assignments = graph["provenance"].get("design_review", {}).get("details", {}).get("skills", {})
    reviewed_files = graph["provenance"].get("skill_files", {})
    attachments = {name: data for name, data in (attachments or {}).items() if name in reviewed_files}
    entries = load_reviewed_skill_entries(workspace, attachments, assignments)
    documents = {}
    for skill, paths in assignments.items():
        prefix = f"skills/{skill}/"
        group = {name[len(prefix):]: data.decode("utf-8-sig")
                 for name, data in attachments.items()
                 if name.startswith(prefix) and name != prefix + SKILL_BUNDLE}
        require("SKILL.md" in group, "定稿指定的技能缺少已驗證來源。")
        group["SKILL.md"] = entries[skill]
        for path in paths:
            documents.setdefault(path, {})[skill] = group
    plan = compile_plan_tree(graph, source["source_hash"], workspace, resolved, documents=documents)
    if deferred_acceptance is not None:
        plan["deferred_acceptance"] = deferred_acceptance
    return plan, graph, {"bindings": resolved["bindings"]}, cases


def compile_plan_tree(graph, source_hash, workspace, resolved, *, documents=None):
    bindings = resolved["bindings"]
    require_production_binding(graph, bindings)
    if any(
        n["kind"] not in {"task", "human_review", "switch", "join", "foreach", "repeat_until"}
        or (
            n["kind"] == "task"
            and resolved["bindings"][n["id"]]["provider"]
            not in {"builtin", "desktop_host", "portable_local", "toolchain"}
        )
        for n in graph["nodes"]
    ):
        raise FlowError("GRAPH_UNSUPPORTED", "此執行版本尚不支援所選控制節點或工具。")
    dependencies = {}
    _, order = validate_blueprint(graph, dependencies=dependencies)
    plan = {
        "format": 2,
        "workflow": graph["workflow"]["id"],
        "version": graph["workflow"]["version"],
        "source_hash": source_hash,
        "graph_hash": digest(graph),
        "graph": graph,
        "capability_fingerprint": resolved["fingerprint"],
        "bindings_hash": digest(bindings),
        "final_outputs": graph["outputs"],
        "order": order,
        "dependencies": dependencies,
    }
    documents = documents or {}
    local_docs = {key: value for key, value in documents.items() if "/" not in key}
    if local_docs:
        plan["skill_documents"] = local_docs
    children = {}
    for node in graph["nodes"]:
        if node["kind"] not in {"foreach", "repeat_until"}:
            continue
        child = {
            **node["body"],
            "blueprint_schema_version": 2,
            "graph_contract_version": graph.get("graph_contract_version", "2.0"),
            "workflow": graph["workflow"],
            "quality_contract": child_execution_review(graph["quality_contract"], node["id"]),
            "provenance": {"parent_graph_hash": plan["graph_hash"], "node": node["id"]},
        }
        model, _ = validate_blueprint(child)
        child = model.model_dump(mode="json", exclude_none=True)
        prefix = node["id"] + "/"
        pinned = {k[len(prefix) :]: v for k, v in bindings.items() if k.startswith(prefix)}
        if any("lock_hash" in binding for binding in pinned.values()):
            child_bindings = {
                "status": "ready",
                "bindings": pinned,
                "fingerprint": digest(
                    {"graph": model.model_dump(mode="json"), "bindings": pinned, "gaps": []}
                ),
            }
        else:
            child_bindings = resolve_graph(child, workspace)
        require(
            child_bindings["status"] == "ready" and child_bindings["bindings"] == pinned,
            "子圖工具版本已變更",
        )
        children[node["id"]] = compile_plan_tree(
            child, source_hash, workspace, child_bindings,
            documents={key[len(prefix):]: value for key, value in documents.items() if key.startswith(prefix)},
        )
        if (execution := node.get("execution")) and execution["mode"] == "branch":
            children[node["id"]]["branches"] = _compile_branches(child, execution, source_hash, workspace, pinned)
        if execution and execution.get("accumulation") == "integer_sum":
            children[node["id"]]["prefix_block"] = _compile_prefix_block(child, source_hash, workspace)
    if children:
        plan["children"] = children
    return plan


def _compile_branches(child, execution, source_hash, workspace, bindings):
    nodes = {step["id"]: step for step in child["nodes"]}
    plans = {}
    for alias in execution["branches"]:
        output = child["outputs"][alias]
        owner = parse_reference(output).owner
        contract = child["quality_contract"]
        if review := contract.get("execution_review"):
            checks = review["critical_steps"]
            contract = {**contract, "execution_review": {**review, "critical_steps":
                         ({owner: checks[owner]} if owner in checks else {})}}
        graph = {**child, "nodes": [nodes[owner]], "outputs": {"result": output}, "quality_contract": contract}
        resolved = resolve_graph(graph, workspace)
        require(resolved["status"] == "ready" and resolved["bindings"] == {owner: bindings[owner]},
                "集合分支工具已變更")
        plans[alias] = compile_plan_tree(graph, source_hash, workspace, resolved)
    return plans


def _compile_prefix_block(child, source_hash, workspace):
    require(not child["quality_contract"].get("execution_review", {}).get("critical_steps"),
            "逐步品質規則須用循序累計，前綴分段無法驗證原子步驟")
    port = {"type": "array", "items": {"type": "integer"}}
    graph = {**child, "inputs": {"item": port}, "quality_contract": {},
             "nodes": [{"id": "prefix", "kind": "task", "capability": COLLECTION_PREFIX_SUM,
                        "capability_version": "1", "permissions": [], "side_effect": "none",
                        "inputs": {"item": {"source": "input://item", "port": port}},
                        "outputs": {"result": port}}], "outputs": {"result": "artifact://prefix/result"}}
    resolved = resolve_graph(graph, workspace)
    require(resolved["status"] == "ready", "整數前綴分段的本機能力不可用")
    return {"plan": compile_plan_tree(graph, source_hash, workspace, resolved), "bindings": resolved["bindings"]}
