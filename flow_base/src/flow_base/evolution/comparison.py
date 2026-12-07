from time import monotonic

from ..blueprints.source import require
from ..outputs import reject_links
from ..runtime import digest, read_json
from .proposals import append


def case_content(root, value):
    if isinstance(value, list):
        return [case_content(root, item) for item in value]
    if isinstance(value, dict):
        if value.keys() == {"$file"}:
            from ..blueprints.trial import fixture_path
            from ..runtime import sha256

            return {"$file_sha256": sha256(fixture_path(root, value["$file"]))}
        return {k: case_content(root, v) for k, v in value.items()}
    return value


def case_id(case):
    return digest([case.get("inputs"), case.get("config", {}), case.get("replies", [])])


def unique(cases, *, allow_expected_error=False):
    by_key = {}
    require(isinstance(cases, list), "比較案例須為清單")
    for case in cases:
        require(
            isinstance(case, dict)
            and isinstance(case.get("inputs"), dict)
            and (isinstance(case.get("expected"), dict)
                 or allow_expected_error and isinstance(case.get("expected_error"), str)),
            "比較案例需要輸入與獨立預期結果",
        )
        key = case_id(case)
        require(key not in by_key or by_key[key] == case, "同一案例包含不一致的判準")
        by_key[key] = case
    return list(by_key.values())


def replay(service, key, cases, *, coverage=None, offline=False, deadline=None, output_hashes=False,
           collect_cases=False, expected_binding=None, expected_cases_sha256=None):
    from ..runtime import FlowError

    try:
        binding = (service.resolve_blueprint_capabilities(key, offline=True) if offline
                   else service.resolve_blueprint_capabilities(key))
        require(binding["status"] == "ready", "比較所需工具有缺口")
        require(expected_binding is None or binding["fingerprint"] == expected_binding, "比較時綁定已變更。")
        if offline and not collect_cases:
            from ..efficiency.paired_trial import isolated_bindings

            require(isolated_bindings(binding["bindings"]), "自動比較只執行可隔離的本機無副作用綁定。")
        resolution = {"capability_fingerprint": binding["fingerprint"]}
        if coverage is None and not offline and not collect_cases:
            build = service.install_workflow(draft_id=key, resolution=resolution, cases=cases)
        else:
            from ..blueprints.installer import verify

            build = verify(service.workspace, key, resolution, cases, coverage=coverage, offline=offline,
                           deadline=deadline, collect_cases=collect_cases, plan_in_trial=collect_cases,
                           expected_cases_sha256=expected_cases_sha256)
    except FlowError as exc:
        from ..blueprints.installer import draft_dir

        failed_id = exc.details.get("build_id")
        observations = []
        outcomes = []
        if failed_id:
            artifact = (
                draft_dir(service.workspace, key) / "builds" / failed_id / "trial-failure.json"
            )
            if artifact.is_file():
                evidence = read_json(artifact)
                observations = evidence.get("measurements", [])
                outcomes = evidence.get("case_observations", [])
        return {
            "passed": False,
            "error": exc.code,
            "reason": exc.details.get("reason", str(exc)),
            "case_count": len(cases),
            "build_id": exc.details.get("build_id"),
            "observed_case_count": len(observations),
            "measurement": "local_trial" if observations else "not_available",
            **{
                field: _total([row.get(field) for row in observations]) if observations else None
                for field in ("review_count", "cost_micro_usd", "model_calls")
            },
            **({"case_observations": outcomes} if collect_cases else {}),
        }
    trials = build["evidence"]["cases"]
    outcomes = build["evidence"].get("case_observations", [])
    return {
        "passed": True,
        "archive": build["archive"],
        "archive_hash": build["archive_sha256"],
        "build_id": build["build_id"],
        "install_hash": build["install_hash"],
        "receipt": build["builder_receipt"],
        "case_count": len(trials),
        "review_count": sum(
            sum(
                w["kind"]
                in {"human", "review", "authorize_external", "iteration_review", "route_review"}
                for w in r["simulated_host_and_review"]
            )
            for r in trials
        ),
        "model_calls": _total([r["usage"]["model_calls"] for r in outcomes or trials]),
        "cost_micro_usd": _total([r["usage"]["cost_micro_usd"] for r in outcomes or trials]),
        "measurement": "local_trial",
        **({"case_observations": outcomes} if collect_cases else {}),
        **({"output_hashes": [r.get("observed_outputs_hash") for r in trials]} if output_hashes else {}),
    }


