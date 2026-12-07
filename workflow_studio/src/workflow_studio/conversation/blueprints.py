"""Freeze an approved design, check it with the installed importer, then deliver inert bytes."""

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from filelock import FileLock
from routinekeel_contracts.approval import is_finalization_approval
from routinekeel_contracts.graph_trials import trial_case_gaps
from routinekeel_contracts.graph_validator import validate_blueprint
from routinekeel_contracts.paths import safe_relative
from routinekeel_contracts.runtime_environment import python_in, workspace_environment
from routinekeel_contracts.skill_files import (
    SKILL_BUNDLE,
    check_skill_bundle,
    check_skill_files,
    is_skill_text,
    missing_skill_files,
)

from ..contracts import StudioError
from ..ingestion.security import reject_links
from ..project.models import canonical_json
from .interviews import DOMAINS, digest


def fail(message):
    raise StudioError("BLUEPRINT_BLOCKED", message)


def visible_design(decisions):
    graph_fields = {"steps", "inputs", "outputs", "quality", "controls", "review", "capabilities"}
    return {key: value for key, value in decisions.items() if key not in graph_fields}


def check_portable(value, *, source_snapshot=False):
    if isinstance(value, dict):
        for key, child in value.items():
            if (
                key.casefold()
                in {
                    "api_key",
                    "access_token",
                    "private_key",
                    "password",
                    "client_secret",
                    "authorization",
                }
                and child
            ) and (not isinstance(child, str) or not child.startswith("secret://")):
                fail("設計含有私人認證欄位，請改為具名需求。")
            check_portable(child, source_snapshot=source_snapshot)
    elif isinstance(value, list):
        for child in value:
            check_portable(child, source_snapshot=source_snapshot)
    elif isinstance(value, str) and re.search(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bBearer [A-Za-z0-9._~+/=-]{12,}|"
        r"\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{20,})|"
        r"""https?://[^/\s@:"'\\]+:[^/\s@"'\\]+@|[?&](?:token|key|signature)=[^\s&]{12,}"""
        + (
            ""
            if source_snapshot
            else r"|(?:(?<![A-Za-z0-9_-])[A-Za-z]:[\\/]|/(?:Users|home)/)[^\s]+"
        ),
        value,
        re.IGNORECASE,
    ):
        fail("設計含有認證資料或本機絕對路徑，請先修訂。")


def skill_contents(studio, pid, selections, *, current=False, require_complete=False):
    attachments, versions = {}, {}
    for selection in selections:
        if set(selection) != {"name", "source_id", "version"}:
            fail("技能來源須指定名稱、來源與版本。")
        name = safe_relative(selection["name"])
        if "/" in name or name in versions:
            fail("技能名稱須唯一且為單一目錄。")
        source = studio.sources.get(pid, selection["source_id"], version=selection["version"])
        if current and (
            source.status != "active"
            or studio.sources.get(pid, source.source_id).version != source.version
        ):
            fail("技能來源已更新或封存，請重新檢視。")
        versions[name] = {
            "source_id": source.source_id,
            "version": source.version,
            "sha256": source.content_hash,
        }
        contents = {}
        for item in source.manifest["files"]:
            relative = safe_relative(item["path"])
            contents[relative] = studio.sources.content(
                pid, source.source_id, item["path"], version=source.version
            )
        bundled = SKILL_BUNDLE in contents
        inventory = check_skill_bundle(contents[SKILL_BUNDLE]) if bundled else contents
        for path, data in inventory.items():
            if is_skill_text(path):
                check_portable(data.decode("utf-8-sig"), source_snapshot=bundled)
        missing = missing_skill_files(inventory) if require_complete or bundled else []
        if require_complete and missing and not bundled:
            fail(
                "技能 "
                + name
                + " 缺少引用檔案："
                + "、".join(missing[:12])
                + "。請讓宿主匯入完整技能資料夾或壓縮檔。"
            )
        if bundled:
            versions[name]["members"] = {
                path: hashlib.sha256(data).hexdigest() for path, data in sorted(inventory.items())
            }
            if missing:
                versions[name]["missing_references"] = missing
        attachments.update({"skills/" + name + "/" + path: data for path, data in contents.items()})
    return attachments, versions


