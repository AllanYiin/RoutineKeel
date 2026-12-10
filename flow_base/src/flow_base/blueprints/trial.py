"""Offline candidate verifier in a separate interpreter and disposable workspace."""

import shutil
import sys
from contextlib import nullcontext, suppress
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory

from ..outputs import reject_links
from ..runtime import FlowError, atomic_json, digest, disposable_trial_writes, read_json
from .sessions import ASSET, Session, check_asset_file
from .source import require

UNOBSERVED_CASE_ERRORS = frozenset({
    "CAPABILITY_UNAVAILABLE", "DEPENDENCY_UNAVAILABLE", "ENV_MISSING", "BINDING_STALE",
    "PERMISSION_DENIED", "DB_BUSY", "TRIAL_PROCESS_EXIT",
})


def fixture_destination(root, name):
    require(isinstance(name, str), "驗收素材路徑須為文字")
    rel = Path(name)
    require(
        not rel.is_absolute() and not rel.drive and len(rel.parts)>1 and rel.parts[0]=="fixtures"
        and ".." not in rel.parts and not any(p.startswith(".") for p in rel.parts),
        "請將驗收素材放到工作區 fixtures/ 內",
    )
    src = root / rel
    reject_links(src)
    return src


def fixture_path(root, name):
    src = fixture_destination(root, name)
    check_asset_file(src)
    return src


def stage_fixtures(root, trial, value):
    if isinstance(value, list):
        for item in value:
            stage_fixtures(root, trial, item)
    if isinstance(value, dict):
        if set(value) == {"$file"}:
            src = fixture_path(root,value["$file"])
            dest = trial / src.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        else:
            for child in value.values():
                stage_fixtures(root, trial, child)


def matches(actual, expected, assets, *, tolerance=False):
    if tolerance and isinstance(expected, dict) and expected.keys() == {"$approx"}:
        rule = expected["$approx"]
        if (type(actual) not in (int, float) or not isinstance(rule, dict) or rule.keys() != {"value", "absolute"}
                or any(type(value) not in (int, float) for value in rule.values())):
            return False
        try:
            current, value, limit = (Decimal(str(number)) for number in (actual, rule["value"], rule["absolute"]))
            return all(number.is_finite() for number in (current, value, limit)) and abs(current - value) <= limit
        except InvalidOperation:
            return False
    if expected == {"$artifact": True}:
        return (
            isinstance(actual, str)
            and ASSET.fullmatch(actual)
            and assets.resolve(actual).stat().st_size > 0
        )
    if isinstance(expected, dict):
        return (
            isinstance(actual, dict)
            and bool(expected)
            and all(k in actual and matches(actual[k], v, assets, tolerance=tolerance) for k, v in expected.items())
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(matches(a, b, assets, tolerance=tolerance) for a, b in zip(actual, expected))
        )
    return actual == expected


def _write_progress(path, snapshot):
    if path is not None:
        with suppress(PermissionError):
            atomic_json(path, snapshot)


def _plan_in_isolated_trial(root, workflow, source):
    from ..core.plan_probe import probe

    # The verified Graph adapter is data-only. Keep the read-only planner and
    # its extraction directory, using the already isolated verifier process.
    with TemporaryDirectory(prefix="plan-", dir=root) as temporary:
        return probe({"workspace": str(root), "task": workflow, "source": str(source), "offline": True},
                     temporary, include_submission=False)["plan"]


