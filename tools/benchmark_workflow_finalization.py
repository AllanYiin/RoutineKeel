"""Measure the two ways to deliver a workflow on deterministic local inputs."""

import argparse
import json
import os
import statistics
import subprocess
import sys
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from math import ceil
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic, sleep


def _source(profile, workflow_id, data_graph):
    graph = data_graph()
    graph["workflow"]["id"] = workflow_id
    graph["quality_contract"]["success_criteria"] = ["提供可核對的原文與轉換結果"]
    if profile == "equipment-fixture":
        graph["workflow"]["goal"] = "整理設備通知測試內容"
        graph["quality_contract"]["golden_cases"] = [
            {"inputs": {"text": mode}, "expected": {"original": mode, "upper": mode.upper()}}
            for mode in ("draft: equipment-01", "direct_send: equipment-02")
        ]
    return graph


def _run_sample(workspace, service, task):
    source = workspace / "benchmark-input.json"
    source.write_text(json.dumps({"inputs": {"text": "benchmark"}}), encoding="utf-8")
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        result = service.run_workflow_sync({"task": task, "source": source})
    assert result["blueprint"]["outputs"] == {"original": "benchmark", "upper": "BENCHMARK"}
    return result["run_id"]


def _legacy(workspace, graph, studio_request, review_factory, service, timeout):
    def studio(action, **params):
        return studio_request(workspace, action, params)

    def shown(proposal):
        return {key: section["sha256"] for key, section in proposal["review_sections"].items()}

    started = monotonic()
    project = studio("create", name=graph["workflow"]["id"], task=graph["workflow"]["goal"])
    project_id = project["project_id"]
    draft = studio(
        "prepare_blueprint", project_id=project_id, expected_revision=project["revision"],
        request_id="prepare", graph=graph, design={"rules": "保留原文"},
    )
    final = studio(
        "finalize_workflow_design", project_id=project_id, expected_revision=draft["revision"],
        request_id="finalize", draft_id=draft["proposal_id"], review=review_factory(draft),
        draft_reply="初稿可進入定稿", shown_sections=shown(draft),
    )
    archive = studio(
        "export_blueprint", project_id=project_id, expected_revision=final["revision"],
        request_id="export", proposal_id=final["proposal_id"], decision="approve",
        user_text="確認定稿並匯出", review_hash=final["review_hash"], shown_sections=shown(final),
    )
    submitted = monotonic()
    state = service.blueprint_completion("start", payload={
        "archive": archive["path"], "request_id": graph["workflow"]["id"], "intent": "install",
    })
    strategy_replies = 0
    if state["status"] == "needs_input" and state["case_review"]["requires_selection"]:
        state = service.blueprint_completion("submit", state["work_id"], {
            "action": "choose_case_strategy", "mode": "synthetic_trial",
            "request_id": "case-strategy", "expected_revision": state["revision"],
            "scope_hash": state["case_review"]["scope_hash"], "user_text": "採用合成試做",
        })
        strategy_replies = 1
    deadline = monotonic() + timeout
    while state["status"] in {"preparing", "qualifying", "trialing", "trial_queued", "installing"}:
        if monotonic() >= deadline:
            raise RuntimeError(f"Completion exceeded {timeout} seconds: {state['work_id']}")
        sleep(0.1)
        state = service.blueprint_completion("status", state["work_id"])
    if state["status"] != "installed":
        raise RuntimeError(f"Expected installation, got {state['status']}: {state['gaps']}")
    ready = monotonic()
    run_id = _run_sample(workspace, service, graph["workflow"]["id"])
    assert state["candidate"]["validation"]["status"] == "PASS"
    return {
        "design_seconds": round(submitted - started, 3),
        "ready_seconds": round(ready - started, 3),
        "run_seconds": round(monotonic() - ready, 3),
        "design_confirmations": 2,
        "case_strategy_replies": strategy_replies,
        "handoff_exports": 1,
        "handoff_imports": 1,
        "cases": len(graph["quality_contract"]["golden_cases"]),
        "work_id": state["work_id"],
        "build_id": state["candidate"]["build_id"],
        "run_id": run_id,
    }


