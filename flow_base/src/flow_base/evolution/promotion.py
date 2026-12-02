import io
import json
import zipfile
from contextlib import closing
from pathlib import Path

from ..blueprints.installer import checked_candidate, draft_dir
from ..blueprints.source import require
from ..outputs import reject_links
from ..runtime import atomic_json, digest, read_json
from .proposals import append, current, require_active_feedback, root


def activate(service, folder, state, params):
    from ..package_updates import update_root

    require(
        state["phase"] in {"compared", "activating"}
        and params.get("comparison_hash") == state["comparison_hash"],
        "需要同一版本通過的比較與本次核准",
    )
    candidate = state["comparison"]["candidate"]
    task = service.workspace.task(state["workflow_id"], read_only=True)
    if state.get("efficiency_repair") and task.manifest.sha256 == state["base_wheel_hash"]:
        check_efficiency_comparison(service.workspace, state)
    if state["comparison"].get("case_set") and task.manifest.sha256 == state["base_wheel_hash"]:
        from .versioned_comparison import verify_acceptance

        verify_acceptance(service, state)
    if state["phase"] != "activating":
        require(task.manifest.sha256 == state["base_wheel_hash"], "正式版本已變更")
        state = append(folder, {**state, "user_decision": params["user_text"]}, "activating")
    atomic_json(
        grant_path(service.workspace, candidate["archive_hash"]),
        {"proposal_id": state["proposal_id"]},
    )
    receipt = (
        service.update_workflow(
            candidate["archive"],
            plan_hash=state["comparison"]["update_plan"],
            task=state["workflow_id"],
        )
        if task.manifest.sha256 == state["base_wheel_hash"]
        else None
    )
    if not receipt or not receipt.get("update_id"):
        for path in update_root(service.workspace).glob("update_*/record.json"):
            record = read_json(path)
            if (
                record.get("status") == "applied"
                and record["plan_hash"] == state["comparison"]["update_plan"]
                and task.manifest.version == state["candidate_version"]
            ):
                receipt = record
                break
    require(receipt and receipt.get("update_id"), "更新狀態待查核")
    return append(folder, {**state, "update_id": receipt["update_id"]}, "active")


def grant_path(workspace, archive_hash):
    path = workspace.runtime.home / "graph_upgrade_grants" / (archive_hash + ".json")
    reject_links(path)
    return path


def check_promotion(workspace, plan, files):
    live = workspace.task(plan["workflow_id"], read_only=True)
    installed_ir = live.folder / "workflow.ir.json"
    if "workflow.ir.json" in files:
        ir = json.loads(files["workflow.ir.json"])
        require("pattern_rehearsal" not in ir.get("provenance", {}),
                "Pattern 回歸候選僅供試做，不可直接套用。")

    def is_graph(body):
        return isinstance(body, dict) and body.get("blueprint_schema_version") == 2

    def graph_plan(wheel):
        with zipfile.ZipFile(wheel) as archive:
            name = live.manifest.python_module + "/plan.json"
            require(name in archive.namelist(), "藍圖工作流缺少執行計畫")
            item = archive.getinfo(name)
            from ..package_updates import MAX_ZIP

            require(item.file_size <= MAX_ZIP, "執行計畫過大")
            return json.loads(archive.read(item)).get("format") == 2

    if not (
        installed_ir.is_file()
        and is_graph(read_json(installed_ir))
        or "workflow.ir.json" in files
        and is_graph(json.loads(files["workflow.ir.json"]))
        or live.manifest.python_module.startswith("rk_bp_")
        and (
            graph_plan(live.folder / live.manifest.package)
            or graph_plan(io.BytesIO(files[json.loads(files["flow.json"])["package"]]))
        )
    ):
        return
    pointer = grant_path(workspace, plan["archive_sha256"])
    require(pointer.is_file(), "Graph 更新需要先比較候選版本並在對話確認")
    state = current(root(workspace.runtime, read_json(pointer)["proposal_id"]))
    report = state["comparison"]
    candidate = report["candidate"]
    require(
        state["phase"] == "activating"
        and state.get("user_decision")
        and digest(report) == state["comparison_hash"]
        and report["update_plan"] == plan["plan_hash"]
        and candidate["archive_hash"] == plan["archive_sha256"]
        and candidate["passed"]
        and live.manifest.sha256 == state["base_wheel_hash"]
        and live.manifest.id == state["workflow_id"],
        "更新核准與候選或正式版不符",
    )
    if state.get("design_work_id"):
        from ..blueprints.completion_store import CompletionStore

        work = CompletionStore(workspace.runtime).read(state["design_work_id"])
        require(work.get("source_id") == state["candidate_key"] and work.get("confirmation_text")
                and work["status"] in {"finalized", "finalizing"},
                "工作流定稿確認與待採用的候選不符。")
    if state.get("efficiency_repair"):
        check_efficiency_comparison(workspace, state)
    if report.get("case_set"):
        from ..core.service import WorkflowService
        from .versioned_comparison import verify_acceptance

        verify_acceptance(WorkflowService(workspace), state)
    with closing(workspace.runtime.connect()) as db:
        for evidence in state["evidence"]:
            row = db.execute(
                "SELECT body FROM graph_feedback WHERE id=?", (evidence["feedback_id"],)
            ).fetchone()
            require(row, "找不到原始回饋")
            require_active_feedback(db, json.loads(row[0]))
    folder = draft_dir(workspace, state["candidate_key"]) / "builds" / candidate["build_id"]
    reject_links(folder)
    record, *_ = checked_candidate(workspace, folder, candidate["install_hash"])
    require(record["archive_sha256"] == plan["archive_sha256"], "更新附件與已驗證成品不符")


def check_efficiency_comparison(workspace, state):
    from .comparison import case_content, unique

    report = state["comparison"]
    scope = report.get("efficiency_scope", {})
    require((state.get("qualification") or {}).get("verdict") == "PASS"
            and report.get("paired", {}).get("status") == "observed"
            and scope.get("finding_ref") == state["efficiency_repair"]["finding_ref"]
            and scope.get("holdout_file") and scope.get("candidate_cases_hash"),
            "效率候選缺少相符的資格或比較收據。")
    relative = Path(scope["holdout_file"])
    require(not relative.is_absolute() and ".." not in relative.parts, "比較案例須保留在工作區。")
    holdout = workspace.root / relative
    candidate = report["candidate"]
    cases = draft_dir(workspace, state["candidate_key"]) / "builds" / candidate["build_id"] / "cases.json"
    reject_links(holdout)
    reject_links(cases)
    try:
        require(holdout.stat().st_size <= 2 * 1024**2 and cases.stat().st_size <= 2 * 1024**2,
                "效率比較案例超出已驗證範圍。")
        corpus = read_json(cases)
        hashes = (digest(case_content(workspace.root, unique(read_json(holdout)))),
                  digest(case_content(workspace.root, corpus)))
    except (OSError, ValueError):
        require(False, "效率比較案例已變更或無法取得。")
    require(hashes == (report["holdout_hash"], scope["candidate_cases_hash"]), "效率比較案例已變更，請重新驗證。")
    if recorded := state["efficiency_repair"].get("recorded_baseline"):
        from ..efficiency.deterministic import match_recorded_runs, recorded_comparison

        run_ids = [row["run_id"] for row in report["paired"]["baseline_runs"]]
        baseline = match_recorded_runs(workspace, recorded, corpus, run_ids)
        require(recorded_comparison(baseline, corpus, candidate) == report["paired"],
                "原版模型回執或等值比較已改變，請重新驗證。")
