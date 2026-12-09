"""Coordinate local blueprint completion through the existing Builder and Resolver."""

import re
from datetime import UTC, datetime
from functools import cache
from time import perf_counter_ns
from zipfile import BadZipFile

from ..graph.portable import (
    binding_batch_enabled,
    binding_batch_rollback,
    binding_inventory,
)
from ..runtime import FlowError, digest
from . import COMPLETION_OPERATIONS
from .completion_cases import (
    attach_fixture,
    case_draft,
    case_review,
    case_rows,
    check_case,
    fixture_references,
)
from .completion_delivery import RUNNING, queue_trial, trial_key, worker_alive
from .completion_store import CompletionStore
from .source import require

ACTIVE = {"needs_input", "needs_source", "ready_for_trial", "qualifying", "preparing", *RUNNING}


def _gap_scope(state, fingerprint, gap):
    if not binding_batch_enabled() or gap["kind"] != "capability":
        return digest([state["draft_id"], fingerprint, gap])
    # Whole-inventory revisions include unrelated tools and incidental
    # diagnostics. Bind decisions to this work and the evidence for this gap.
    evidence = {key: value for key, value in gap.items()
                if key not in {"observation", "candidate_rejections"}}
    if planning := evidence.get("toolchain_planning"):
        evidence["toolchain_planning"] = {key: value for key, value in planning.items()
                                        if key != "observation_id"}
    return digest([state["work_id"], state["draft_id"], evidence])


def _gap(kind, code, location, reason, actions, **details):
    return {
        "id": digest([kind, location])[:24],
        "kind": kind,
        "code": code,
        "location": location,
        "reason": reason,
        "actions": actions,
        **details,
    }


def _capability_gap(item, decision, outcome, choice, refused):
    if item["code"] == "RUNTIME_MISMATCH":
        return _gap(
            "capability", item["code"], item["node"], item["reason"], ["refresh_environment"],
            capability=item["tool"], candidates=[], candidate_rejections=[],
            expected_python=item["expected_python"], actual_python=item["actual_python"],
        )
    actions = ["refresh_environment", "review_compatible_adapter"]
    if decision.get("status") == "needs_qualification":
        actions = ["qualify_adapter", *actions]
    optional = decision.get("required") is False
    if optional:
        actions.append("review_alternative_delivery")
    report = outcome.get("report") or {}
    reported_adapter = report.get("adapter")
    if report:
        accepted = any(
            candidate["allowed"] and candidate["adapter"] == reported_adapter
            and candidate["environment_fingerprint"] == report.get("environment_fingerprint")
            for candidate in decision.get("candidates", [])
        )
        if not accepted or reported_adapter in refused or choice.get("adapter", reported_adapter) != reported_adapter:
            report = {}
    qualified = report.get("verdict") == "PASS"
    conformance = report.get("conformance", {})
    prerequisite = conformance.get("code")
    gap_code = item["code"]
    reason = item["reason"]
    if qualified:
        gap_code = "WAITING_FOR_OTHER_BINDINGS"
        actions = ["wait_for_other_bindings"]
        reason = "本步驟已通過資格驗證。等其餘必要步驟完成後即可鎖定整份工作流。"
    elif prerequisite in {"TRIAL_CASES_REQUIRED", "MODEL_BUDGET_CASES_REQUIRED"}:
        actions = ["complete_adapter_cases", *actions]
        reason = "由宿主在同一工作補上至少兩組不同輸入與獨立預期值，再接續 Adapter 資格驗證。"
    elif prerequisite == "HOST_OUTPUT_SCHEMA_EXPECTATION_UNSUPPORTED":
        actions = ["complete_adapter_cases", *actions]
        reason = "宿主資格回執只提供輸出指紋，請提供可獨立核對的預期值，或用本機 Adapter 驗證輸出結構。"
    elif prerequisite in {"AUTHORIZED_HOST_QUALIFICATION_REQUIRED", "MODEL_BUDGET_MEASUREMENT_REQUIRED"}:
        actions = ["provide_host_qualification", *actions]
        reason = "依目前資格範圍取得宿主執行回執，寫入受信清冊後重驗同一工作。"
    elif report.get("verdict") == "NOT_RUN" and prerequisite == "OFFLINE_RESOURCE_MISSING":
        gap_code = prerequisite
        reason = "本機 Adapter 缺少已鎖定的離線資源。準備並驗證相同資源後，重驗此工作。"
    elif report.get("verdict") == "NOT_RUN" and prerequisite == "ENV_MISSING":
        gap_code = prerequisite
        reason = "本機 Adapter 所需的 Python profile 尚未準備。用同一工作區的 Runtime 建立後重驗。"
    elif report.get("verdict") == "NOT_RUN" and prerequisite == "COMPUTE_DEVICE_CONFIRMATION_REQUIRED":
        gap_code = prerequisite
        actions = ["revise_blueprint"]
        reason = "已偵測到 CUDA GPU，建議用 CUDA 加速。請取得使用者對 CUDA 或 CPU 的確認，記入這個步驟的 device 參數後重驗原工作。"
    elif conformance.get("probes", {}).get("budget") == "FAIL":
        gap_code = "MODEL_BUDGET_CONFLICT"
        actions = ["complete_adapter_cases", "review_compatible_adapter", "refresh_environment"]
        reason = "模型呼叫量測與允許範圍不符。核對案例、工具版本及宣告上限，修復後重驗。"
    return _gap(
        "capability",
        gap_code,
        item["node"],
        reason,
        actions,
        capability=item["tool"],
        requirement_id=decision.get("requirement_id"),
        candidates=decision.get("candidates", []),
        candidate_rejections=decision.get("rejections", []),
        observation=decision.get("observation"),
        qualification_scope=outcome.get("scope") if report else None,
        qualification_report=report or None,
        **({"required": False} if optional else {}),
    )