def _unified(workspace, graph, _studio_request, review_factory, service, timeout, *, measure_redraft=False):
    workflow = graph["workflow"]
    started = monotonic()
    state = service.workflow_design("start", payload={
        "name": workflow["id"], "task": workflow["goal"], "intent": "install",
        "request_id": workflow["id"], "presentation": "conversation",
    })
    work_id = state["work_id"]

    def revise(prior, operation, *, request_id=None, **payload):
        return service.workflow_design(operation, work_id, {
            **payload, "request_id": request_id or operation, "expected_revision": prior["revision"],
        })

    draft = revise(state, "prepare", graph=graph, design={"rules": "保留原文"})
    first_draft = monotonic()
    redraft_seconds = None
    if measure_redraft:
        start_redraft = monotonic()
        draft = revise(draft, "prepare", request_id="redraft", graph={
            **graph, "quality_contract": {
                **graph["quality_contract"], "success_criteria": ["保留原文並提供可核對的大寫結果"],
            },
        }, design={"rules": "原文保留，大寫結果須可核對"}, reopen_draft=True)
        redraft_seconds = monotonic() - start_redraft
    proposal = draft["proposal"]
    draft = revise(draft, "confirm_draft", user_text="確認流程", proposal_id=proposal["proposal_id"],
                   shown_diagram_sha256=proposal["draft_diagram_sha256"],
                   shown_sections={key: row["sha256"] for key, row in proposal["review_sections"].items()})
    confirmed = monotonic()
    review = revise(draft, "review", review=review_factory(draft["proposal"]))
    answers = [{
        "question_id": question["question_id"], "scope_hash": question["scope_hash"],
        "value": "synthetic_trial" if question["kind"] == "choice" else True,
        "user_text": "選擇合成試做" if question["kind"] == "choice" else "是",
    } for question in review["questions"]]
    proposal = review["proposal"]
    state = revise(review, "submit_for_finalization", decision="approve", user_text="是", answers=answers,
                   proposal_id=proposal["proposal_id"], review_hash=proposal["review_hash"],
                   shown_diagram_sha256=proposal["final_diagram_sha256"],
                   shown_sections={key: row["sha256"] for key, row in proposal["review_sections"].items()})
    submitted = monotonic()
    deadline = monotonic() + timeout
    while state["status"] != "finalized":
        if state.get("finalization", {}).get("status") == "needs_input":
            raise RuntimeError(f"Finalization needs input: {state['finalization']['gaps']}")
        if monotonic() >= deadline:
            raise RuntimeError(f"Finalization exceeded {timeout} seconds: {work_id}")
        sleep(0.1)
        state = service.workflow_design("status", work_id)
    assert state["finalization"]["status"] == "installed"
    ready = monotonic()
    run_id = _run_sample(workspace, service, state["finalized"]["reference"])
    return {
        "design_seconds": round(submitted - started, 3),
        "ready_seconds": round(ready - started, 3),
        "run_seconds": round(monotonic() - ready, 3),
        "first_draft_seconds": round(first_draft - started, 6),
        "qualification_and_install_seconds": round(ready - confirmed, 6),
        **({"redraft_seconds": round(redraft_seconds, 6)} if redraft_seconds is not None else {}),
        "design_confirmations": 2, "case_strategy_replies": 0,
        "case_strategy_in_same_submission": any(question["kind"] == "choice" for question in review["questions"]),
        "handoff_exports": 0, "handoff_imports": 0,
        "cases": len(graph["quality_contract"]["golden_cases"]),
        "work_id": work_id, "build_id": state["finalized"]["build_id"], "run_id": run_id,
    }


