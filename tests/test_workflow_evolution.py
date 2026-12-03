import copy
import json
import os
from pathlib import Path

import pytest
from flow_base.runtime import FlowError
from test_graph_builder import data_graph, import_graph
from test_quality_feedback import decision


def test_numeric_tolerance_is_explicit_and_does_not_accept_a_different_type():
    from flow_base.blueprints.trial import matches

    expectation = {"$approx": {"value": 10.0, "absolute": 0.05}}
    assert matches({"rows": [10.05]}, {"rows": [expectation]}, None, tolerance=True)
    assert not matches(10.06, expectation, None, tolerance=True)
    assert not matches("10.0", expectation, None, tolerance=True)
    assert not matches(10.0, expectation, None)


def test_boundary_needs_observed_error_and_preserves_unknown_usage(tmp_path, monkeypatch):
    from flow_base.blueprints import trial

    cases = [{"inputs": {"text": value}, "expected_error": "WORKFLOW_CHECK_FAILED"} for value in ("a", "b", "c")]
    (tmp_path / "cases.json").write_text(json.dumps(cases), encoding="utf-8")

    def run(_root, _workflow, _case, index, _service, _results, measurements, *_args, **_kwargs):
        if index == 2:
            measurements.append({"case": index, "run_id": "run_fixture", "output_hash": None, "model_calls": None})
        raise FlowError("WORKFLOW_CHECK_FAILED" if index < 2 else "TIME_LIMIT", "fixture", case_executed=index > 0)

    monkeypatch.setattr(trial, "_exercise_case", run)
    result = trial.exercise(tmp_path, "synthetic", [], collect_cases=True)
    assert not result["passed"]
    assert [row["status"] for row in result["case_observations"]] == ["not_run", "passed", "failed"]
    assert result["case_observations"][2]["usage"]["model_calls"] is None
    assert [row["case"] for row in result["cases"]] == [1]


def test_paired_replay_rejects_changed_staged_fixture_before_execution(tmp_path, monkeypatch):
    from flow_base.blueprints import trial
    from flow_base.evolution.comparison import case_content, replay
    from flow_base.runtime import digest

    fixture = tmp_path / "fixtures/sample.txt"
    fixture.parent.mkdir()
    fixture.write_text("original synthetic bytes", encoding="utf-8")
    graph = data_graph()
    service, key, _ = import_graph(tmp_path, graph)
    cases = graph["quality_contract"]["golden_cases"] + [{**case("fixture"),
             "config": {"sample": {"$file": "fixtures/sample.txt"}}}]
    fingerprint = digest(case_content(tmp_path, cases))
    original = trial.stage_fixtures

    def stage(root, target, value):
        original(root, target, value)
        if isinstance(value, list) and (target / "fixtures/sample.txt").is_file():
            (target / "fixtures/sample.txt").write_text("different bytes", encoding="utf-8")

    monkeypatch.setattr(trial, "stage_fixtures", stage)
    result = replay(service, key, cases, offline=True, collect_cases=True, expected_cases_sha256=fingerprint)
    assert not result["passed"] and result["observed_case_count"] == 0
    assert "試做素材在匯入期間已變更" in result["reason"]
    assert fixture.read_text(encoding="utf-8") == "original synthetic bytes"


def test_holdout_compares_fixture_bytes_even_when_the_names_differ(tmp_path):
    from flow_base.evolution.comparison import case_content

    folder = tmp_path / "fixtures"
    folder.mkdir()
    (folder / "training.txt").write_bytes(b"same input")
    (folder / "blind.txt").write_bytes(b"same input")

    def identity(name):
        return case_content(tmp_path, {"sources": [{"$file": "fixtures/" + name}]})

    assert identity("training.txt") == identity("blind.txt")
    (folder / "blind.txt").write_bytes(b"unseen input")
    assert identity("training.txt") != identity("blind.txt")


