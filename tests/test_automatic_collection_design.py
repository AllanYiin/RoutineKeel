import pytest
from flow_base.core.service import WorkflowService
from flow_base.graph.session import GraphSession
from routinekeel_contracts.graph_validator import validate_blueprint
from test_graph_builder import data_graph
from test_graph_scheduler import setup
from test_workflow_design import _approval, _change, _confirm_draft, _wait
from workflow_studio.conversation.collection_rewrite import rewrite_draft


def typed_uppercase():
    array = {"type": "array", "items": {"type": "string"}}
    graph = data_graph()
    upper = graph["nodes"][0]
    upper["inputs"]["source"] = {"source": "input://rows", "port": array}
    upper["outputs"]["result"] = array
    graph.update(
        inputs={"rows": array},
        nodes=[upper],
        outputs={"answer": "artifact://upper/result"},
    )
    graph["quality_contract"]["golden_cases"] = [
        {"inputs": {"rows": ["a", "a", "b"]}, "expected": {"answer": ["A", "A", "B"]}}
    ]
    graph["quality_contract"]["success_criteria"] = ["按原順序保留並整理每筆文字"]
    return graph


def prepare(service, graph, request_id):
    state = service.workflow_design(
        "start",
        payload={
            "name": "整理文字",
            "task": graph["workflow"]["goal"],
            "request_id": f"start-{request_id}",
        },
    )
    request = {
        "expected_revision": state["revision"],
        "request_id": request_id,
        "graph": graph,
        "design": {"rules": "依輸入順序整理已聲明的文字資料"},
    }
    return service.workflow_design("prepare", state["work_id"], request), request


def test_first_workflow_draft_selects_collection_for_typed_items(tmp_path, monkeypatch):
    graph = typed_uppercase()
    service = WorkflowService(tmp_path)
    before, request = prepare(service, graph, "prepare-first")
    draft = before["proposal"]
    (node,) = draft["graph"]["nodes"]
    assert node["kind"] == "foreach" and node["execution"]["max_in_flight"] == 1
    assert draft["graph"]["outputs"] == {"answer": "artifact://upper/results"}
    assert (
        "逐項" in draft["draft_design"]["diagram"]
        and "等待試做" in draft["display_text"]
    )
    rewrite = draft["collection_rewrite"]
    assert (
        rewrite["status"] == "pending_trial"
        and rewrite["original_graph"]["nodes"][0]["kind"] == "task"
    )
    assert graph["nodes"][0]["kind"] == "task"
    replay = service.workflow_design("prepare", before["work_id"], request)
    assert (
        replay["proposal"]["proposal_id"] == draft["proposal_id"]
        and replay["revision"] == before["revision"]
    )
    monkeypatch.setenv("ROUTINEKEEL_COLLECTION_REWRITE_DISABLED", "1")
    original, _ = prepare(service, graph, "prepare-disabled")
    assert original["proposal"]["graph"]["nodes"][0]["kind"] == "task"
    assert "collection_rewrite" not in original["proposal"]


def expanded_uppercase():
    graph = data_graph()
    prototype = graph["nodes"][0]
    port = {"type": "string"}
    a = {
        **prototype,
        "id": "uppercase_a",
        "inputs": {"source": {"source": "input://row_a", "port": port}},
    }
    b = {
        **prototype,
        "id": "uppercase_b",
        "depends_on": ["uppercase_a"],
        "inputs": {"source": {"source": "input://row_b", "port": port}},
    }
    graph.update(
        nodes=[a, b],
        inputs={"row_a": port, "row_b": port},
        outputs={
            "upper_a": "artifact://uppercase_a/result",
            "upper_b": "artifact://uppercase_b/result",
        },
    )
    graph["quality_contract"]["golden_cases"] = [
        {
            "inputs": {"row_a": "ok", "row_b": "ok"},
            "expected": {"upper_a": "OK", "upper_b": "OK"},
        }
    ]
    graph["quality_contract"]["success_criteria"] = ["各自具名的文字成果轉為大寫"]
    return graph