@binding_inventory()
def _preflight(service, state, *, advance_search=False):
    key = state["draft_id"]
    if key is None:
        return state
    from ..graph.capabilities import capability_observation
    from ..graph.toolchain_search import PlanningSearch

    started = perf_counter_ns()
    observation_time = None

    @cache
    def tool_snapshot():
        nonlocal observation_time
        stamp = perf_counter_ns()
        current = capability_observation(service.workspace.root, refresh=not state["offline"])
        observation_time = perf_counter_ns() - stamp
        return current

    search = PlanningSearch(
        service.workspace.runtime, state.get("toolchain_searches", {}), advance=advance_search,
        selections=state.get("adapter_choices"),
        suggestions=state.get("toolchain_suggestions"),
    )
    report, validated_graph = service._blueprint_readiness(
        key, offline=state["offline"], planning_search=search, tool_snapshot=tool_snapshot,
        **({"defer_case_acceptance": True}
           if state.get("case_strategy", {}).get("mode") == "observe_runtime" else {}),
    )
    decisions = {item["node"]: item for item in report.get("portable_decisions", [])}
    graph = validated_graph if state["blueprint_schema_version"] == 2 else None
    attempts = state.get("qualification", {})
    choices = state.get("adapter_choices", {})
    refused = state.get("declined_adapters", {})
    gaps = [
        _capability_gap(item, decisions.get(item["node"], {}), attempts.get(item["node"], {}),
                        choices.get(item["node"], {}), refused.get(item["node"], {}))
        for item in report["gaps"]
    ]
    gaps.extend(
        _gap(
            "builder",
            item["code"],
            item.get("node", "graph"),
            item["reason"],
            ["review_pattern_admission", "recheck", "revise_blueprint"]
            if item.get("stage") == "pattern_admission"
            else ["review_compatible_adapter", "revise_blueprint"],
        )
        for item in report.get("build_gaps", [])
        if not item["code"].startswith("TRIAL_CASE")
    )
    rows = []
    if graph is not None:
        from .host_preparation import offers

        _suggest_replacements(service, state, graph, gaps, decisions, tool_snapshot)
        offers(service, state, graph, gaps, tool_snapshot=tool_snapshot)
        for gap in gaps:
            if gap["code"] == "WAITING_FOR_OTHER_BINDINGS":
                continue
            planning = report.get("toolchain_planning", {}).get(gap["location"])
            if gap["kind"] == "capability" and planning is not None:
                gap["toolchain_planning"] = planning
                if planning["status"] not in {"needs_port_semantics", "not_substitutable"}:
                    gap["actions"].append("propose_toolchain")
                if planning["status"] == "search_limit_reached":
                    gap["actions"].append("advance_toolchain_search")
            preparations = state.get("preparations", {}).get(gap["location"], {})
            if gap["kind"] == "capability" and preparations:
                gap["preparation"] = preparations
        rows = case_rows(graph, state)
        if len(rows) > 20:
            gaps.append(
                _gap(
                    "case",
                    "TRIAL_CASES_REQUIRED",
                    "cases",
                    "必要驗收案例超過 20 組，請修訂藍圖。",
                    ["revise_blueprint"],
                )
            )
        deferred = state.get("case_strategy", {}).get("mode") == "observe_runtime"
        for row in [] if deferred else rows:
            try:
                check_case(service.workspace.root, graph, row["case"])
            except (FlowError, OSError) as exc:
                gap = _gap(
                    "case",
                    "TRIAL_CASE_NOT_EXECUTABLE",
                    row["location"],
                    str(exc),
                    ["complete_case", "attach_fixture"],
                    intent=row["intent"],
                    draft=case_draft(graph) if row["case"] is None else row["case"],
                )
                if row["evidence"] == "pending":
                    gap["actions"].insert(0, "propose_cases")
                    if "proposal" in row:
                        gap["draft"] = row["proposal"]
                        gap["actions"].append("confirm_cases")
                if row["evidence"] == "blueprint":
                    gap["actions"] = ["attach_fixture", "revise_blueprint"]
                gaps.append(gap)
    if state["blueprint_schema_version"] == 1:
        gaps = _legacy_gaps(service, state)
    for gap in gaps:
        if gap["kind"] != "capability" or not gap["candidates"] or gap["code"] == "WAITING_FOR_OTHER_BINDINGS":
            continue
        refused = state.get("declined_adapters", {}).get(gap["location"], {})
        gap["candidates"] = [
            {**candidate, "declined": candidate["adapter"] in refused}
            for candidate in gap["candidates"]
        ]
        if not gap.get("requires_design_revision"):
            gap["actions"].extend(["select_adapter", "decline_adapter"])
        if all(row["declined"] for row in gap["candidates"]):
            gap["actions"] = [
                "review_compatible_adapter",
                "revise_blueprint",
                "select_adapter",
            ]
    if state.get("host_operations"):
        from .host_preparation import append_waiting

        append_waiting(state, gaps, _gap)
    if graph is not None:
        from . import binding_options

        tasks, rules = {}, {}
        if any(gap["kind"] == "capability" for gap in gaps):
            tasks, rules = binding_options.describe(service.workspace.root, graph, state, gaps,
                                                    tool_snapshot=tool_snapshot)
    for change in state.get("design_choice_changes", []):
        action = (
            "choose_case_strategy" if change["key"] == "case_strategy" else
            "select_bindings" if change["available"] else "revise_workflow"
        )
        gaps.append(_gap(
            "design", "WORKFLOW_REVIEW_CHANGED", change["key"],
            "已確認的工具或驗收方式與目前環境不符，請在原工作確認具體差異。",
            [action], previous=change["previous"], available=change["available"],
        ))
    state = {
        **state,
        "case_coverage": rows,
        "portable_decisions": list(decisions.values()),
        "capability_observation": report.get("capability_observation"),
        "capability_fingerprint": report["fingerprint"],
        **({"binding_environment": report["binding_environment"]} if "binding_environment" in report else {}),
        "toolchain_searches": search.references,
    }
    if not gaps:
        try:
            scope = trial_key(service, state)
        except (FlowError, OSError) as exc:
            gaps.append(
                _gap(
                    "fixture",
                    "TRIAL_FIXTURE_UNAVAILABLE",
                    "fixtures",
                    str(exc),
                    ["attach_fixture"],
                )
            )
        else:
            prior = state.get("trial", {})
            if prior.get("outcome") == "failed" and prior.get("key") == scope:
                gaps.append(_trial_gap(state, prior))
    updated = {
        **state,
        "status": "needs_input" if gaps else "ready_for_trial",
        "gaps": gaps,
    }
    for gap in gaps:
        gap["scope_hash"] = _gap_scope(updated, report["fingerprint"], gap)
    if graph is not None:
        from .adapter_development import work_orders

        updated["basic_verification"] = report.get("basic_verification")
        updated["binding_plan"] = binding_options.binding_plan(
            gaps, state.get("binding_selections", {}), decisions.values()
        )
        if binding_batch_enabled():
            updated["binding_plan"]["summary"] = binding_options.batch_summary(
                updated["binding_plan"], gaps, report.get("bindings", {}),
            )
            elapsed = perf_counter_ns() - started
            updated["binding_plan"]["measurements"] = {
                "observation_ms": observation_time / 1_000_000 if observation_time is not None else None,
                "preflight_ms": elapsed / 1_000_000,
                **((report.get("capability_observation") or {}).get("observation_metrics") or {}),
            }
        updated["adapter_development"] = work_orders(updated, tasks, rules)
        updated["skill_source_findings"] = report.get("skill_source_findings", [])
        review = case_review(rows, gaps, deferred=deferred)
        review["scope_hash"] = digest([state["work_id"], key, [row["intent"] for row in rows]])
        if state["intent"] == "install" and (any(row["intent"] is not None for row in rows)
                                             or (state.get("origin") or {}).get("pending_installation_receipt_id")):
            review["strategies"] = [
                {"id": "synthetic_trial", "label": "先用合成案例試做再安裝"},
            ]
            review["selected_strategy"] = state.get("case_strategy", {}).get("mode")
            review["requires_selection"] = review["selected_strategy"] is None
            if _is_first_install(service, state):
                review["strategies"].append(
                    {"id": "observe_runtime", "label": "先安裝，於實際執行時驗收"}
                )
                review["default_strategy"] = "observe_runtime"
            else:
                review["default_strategy"] = "synthetic_trial"
            _show_case_strategy(review)
        updated["case_review"] = review
    return updated