def exercise(root, workflow, measurements=None, progress=None, progress_path=None, *, plan_in_trial=False,
             collect_cases=False, observations=None):
    from ..core.service import WorkflowService

    service = WorkflowService(root)
    results = []
    observations = [] if observations is None else observations
    cases = read_json(root / "cases.json")
    for index, case in enumerate(cases):
        try:
            _exercise_case(root, workflow, case, index, service, results, measurements, progress, progress_path,
                           plan_in_trial=plan_in_trial, collect_cases=collect_cases)
        except FlowError as error:
            if not collect_cases:
                raise
            row = _case_result(index, measurements)
            observed = (error.code not in UNOBSERVED_CASE_ERRORS
                        and bool(row.get("run_id") or error.details.get("case_executed")))
            matched = observed and case.get("expected_error") == error.code
            if matched:
                results.append({"case": index, "run_id": row.get("run_id"), "usage": row["usage"],
                                "observed_outputs_hash": digest({"error": error.code}), "simulated_host_and_review": []})
                evidence = root / "evidence" / f"case-{index + 1}"
                evidence.mkdir(parents=True, exist_ok=True)
                atomic_json(evidence / "observations.json", {"expected_error": error.code})
            observations.append({**row, "status": "passed" if matched else
                                 "failed" if observed else "not_run",
                                 "code": error.code})
        else:
            if collect_cases:
                observations.append({**_case_result(index, measurements), "status": "passed", "code": None})
    outcome = {"passed": len(results) == len(cases), "cases": results, "provider_calls": 0,
               **({"plan_execution": "isolated_trial"} if plan_in_trial else {})}
    if collect_cases:
        outcome["case_observations"] = observations
        if not outcome["passed"]:
            outcome.update(code="TEST_FAILED", error="案例集有未通過或未執行項目。", measurements=measurements or [])
    return outcome


def _case_result(index, measurements):
    found = next((row for row in reversed(measurements or []) if row["case"] == index), {})
    return {"case": index, "run_id": found.get("run_id"), "output_hash": found.get("output_hash"),
            "quality_status": found.get("result_status"), "usage": {
                key: found.get(key) for key in ("review_count", "model_calls", "cost_micro_usd")},
            "streamed_replies": found.get("streamed_replies", 0)}