def _total(values):
    return sum(values) if all(value is not None for value in values) else None


def _candidate_coverage(service, key, work_id):
    from ..blueprints.completion_store import CompletionStore
    from ..blueprints.installer import checked_candidate, draft_dir

    work = CompletionStore(service.workspace.runtime).read(work_id)
    require(work["status"] == "needs_update" and work["draft_id"] == key, "候選與補強工作不符。")
    candidate = work["candidate"]
    folder = draft_dir(service.workspace, key) / "builds" / candidate["build_id"]
    record, *_ = checked_candidate(service.workspace, folder, candidate["install_hash"])
    return read_json(folder / "completion-cases.json") if record.get("completion_cases") else None


def _baseline_coverage(service, state, graph):
    from routinekeel_contracts.graph_trials import trial_case_gaps

    from ..blueprints.installer import checked_candidate, draft_dir
    from ..package_updates import _read_archive

    if not trial_case_gaps(graph["quality_contract"].get("golden_cases"), graph["outputs"]):
        return None
    folder = draft_dir(service.workspace, state["base_source_hash"]) / "builds"
    reject_links(folder)
    for path in sorted(folder.glob("*/verification.json"), reverse=True):
        reject_links(path)
        candidate = read_json(path)
        if candidate.get("status") != "verified" or not candidate.get("completion_cases"):
            continue
        archive = path.parent / "workflow.zip"
        if not archive.is_file():
            continue
        manifest, *_ = _read_archive(archive)
        if manifest.sha256 != state["base_wheel_hash"]:
            continue
        record, manifest, *_ = checked_candidate(service.workspace, path.parent, candidate["install_hash"])
        if manifest.sha256 == state["base_wheel_hash"] and record["draft_id"] == state["base_source_hash"]:
            return read_json(path.parent / "completion-cases.json")
    require(False, "正式版缺少可對應已安裝內容的案例證據，請補齊回歸來源。")


def _regression_cases(root, graph, coverage):
    if coverage is None:
        return unique(graph["quality_contract"]["golden_cases"])
    from ..blueprints.completion_cases import trial_cases

    return unique(trial_cases(root, graph, coverage))