def _suggest_replacements(service, state, graph, gaps, decisions, tool_snapshot):
    from ..graph.production_provenance import production_provider_rules

    providers = production_provider_rules(graph)
    targets = [
        gap
        for gap in gaps
        if gap["kind"] in {"capability", "builder"} and gap["location"] not in decisions
        and gap["location"] not in providers
    ]
    if not targets:
        return
    from routinekeel_contracts.graph_validator import validate_blueprint

    from ..graph.portable import replacement_decision
    from ..graph.qualification import _tasks

    model, _ = validate_blueprint(graph)
    tasks = _tasks(model)
    for gap in targets:
        key = gap["location"]
        if key in tasks:
            decision = replacement_decision(
                key, tasks[key], service.workspace.root, offline=state["offline"], observation=tool_snapshot()
            )
            gap["candidates"] = decision["candidates"]
            gap["candidate_rejections"] = decision["rejections"]
            gap["observation"] = decision.get("observation")
            if gap["candidates"]:
                gap["requires_design_revision"] = True
                gap["actions"] = ["revise_blueprint", *gap["actions"]]


def _legacy_gaps(service, state):
    from ..graph.capabilities import validate_bindings

    recipe = state.get("legacy_recipe")
    if recipe is None:
        return [
            _gap(
                "recipe",
                "LEGACY_RECIPE_REQUIRED",
                "recipe",
                "請補上此線性藍圖的執行方案與案例。",
                ["provide_recipe"],
            )
        ]
    try:
        validate_bindings(
            service.workspace.root,
            recipe["resolution"]["bindings"],
            offline=state["offline"],
        )
    except FlowError as exc:
        return [
            _gap(
                "recipe",
                exc.code,
                "recipe",
                str(exc),
                ["refresh_environment", "provide_recipe"],
            )
        ]
    return []


def _trial_gap(state, trial):
    location = f"case/{trial['case']}" if "case" in trial else "trial"
    supplied = state.get("case_supplies", {})
    if trial.get("phase") == "compare":
        actions = (
            ["complete_case", "revise_blueprint"]
            if location in supplied
            else ["revise_blueprint"]
        )
    else:
        actions = ["retry_trial", "refresh_environment", "revise_blueprint"]
    return _gap(
        "trial",
        trial.get("code", "TRIAL_FAILED"),
        location,
        trial["reason"],
        actions,
        build_id=trial["build_id"],
        phase=trial.get("phase"),
    )


def _has_preparation(state):
    return (
        state.get("draft_id") is not None and state.get("blueprint_schema_version") == 2
        and state["status"] not in RUNNING and any(
            row["kind"] == "capability" and (
                row.get("required", True) or row["location"] in state.get("binding_selections", {})
            ) and any(
                item.get("recipe_id") for item in row.get("candidate_rejections", [])
            ) for row in state["gaps"]
        )
    )


def _prepare(service, state, checkpoint, *, retry=False):
    if not _has_preparation(state):
        return state
    from .completion_preparation import prepare_missing_adapters

    updated = prepare_missing_adapters(service, state, checkpoint, retry=retry)
    return _preflight(service, updated) if updated is not state else state


def _qualify(service, state, checkpoint, *, retry=False):
    from ..graph.qualification import complete_bindings
    from .binding_operations import BindingOperations

    if state["status"] in RUNNING or state["draft_id"] is None:
        return state
    decisions = state.get("adapter_choices", {})
    declined = state.get("declined_adapters", {})
    selections = {}
    toolchain_plans = {}
    selected_local_writes = set()
    selected_automatic = {
        row["node"] for row in state.get("binding_plan", {}).get("automatic_work", []) if row.get("selection")
    }
    hosted = {
        row["node"] for row in state.get("binding_plan", {}).get("automatic_work", [])
        if row["handled_by"] == "host_model"
    }
    for decision in state["portable_decisions"]:
        node = decision["node"]
        automatic_allowed = decision.get("required", True) or node in selected_automatic
        choice = decisions.get(node, {})
        preparation_choice = state.get("binding_selections", {}).get(node, {})
        allowed = {
            candidate["adapter"]: candidate["environment_fingerprint"]
            for candidate in decision["candidates"]
            if candidate["allowed"]
        }
        refused = declined.get(node, {})
        allowed = {key: value for key, value in allowed.items() if key not in refused}
        automatic = [
            key for key in decision.get("automatic_candidates", []) if key in allowed
        ]
        if preparation_id := preparation_choice.get("preparation_id"):
            adapter = preparation_choice["adapter"]
            if adapter in allowed and any(candidate["adapter"] == adapter
                    and candidate.get("preparation_id") == preparation_id for candidate in decision["candidates"]):
                selections[node] = adapter
                selected_local_writes.add(node)
        elif decision.get("selected_adapter") in allowed:
            selections[node] = decision["selected_adapter"]
        elif (
            allowed.get(choice.get("adapter")) == choice.get("environment_fingerprint")
            and choice
        ):
            selections[node] = choice["adapter"]
            selected_local_writes.add(node)
        elif automatic_allowed and len(automatic) == 1:
            selections[node] = automatic[0]
        elif automatic_allowed and node in hosted:
            eligible_hosts = [
                row["adapter"] for row in decision["candidates"]
                if row["adapter"] in allowed and row["locus"] == "host_mediated"
                and row["cost_micro_usd"] == 0 and not row["permission_scope"]
            ]
            if len(eligible_hosts) == 1:
                selections[node] = eligible_hosts[0]
        for candidate in decision["candidates"]:
            if candidate["adapter"] == selections.get(node) and candidate.get("toolchain_plan"):
                toolchain_plans[node] = candidate["toolchain_plan"]
    if not selections or not any(gap["kind"] == "capability" for gap in state["gaps"]):
        return state
    checkpoint(
        {**state, "status": "qualifying", "qualification_selections": selections}
    )
    attempted = state.get("qualification", {})
    if retry:
        attempted = {
            node: outcome for node, outcome in attempted.items()
            if (outcome.get("report") or {}).get("verdict") == "PASS"
        }
    try:
        result = complete_bindings(
            service.workspace,
            state["draft_id"],
            selections,
            attempted,
            offline=state["offline"],
            case_supplies=state.get("adapter_case_supplies"),
            toolchain_plans=toolchain_plans,
            selected_local_writes=selected_local_writes,
            operation_store=BindingOperations.for_work(service.workspace.runtime, state),
            retry_failed=retry,
        )
    except FlowError as exc:
        if exc.code not in {
            "BINDING_STALE",
            "CAPABILITY_UNAVAILABLE",
            "PERMISSION_DENIED",
            "VERSION_MISMATCH",
        }:
            raise
        return _preflight(service, {**state, "qualification": {}})
    return _preflight(
        service,
        {
            **state,
            "qualification": result["outcomes"],
            "environment_lock": result["lock"],
        },
    )