def archive_bytes(graph, files):
    check_portable(graph)
    check_skill_files(graph, files)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in sorted(
            {"blueprint.json": canonical_json(graph).encode(), **files}.items()
        ):
            info = zipfile.ZipInfo("design/" + name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, body, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def prepare(
    studio,
    project_id,
    expected_revision,
    request_id,
    graph,
    design=None,
    skills=None,
    lineage=None,
    *,
    diagram_labels=None,
    collection_requirements=None,
    _pattern_compositions=None,
    _pattern_rehearsal=None,
    _source_import=None,
    workflow_submission=False,
):
    design = {} if design is None else design
    skills = [] if skills is None else skills
    revision_source = {}
    if lineage is not None:
        if (
            not isinstance(lineage, dict)
            or set(lineage) != {"base_source_hash", "improvement_id"}
            or not all(
                isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in lineage.values()
            )
        ):
            fail("修訂來源須包含提案與原藍圖指紋。")
        revision_source = {"lineage": lineage}
    if not isinstance(design, dict) or set(design) - DOMAINS.keys():
        fail("設計摘要含未知領域。")
    if graph.get("provenance"):
        fail("來源追蹤由 Studio 依專案版本產生。")
    if (
        isinstance(graph.get("quality_contract"), dict)
        and "execution_review" in graph["quality_contract"]
    ):
        fail("關鍵檢核及交付模式請透過工作流定稿入口設定。")
    if _pattern_compositions is not None:
        graph = {**graph, "provenance": {"pattern_compositions": _pattern_compositions}}
        if _pattern_rehearsal is not None:
            graph["provenance"]["pattern_rehearsal"] = _pattern_rehearsal
    if _source_import is not None:
        graph = {**graph, "provenance": {"source_import": _source_import}}
    from .diagram_projection import normalize_diagram_labels

    model, order = validate_blueprint(graph)
    canonical = model.model_dump(mode="json", exclude_none=True)
    provided_labels = normalize_diagram_labels(model, diagram_labels)
    rewrite = None
    if (
        workflow_submission
        and not lineage
        and not (set(design) & {"steps", "controls", "capabilities"})
    ):
        from .collection_rewrite import rewrite_draft

        canonical, rewrite = rewrite_draft(canonical, collection_requirements)
        if rewrite is not None:
            model, order = validate_blueprint(canonical)
            provided_labels = normalize_diagram_labels(model, provided_labels, inherited=True)
    for entries in provided_labels.values():
        check_portable(list(entries.values()))

    def edit(db, state):
        if state["phase"] == "paused":
            fail("請先恢復訪談。")
        files, versions = skill_contents(
            studio, project_id, skills, current=True, require_complete=True
        )
        controls = [n for n in canonical["nodes"] if n["kind"] not in {"task", "human_review"}]
        summary = {
            "goal": model.workflow.goal,
            "inputs": canonical["inputs"],
            "outputs": canonical["outputs"],
            "steps": canonical["nodes"],
            "controls": controls,
            "review": [
                {"step": n["id"], "prompt": n["prompt"]}
                for n in canonical["nodes"]
                if n["kind"] == "human_review"
            ],
            "capabilities": [
                {
                    "node": n["id"],
                    "capability": n["capability"],
                    "permissions": n["permissions"],
                    "side_effect": n["side_effect"],
                }
                for n in canonical["nodes"]
                if n["kind"] == "task"
            ],
            "quality": canonical["quality_contract"],
            "success": canonical["quality_contract"].get("success_criteria"),
            "cases": canonical["quality_contract"].get("golden_cases"),
            "evolution": canonical["evolution_policy"] or {"automatic_promotion": False},
            "actors": "本機使用者",
            "preferences": {},
            "recovery": "中斷後保留已完成成果",
            "budget": "未授權付費",
            "rules": None,
        }
        open_domains = []
        for key, item in state["coverage"].items():
            if item["status"] == "blocked":
                open_domains.append(key)
            if key in design:
                if item["status"] == "confirmed" and item["value"] != design[key]:
                    fail("請先修訂已確認的決策：" + key)
                if (
                    key
                    in {
                        "goal",
                        "inputs",
                        "outputs",
                        "steps",
                        "controls",
                        "review",
                        "capabilities",
                        "quality",
                        "success",
                        "cases",
                    }
                    and design[key] != summary[key]
                ):
                    fail("摘要與圖形欄位不一致：" + key)
                summary[key] = design[key]
            if item["status"] == "confirmed":
                # Keep the human wording as well as the executable design representation.
                if key == "goal" and item["value"] != summary["goal"]:
                    fail("圖形目標與已確認訪談不符。")
                if key not in design and key not in {
                    "goal",
                    "inputs",
                    "outputs",
                    "steps",
                    "controls",
                    "review",
                    "capabilities",
                    "quality",
                    "success",
                    "cases",
                }:
                    summary[key] = item["value"]
        confirmed = {
            k: {"value": v["value"], "revision": v["revision"]}
            for k, v in state["coverage"].items()
            if v["status"] == "confirmed"
        }
        proposed = {
            **revision_source,
            **({"workflow_submission": True} if workflow_submission else {}),
            "graph": canonical,
            "decisions": summary,
            "confirmed": confirmed,
            "skill_sources": versions,
            "skill_files": {n: hashlib.sha256(b).hexdigest() for n, b in files.items()},
            "selections": skills,
            "order": order,
            "project_id": project_id,
            "revision": expected_revision + 1,
            "open_design_domains": open_domains,
        }
        if rewrite is not None:
            proposed["collection_rewrite"] = rewrite
        elif collection_requirements is not None:
            proposed["collection_rewrite_declined"] = True
        check_skill_files({"provenance": {"skill_files": proposed["skill_files"]}}, files)
        case_gaps = trial_case_gaps(summary["cases"], canonical["outputs"])
        if case_gaps:
            proposed["build_gaps"] = case_gaps
        from .design_review import draft_presentation, review_sections, review_text

        check_portable(canonical)
        check_portable(visible_design(summary))
        previous = state.get("blueprint_proposal", {})
        previous_draft = (
            previous.get("draft_design", {})
            if previous.get("graph", {}).get("workflow", {}).get("id") == model.workflow.id
            else {}
        )
        labels = provided_labels
        if diagram_labels is None:
            labels = normalize_diagram_labels(
                model, previous_draft.get("diagram_labels"), inherited=True
            )
        proposed["draft_design"] = draft_presentation(
            canonical, diagram_labels=labels, previous=previous_draft.get("projection")
        )
        proposed["status"] = "design_review_required"
        proposed["review_sections"] = review_sections(proposed)
        proposed["display_text"] = review_text(proposed)
        proposed["proposal_id"] = digest(proposed)
        state["blueprint_proposal"] = proposed
        state["phase"] = "needs_confirmation"

    state = studio.interviews._change(
        project_id,
        expected_revision,
        request_id,
        {
            "action": "workflow_draft" if workflow_submission else "blueprint_preview",
            "graph": canonical,
            "design": design,
            "skills": skills,
            **({"diagram_labels": provided_labels} if diagram_labels is not None else {}),
            **(
                {"collection_requirements": collection_requirements}
                if collection_requirements is not None
                else {}
            ),
            **revision_source,
        },
        edit,
    )
    return state["blueprint_proposal"]


def check_import(raw, expected, workspace, *, runtime_python=None):
    exe = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    adjacent = Path(sys.prefix).resolve().parent / ".venv" / exe
    if runtime_python is None:
        environment = workspace_environment(workspace)
        if environment is not None:
            runtime_python = python_in(environment)
        elif Path(sys.prefix).name == ".studio-venv" and adjacent.is_file():
            runtime_python = adjacent
        else:
            runtime_python = sys.executable
    with tempfile.TemporaryDirectory(prefix="rk-export-check-") as folder:
        path = Path(folder) / "source.zip"
        path.write_bytes(raw)
        code = (
            "import json,sys;from pathlib import Path;from flow_base.blueprints.source import inspect_blueprint;"
            "source,_=inspect_blueprint(Path(sys.argv[1]).read_bytes());print(json.dumps(source['graph']))"
        )
        try:
            result = subprocess.run(
                [str(runtime_python), "-I", "-X", "utf8", "-c", code, str(path)],
                capture_output=True,
                encoding="utf-8",
                cwd=folder,
                timeout=40,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise StudioError(
                "BLUEPRINT_BLOCKED", "無法啟動底座 Python 完成藍圖匯入驗證。"
            ) from exc
        if result.returncode or json.loads(result.stdout) != expected:
            fail("底座匯入結果與已確認設計不一致。")


def materialize(studio, workflow, raw):
    key = hashlib.sha256(raw).hexdigest()
    exports = studio.repository.root / "workflow_exports"
    folder = exports / safe_relative(workflow)
    for parent in (exports, folder):
        parent.mkdir(exist_ok=True)
        reject_links(parent)
    target = folder / (key + ".zip")
    lock = folder / (key + ".lock")
    if lock.exists() or lock.is_symlink():
        reject_links(lock)
    with FileLock(str(lock), timeout=15):
        if target.exists() or target.is_symlink():
            reject_links(target)
            if target.read_bytes() != raw:
                fail("已儲存的工作流來源與版本內容不符，已保留原檔。")
        else:
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
                staged = Path(temp.name)
                try:
                    temp.write(raw)
                    temp.flush()
                    os.fsync(temp.fileno())
                finally:
                    temp.close()
            try:
                os.replace(staged, target)
            finally:
                staged.unlink(missing_ok=True)
    return target


def export(
    studio,
    workspace,
    project_id,
    expected_revision,
    request_id,
    proposal_id,
    user_text,
    decision,
    review_hash=None,
    shown_sections=None,
    *,
    runtime_python=None,
    workflow_submission=False,
):
    if not isinstance(user_text, str) or not user_text.strip():
        fail("請先在對話確認目前顯示的藍圖摘要。")

    approved_bytes = None

    def edit(db, state):
        nonlocal approved_bytes
        proposal = state.get("blueprint_proposal", {})
        if (
            proposal.get("proposal_id") != proposal_id
            or proposal.get("revision") != expected_revision
            or bool(proposal.get("workflow_submission")) != workflow_submission
        ):
            fail("摘要已過期，請重新預覽。")
        if decision == "decline":
            state.pop("blueprint_proposal")
            state["phase"] = "collecting"
            state["last_blueprint_decision"] = {
                "proposal_id": proposal_id,
                "decision": decision,
                "user_text": user_text,
            }
            return
        if decision != "approve":
            fail("尚未收到這一版的匯出決定。")
        if (
            proposal.get("status") != "ready_for_confirmation"
            or "design_review" not in proposal
            or not review_hash
            or review_hash != proposal.get("review_hash")
        ):
            fail("須先顯示完整定稿，並確認該版的定稿指紋。")
        if not workflow_submission and not proposal.get("draft_confirmation"):
            fail("這份定稿缺少初稿校閱回覆，請重新預覽並校閱初稿。")
        reply = user_text.strip().rstrip("。！.!").strip().casefold()
        if workflow_submission:
            if not is_finalization_approval(user_text):
                fail("請轉交使用者對本版流程明確送交工作流定稿的實際答覆。")
        elif reply not in {
            "確認定稿並匯出",
            "同意定稿並匯出",
            "同意匯出",
            "確認匯出",
            "可匯出",
            "同意這份設計",
            "確認匯出新版",
            "確認匯出這份回歸候選",
            "approve and export",
            "confirm and export",
        }:
            fail("回覆未明確核准匯出，請使用「確認定稿並匯出」或選擇拒絕。")
        from .design_review import require_shown_sections

        require_shown_sections(proposal, shown_sections)
        files, versions = skill_contents(studio, project_id, proposal["selections"], current=True)
        if versions != proposal["skill_sources"]:
            fail("技能來源版本已變更。")
        graph = dict(proposal["graph"])
        registry = studio.tools.packs
        rehearsal = graph["provenance"].get("pattern_rehearsal")
        if rehearsal:
            from ..patterns.evolution import get, rehearsal_trial

            target_ref = get(studio, rehearsal)["target_ref"]
        for composition in graph["provenance"].get("pattern_compositions", []):
            ref = composition["ref"]
            if rehearsal and ref == target_ref:
                rehearsal_trial(
                    studio, rehearsal, ref, composition["hash"], composition["qualification_hash"]
                )
                continue
            pattern = registry.pattern_status(ref)
            if (
                pattern["status"] != "active"
                or pattern["content_hash"] != composition["hash"]
                or pattern["qualification_hash"] != composition["qualification_hash"]
                or not registry._has_active_pack(ref)
            ):
                fail("Pattern 版本、試做收據或 Pack 狀態已更改，請重新核對草稿。")
        graph["provenance"] = {
            **graph["provenance"],
            **({"lineage": proposal["lineage"]} if "lineage" in proposal else {}),
            "project_id": project_id,
            "interview_revision": expected_revision,
            "proposal_id": proposal_id,
            "decisions_hash": digest(proposal["decisions"]),
            "design": visible_design(proposal["decisions"]),
            "skill_sources": versions,
            "skill_files": proposal["skill_files"],
        }
        graph["provenance"]["design_review"] = {
            "sha256": proposal["review_hash"],
            "details": proposal["design_review"],
        }
        raw = archive_bytes(graph, files)
        if workflow_submission:
            approved_bytes = raw
        else:
            check_import(raw, graph, workspace, runtime_python=runtime_python)
        state["workflow_submission" if workflow_submission else "blueprint_revision"] = {
            "graph": graph,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "revision": expected_revision + 1,
            "selections": proposal["selections"],
            "confirmation_text": user_text,
            "shown_sections": shown_sections,
        }
        for domain, value in proposal["decisions"].items():
            item = state["coverage"][domain]
            if item["status"] != "confirmed":
                item.update(
                    value=value,
                    status="confirmed",
                    origin="desktop_conversation",
                    evidence_refs=["design-summary/" + proposal_id],
                    revision=expected_revision + 1,
                )
        state["stale_cases"] = []
        state["phase"] = "workflow_confirmed" if workflow_submission else "exported"

    state = studio.interviews._change(
        project_id,
        expected_revision,
        request_id,
        {
            "action": "submit_for_finalization" if workflow_submission else "export",
            "proposal_id": proposal_id,
            "user_text": user_text,
            "decision": decision,
            **({"review_hash": review_hash} if review_hash is not None else {}),
            **({"shown_sections": shown_sections} if shown_sections is not None else {}),
        },
        edit,
    )
    if decision == "decline":
        return {"status": "declined", "project_id": project_id, "revision": state["revision"]}
    if workflow_submission:
        return submission_result(studio, state, approved_bytes)
    return deliver(studio, state["blueprint_revision"], project_id)


def submission_result(studio, state, raw=None):
    project_id = state["project_id"]
    if (
        state.get("last_blueprint_decision", {}).get("decision") == "decline"
        and state["phase"] == "collecting"
    ):
        return {"status": "declined", "project_id": project_id, "revision": state["revision"]}
    revision = state["workflow_submission"]
    if raw is None:
        raw = approved_archive(studio, revision, project_id)
    return {
        "status": "workflow_confirmed",
        "project_id": project_id,
        "revision": revision["revision"],
        "workflow_id": revision["graph"]["workflow"]["id"],
        "sha256": revision["sha256"],
        "graph_sha256": digest(revision["graph"]),
        "archive_data": base64.b64encode(raw).decode("ascii"),
    }


def approved_archive(studio, revision, project_id):
    graph = revision["graph"]
    files, _ = skill_contents(studio, project_id, revision["selections"])
    raw = archive_bytes(graph, files)
    if hashlib.sha256(raw).hexdigest() != revision["sha256"]:
        fail("歷史來源與匯出版本指紋不一致。")
    return raw


def deliver(studio, revision, project_id):
    raw = approved_archive(studio, revision, project_id)
    graph = revision["graph"]
    path = materialize(studio, graph["workflow"]["id"], raw)
    return {
        "status": "exported",
        "project_id": project_id,
        "revision": revision["revision"],
        "path": str(path),
        "sha256": revision["sha256"],
    }