def test_approved_profile_supplies_input_and_reuses_only_identical_pure_work(tmp_path):
    from flow_base.efficiency.graph import inspect_graph_usage
    from flow_base.efficiency.graph_work import graph_work_findings
    from flow_base.graph.session import GraphSession
    from flow_base.quality import save_profile
    from flow_base.runtime import read_json
    from test_graph_scheduler import diamond, setup

    graph = diamond()
    graph["quality_contract"]["personalization"] = {
        "parameters": {"cache_pure_tasks": {"type": "boolean"}, "text": {"type": "string"}}
    }
    runtime, plan, bindings = setup(tmp_path, graph)
    runtime.initialize()
    save_profile(
        runtime,
        plan["graph"],
        "local",
        0,
        {"cache_pure_tasks": True, "text": "default"},
        "approved",
        "同意設定",
    )
    plain_id = "run_" + "a" * 32
    plain = GraphSession.begin(runtime, plan, {"inputs": {"text": "default"}}, tmp_path, bindings,
                               key=plain_id[4:], run_id=plain_id)
    baseline = graph_work_findings({"graph": inspect_graph_usage(runtime, plain_id)})[-1]
    assert baseline["rule_id"] == "GRAPH-04" and baseline["verdict"] == "warning"
    assert baseline["evidence"]["groups"][0]["actual_executions"] == 2

    run_id = "run_" + "b" * 32
    view = GraphSession.begin(
        runtime,
        plan,
        {"inputs": {}, "profile_id": "local", "profile_revision": 1},
        tmp_path,
        bindings,
        key=run_id[4:],
        run_id=run_id,
    )
    state = read_json(GraphSession(runtime, view["session_id"]).path)
    assert view["outputs"] == plain["outputs"] == {"result": "DEFAULT"}
    assert any(h["evidence"]["kind"] == "local_cache" for h in state["history"])
    result = graph_work_findings({"graph": inspect_graph_usage(runtime, run_id)})[-1]
    group, = result["evidence"]["groups"]
    assert result["verdict"] == "pass" and group["actual_executions"] == group["verified_reuses"] == 1
    override = GraphSession.begin(
        runtime,
        plan,
        {"inputs": {"text": "override"}, "profile_id": "local", "profile_revision": 1},
        tmp_path,
        bindings,
    )
    assert override["outputs"] == {"result": "OVERRIDE"}


def case(text):
    return {
        "inputs": {"text": text},
        "expected": {"original": text, "upper": text.upper()},
    }


def test_failed_local_comparison_retains_observed_usage(tmp_path):
    from flow_base.evolution.comparison import replay

    graph = data_graph()
    graph["quality_contract"]["golden_cases"][0]["expected"]["upper"] = "wrong"
    svc, key, _ = import_graph(tmp_path, graph)
    denied = replay(svc, key, graph["quality_contract"]["golden_cases"])
    assert not denied["passed"] and denied["observed_case_count"] == 1
    assert denied["measurement"] == "local_trial" and denied["cost_micro_usd"] == 0


@pytest.mark.parametrize(("with_completion", "versioned"), [(False, False), (True, False), (False, True)],
                         ids=["existing-entry", "completion", "versioned-case-set"])