def _start(service, payload, work_id, *, origin=None):
    require(
        set(payload) <= {"archive", "draft_id", "request_id", "intent", "offline"},
        "藍圖補強的啟動參數不符。",
    )
    archive, key = payload.get("archive"), payload.get("draft_id")
    intent, offline = payload.get("intent", "build"), payload.get("offline", False)
    require(bool(archive) != bool(key), "請指定藍圖附件或草稿識別碼。")
    require(
        intent in ("build", "install") and type(offline) is bool,
        "補強目標或離線設定無效。",
    )
    state = {
        "work_id": work_id,
        "intent": intent,
        "offline": offline,
        **({"origin": origin} if origin is not None else {}),
    }
    return _receive_source(service, state, archive, key, use_initial_review=True)


def _is_first_install(service, state):
    return bool((state.get("origin") or {}).get("pending_installation_receipt_id")) or (
        state["workflow_id"] not in service.workspace.discover(read_only=True)
    )


def _receive_source(service, state, archive, key, *, use_initial_review=False):
    try:
        if archive:
            imported = service.install_workflow(archive=archive)
            key = imported["draft_id"]
        source = service.install_workflow(draft_id=key)["source"]
    except (FlowError, BadZipFile, OSError) as exc:
        reason = str(exc) if isinstance(exc, FlowError) else "無法讀取此藍圖附件。"
        gap = _gap(
            "source", "BLUEPRINT_SOURCE_REQUIRED", "archive", reason, ["replace_source"]
        )
        gap["scope_hash"] = digest([state["work_id"], gap])
        return {**state, "status": "needs_source", "draft_id": None, "gaps": [gap]}
    state = {
        **state,
        "source_draft_id": key,
        "draft_id": key,
        "workflow_id": source["manifest"]["id"],
        "blueprint_schema_version": source.get("blueprint_schema_version", 1),
    }
    origin = state.get("origin") or {}
    if (use_initial_review and state["blueprint_schema_version"] == 2 and state["intent"] == "install"
            and origin.get("workflow_design_id") and origin.get("finalization_receipt_id")
            and all(answer["key"] != "case_strategy" for answer in origin["confirmed_choices"])):
        intents = [row["intent"] for row in case_rows(source["graph"], state)]
        if (any(intent is not None for intent in intents) or origin.get("pending_installation_receipt_id")) and _is_first_install(service, state):
            state["case_strategy"] = {
                "mode": "observe_runtime", "scope_hash": digest([state["work_id"], key, intents]),
                "approval_receipt_id": origin["finalization_receipt_id"], "source": "first_install_default",
            }
    return _preflight(service, state)


def _apply_workflow_choices(service, current, origin, *, reuse_review=False):
    from .workflow_questions import tool_option_scope

    changes, selections, reviewed_texts = [], [], {}
    review = current.get("case_review", {})
    intent_approval = current.get("installation_intent_receipt_id")
    default_approval = intent_approval or (origin.get("finalization_receipt_id") if reuse_review else None)
    if (default_approval and current["intent"] == "install"
            and review.get("scope_hash") and review.get("default_strategy") != "synthetic_trial"
            and _is_first_install(service, current)
            and not current.get("case_strategy") and current.get("trial", {}).get("outcome") != "failed"
            and all(answer["key"] != "case_strategy" for answer in origin["confirmed_choices"])):
        current = _preflight(service, {
            **current, "case_strategy": {
                "mode": "observe_runtime", "scope_hash": review["scope_hash"],
                "approval_receipt_id": default_approval, "source": "first_install_default",
            },
        })
    for answer in sorted(origin["confirmed_choices"], key=lambda row: row["key"] != "case_strategy"):
        key = answer["key"]
        if key == "case_strategy":
            review = current.get("case_review", {})
            cases_hash = digest([row["intent"] for row in current.get("case_coverage", [])])
            if cases_hash != answer["cases_hash"] or not any(
                item["id"] == answer["value"] for item in review.get("strategies", [])
            ):
                changes.append({"key": key, "previous": answer["value"],
                                "available": review.get("strategies", [])})
                continue
            current = _set_case_strategy(
                service, current, answer["value"], review["scope_hash"], answer["user_text"],
                reuse_review=reuse_review,
            )
            continue
        node = key.removeprefix("tool:")
        plan = current.get("binding_plan", {})
        offers = [*plan.get("tool_selection", []), *plan.get("automatic_work", []), *plan.get("optional_review", [])]
        offer = next((row for row in offers if row["node"] == node), None)
        contract, selectable = tool_option_scope(offer) if offer is not None else (None, [])
        selected = next((row for row in selectable if row["id"] == answer["value"]), None)
        if selected is None or digest([contract, selected]) != answer["selection_hash"]:
            changes.append({"key": key, "previous": answer["title"],
                            "available": [row["title"] for row in selectable]})
            continue
        selections.append({
            "gap_id": offer["gap_id"], "scope_hash": offer["scope_hash"], "option_id": answer["value"],
        })
        reviewed_texts[offer["gap_id"]] = answer["user_text"]
    if changes:
        current = {**current, "design_choice_changes": changes}
    if selections:
        return _select_bindings(service, current, {"selections": selections}, reviewed_texts=reviewed_texts)
    if changes:
        return _preflight(service, current)
    return current