def test_first_draft_folds_expanded_steps_and_keeps_named_ports(tmp_path):
    graph = expanded_uppercase()
    service = WorkflowService(tmp_path)
    state, _ = prepare(service, graph, "fold")
    draft = state["proposal"]
    candidate = draft["graph"]
    assert candidate["graph_contract_version"] == "2.4"
    assert [node["kind"] for node in candidate["nodes"]] == ["task", "foreach", "task"]
    assert set(candidate["inputs"]) == set(graph["inputs"]) and set(
        candidate["outputs"]
    ) == set(graph["outputs"])
    assert (
        draft["collection_rewrite"]["mapping"]["nodes"]["uppercase_b"]["ordinal"] == 1
    )
    runtime, plan, bindings = setup(tmp_path, candidate)
    (case,) = graph["quality_contract"]["golden_cases"]
    done = GraphSession.begin(
        runtime, plan, {"inputs": case["inputs"]}, tmp_path, bindings
    )
    assert done["outputs"] == case["expected"]
    distinct = GraphSession.begin(
        runtime, plan, {"inputs": {"row_a": "one", "row_b": "two"}}, tmp_path, bindings
    )
    assert distinct["outputs"] == {"upper_a": "ONE", "upper_b": "TWO"}


def test_fold_declines_unknown_order_effect_changes_and_cross_item_dependencies():
    variants = [
        lambda node: node.update(depends_on=[]),
        lambda node: node.update(capability_version="2"),
        lambda node: node.update(side_effect="external"),
        lambda node: node["inputs"]["source"].update(
            source="artifact://uppercase_a/result"
        ),
    ]
    for vary in variants:
        payload = expanded_uppercase()
        vary(payload["nodes"][1])
        model, _ = validate_blueprint(payload)
        graph = model.model_dump(mode="json", exclude_none=True)
        assert rewrite_draft(graph) == (graph, None)


@pytest.mark.parametrize(
    "tool,params,facts,element,result,values,answer,mode",
    [
        (
            "text.upper",
            {},
            {"preview_in_input_order": True},
            {"type": "string"},
            {"type": "string"},
            ["a", "b"],
            ["A", "B"],
            "map",
        ),
        (
            "data.predicate",
            {
                "predicate": {
                    "source": "input://value",
                    "op": "greater_than",
                    "value": 0,
                }
            },
            None,
            {"type": "integer"},
            {"type": "integer"},
            [-2, 1, 1],
            [1, 1],
            "filter",
        ),
        (
            "json.identity",
            {},
            {"group_size": 2},
            {"type": "integer"},
            {"type": "array", "items": {"type": "integer"}},
            [1, 2, 3],
            [[1, 2], [1, 3], [2, 3]],
            "combinations",
        ),
        (
            "json.identity",
            {},
            {
                "named_checks": [
                    {"name": "uppercase", "text_operation": "uppercase"},
                    {"name": "copy", "text_operation": "copy"},
                ]
            },
            {"type": "string"},
            {"type": "object"},
            ["a"],
            [{"uppercase": "A", "copy": "a"}],
            "branch",
        ),
        (
            "data.combine",
            {"operation": "subtract"},
            {"total_starts_at_first": True},
            {"type": "integer"},
            {"type": "integer"},
            [9, 3, 2],
            [9, 6, 4],
            "accumulate",
        ),
    ],
    ids=["preview", "predicate", "combinations", "branches", "prefix"],
)
def test_business_requirements_select_and_execute_the_correct_collection(
    tmp_path, tool, params, facts, element, result, values, answer, mode
):
    payload = typed_uppercase()
    step = payload["nodes"][0]

    def to_array(item):
        return {"type": "array", "items": item}

    step.update(
        capability=tool, parameters=params, outputs={"result": to_array(result)}
    )
    step["inputs"]["source"]["port"] = payload["inputs"]["rows"] = to_array(element)
    payload["quality_contract"]["golden_cases"] = [
        {"inputs": {"rows": values}, "expected": {"answer": answer}}
    ]
    original, _ = validate_blueprint(payload)
    graph = original.model_dump(mode="json", exclude_none=True)
    candidate, evidence = rewrite_draft(graph, facts)
    assert evidence["reference_kind"] == "independent_cases"
    assert candidate["nodes"][0]["execution"]["mode"] == mode
    assert rewrite_draft(candidate) == (candidate, None)
    runtime, plan, bindings = setup(tmp_path, candidate)
    done = GraphSession.begin(
        runtime, plan, {"inputs": {"rows": values}}, tmp_path, bindings
    )
    assert done["outputs"] == {"answer": answer}