def _exercise_case(root, workflow, case, index, service, results, measurements, progress, progress_path, *,
                   plan_in_trial, collect_cases):
    if progress is not None:
        progress.update(case=index + 1, phase="prepare")
        _write_progress(progress_path, progress)
    request = root / f"input-{index}.json"
    require(
        isinstance(case.get("inputs"), dict) and (case.get("expected") or collect_cases and case.get("expected_error")),
        "案例缺少輸入或預期成果",
    )
    atomic_json(request, {"inputs": case["inputs"], "config": case.get("config", {})})
    options = {"task": workflow, "source": request, "offline": True}
    plan = _plan_in_isolated_trial(root, workflow, request) if plan_in_trial else service.plan_workflow(options).plan
    if collect_cases and plan["blocked"]:
        codes = {item.get("code") for item in plan["blocked"] if isinstance(item, dict)}
        if len(codes) == 1 and isinstance(code := next(iter(codes)), str):
            raise FlowError(code, "隔離計畫拒絕此組輸入。", case_executed=True)
    require(not plan["blocked"], "候選包計畫無法執行")
    if index == 0:
        # Every case plans and runs the same installed candidate. Prepare and
        # explicitly verify its environment once, then let each plan recheck its bindings.
        if plan_in_trial:
            setup = service.launch_prepare(workflow, offline=True)
            require(setup["prepared"]["ok"] and setup["verified"]["ok"], "環境或流程驗證失敗")
        else:
            require(service.prepare_workflow(workflow, offline=True)["ok"]
                    and service.verify_workflow(workflow)["ok"], "環境或流程驗證失敗")
    try:
        report = service.run_workflow_sync(options)
    except FlowError as error:
        if collect_cases:
            error.details["case_executed"] = True
        raise
    if progress is not None:
        progress["phase"] = "exercise"
        _write_progress(progress_path, progress)
    view = report["blueprint"]
    session = Session(service.workspace.runtime, view["session_id"])
    is_graph = read_json(session.path)["plan"].get("format") == 2
    if is_graph:
        from ..graph.iterations import merged_meter
        from ..graph.session import GraphSession

        session = GraphSession(service.workspace.runtime, view["session_id"])
    mocks = []
    streamed = 0
    missing_usage = False
    for reply in case.get("replies", []):
        candidates=[t for t in view.get("pending_tasks",[view["pending"]]) if t and t["step"]==reply["step"]
                    and t["kind"]==reply["kind"] and (not reply.get("child_step") or t.get("child_step")==reply["child_step"])]
        require(len(candidates)==1,"案例待辦缺失或不明確")
        pending=candidates[0]
        require(
            pending and pending["step"] == reply["step"] and pending["kind"] == reply["kind"],
            "案例待辦不符",
        )
        payload = {"revision": view["revision"], "task_id": pending["id"]}
        payload.update(
            scope_hash=pending.get("scope_hash"), payload_hash=pending.get("payload_hash")
        )
        if pending["kind"] == "authorize_external":
            view = session.interact(
                "authorize",
                {
                    **payload,
                    "scope_hash": pending["scope_hash"],
                    "payload_hash": pending["payload_hash"],
                    "user_text": "模擬此案例的具體授權",
                },
            )
            mocks.append({"step": pending["step"], "kind": pending["kind"]})
            continue
        if pending.get("claim_required"):
            view = session.interact(
                "claim", payload, **({"simulation": True} if is_graph else {})
            )
            payload["revision"] = view["revision"]
            if pending.get("idempotency_key"):
                from ..graph.external import record_observation
                stream=None
                chunks=reply.get("deltas",[])
                dispatch = view.get("dispatch") or {}
                model = bool((dispatch.get("arguments") or {}).get("model_budget") or dispatch.get("model_profile"))
                if collect_cases and model:
                    require(chunks and reply.get("stream_completed") is True,
                            "模型案例缺少完整的串流回覆證據。")
                    usage = reply.get("usage")
                    missing_usage |= not isinstance(usage, dict) or not {"model_calls", "cost_micro_usd"} <= usage.keys()
                if chunks:
                    stream_hash=None
                    for sequence,text in enumerate(chunks):
                        view=session.interact("stream_delta",{**payload,"sequence":sequence,"text":text})
                        payload["revision"]=view["revision"]
                        stream_hash=digest([stream_hash,sequence,text])
                    stream={"count":len(chunks),"hash":stream_hash,"completed":reply.get("stream_completed") is True}
                    streamed += stream["completed"]
                record_observation(
                    root,
                    pending["idempotency_key"],
                    pending["scope_hash"],
                    "trial-fixture",
                    "succeeded",
                    reply.get("outputs", {}),
                    usage=reply.get("usage"),stream=stream,
                )
        mocks.append({"step": pending["step"], "kind": pending["kind"]})
        view = session.interact(
            "complete",
            {
                **payload,
                "outputs": reply.get("outputs", {}),
                "route": reply.get("route"),
                "evidence": {
                    "user_text": "試做案例提供的校閱回覆",
                    "actor": "trial-fixture",
                    "decision": "approved",
                    "receipt": "fixture-only",
                },
            },
        )
    if is_graph and measurements is not None:
        usage=merged_meter(read_json(session.path)["nodes"])
        measurements.append({"case":index,"run_id":report["run_id"],
            "review_count":sum(t["kind"] in {"human","review","authorize_external","iteration_review","route_review"} for t in mocks),
            **usage,"result_status":view.get("result_status"),"output_hash":digest(view.get("outputs"))})
        if collect_cases:
            measurements[-1]["streamed_replies"] = streamed
            if missing_usage:
                measurements[-1].update(model_calls=None, cost_micro_usd=None)
        if view["status"] != "complete":
            measurements[-1]["unfinished_nodes"] = {
                key: {field: node[field] for field in ("status", "error", "diagnostic") if field in node}
                for key, node in view["nodes"].items() if node["status"] not in {"succeeded", "skipped"}
            }
            if collect_cases:
                faults = {item.get("error") for item in measurements[-1]["unfinished_nodes"].values()
                          if isinstance(item.get("error"), str)}
                if len(faults) == 1:
                    raise FlowError(next(iter(faults)), "執行回報此案例的失敗類型。", case_executed=True)
    require(view["status"] == "complete", "驗收案例仍有未完成步驟")
    if collect_cases and case.get("expected_error"):
        raise FlowError("TEST_FAILED", "預期失敗的邊界案例實際完成。", case_executed=True)
    if progress is not None:
        progress["phase"] = "compare"
        _write_progress(progress_path, progress)
    require(
        set(view["outputs"]) == set(case["expected"])
        and matches(view["outputs"], case["expected"], session.assets, tolerance=collect_cases),
        "實際輸出與預期成果不符",
    )
    if view.get("assessment_id"):
        require(view["result_status"]!="blocked","候選工作流缺少必要品質評估器")
        if case.get("expected_result_status"):
            require(view["result_status"]==case["expected_result_status"],"試做的業務判定不符")
        else:
            require(view["result_status"]!="rejected","候選成果未通過必要品質條件")
    elif collect_cases and case.get("expected_result_status"):
        raise FlowError("TEST_FAILED", "此案例缺少可查的品質判定。", case_executed=True)
    if mocks:
        atomic_json(request, {"session_id": session.id})
        report = service.run_workflow_sync({**options, "output": root / f"completed-{index}"})
    require(report["blueprint"]["status"] == "complete", "執行交付未完成")
    # Preserve the artifacts actually checked by the independent verifier.
    label = f"case-{index + 1}"
    evidence_dir = root / "evidence" / label
    shutil.copytree(Path(report["output"]) / "artifacts", evidence_dir / "artifacts")
    snapshot = read_json(session.path)
    atomic_json(
        evidence_dir / "observations.json",
        [
            {
                "step": r["step"],
                "outputs_hash": digest(r["outputs"]),
                "evidence_kind": "fixture"
                if any(x["step"] == r["step"] for x in mocks)
                else "local_execution",
                **({"selected_route": r["evidence"]["selected"]}
                   if r["evidence"].get("kind") == "route" else {}),
                **({"fallback_used": r["evidence"].get("fallback_used", [])}
                   if r["evidence"].get("kind") == "join" else {}),
            }
            for r in snapshot["history"]
        ],
    )
    results.append(
        {
            **({"usage": merged_meter(snapshot["nodes"])} if is_graph else {}),
            "case": index,
            "run_id": report["run_id"],
            "observed_outputs_hash": digest(view["outputs"]),
            "artifacts": "trials/" + label + "/artifacts",
            "simulated_host_and_review": mocks,
        }
    )