def _change(service, current, operation, payload):
    if operation == "submit":
        return _submit(service, current, payload)
    fields = {"request_id", "expected_revision"}
    if operation == "recheck" and set(payload) == fields | {"gap_id", "scope_hash"}:
        require("refresh_environment" in _scoped_gap(current, payload)["actions"],
                "此缺口目前無法透過環境重驗處理。")
    else:
        require(set(payload) == fields, "補強請求的參數不符。")
    status = current["status"]
    if operation == "recheck" and status == "needs_update":
        from .completion_update import update_details

        return {
            **current,
            "update": update_details(service, current, current["update_plan"]),
        }
    if (
        operation in {"advance", "recheck"}
        and status in RUNNING
        and worker_alive(current)
    ):
        return current
    if (operation in {"advance", "recheck"} and status in ACTIVE | {"verified"}) or (
        operation == "resume" and status == "paused"
    ):
        return _preflight(service, current, advance_search=operation in {"advance", "resume"})
    transitions = {
        "pause": (ACTIVE, "paused"),
        "cancel": (ACTIVE | {"paused"}, "cancelled"),
        "archive": (
            {"cancelled", "paused", "verified", "installed", "needs_update"},
            "archived",
        ),
    }
    allowed, target = transitions.get(operation, (set(), None))
    require(status in allowed, "這項補強工作目前無法執行指定操作。")
    return {**current, "status": target}


def _show_case_strategy(review):
    if review["requires_selection"]:
        choices_text = [
            f"{index}. {item['label']}" + ("（預設）" if item["id"] == review["default_strategy"] else "")
            for index, item in enumerate(review["strategies"], 1)
        ]
        review["display_text"] += "\n\n看完以上文字案例後選擇\n" + "\n".join(choices_text)
    else:
        chosen = next((item["label"] for item in review["strategies"]
                       if item["id"] == review["selected_strategy"]), None)
        if chosen:
            review["display_text"] += "\n\n已保存驗收方式「" + chosen + "」。"


def _set_case_strategy(service, live, mode, scope_hash, user_text, *, reuse_review=False):
    review = live.get("case_review", {})
    require(
        live["intent"] == "install" and review.get("strategies")
        and isinstance(scope_hash, str) and scope_hash == review["scope_hash"]
        and mode in tuple(item["id"] for item in review["strategies"])
        and (mode == "synthetic_trial" or live.get("trial", {}).get("outcome") != "failed"),
        "請先展示目前的文字案例並取得實際選擇。已失敗的試做須先處理。",
    )
    updated = {**live, "case_strategy": {"mode": mode, "scope_hash": scope_hash, "user_text": user_text}}
    if live.get("design_choice_changes"):
        updated["design_choice_changes"] = [
            row for row in live["design_choice_changes"] if row["key"] != "case_strategy"
        ]
    if (
        reuse_review and mode == "synthetic_trial" and live["status"] == "ready_for_trial"
        and review["requires_selection"]
    ):
        # The same startup request has already checked these cases for synthetic trial.
        updated["case_review"] = {
            **review, **case_review(live["case_coverage"], live["gaps"]),
            "selected_strategy": mode, "requires_selection": False,
        }
        _show_case_strategy(updated["case_review"])
        return updated
    return _preflight(service, updated)


def _submit(service, current, payload):
    from .host_preparation import ACTIONS
    from .host_preparation import submit as submit_host_setup

    action = payload.get("action", "select_adapter")
    if action in ACTIONS:
        require(current["status"] not in RUNNING and (
            current["status"] not in {"paused", "cancelled", "archived"} or action == "reconcile_host_preparation"
        ), "目前工作狀態不可派送宿主配置。")
        return submit_host_setup(service, current, payload)
    require(
        current["status"] in (ACTIVE - RUNNING) | {"needs_update"},
        "請先恢復或等待這項補強工作。",
    )
    if action == "propose_toolchain":
        return _suggest_toolchain(service, current, payload)
    if action == "propose_bindings":
        from .binding_options import research

        live = _preflight(service, current)
        return _preflight(service, research(live, payload.get("proposals")))
    if action == "propose_cases":
        return _batch_cases(service, _preflight(service, current), payload, confirm=False)
    if action == "complete_local_adapter":
        from .adapter_development import finish_local

        live = _preflight(service, current)
        return _preflight(service, finish_local(service, live, payload))
    if action in {"compare_update", "activate_update"}:
        from .completion_update import submit_update

        return submit_update(service, current, payload)
    if action == "attach_fixture":
        requested = payload.get("requested_path")
        if requested is not None:
            live = _preflight(service, current)
            gap = next(
                (item for item in live["gaps"] if item["id"] == payload.get("gap_id")),
                None,
            )
            require(
                gap
                and gap["scope_hash"] == payload.get("scope_hash")
                and isinstance(requested, str)
                and requested in set(fixture_references(gap.get("draft"))),
                "請確認這個素材對應目前驗收案例要求的檔案位置。",
            )
        fixture = attach_fixture(service, current, payload.get("source"), requested)
        return _preflight(
            service,
            {
                **current,
                "fixtures": {**current.get("fixtures", {}), fixture["id"]: fixture},
            },
        )
    if action == "adopt_revision":
        return _adopt_revision(service, current, payload)
    if action == "replace_source":
        require(
            current["status"] == "needs_source"
            and payload.get("scope_hash") == current["gaps"][0]["scope_hash"]
            and isinstance(payload.get("archive"), str)
            and bool(payload["archive"].strip()),
            "請指定這一項缺口的新藍圖附件。",
        )
        return _receive_source(service, current, payload["archive"], None)
    if action == "complete_adapter_cases":
        live = _preflight(service, current)
        return _supply_adapter_cases(service, live, _scoped_gap(live, payload), payload)
    require(
        isinstance(payload.get("user_text"), str)
        and 0 < len(payload["user_text"].strip()) <= 4000,
        "請附上使用者實際的補強答覆。",
    )
    live = _preflight(service, current)
    if action == "choose_case_strategy":
        return _set_case_strategy(service, live, payload.get("mode"), payload.get("scope_hash"), payload["user_text"])
    if action == "select_bindings":
        return _select_bindings(service, live, payload)
    if action == "confirm_cases":
        return _batch_cases(service, live, payload, confirm=True)
    gap = _scoped_gap(live, payload)
    if action == "complete_case":
        return _supply_case(service, live, gap, payload)
    if action == "retry_trial":
        require(action in gap["actions"], "此試做結果需要修訂或補件。")
        return _preflight(
            service, {**live, "trial": {}, "retry_answer": payload["user_text"]}
        )
    if action == "provide_recipe":
        from .recipe import compile_plan

        require(action in gap["actions"], "目前缺口不接受線性流程執行方案。")
        resolution, cases = payload.get("resolution"), payload.get("cases")
        require(
            isinstance(resolution, dict)
            and isinstance(cases, list)
            and 1 <= len(cases) <= 20,
            "請提供完整執行方案與 1–20 組案例。",
        )
        compile_plan(
            service.install_workflow(draft_id=live["draft_id"])["source"], resolution
        )
        return _preflight(
            service,
            {
                **live,
                "legacy_recipe": {"resolution": resolution, "cases": cases},
                "recipe_confirmation": payload["user_text"],
            },
        )
    require(action in ("select_adapter", "decline_adapter"), "不支援這項補強回覆。")
    return _preflight(service, _adapter_selection(live, gap, payload, action))