def test_conflicting_collection_requirements_do_not_guess_a_mode():
    model, _ = validate_blueprint(typed_uppercase())
    graph = model.model_dump(mode="json", exclude_none=True)
    assert rewrite_draft(graph, {"group_size": 2, "preview_in_input_order": True}) == (
        graph,
        None,
    )


def _approved_collection_records_isolated_outputs(
    tmp_path, workflow_design_review, source_graph, expected_status
):
    import json

    service = WorkflowService(tmp_path)
    draft, _ = prepare(service, source_graph(), expected_status)
    checked = _confirm_draft(service, draft)
    reviewed = _change(
        service, checked, "review", review=workflow_design_review(checked["proposal"])
    )
    service.workflow_design(
        "submit_for_finalization", reviewed["work_id"], _approval(reviewed)
    )
    done = _wait(service, reviewed["work_id"])
    assert done["status"] == "finalized", done
    assert done["finalization"]["collection_rewrite"]["status"] == expected_status
    assert done["finalization"]["collection_parallel"]["preselect"] is False
    (path,) = service.workspace.runtime.home.glob(
        "workflow_sources/*/builds/*/collection-trial.json"
    )
    proof = json.loads(path.read_text(encoding="utf-8"))
    assert proof["status"] == expected_status
    if expected_status == "paired_cases_equal":
        assert proof["observed_output_hashes"] == proof["original_output_hashes"]
        from flow_base.blueprints.collection_trial import verify_rewrite
        from flow_base.runtime import FlowError, read_json

        record = read_json(path.parent / "verification.json")
        candidate = read_json(path.parent / "workflow.ir.json")
        bad = {
            **record["evidence"],
            "cases": [
                {**row, "observed_outputs_hash": "changed"}
                for row in record["evidence"]["cases"]
            ],
        }
        rejected = tmp_path / "rejected"
        rejected.mkdir()
        with pytest.raises(FlowError, match="隔離結果與原流程不同"):
            verify_rewrite(
                service.workspace,
                rejected,
                proof["scope_sha256"],
                record["draft_id"],
                candidate,
                record["capability_evidence"],
                read_json(path.parent / "cases.json"),
                bad,
                plan_hash=record["plan_hash"],
            )
        assert read_json(rejected / "collection-trial.json")["status"] == "different"
    else:
        assert "original_output_hashes" not in proof
    assert len(proof["run_ids"]) == 1 and len(proof["scope_sha256"]) == 64


def test_approved_fold_records_isolated_paired_outputs(
    tmp_path, workflow_design_review
):
    _approved_collection_records_isolated_outputs(
        tmp_path, workflow_design_review, expanded_uppercase, "paired_cases_equal"
    )


def test_approved_typed_collection_records_independent_cases(
    tmp_path, workflow_design_review
):
    _approved_collection_records_isolated_outputs(
        tmp_path, workflow_design_review, typed_uppercase, "business_cases_passed"
    )


def test_parallel_decision_requires_equivalence_speed_and_both_thermal_regimes():
    from copy import deepcopy

    from flow_base.efficiency.collection_parallel import assess_parallelism

    scope = {
        "max_in_flight": 2,
        "equivalence_sha256": "equivalence",
        "measurement": "workflow_end_to_end",
        "bindings_sha256": "bindings",
    }

    def pairs(count, candidate_ms, slots):
        fields = {
            "status": "complete",
            "quality_sha256": "quality",
            "output_sha256": "outputs",
            "use": {"model_calls": 0, "cost_micro_usd": 0},
            "effects": [],
            "permissions": [],
        }
        return [
            {
                "order": ["base", "candidate"][:: (-1 if index % 2 else 1)],
                "base": {**fields, "elapsed_ms": 100, "observed_slots": 1},
                "candidate": {
                    **fields,
                    "elapsed_ms": candidate_ms,
                    "observed_slots": slots,
                },
            }
            for index in range(count)
        ]

    receipt = {
        "scope": scope,
        **{
            thermal: {"aa": pairs(5, 103, 1), "ab": pairs(40, 80, 2)}
            for thermal in ("cold", "warm")
        },
    }
    assert assess_parallelism(receipt, scope)["preselect"]
    assert not assess_parallelism(receipt, {**scope, "bindings_sha256": "changed"})[
        "preselect"
    ]
    for phase, status, reason, change in (
        ("aa", "undetermined", "calibration_noise", {"elapsed_ms": 130}),
        ("ab", "undetermined", "comparison_incomplete", {"status": "cancelled"}),
        ("ab", "rejected", "use", {"use": {"model_calls": 1, "cost_micro_usd": 0}}),
        ("ab", "undetermined", "concurrency_unobserved", {"observed_slots": 1}),
        ("ab", "rejected", "performance_threshold", {"elapsed_ms": 130}),
    ):
        changed = deepcopy(receipt)
        for sample in changed["cold"][phase][-3:]:
            sample["candidate"].update(change)
        result = assess_parallelism(changed, scope)
        assert result["status"] == status
        assert (
            not result["preselect"] and result["dimensions"]["cold"]["reason"] == reason
        )