def _same_source_noise(rows):
    comparisons = {}
    for name in [key.removesuffix("/baseline_a") for key in rows if key.endswith("/baseline_a")]:
        left, right = (rows[f"{name}/baseline_{arm}"]["samples"] for arm in ("a", "b"))
        pairs = list(zip(left, right, strict=True))
        for first, second in pairs:
            if first["sample"] != second["sample"]:
                raise ValueError("A/A samples do not share the same pairing index")
        valid = [(first, second) for first, second in pairs if "error" not in first and "error" not in second]
        dimensions = {}
        for field in ("first_draft_seconds", "redraft_seconds", "qualification_and_install_seconds", "run_seconds"):
            if not valid:
                dimensions[field] = {"status": "NOT_RUN"}
                continue
            baseline = statistics.median([first[field] for first, _ in valid])
            deltas = sorted(abs(second[field] - first[field]) for first, second in valid)
            limit = max(0.020, 0.05 * baseline)
            p95 = deltas[ceil(len(deltas) * 0.95) - 1]
            dimensions[field] = {
                "baseline_p50_seconds": baseline,
                "paired_absolute_delta_p50_seconds": statistics.median(deltas),
                "paired_absolute_delta_p95_seconds": p95,
                "limit_seconds": limit,
                "status": "NOT_RUN" if len(valid) < 5 or len(valid) != len(pairs)
                else ("PASS" if p95 <= limit else "FAIL"),
            }
        comparisons[name] = {"valid_pairs": len(valid), "attempted_pairs": len(pairs), "dimensions": dimensions}
    return comparisons


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--path", choices=("legacy", "unified", "paired", "aa"), default="legacy")
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--revision", help="Source revision recorded by an installed package when no Git checkout is present")
    parser.add_argument("--cold-studio-bridge", action="store_true", help="Open a fresh Studio bridge for each cold host session")
    args = parser.parse_args(argv)
    if args.samples < 1 or args.timeout < 1:
        parser.error("--samples and --timeout must be positive")

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "tests"))
    from conftest import workflow_design_review
    from flow_base.core.service import WorkflowService
    from flow_base.studio import StudioBridge, studio_request
    from test_graph_builder import data_graph

    measurements = {"legacy": _legacy, "unified": _unified}
    if args.path == "aa":
        from functools import partial

        repeated = partial(_unified, measure_redraft=True)
        measurements.update({"baseline_a": repeated, "baseline_b": repeated})
    paths = {
        "paired": ("legacy", "unified"),
        "aa": ("baseline_a", "baseline_b"),
    }.get(args.path, (args.path,))
    rows = {}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Retain receipts even when a timed-out trial worker is still using the workspace.
    trial_root = Path(mkdtemp(prefix="rk-base-", dir=args.output.parent)).resolve()
    for profile in ("text", "equipment-fixture"):
        for temperature in ("cold", "warm"):
            key = f"{profile}/{temperature}"
            samples = {path: [] for path in paths}
            workspaces = {path: trial_root / key / path for path in paths}
            with ExitStack() as scope:
                bridges = {}
                for path, workspace in workspaces.items():
                    workspace.mkdir(parents=True)
                    if temperature == "warm":
                        bridge = bridges[path] = StudioBridge(workspace)
                        scope.callback(bridge.close)
                        with bridge.activate():
                            prepared = studio_request(workspace, "create", {"name": "預熱", "task": "預熱"})
                            studio_request(workspace, "get", {"project_id": prepared["project_id"]})
                        WorkflowService(workspace).workspace.initialize()
                for index in range(args.samples):
                    order = tuple(reversed(paths)) if index % 2 else paths
                    for path in order:
                        workspace = workspaces[path] if temperature == "warm" else workspaces[path] / str(index)
                        workspace.mkdir(exist_ok=True)
                        graph = _source(profile, f"benchmark_{index}", data_graph)
                        review = workflow_design_review.__wrapped__(workspace)
                        try:
                            with ExitStack() as sample_scope:
                                bridge = bridges.get(path)
                                if bridge is None and args.cold_studio_bridge:
                                    bridge = StudioBridge(workspace)
                                    sample_scope.callback(bridge.close)
                                if bridge is not None:
                                    sample_scope.enter_context(bridge.activate())
                                timing = measurements[path](workspace, graph, studio_request, review,
                                                            WorkflowService(workspace), args.timeout)
                            samples[path].append({"sample": index, **timing})
                        except Exception as exc:  # noqa: BLE001 - Record failed samples and keep measuring.
                            samples[path].append({"sample": index, "error": str(exc)})
                            print(f"{key}/{path}/{index}: {exc}", file=sys.stderr, flush=True)
            for path, measured in samples.items():
                label = f"{key}/{path}" if len(paths) > 1 else key
                rows[label] = {
                    "samples": measured,
                    "median_seconds": {
                        field: statistics.median([sample[field] for sample in measured]) if
                        all(field in sample for sample in measured) else None
                        for field in ("design_seconds", "ready_seconds", "run_seconds", "first_draft_seconds",
                                      "redraft_seconds", "qualification_and_install_seconds")
                        if field in {"design_seconds", "ready_seconds", "run_seconds"}
                        or any(field in sample for sample in measured)
                    },
                }
                print(label, rows[label]["median_seconds"], flush=True)
    report = {
        "head": args.revision or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        "python": sys.version.split()[0], "platform": sys.platform,
        "path": args.path,
        "studio_python": Path(os.environ.get("ROUTINEKEEL_STUDIO_PYTHON", sys.executable)).name,
        "conditions": ["fixed user answers", "no live model", "no real email",
                       "fresh Studio bridge per cold sample" if args.cold_studio_bridge else
                       "fresh Studio command process for each cold request",
                       f"{args.timeout} second candidate observation limit"],
        "workspace_root": str(trial_root),
        "rows": rows,
    }
    if args.path == "paired":
        comparisons = {}
        for key in (name.removesuffix("/legacy") for name in rows if name.endswith("/legacy")):
            before, after = (rows[f"{key}/{path}"] for path in paths)
            if None in (before["median_seconds"]["ready_seconds"], after["median_seconds"]["ready_seconds"]):
                comparisons[key] = {"status": "NOT_RUN", "reason": "at least one pair did not finish"}
                continue
            improvements = [100 * (a["ready_seconds"] - b["ready_seconds"]) / a["ready_seconds"]
                            for a, b in zip(before["samples"], after["samples"], strict=True)]
            # With immediate fixture replies, elapsed time to readiness also measures automated processing.
            change = round(statistics.median(improvements), 3)
            comparisons[key] = {"status": "PASS" if change >= 20 else "FAIL", "paired_ready_improvement_percent": change,
                                "automated_processing_increase_percent": -change}
        report["comparison"] = comparisons
    if args.path == "aa":
        report["comparison"] = _same_source_noise(rows)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return int(any("error" in sample for row in rows.values() for sample in row["samples"]))


if __name__ == "__main__":
    raise SystemExit(main())