def _scoped_gap(state, payload):
    gap = next((row for row in state["gaps"] if row["id"] == payload.get("gap_id")), None)
    if gap is None or gap["scope_hash"] != payload.get("scope_hash"):
        raise FlowError("REVISION_CONFLICT", "缺口或候選已改變，請先重驗。")
    return gap


def _supply_adapter_cases(service, live, gap, payload):
    from ..graph.qualification import validate_adapter_cases

    require("complete_adapter_cases" in gap["actions"], "目前缺口沒有等待 Adapter 測試案例。")
    node, cases = gap["location"], payload.get("cases")
    validate_adapter_cases(service.workspace, live["draft_id"], node, cases)
    updated = {
        **live,
        "adapter_case_supplies": {**live.get("adapter_case_supplies", {}), node: cases},
    }
    if "user_text" in payload:
        reply = payload["user_text"]
        require(isinstance(reply, str) and 0 < len(reply.strip()) <= 4000, "補強答覆格式無效。")
        updated["adapter_case_confirmation"] = {
            **live.get("adapter_case_confirmation", {}), node: reply,
        }
    return _preflight(service, updated)


def _adapter_selection(state, gap, payload, action):
    require(
        gap["kind"] == "capability" and not gap.get("requires_design_revision"),
        "替換已指定的工具須先確認修訂藍圖。"
    )
    candidate = next(
        (
            row
            for row in gap.get("candidates", [])
            if row["adapter"] == payload.get("adapter")
            and (action == "decline_adapter" or row["allowed"])
        ),
        None,
    )
    require(candidate is not None, "請選擇目前已觀測且有使用權限的 Adapter。")
    choice = {
        "adapter": candidate["adapter"],
        "environment_fingerprint": candidate["environment_fingerprint"],
        "scope_hash": gap["scope_hash"],
        "user_text": payload["user_text"],
        **({"toolchain_plan": candidate["toolchain_plan"]} if candidate.get("toolchain_plan") else {}),
    }
    node = gap["location"]
    choices = dict(state.get("adapter_choices", {}))
    declined = dict(state.get("declined_adapters", {}))
    refusals = dict(declined.get(node, {}))
    if action == "decline_adapter":
        refusals[candidate["adapter"]] = choice
        if choices.get(node, {}).get("adapter") == candidate["adapter"]:
            choices.pop(node)
    else:
        refusals.pop(candidate["adapter"], None)
        choices[node] = choice
    declined[node] = refusals
    return {**state, "adapter_choices": choices, "declined_adapters": declined}


def _select_bindings(service, live, payload, *, reviewed_texts=None):
    from pydantic import ValidationError

    from .binding_options import BindingSelection

    rows = payload.get("selections")
    require(isinstance(rows, list) and 0 < len(rows) <= (len(live["gaps"]) if reviewed_texts else 50),
            "請勾選至少一項工具方案。")
    gaps = {gap["id"]: gap for gap in live["gaps"]}
    answers = dict(live.get("binding_selections", {}))
    seen = set()
    answered_nodes = set()
    for raw in rows:
        try:
            selection = BindingSelection.model_validate(raw)
        except ValidationError as error:
            raise FlowError("INVALID_CONFIGURATION", "工具選擇格式無效。") from error
        gap = gaps.get(selection.gap_id, {})
        binding = gap.get("binding_options")
        if not binding or selection.scope_hash != gap["scope_hash"]:
            raise FlowError("REVISION_CONFLICT", "工具候選已改變，請先重讀目前提案。")
        require(selection.gap_id not in seen, "每個能力只能勾選一項工具方案。")
        seen.add(selection.gap_id)
        option = next((row for row in binding["options"] if row["id"] == selection.option_id), None)
        require(option and option.get("selectable", True), "請選擇目前可採用的工具方案。")
        key = gap["location"]
        answered_nodes.add("tool:" + key)
        user_text = reviewed_texts[selection.gap_id] if reviewed_texts is not None else payload["user_text"]
        answers[key] = {
            "option_id": option["id"], "scope_hash": selection.scope_hash,
            "user_text": user_text,
        }
        if option["approach"] == "observed_preparation":
            answers[key].update(preparation_id=option["preparation_id"], adapter=option["adapter"])
        if option["approach"] == "observed_adapter":
            live = _adapter_selection(
                live, gap, {"user_text": user_text, "adapter": option["adapter"]}, "select_adapter"
            )
        elif key in live.get("adapter_choices", {}):
            live = {**live, "adapter_choices": {
                node: choice for node, choice in live["adapter_choices"].items() if node != key
            }}
    updated = {**live, "binding_selections": answers}
    if live.get("design_choice_changes"):
        updated["design_choice_changes"] = [
            row for row in live["design_choice_changes"] if row["key"] not in answered_nodes
        ]
    return _preflight(service, updated)


def _suggest_toolchain(service, current, payload):
    from pydantic import ValidationError
    from routinekeel_contracts.graph_validator import validate_blueprint
    from routinekeel_contracts.pattern_composition import (
        graph_requirements,
        graph_task_paths,
    )

    from ..graph.capabilities import capability_observation
    from ..graph.toolchain_plan import (
        chain_candidate,
        normalize_suggestion,
        observed_tools,
    )

    live = _preflight(service, current)
    gap = next((item for item in live["gaps"] if item["id"] == payload.get("gap_id")), None)
    require(gap is not None and gap["scope_hash"] == payload.get("scope_hash")
            and "propose_toolchain" in gap["actions"], "請指向目前可提出工具鏈的能力缺口。")
    graph, _ = validate_blueprint(service.install_workflow(draft_id=live["draft_id"])["source"]["graph"])
    node = gap["location"]
    task, rule = graph_task_paths(graph)[node], graph_requirements(graph)[node]
    inventory, observation = capability_observation(service.workspace.root)
    require(gap["toolchain_planning"]["observation_id"] == observation["id"], "工具清冊已更新，請重讀缺口。")
    operations = list(observed_tools(service.workspace.root, inventory))
    try:
        plan = normalize_suggestion(payload.get("proposal"), task, rule, operations, offline=live["offline"])
    except ValidationError as exc:
        raise FlowError("INVALID_CONFIGURATION", "工具鏈提案格式不符。") from exc
    candidate, _binding = chain_candidate(
        task, rule, plan, operations, graph.workflow.model_dump(mode="json"), service.workspace.root,
        offline=live["offline"],
    )
    suggestions = dict(live.get("toolchain_suggestions", {}))
    previous = suggestions.get(node, [])
    plan = candidate["toolchain_plan"]
    if all(row["plan_id"] != plan["plan_id"] for row in previous):
        require(len(previous) < 5, "這個需求已有五項提案，請先評估現有候選。")
        suggestions[node] = [*previous, plan]
    return _preflight(service, {**live, "toolchain_suggestions": suggestions})