def test_installed_run_offers_fold_and_keeps_version_bound_history(tmp_path):
    import json

    from flow_base.runtime import FlowError
    from test_graph_builder import import_graph

    graph = expanded_uppercase()
    service, draft_id, resolution = import_graph(tmp_path, graph)
    base = service.install_workflow(draft_id=draft_id, resolution=resolution)
    service.install_workflow(
        draft_id=draft_id, build_id=base["build_id"], install_hash=base["install_hash"]
    )
    workflow = graph["workflow"]["id"]

    def case(text):
        return {
            "inputs": {"row_a": text, "row_b": text + "b"},
            "expected": {"upper_a": text.upper(), "upper_b": text.upper() + "B"},
        }

    source = tmp_path / "existing.json"
    source.write_text(
        json.dumps({"inputs": case("original")["inputs"]}), encoding="utf-8"
    )
    run = service.run_workflow_sync(
        {"task": workflow, "source": source, "offline": True}
    )
    origin = run["run_id"]
    observation = service.inspect_efficiency(origin, node_path="uppercase_a")
    (finding,) = [
        row
        for row in observation["assessment"]["findings"]
        if row["rule_id"] == "GRAPH-09"
    ]
    payload = {
        "action": finding["evidence"]["action"],
        "node_path": finding["evidence"]["node_path"],
        "finding_ref": finding["finding_ref"],
        "expected_version": graph["workflow"]["version"],
        "request_id": "prepare-collection",
    }
    proposal = service.workflow_evolution(origin, "prepare_efficiency", payload)
    assert proposal["phase"] == "exported"
    assert service.workflow_evolution(origin, "prepare_efficiency", payload) == proposal
    assert (
        service.describe_workflow(workflow)["version"] == graph["workflow"]["version"]
    )
    with pytest.raises(FlowError, match="原工作流版本已變更"):
        service.workflow_evolution(
            origin, "prepare_efficiency", {**payload, "expected_version": "0.0.1"}
        )

    def transition(action, current, **fields):
        return service.workflow_evolution(
            origin,
            action,
            {
                "proposal_id": current["proposal_id"],
                "expected_revision": current["revision"],
                "request_id": action,
                **fields,
            },
        )

    holdout = tmp_path / "collection-holdout.json"
    holdout.write_text(json.dumps([case("independent")]), encoding="utf-8")
    compared = transition(
        "compare",
        proposal,
        change_cases=[case("boundary")],
        holdout_file=str(holdout),
        holdout_origin="隔離保留的文字案例",
        unseen_by_proposer=True,
    )
    assert compared["phase"] == "compared", compared.get("comparison")
    adopted = transition(
        "activate",
        compared,
        comparison_hash=compared["comparison_hash"],
        user_text="同意採用已驗證的逐筆處理及原具名成果",
    )
    assert (
        service.describe_workflow(workflow)["version"] == proposal["candidate_version"]
    )
    assert (
        transition(
            "activate",
            compared,
            comparison_hash=compared["comparison_hash"],
            user_text="同意採用已驗證的逐筆處理及原具名成果",
        )
        == adopted
    )
    rolled_back = transition("rollback", adopted, user_text="回復原版流程")
    assert rolled_back["phase"] == "rolled_back"
    assert (
        service.describe_workflow(workflow)["version"] == graph["workflow"]["version"]
    )
    assert (
        service.inspect_efficiency(origin)["graph"]["collection_rewrite_candidate"][
            "source_sha256"
        ]
        == draft_id
    )