def compare(service, folder, state, baseline, params, *, historical=False):
    source = service.install_workflow(draft_id=state["candidate_key"])["source"]
    local_import = False
    if state.get("design_work_id"):
        from ..blueprints.completion_store import CompletionStore

        design = CompletionStore(service.workspace.runtime).observe(state["design_work_id"]) or {}
        local_import = bool(
            design.get("import_binding_scope")
            and design.get("source_id") == state["candidate_key"]
            and design.get("base_version", {}).get("source_sha256") == state["base_source_hash"]
        )
    require(
        local_import or source["graph"]["provenance"].get("lineage")
        == {"base_source_hash": state["base_source_hash"], "improvement_id": state["proposal_id"]},
        "候選藍圖與改善提案或原版本不符",
    )
    workspace = service.workspace.root
    old_coverage = _baseline_coverage(service, state, baseline)
    new_coverage = (
        _candidate_coverage(service, state["candidate_key"], params["completion_work_id"])
        if "completion_work_id" in params else None
    )
    old = _regression_cases(workspace, baseline, old_coverage)
    new = _regression_cases(workspace, source["graph"], new_coverage)
    efficiency = state.get("efficiency_repair")
    recorded = (efficiency or {}).get("recorded_baseline")
    from ..efficiency.collection_repair import ACTION as COLLECTION_ACTION

    collection_fold = (efficiency or {}).get("action") == COLLECTION_ACTION
    if state.get("design_work_id") or efficiency:
        defects = unique(params.get("change_cases"))
        require(defects, "請提供本次流程變更的獨立驗收案例。")
    else:
        evidence_ids = {event["feedback_id"] for event in state["evidence"]}
        defect_cases = params["defect_cases"]
        require(
            isinstance(defect_cases, list)
            and all(
                isinstance(case, dict) and case.get("feedback_id") in evidence_ids
                for case in defect_cases
            ),
            "缺陷案例須指向本提案的實際回饋",
        )
        defects = unique(
            [{k: v for k, v in case.items() if k != "feedback_id"} for case in defect_cases]
        )
        require(defects, "請提供對應本次回饋的新缺陷案例")
    if "case_set_file" in params:
        from .versioned_comparison import compare_case_set

        return compare_case_set(service, folder, state, params, old, new, defects, old_coverage, new_coverage,
                                historical=historical)
    selected = service._path(params["holdout_file"], allow_external=False)
    reject_links(selected)
    require(
        selected.is_file()
        and selected.suffix == ".json"
        and selected.stat().st_size <= 2 * 1024**2,
        "未見資料須為本機案例 JSON",
    )
    held = unique(read_json(selected))
    seen = {digest(case_content(workspace, c["inputs"])) for c in old + new + defects}
    require(
        held and not any(digest(case_content(workspace, c["inputs"])) in seen for c in held),
        "未見案例與已用資料重疊",
    )
    require(
        isinstance(params.get("holdout_origin"), str)
        and params["holdout_origin"].strip()
        and params.get("unseen_by_proposer") is True,
        "請提供獨立資料來源及未提供給提案模型的記錄",
    )
    holdout_hash = digest(case_content(workspace, held))
    baseline_records = None
    if recorded:
        from ..efficiency.deterministic import (
            match_recorded_runs,
            without_model_replies,
        )

        node_path = recorded["node_path"]
        old, new, defects, held = (without_model_replies(cases, node_path) for cases in (old, new, defects, held))
    full = unique(old + new + defects + held)
    if recorded:
        baseline_records = match_recorded_runs(service.workspace, recorded, full, params.get("baseline_runs"))
    corpus_hash = digest(case_content(workspace, full))
    caps = params.get("limits", {})
    require(
        isinstance(caps, dict)
        and set(caps) <= {"review_count", "model_calls", "cost_micro_usd"}
        and all(type(v) is int and v >= 0 for v in caps.values()),
        "比較預算或人工負擔上限無效",
    )
    deadline = None
    if efficiency:
        seconds = params.get("max_compare_seconds", 300)
        require(type(seconds) is int and 1 <= seconds <= 300, "自動修正比較需要不超過 300 秒的上限。")
        caps = {**caps, "cost_micro_usd": 0}
        round_key = digest([state["candidate_key"], corpus_hash])
        rounds = state.get("efficiency_comparisons", [])
        require(len(rounds) < 2 and round_key not in rounds, "已比較相同案例或達兩輪上限，請檢視原提案。")
        state = append(folder, {**state, "efficiency_comparisons": [*rounds, round_key]}, "comparison_failed")
        deadline = monotonic() + seconds

    def checked_replay(key, cases, coverage):
        require(deadline is None or monotonic() < deadline, "自動比較已達時間上限。")
        return replay(service, key, cases, coverage=coverage, offline=bool(efficiency), deadline=deadline,
                      output_hashes=bool(recorded) or collection_fold)

    base_key = state["base_source_hash"]
    if baseline_records is not None:
        by_input = {receipt["input_hash"]: receipt for receipt in baseline_records["baseline_runs"]}

        def observed_cases(cases):
            scope = [(by_input[digest([case_content(workspace, case["inputs"]), case.get("config", {})])], case)
                     for case in cases]
            return {"passed": all(receipt["output_hash"] == digest(case["expected"]) for receipt, case in scope),
                    "case_count": len(cases), "model_calls": sum(row["model_calls"] for row, _ in scope),
                    "measurement": "recorded_model_runs"}

        prior = {group: observed_cases(cases) for group, cases in (("fixed", old), ("defects", defects), ("holdout", held))}
    elif collection_fold:
        original = checked_replay(base_key, full, old_coverage)
        prior = {"fixed": original}
    else:
        prior = {
            group: checked_replay(base_key, unique(old + extra), old_coverage)
            for group, extra in (("fixed", []), ("defects", defects), ("holdout", held))
        }
    candidate = checked_replay(state["candidate_key"], full, new_coverage)
    require(deadline is None or monotonic() < deadline, "自動比較已達時間上限。")
    require(digest(case_content(workspace, full)) == corpus_hash, "比較期間案例素材已改變")
    report = {
        "base": prior,
        "candidate": candidate,
        "base_hash": state["base_wheel_hash"],
        "holdout_origin": params["holdout_origin"],
        "holdout_hash": holdout_hash,
        "corpus_hash": corpus_hash,
        "fixed_count": len(old),
        "defect_count": len(defects),
        "holdout_count": len(held),
    }
    report["limits"] = caps
    if efficiency:
        report["efficiency_scope"] = {
            "action": efficiency["action"], "node_path": efficiency["node_path"],
            "finding_ref": efficiency["finding_ref"], "coverage": "recorded_model_runs" if recorded else "isolated_trial",
            "comparison_round": len(state["efficiency_comparisons"]),
        }
    eligible = (
        prior["fixed"]["passed"]
        and candidate["passed"]
        and all(candidate[k] <= v for k, v in caps.items())
    )
    if recorded or eligible and efficiency:
        if recorded:
            from ..efficiency.deterministic import recorded_comparison

            report["paired"] = recorded_comparison(baseline_records, full, candidate)
        elif collection_fold:
            original_hashes = original.get("output_hashes")
            equivalent = bool(original_hashes and len(original_hashes) == len(full)
                              and original_hashes == candidate.get("output_hashes"))
            report["paired"] = {
                "status": "observed" if equivalent else "different",
                "coverage": "isolated_output_equivalence",
                "case_count": len(full),
                "base_outputs": original_hashes,
                "candidate_outputs": candidate.get("output_hashes"),
            }
        else:
            from ..efficiency.paired_trial import paired_trial
            from ..runtime import canonical

            representative = max(defects, key=lambda case: len(canonical(case["inputs"])))
            report["paired"] = paired_trial(
                service, {"base": (base_key, prior["fixed"]), "candidate": (state["candidate_key"], candidate)},
                representative, deadline,
            )
        eligible = eligible and report["paired"]["status"] == "observed"
        require(digest(case_content(workspace, full)) == corpus_hash, "配對試做期間素材已變更。")
        if eligible:
            from ..blueprints.installer import draft_dir

            build = draft_dir(service.workspace, state["candidate_key"]) / "builds" / candidate["build_id"]
            report["efficiency_scope"].update(
                holdout_file=selected.relative_to(workspace).as_posix(),
                candidate_cases_hash=digest(case_content(workspace, read_json(build / "cases.json"))),
            )
    if eligible and state.get("base_wheel_hash") is not None:
        install = service.install_workflow(
            draft_id=state["candidate_key"],
            build_id=candidate["build_id"],
            install_hash=candidate["install_hash"],
        )
        require(install["status"] == "update_required", "候選必須對應原本的正式工作流")
        update = service.preview_workflow_update(candidate["archive"], task=state["workflow_id"])
        report.update(
            update_plan=update["plan_hash"],
            from_version=update["from_version"],
            to_version=update["to_version"],
        )
    return append(
        folder,
        {**state, "comparison": report, "comparison_hash": digest(report)},
        "compared" if eligible else "comparison_failed",
    )