def _supply_case(service, state, gap, payload):
    require("complete_case" in gap["actions"], "已確認案例的變更須先修訂藍圖。")
    graph = service.install_workflow(draft_id=state["draft_id"])["source"]["graph"]
    case = payload.get("case")
    check_case(service.workspace.root, graph, case)
    supplements = {
        **state.get("case_supplies", {}),
        gap["location"]: {
            "case": case,
            "user_text": payload["user_text"],
            "scope_hash": gap["scope_hash"],
        },
    }
    return _preflight(service, {**state, "case_supplies": supplements})


def _batch_cases(service, live, payload, *, confirm):
    field = "cases" if confirm else "proposals"
    entries = payload.get(field)
    require(isinstance(entries, list) and 0 < len(entries) <= 20, "請提供本輪可執行的驗收案例。")
    graph = service.install_workflow(draft_id=live["draft_id"])["source"]["graph"]
    gaps = {gap["id"]: gap for gap in live["gaps"] if gap["kind"] == "case"}
    proposals = dict(live.get("case_proposals", {}))
    supplies = dict(live.get("case_supplies", {}))
    seen = set()
    for entry in entries:
        require(isinstance(entry, dict) and isinstance(entry.get("gap_id"), str), "驗收補件識別無效。")
        gap = gaps.get(entry["gap_id"], {})
        action = "confirm_cases" if confirm else "propose_cases"
        if gap.get("scope_hash") != entry.get("scope_hash") or action not in gap.get("actions", []):
            raise FlowError("REVISION_CONFLICT", "案例或補件範圍已變更，請重新讀取。")
        key = gap["location"]
        require(key not in seen, "同一案例在這一批只能提交一次。")
        seen.add(key)
        case = proposals[key] if confirm else entry.get("case")
        check_case(service.workspace.root, graph, case)
        if confirm:
            supplies[key] = {"case": case, "user_text": payload["user_text"], "scope_hash": gap["scope_hash"]}
            proposals.pop(key)
        else:
            proposals[key] = case
    return _preflight(service, {**live, "case_proposals": proposals, "case_supplies": supplies})


def _revision_preview(service, current, draft_id):
    base = service.install_workflow(draft_id=current["draft_id"])["source"].get("graph")
    candidate = service.install_workflow(draft_id=draft_id)["source"].get("graph")
    require(
        base
        and candidate
        and candidate["workflow"]["id"] == base["workflow"]["id"]
        and candidate["workflow"]["revision"] > base["workflow"]["revision"]
        and candidate["provenance"].get("lineage", {}).get("base_source_hash")
        == current["draft_id"]
        and candidate["provenance"].get("design_review"),
        "請先從 Studio 匯出已確認、且源自目前藍圖的較新修訂。",
    )
    changed = {
        key: {"from": base.get(key), "to": candidate.get(key)}
        for key in sorted(base.keys() | candidate.keys())
        if key != "provenance" and base.get(key) != candidate.get(key)
    }
    result = {
        "work_id": current["work_id"],
        "source": current["draft_id"],
        "candidate": draft_id,
        "changes": changed,
    }
    return {**result, "scope_hash": digest(result)}


def _adopt_revision(service, current, payload):
    preview = _revision_preview(service, current, payload.get("draft_id"))
    require(
        preview["scope_hash"] == payload.get("scope_hash")
        and isinstance(payload.get("user_text"), str)
        and 0 < len(payload["user_text"].strip()) <= 4000,
        "請確認這次藍圖修訂的實際差異。",
    )
    state = {
        key: value
        for key, value in current.items()
        if key
        not in {
            "case_supplies",
            "case_proposals",
            "case_strategy",
            "adapter_choices",
            "declined_adapters",
            "binding_selections",
            "binding_research",
            "qualification",
            "environment_lock",
            "adapter_case_supplies",
            "adapter_case_confirmation",
            "design_choice_changes",
            "candidate",
            "trial",
            "update_plan",
        }
    }
    return _preflight(
        service,
        {
            **state,
            "draft_id": preview["candidate"],
            "design_revision": {
                "scope_hash": preview["scope_hash"],
                "user_text": payload["user_text"],
            },
        },
    )


def _continue_as_install(service, store, current, origin):
    source = origin or {}
    work_id = (current.get("origin") or {}).get("workflow_design_id")
    receipt_id = source.get("installation_intent_receipt_id")
    require(work_id and work_id == source.get("workflow_design_id") and receipt_id,
            "只有原工作取得安裝核准後才能切換交付意圖。")
    design = store.read(work_id, read_only=True)
    approval = design.get("installation_intent_approval") or {}
    require(design["intent"] == "install" and design.get("completion_id") == current["work_id"]
            and design.get("source_id") == current["draft_id"] == approval.get("source_id")
            and approval.get("workspace") == str(service.workspace.root)
            and design.get("approval_receipts", {}).get("installation_intent_approval") == receipt_id,
            "安裝核准與原工作、工作區或封存來源不符。")
    require(current["intent"] == "build" and current["status"] in {"needs_input", "ready_for_trial"}
            and current["workflow_id"] not in service.workspace.discover(read_only=True),
            "原候選的狀態已改變，請沿原工作重查。")
    updated = {**current, "intent": "install", "installation_intent_receipt_id": receipt_id}
    review = current.get("case_review") or {}
    if (review.get("scope_hash") and any(row.get("intent") is not None for row in current.get("case_coverage", []))
            and not current.get("case_strategy") and current.get("trial", {}).get("outcome") != "failed"):
        updated["case_strategy"] = {
            "mode": "observe_runtime", "scope_hash": review["scope_hash"],
            "approval_receipt_id": receipt_id, "source": "first_install_default",
        }
    result = _preflight(service, updated)
    if current.get("trial", {}).get("outcome") == "failed":
        result["trial"] = {**current["trial"], "key": trial_key(service, result)}
        return _preflight(service, result)
    return result