if __name__ == "__main__":
    trial, task = Path(sys.argv[1]), sys.argv[2]
    measurements=[]
    observations = []
    progress = {}
    progress_path = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    try:
        if sys.argv[4:] in (["--verify-load"], ["--verify-pending"]):
            from ..core.service import WorkflowService

            service = WorkflowService(trial)
            pending = sys.argv[4:] == ["--verify-pending"]
            prepared = service.prepare_workflow(task, offline=True)
            verified = service.verify_workflow(task)
            require(
                prepared["ok"] and (verified.get("code") == "WORKFLOW_NOT_READY" and not verified["ok"]
                                    if pending else verified["ok"]),
                "候選套件的隔離載入或綁定驗證失敗。",
            )
            result = {"passed": True, "runtime_load": "PASS", "cases": [], "provider_calls": 0}
            if pending:
                result["execution_guard"] = "PASS"
        else:
            plan_in_trial = "--plan-in-trial" in sys.argv[4:]
            # The installer also uses a short temporary prefix on Windows. Progress,
            # evidence, and the final result remain outside the scratch-write scope.
            disk_writes = (disposable_trial_writes(trial)
                           if plan_in_trial and trial.parent.name.startswith(("rk-trial-", ".rk-"))
                           else nullcontext())
            with disk_writes:
                result = exercise(trial, task, measurements, progress, progress_path, plan_in_trial=plan_in_trial,
                                  collect_cases="--collect-cases" in sys.argv[4:], observations=observations)
        atomic_json(trial / "result.json", result)
    except Exception as exc:  # noqa: BLE001 -- the verifier subprocess must report any candidate failure as a failed trial
        atomic_json(trial / "result.json", {
            "passed": False, "error": str(exc)[:1000], "code": getattr(exc, "code", type(exc).__name__),
            "measurements": measurements, **({"case_observations": observations} if observations else {}), **progress,
        })
        sys.exit(1)