def test_compare_fixed_defect_and_holdout_before_switch_and_rollback(
    tmp_path, monkeypatch, workflow_design_review, with_completion, versioned,
):
    base = data_graph()
    base["nodes"][0]["capability"] = "text.copy"
    base["quality_contract"].update(golden_cases=[case("OK")], success_criteria=["交付原文與大寫"])
    svc, key, resolution = import_graph(tmp_path, base)
    build = svc.install_workflow(draft_id=key, resolution=resolution)
    svc.install_workflow(
        draft_id=key, build_id=build["build_id"], install_hash=build["install_hash"]
    )
    source = tmp_path / "job.json"
    source.write_text(json.dumps({"inputs": {"text": "bad"}}))
    result = svc.run_workflow_sync({"task": "graph_copy", "source": source})["blueprint"]
    assert result["outputs"]["upper"] == "bad"
    sid = result["session_id"]
    event, _ = decision(svc, sid, "correct", outputs=case("bad")["expected"])
    proposal = svc.workflow_evolution(
        sid,
        "propose",
        {
            "feedback_ids": [event["feedback_id"]],
            "category": "logic",
            "hypothesis": "大寫節點使用了複製",
            "impact": "交付大寫",
            "risk": "既有輸出可能改變",
            "request_id": "propose",
        },
    )

    def act(state, action, req, **params):
        return svc.workflow_evolution(
            sid,
            action,
            dict(
                proposal_id=state["proposal_id"],
                expected_revision=state["revision"],
                request_id=req,
                **params,
            ),
        )

    candidate = copy.deepcopy(base)
    other = svc.workflow_evolution(
        sid,
        "propose",
        {
            "feedback_ids": [event["feedback_id"]],
            "category": "goal",
            "hypothesis": "另一個目標",
            "impact": "調整成品",
            "risk": "舊結果會不同",
            "request_id": "other",
        },
    )
    rejected = act(other, "reject", "decline", user_text="維持原目標")
    assert rejected["phase"] == "rejected"
    candidate["workflow"].update(version="1.1.0", revision=2)
    candidate["nodes"][0]["capability"] = "text.upper"
    if with_completion:
        candidate["quality_contract"].update(
            golden_cases=["確認已知文字的原文與大寫"],
            case_recipes={"1": {
                "inputs": {"text": "OK"},
                "assertions": {
                    "original": {"input": "text", "operation": "identity"},
                    "upper": {"input": "text", "operation": "uppercase"},
                },
            }},
        )
    changed_goal = copy.deepcopy(candidate)
    changed_goal["workflow"]["goal"] = "其他目標"
    with pytest.raises(FlowError, match="目標"):
        act(
            proposal,
            "prepare",
            "changed-goal",
            graph=changed_goal,
            design={"rules": "保留原文"},
        )
    preview = act(proposal, "prepare", "design", graph=candidate, design={"rules": "保留原文"})
    preview = act(preview, "finalize", "finalize", design_id=preview["design_id"],
                  review=workflow_design_review(preview), draft_reply="初稿可進入定稿",
                  shown_sections={key: item["sha256"] for key, item in preview["review_sections"].items()})
    exported = act(
        preview,
        "export",
        "export",
        design_id=preview["design_id"],
        review_hash=preview["review_hash"],
        shown_sections={key: item["sha256"] for key, item in preview["review_sections"].items()},
        user_text="確認定稿並匯出",
    )
    held = tmp_path / "holdout.json"
    params = {
        "holdout_file": str(held),
        "holdout_origin": "獨立驗收資料",
        "unseen_by_proposer": True,
        "defect_cases": [{**case("bad"), "feedback_id": event["feedback_id"]}],
        "limits": {"review_count": 0, "cost_micro_usd": 0, "model_calls": 0},
    }
    if with_completion:
        from test_blueprint_completion import wait_completion

        started = svc.blueprint_completion("start", payload={
            "draft_id": exported["candidate_key"], "request_id": "complete-update", "intent": "install",
        })
        pending = wait_completion(svc, started)
        assert pending["status"] == "needs_update"
        held.write_text(json.dumps([case("fresh")]))
        compared = svc.blueprint_completion("submit", pending["work_id"], {
            "request_id": "compare-from-completion", "expected_revision": pending["revision"],
            "action": "compare_update", "scope_hash": pending["update"]["scope_hash"], "comparison": params,
        })
        assert compared["update"]["phase"] == "compared"
        assert compared["update"]["comparison"]["candidate"]["case_count"] == 3
        assert svc.describe_workflow("graph_copy")["version"] == "1.0.0"
        installed = svc.blueprint_completion("submit", compared["work_id"], {
            "request_id": "activate-from-completion", "expected_revision": compared["revision"],
            "action": "activate_update", "scope_hash": compared["update"]["scope_hash"],
            "user_text": "正式採用通過回歸的版本",
        })
        assert installed["installation"]["update_id"]
        assert svc.describe_workflow("graph_copy")["version"] == "1.1.0"
        return
    if versioned:
        from flow_base.evolution.case_sets import registry

        dataset = tmp_path / "case-set.json"
        document = {"schema_version": 1, "id": "copy-cases", "version": "1.0.0", "origin": "local synthetic examples",
                    "unseen_by_proposer": True, "fixed": [], "holdout": [], "boundary": [case("")]}
        suite_params = {key: value for key, value in params.items() if not key.startswith("holdout_")}

        def suite_args(state, **parts):
            dataset.write_text(json.dumps({**document, **parts}), encoding="utf-8")
            shown = svc.workflow_evolution(sid, "preview_cases", {
                "proposal_id": state["proposal_id"], "case_set_file": dataset.name,
            })
            return {**suite_params, "case_set_file": dataset.name, "case_set_scope_sha256": shown["scope_sha256"],
                    "case_set_user_text": "確認固定、保留及邊界案例只供此次本機試做"}

        incomplete = act(exported, "compare", "missing-holdout", **suite_args(exported))
        assert incomplete["phase"] == "comparison_failed" and incomplete["comparison"]["issues"] == ["holdout"]
        with pytest.raises(FlowError, match="新版本"):
            act(incomplete, "compare", "changed-version", **suite_args(incomplete, holdout=[case("fresh")]))
        wrong = {**case("third"), "expected": {"original": "third", "upper": "WRONG"}}
        failed = act(incomplete, "compare", "negative", **suite_args(incomplete, version="1.1.0", holdout=[wrong]))
        assert failed["phase"] == "comparison_failed"
        rows = failed["comparison"]["cases"]
        denied, = [row for row in rows if "holdout" in row["groups"]]
        assert denied["candidate"]["status"] == "failed" and denied["candidate"]["run_id"]
        assert all(row["candidate"]["status"] != "not_run" for row in rows)
        failed = act(failed, "note_exception", "preserve-negative", comparison_hash=failed["comparison_hash"],
                     case_sha256=denied["case_sha256"], user_text="保留失敗證據，不採用此版本")
        assert failed["case_exceptions"][0]["case_sha256"] == denied["case_sha256"]
    else:
        held.write_text(json.dumps([case("bad")]))
        with pytest.raises(FlowError, match="重疊"):
            act(exported, "compare", "overlap", **params)
        held.write_text(json.dumps([{**case("third"), "expected": {"original": "third", "upper": "WRONG"}}]))
        failed = act(exported, "compare", "negative", **params)
        assert failed["phase"] == "comparison_failed"
        assert failed["comparison"]["candidate"]["observed_case_count"] == 3
        assert failed["comparison"]["candidate"]["cost_micro_usd"] == 0
    with pytest.raises(FlowError):
        act(
            failed,
            "activate",
            "model-score",
            comparison_hash=failed["comparison_hash"],
            user_text="高分",
        )
    if versioned:
        original_resolve = svc.resolve_blueprint_capabilities

        def different_model(key, **kwargs):
            result = original_resolve(key, **kwargs)
            model = {"provider": "desktop_host", "tool": "fixture-model", "version": "1.0",
                     "model_profile": {"digest": "a" * 64 if key == exported["candidate_key"] else "b" * 64}}
            return {**result, "bindings": {**result["bindings"], "fixture-model": model}}

        with monkeypatch.context() as changed_environment:
            changed_environment.setattr(svc, "resolve_blueprint_capabilities", different_model)
            unequal = act(failed, "compare", "different-model",
                          **suite_args(failed, version="1.2.0", holdout=[case("fresh")]))
        assert unequal["comparison"]["environment"]["status"] == "different"
        assert unequal["comparison"]["issues"] == ["environment_not_equivalent"]
        assert all(row["candidate"]["status"] == "not_run" for row in unequal["comparison"]["cases"])
        compared = act(unequal, "compare", "positive", **suite_args(unequal, version="1.2.0", holdout=[case("fresh")]))
    else:
        held.write_text(json.dumps([case("fresh")]))
        compared = act(failed, "compare", "positive", **params)
    report = compared["comparison"]
    assert compared["phase"] == "compared", report
    if versioned:
        assert report["environment"]["status"] == "equivalent"
        assert report["candidate"]["case_count"] == 4
        assert any(row["outputs_changed"] is True for row in report["cases"] if "defect" in row["groups"])
        assert report["case_set_authorization"]["user_text"] and compared["case_exceptions"]
        snapshot = registry(svc.workspace, report["case_set"])
        original = snapshot.read_bytes()
        changed = json.loads(original)
        changed["document"]["origin"] = "changed provenance"
        snapshot.write_text(json.dumps(changed), encoding="utf-8")
        with pytest.raises(FlowError, match="重新比較"):
            act(compared, "activate", "changed-data", comparison_hash=compared["comparison_hash"],
                user_text="候選與原確認同一範圍時才採用")
        snapshot.write_bytes(original)
    else:
        assert report["base"]["fixed"]["passed"]
        assert not report["base"]["defects"]["passed"] and not report["base"]["holdout"]["passed"]
        assert report["candidate"]["case_count"] == 3
    assert svc.describe_workflow("graph_copy")["version"] == "1.0.0"
    with pytest.raises(FlowError, match="對話確認"):
        svc.update_workflow(report["candidate"]["archive"], plan_hash=report["update_plan"])
    from flow_base.evolution import promotion

    original_append = promotion.append

    def interrupted(folder, state, phase):
        if phase == "active":
            raise InterruptedError("中斷於套件切換與記錄提案之間")
        return original_append(folder, state, phase)

    with monkeypatch.context() as fault:
        fault.setattr(promotion, "append", interrupted)
        with pytest.raises(InterruptedError):
            act(
                compared,
                "activate",
                "approve",
                comparison_hash=compared["comparison_hash"],
                user_text="採用測過的新版",
            )
    active = act(
        compared,
        "activate",
        "approve",
        comparison_hash=compared["comparison_hash"],
        user_text="採用測過的新版",
    )
    assert active["phase"] == "active" and svc.describe_workflow("graph_copy")["version"] == "1.1.0"
    source.write_text(json.dumps({"inputs": {"text": "again"}}))
    assert (
        svc.run_workflow_sync(
            {"task": "graph_copy", "source": source, "output": tmp_path / "new-result"}
        )["blueprint"]["outputs"]["upper"]
        == "AGAIN"
    )
    restored = act(active, "rollback", "restore", user_text="退回前一版")
    assert (
        restored["phase"] == "rolled_back"
        and svc.describe_workflow("graph_copy")["version"] == "1.0.0"
    )
    assert (
        svc.run_workflow_sync(
            {"task": "graph_copy", "source": source, "output": tmp_path / "old-result"}
        )["blueprint"]["outputs"]["upper"]
        == "again"
    )
    if versioned:
        assert restored["comparison"]["case_set"]["version"] == "1.2.0" and restored["rollback"]["handoff_receipt"]
        accepted_dataset = dataset.read_bytes()
        rechecked = act(restored, "recheck_cases", "recheck-original",
                        **suite_args(restored, version="1.3.0", holdout=[case("unseen_again")]))
        assert rechecked["phase"] == "rolled_back" and rechecked["rollback"] == restored["rollback"]
        assert rechecked["comparison_hash"] == compared["comparison_hash"]
        assert rechecked["case_recheck"]["status"] == "passed"
        assert rechecked["case_recheck"]["comparison"]["case_set"]["version"] == "1.3.0"
        assert svc.describe_workflow("graph_copy")["version"] == "1.0.0"
        if directory := os.environ.get("ROUTINEKEEL_STAGE10_EVIDENCE"):
            out = Path(directory)
            out.mkdir(parents=True, exist_ok=True)
            (out / "case-set.json").write_bytes(accepted_dataset)
            (out / "recheck-case-set.json").write_bytes(dataset.read_bytes())
            for name, value in (("missing-holdout", incomplete), ("required-failure", failed),
                                ("different-model", unequal), ("accepted-comparison", compared), ("rollback", restored),
                                ("historical-recheck", rechecked)):
                (out / (name + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