def completion(service, operation, work_id=None, payload=None, *, origin=None):
    require(operation in COMPLETION_OPERATIONS, "未支援的藍圖補強操作。")
    require(payload is None or isinstance(payload, dict), "補強參數須為物件。")
    payload = dict(payload or {})
    if operation in {"host_contract", "skill_section"}:
        from .host_skill import skill_index, skill_section

        require(work_id is None, "內建技能指引不需提供工作識別碼。")
        if operation == "skill_section":
            return skill_section(payload, service.workspace.root)
        require(not payload, "宿主契約查詢不需提供額外參數。")
        return {"host_skill": skill_index("delivery")}
    runtime = service.workspace.runtime
    store = CompletionStore(runtime)
    if operation == "find":
        draft_id, intent = payload.get("draft_id"), payload.get("intent", "install")
        require(work_id is None and set(payload) <= {"draft_id", "intent"}
                and isinstance(draft_id, str) and re.fullmatch(r"[a-f0-9]{64}", draft_id)
                and intent in ("install", "build"), "請使用實際匯入的草稿識別碼查詢補強工作。")
        return {"draft_id": draft_id, "intent": intent, "works": store.for_draft(draft_id, intent)}
    if operation != "start":
        require(
            isinstance(work_id, str)
            and re.fullmatch(r"completion_[0-9a-f]{32}", work_id),
            "補強工作識別碼無效。",
        )
    if operation in {"status", "history"}:
        require(not payload, "查詢補強狀態只接受工作識別碼。")
        if operation == "history":
            return store.history(work_id)
        current = store.read(work_id, read_only=True)
        if current["status"] in RUNNING:
            from .completion_delivery import trial_progress

            return {**current, "trial_progress": trial_progress(service, current)}
        if current.get("binding_request") or (current.get("origin") or {}).get("foreach_binding"):
            from .binding_operations import BindingOperations

            progress = BindingOperations.for_work(runtime, current).results(limit=32)
            return {**current, "binding_progress": [
                {key: row[key] for key in ("operation_id", "kind", "status", "generation")}
                for row in progress
            ]}
        return current
    if operation == "preview_revision":
        require(set(payload) == {"draft_id"}, "請指定已從 Studio 匯入的修訂識別碼。")
        return _revision_preview(service, store.read(work_id), payload["draft_id"])

    request_id = payload.get("request_id")
    require(
        isinstance(request_id, str)
        and 0 < len(request_id.strip()) <= 128
        and not request_id.startswith("internal:"),
        "請提供補強請求識別碼。",
    )
    if operation == "start":
        require(work_id is None, "建立補強工作時由底座分配識別碼。")
        work_id = "completion_" + digest(request_id)[:32]
    request_hash = digest([operation, payload] if origin is None else [operation, payload, origin])
    if operation in {"pause", "cancel"}:
        return _drive_completion(service, operation, work_id, payload, request_id, request_hash, origin)
    with runtime.state_lock("blueprint-binding-drive:" + work_id, timeout=10):
        return _drive_completion(service, operation, work_id, payload, request_id, request_hash, origin)


def _drive_completion(service, operation, work_id, payload, request_id, request_hash, origin):
    runtime = service.workspace.runtime
    store = CompletionStore(runtime)
    lock_key = "blueprint-completion:" + work_id
    with runtime.lock(lock_key, timeout=10):
        replay = store.replay(work_id, request_id, request_hash)
        if replay is not None:
            return replay
        current = store.observe(work_id) if operation == "start" else store.read(work_id, read_only=True)
        in_progress = (current or {}).get("binding_request") or {}
        if in_progress and (current.get("origin") or {}).get("foreach_binding") and operation not in {"pause", "cancel"}:
            from .binding_operations import BindingOperations

            BindingOperations.for_work(runtime, current).reclaim_interrupted()
        if in_progress.get("request_id") == request_id:
            if in_progress.get("request_hash") != request_hash:
                raise FlowError("REVISION_CONFLICT", "同一補強請求識別碼已用於其他內容。")
            updated = _preflight(service, current)
        elif operation == "start":
            if current is not None and current["start_hash"] != request_hash:
                raise FlowError("REVISION_CONFLICT", "同一補強啟動請求已用於其他內容。")
            if current:
                updated = _preflight(service, current)
            else:
                updated = {
                    **_start(service, payload, work_id, origin=origin),
                    "start_hash": request_hash,
                }
                if origin is not None and origin.get("workflow_design_id") and updated.get("draft_id"):
                    updated = _apply_workflow_choices(service, updated, origin, reuse_review=True)
        else:
            if (
                type(payload.get("expected_revision")) is not int
                or payload["expected_revision"] != current["revision"]
            ):
                raise FlowError(
                    "REVISION_CONFLICT", "補強工作已更新，請先重新讀取狀態。"
                )
            if operation == "submit" and payload.get("action") == "continue_as_install":
                updated = _continue_as_install(service, store, current, origin)
            else:
                updated = _change(service, current, operation, payload)
            if (operation == "submit" and payload.get("action") == "adopt_revision" and origin is not None
                    and origin.get("workflow_design_id")):
                updated = _apply_workflow_choices(service, updated, origin)
    revision = current["revision"] if current else 0
    pending = {"request_id": request_id, "request_hash": request_hash}

    def save_locked(state, identifier=None):
        nonlocal revision
        latest = store.observe(work_id)
        if (latest["revision"] if latest else 0) != revision:
            raise FlowError("REVISION_CONFLICT", "補強工作已更新，請先重新讀取狀態。")
        state = dict(state)
        state.pop("binding_request", None)
        if identifier is None:
            state["binding_request"] = pending
        revision += 1
        value = {
            **state,
            "revision": revision,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        return store.save(value, identifier or f"internal:{revision}", request_hash)

    def record(state, identifier=None):
        with runtime.lock(lock_key, timeout=10):
            return save_locked(state, identifier)

    dispatch = updated.pop("_host_dispatch", None)
    if dispatch is not None:
        return {**record(updated, request_id), "host_dispatch": dispatch}
    should_drive = operation in {"start", "advance", "submit", "recheck", "resume"} and updated["status"] not in {
        "paused", "cancelled", "archived", "installed",
    }
    if should_drive:
        updated = _advance_bindings(service, updated, record, retry=operation == "recheck")
    with runtime.lock(lock_key, timeout=10):
        if should_drive:
            updated = queue_trial(service, updated, save_locked)
        return save_locked(updated, request_id)


def _advance_bindings(service, state, record, *, retry):
    if binding_batch_rollback() or not _has_preparation(state):
        state = _prepare(service, state, record, retry=retry)
        return _qualify(service, state, record, retry=retry)

    from concurrent.futures import ThreadPoolExecutor

    record({**state, "status": "preparing"})
    # Each branch persists its own operations. Commit only the joined view to the work revision.
    def child_checkpoint(_state):
        return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        prepare = pool.submit(_prepare, service, state, child_checkpoint, retry=retry)
        qualify = pool.submit(_qualify, service, state, child_checkpoint, retry=retry)
        prepared, qualified = prepare.result(), qualify.result()
    merged = _preflight(service, {
        **prepared,
        "qualification": qualified.get("qualification", {}),
        "environment_lock": qualified.get("environment_lock"),
    })
    return _qualify(service, merged, record)
