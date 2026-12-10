"""First installation. Drafts and trials live outside discoverable workflow folders."""

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from routinekeel_contracts.skill_files import SKILL_BUNDLE

from ..execution.process import worker_environment
from ..outputs import reject_links
from ..package_updates import (
    MAX_ZIP,
    _idle,
    _read_archive,
    ensure_no_pending,
    package_lock,
)
from ..runtime import (
    FlowError,
    atomic_bytes,
    atomic_copy,
    atomic_json,
    digest,
    read_json,
    sha256,
)
from ..workflow_sources import directory as source_directory
from ..workspace import Manifest
from .adapter import ADAPTER_SOURCE, PENDING_ADAPTER_SOURCE, workflow_module
from .ir import POLICY_VERSION, check_with_studio, studio_ir
from .recipe import compile_plan, local_operations
from .source import inspect_blueprint, require
from .trial_evidence import retain_trial_evidence, verify_trial_evidence
from .wheel import write_wheel


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2).encode()


def _temporary_check(workspace, prefix):
    # Some native Windows wheel dependencies cannot load DLLs from the long sandbox TEMP path.
    if sys.platform == "win32" and len(str(workspace)) < len(tempfile.gettempdir()):
        reject_links(workspace)
        return tempfile.TemporaryDirectory(prefix=".rk-", dir=workspace)
    # macOS can return TMPDIR under /var, a system alias for /private/var.
    return tempfile.TemporaryDirectory(prefix=prefix, dir=Path(tempfile.gettempdir()).resolve(strict=True))


def admission(ir, package_hash, validation, evidence):
    from routinekeel_contracts.builder import issue_admission

    if pending := evidence.get("pending_installation"):
        require(validation["status"] == "PASS" and evidence.get("runtime_load") == "PASS"
                and evidence.get("execution_guard") == "PASS" and evidence.get("cases") == [],
                "待補強安裝須通過套件完整性、隔離載入及執行擋點檢查。")
        result = {"policy": "routinekeel-builder/pending-bindings-1", "package_hash": package_hash,
                  "ir_hash": digest(ir), "approval_hash": digest(pending), "case_count": 0}
        return {**result, "receipt_hash": digest(result)}
    if pending := evidence.get("deferred_acceptance"):
        require(
            validation["status"] == "PASS"
            and evidence.get("runtime_load") == "PASS" and evidence.get("cases") == []
            and re.fullmatch(r"[0-9a-f]{64}", pending.get("approval_sha256", ""))
            and re.fullmatch(r"[0-9a-f]{64}", pending.get("case_scope", "")),
            "先安裝須具備文字案例的實際選擇及隔離載入驗證。",
        )
        receipt = {
            "policy": "routinekeel-builder/pending-real-runs-1",
            "package_hash": package_hash,
            "ir_hash": digest(ir),
            "deferred_acceptance_hash": digest(pending),
            "case_count": 0,
            "pending_case_count": len(pending["cases"]),
        }
        return {**receipt, "receipt_hash": digest(receipt)}
    return issue_admission(
        ir,
        package_hash,
        validation["status"],
        [
            {
                "case_id": str(row["case"]),
                "status": "passed" if evidence["passed"] else "failed",
                "output_hash": row["observed_outputs_hash"],
            }
            for row in evidence["cases"]
        ],
    )


def read_archive(path):
    require(path.is_file() and path.stat().st_size <= MAX_ZIP, "附件不存在或過大")
    with path.open("rb") as f:
        raw = f.read(MAX_ZIP + 1)
    require(len(raw) <= MAX_ZIP, "附件過大")
    return raw


def draft_dir(ws, key):
    return source_directory(ws.runtime.home, key)


def unpack_workflow_source(path, raw):
    """Read the design embedded in an older executable workflow, when present."""
    suggested = None
    # Portable packages carry the original, inert blueprint. Recompile locally.
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        executable = any(n.endswith(".whl") for n in archive.namelist()) and not any(
            n.endswith("/workflow.definition.json") for n in archive.namelist()
        )
    if executable:
        manifest, files, _, _ = _read_archive(path, raw=raw)
        with zipfile.ZipFile(io.BytesIO(files[manifest.package])) as wheel:
            item = wheel.getinfo(manifest.python_module + "/source.blueprint")
            require(item.file_size <= MAX_ZIP, "藍圖來源過大")
            raw = wheel.read(item)
            suggested = json.loads(wheel.read(manifest.python_module + "/conversion.json"))
    return raw, suggested


def import_source(ws, path, *, expected_sha=None):
    raw = read_archive(path)
    if expected_sha is not None and hashlib.sha256(raw).hexdigest() != expected_sha:
        raise FlowError("PREFLIGHT_STALE", "套件已變更，請重新預檢。")
    raw, suggested = unpack_workflow_source(path, raw)
    src = _draft_source(raw)
    folder = draft_dir(ws, src["source_hash"])
    with package_lock(ws):
        _write_draft(folder, raw, src)
        if suggested is not None:
            atomic_json(folder / ("proposal-" + digest(suggested) + ".json"), suggested)
    return {
        "status": "draft",
        "draft_id": src["source_hash"],
        "workflow_id": src["manifest"]["id"],
        "version": src["manifest"]["version"],
        "steps": src["steps"],
        "blueprint_schema_version": src.get("blueprint_schema_version", 1),
        "dependencies": src["dependencies"],
        "gaps": src["gaps"],
        "review": src["definition"]["review"],
        "draft": str(folder),
        "suggested_resolution": suggested,
        "findings": src["findings"],
        "local_operations": {k: v.dist.version for k, v in local_operations().items()},
    }


def _draft_source(raw):
    src, _files = inspect_blueprint(raw)
    if "graph" not in src:
        try:
            from ..graph.source import convert_linear

            src["graph"], src["graph_order"] = convert_linear(src)
        except ImportError:
            src["findings"].append({"kind": "graph_conversion", "code": "VALIDATOR_UNAVAILABLE"})
        except FlowError as exc:
            src["findings"].append(
                {"kind": "graph_conversion", "code": exc.code, "reason": str(exc)}
            )
    return src


def _write_draft(folder, raw, source):
    atomic_bytes(folder / "source.zip", raw)
    atomic_json(folder / "blueprint.json", source)


def recover_embedded_draft(ws, raw, source_hash, *, graph_hash=None):
    """Verify and save the exact content-addressed source received from a plan or Studio."""
    src = _draft_source(raw)
    require(src["source_hash"] == source_hash, "原 Run 的藍圖指紋已變更。")
    if graph_hash is not None:
        require("graph" in src and digest(src["graph"]) == graph_hash, "底座匯入結果與已確認流程不一致。")
    folder = draft_dir(ws, source_hash)
    with ws.runtime.lock("blueprint-draft:" + source_hash, timeout=10):
        if not (folder / "source.zip").is_file() or not (folder / "blueprint.json").is_file():
            _write_draft(folder, raw, src)
    return source_hash


def read_member(ws, key, name, offset):
    from routinekeel_contracts.skill_files import (
        SKILL_BUNDLE,
        check_skill_bundle,
        is_skill_text,
    )

    folder = draft_dir(ws, key)
    raw = read_archive(folder / "source.zip")
    require(hashlib.sha256(raw).hexdigest() == key, "草稿來源已變更")
    _src, files = inspect_blueprint(raw)
    data = files.get(name)
    if data is None and name.startswith("skills/") and name.count("/") >= 2:
        _category, skill, member = name.split("/", 2)
        bundle = files.get(f"skills/{skill}/{SKILL_BUNDLE}")
        if bundle is not None:
            data = check_skill_bundle(bundle).get(member)
    require(data is not None and is_skill_text(name), "請選擇藍圖內的文字檔")
    content = data.decode("utf-8-sig")
    require(type(offset) is int and 0 <= offset <= len(content), "文字位移無效")
    return {
        "draft_id": key,
        "member": name,
        "offset": offset,
        "total_chars": len(content),
        "text": content[offset : offset + 16384],
    }


def _workflow_skills(files):
    groups = {}
    for path, data in files.items():
        if path.startswith("skills/"):
            _, skill, member = path.split("/", 2)
            groups.setdefault(skill, {})[member] = data
    release = {}
    for skill, members in groups.items():
        bundle = members.get(SKILL_BUNDLE)
        if bundle is None:
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w") as archive:
                for name, data in sorted(members.items()):
                    info = zipfile.ZipInfo(name)
                    info.create_system = 3
                    info.external_attr = 0o100644 << 16
                    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
            bundle = output.getvalue()
        release[f"skills/{skill}.skill"] = bundle
    return release


def pack(directory, src, plan, raw, resolution, ir, registry, *, attachments):
    manifest = dict(src["manifest"])
    workflow_id = manifest["id"]
    module = workflow_module(workflow_id)
    version = plan["version"]
    wheel = directory / f"{module}-{version}-py3-none-any.whl"
    guide = (
        "此流程透過底座接受 JSON 工作輸入。執行 run 後查看 blueprint.pending；"
        "透過 workflow-task 完成各步並依回執續跑。見 flow_base/AGENTS.md。"
    )
    if plan.get("pending_bindings"):
        guide = "此流程已封裝為可安裝版本。查閱定稿工作狀態，等必要能力齊備後再執行。"
    skill_files = _workflow_skills(attachments)
    if skill_files:
        guide += (
            "\n\n本流程所選技能存於 `skills/`，底座按本版步驟以 Documa Skill Loader 載入。"
            "宿主需另行載入時，將對應 `.skill` 解至隔離技能根目錄並交由 Documa 具名選取。"
        )
    if plan["format"] == 2:
        manifest.update(
            schema_version=1,
            runtime_api="0.2",
            description=manifest["title"],
            keywords=[manifest["id"]],
        )
    payload = {
        "adapter.py": PENDING_ADAPTER_SOURCE if plan.get("pending_bindings") else ADAPTER_SOURCE,
        "__init__.py": b"",
        "plan.json": encoded(plan),
        "tool-signatures.json": encoded(registry),
        "source.blueprint": raw,
        "conversion.json": encoded({k: v for k, v in resolution.items() if k != "bindings"}),
    }
    # Keep attachment code inert. Only selected Markdown is exposed at execution.
    reject_links(wheel)
    with tempfile.TemporaryDirectory(prefix=".wheel-", dir=directory) as temporary:
        staged_wheel = Path(temporary) / "candidate.whl"
        write_wheel(staged_wheel, module, version, {module + "/" + k: v for k, v in payload.items()})
        atomic_copy(staged_wheel, wheel)
    manifest.update(
        module=module,
        version=version,
        package=wheel.name,
        sha256=sha256(wheel),
        actions=[],
        input_extensions=[".json"],
        output_layout="categorized-v1",
        outputs={},
        defaults={},
        rules=[],
        parameter_paths=[],
    )
    Manifest.model_validate(manifest)
    release = {
        "flow.json": encoded(manifest),
        wheel.name: wheel.read_bytes(),
        "AGENTS.md": guide.encode(),
        "README.md": (manifest["title"] + "\n\n" + guide).encode(),
        "workflow.ir.json": encoded(ir),
        "PROVENANCE.md": (
            "Blueprint SHA-256: "
            + src["source_hash"]
            + "\nIR SHA-256: "
            + digest(ir)
            + "\nRuntime plan SHA-256: "
            + digest(plan)
        ).encode(),
        "settings.example.json": b"{}",
        **skill_files,
    }
    path = directory / "workflow.zip"
    reject_links(path)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for name, body in sorted(release.items()):
            member = zipfile.ZipInfo(manifest["id"] + "/" + name)
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            member.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(member, body)
    atomic_bytes(path, archive.getvalue())
    _read_archive(path)
    return path


def verify(ws, key, resolution, cases, *, build_id=None, coverage=None, offline=False,
           deferred_acceptance=None, plan_in_trial=False, deadline=None, collect_cases=False,
           expected_cases_sha256=None, collection_rewrite_scope=None, pending_installation=None):
    from time import monotonic

    require(deadline is None or monotonic() < deadline, "隔離試做已達時間上限。")
    folder = draft_dir(ws, key)
    raw = read_archive(folder / "source.zip")
    src, files = inspect_blueprint(raw)
    require(src["source_hash"] == key, "草稿來源已變更")
    if pending_installation is not None:
        require(src.get("blueprint_schema_version") == 2 and deferred_acceptance is None and coverage is None,
                "只有已確認的 Graph 首次安裝可保留待補強能力。")
    executes_cases = deferred_acceptance is None and pending_installation is None
    build = build_id or uuid.uuid4().hex
    require(re.fullmatch(r"[0-9a-f]{32}", build), "建置識別碼無效")
    dest = folder / "builds" / build
    reject_links(dest)
    dest.mkdir(parents=True, exist_ok=build_id is not None)
    atomic_json(dest / "resolution.json", resolution)
    validation = {"policy_version": POLICY_VERSION, "status": "NOT_RUN"}
    try:
        if src.get("blueprint_schema_version") == 2:
            from routinekeel_contracts.graph_trials import trial_case_gaps

            from ..graph.builder import build_graph
            from ..graph.degradation import check_degradation

            check_degradation(ws, key, src["graph"]["provenance"].get("degraded_delivery"))
            plan, ir, registry, cases = build_graph(
                src, resolution, cases, ws.root, attachments=files, coverage=coverage, offline=offline,
                deferred_acceptance=deferred_acceptance, pending_bindings=pending_installation is not None,
            )
            if executes_cases:
                gaps = trial_case_gaps(cases, ir["outputs"], allow_expected_error=collect_cases)
                require(not gaps, "；".join(dict.fromkeys(gap["reason"] for gap in gaps)))
            capability_evidence = registry["bindings"]
            resolution = {**resolution, "bindings": capability_evidence}
            atomic_json(dest / "resolution.json", resolution)
        else:
            plan = compile_plan(src, resolution)
            from ..graph.capabilities import validate_bindings
            from .bundled_skills import load_bundled_skills

            capability_evidence = validate_bindings(ws.root, resolution["bindings"])
            load_bundled_skills(ws.root, plan, src, files)
            ir, registry = studio_ir(src, plan)
        atomic_json(dest / "workflow.ir.json", ir)
        atomic_json(dest / "tool-signatures.json", registry)
        atomic_json(dest / "cases.json", cases)
        if coverage is not None and executes_cases:
            atomic_json(dest / "completion-cases.json", coverage)
        case_input_hash = None
        if executes_cases and (coverage is not None or expected_cases_sha256 is not None):
            from ..evolution.comparison import case_content

            case_input_hash = digest(case_content(ws.root, cases))
            require(expected_cases_sha256 is None or expected_cases_sha256 == case_input_hash,
                    "比較素材與已確認範圍不符。")
        path = pack(dest, src, plan, raw, resolution, ir, registry, attachments=files)
        if executes_cases:
            require(isinstance(cases, list) and 1 <= len(cases) <= 20, "需要 1–20 組驗收案例")
        require(len(encoded(cases)) <= 2 * 1024**2, "案例描述太大")
        from .trial import stage_fixtures

        with _temporary_check(ws.root, "rk-trial-") as temp:
            trial = Path(temp) / ("w" if sys.platform == "win32" else "workspace")
            trial.mkdir()
            trial_catalog = Path(temp) / "host" / "catalog.json"
            source_catalog = None
            if any(item["provider"] in {"desktop_host", "portable_local", "toolchain"}
                   for item in capability_evidence.values()):
                from ..graph.capabilities import read_host_inventory

                # The trial can inspect already observed tool metadata; its receipts are disposable.
                source_catalog = read_host_inventory(ws.root, refresh=not offline)
            atomic_json(trial_catalog, source_catalog or {
                "version": 1, "expires_at": "2099-01-01T00:00:00+00:00", "tools": {},
            })
            stage_fixtures(ws.root, trial, cases)
            if case_input_hash is not None:
                require(digest(case_content(trial, cases)) == case_input_hash, "試做素材在匯入期間已變更。")
            _, members, _modes, _ = _read_archive(path)
            task = trial / src["manifest"]["id"]
            task.mkdir()
            for n, body in members.items():
                member = task / n
                member.parent.mkdir(parents=True, exist_ok=True)
                member.write_bytes(body)
            validation = check_with_studio(ir, registry, task)
            require(validation["status"] == "PASS", validation.get("reason", "必要驗證未通過"))
            atomic_json(
                trial / "share_states/blueprint_bindings" / (digest(plan) + ".json"),
                resolution["bindings"],
            )
            if plan["format"] == 2:
                from ..graph.preparation import copy_preparations
                from ..workspace import Workspace

                copy_preparations(ws.runtime, Workspace(trial).runtime, capability_evidence)
                locks = {item["lock_hash"] for item in capability_evidence.values() if "lock_hash" in item}
                if locks:
                    from routinekeel_contracts.graph_validator import validate_blueprint

                    from ..graph.locking import copy_lock_for_trial
                    from ..graph.qualification import graph_fingerprint

                    shape, _ = validate_blueprint(ir)
                    require(len(locks) == 1, "候選試做須使用同一份環境鎖定。")
                    copy_lock_for_trial(ws.root, trial, graph_fingerprint(shape), next(iter(locks)))
            evidence = _exercise_candidate(
                trial, task.name, dest, trial_catalog, cases, deferred_acceptance,
                repeat=build_id is not None,
                plan_in_trial=plan_in_trial and src.get("blueprint_schema_version") == 2,
                deadline=deadline,
                collect_cases=collect_cases,
                pending_installation=pending_installation,
            )
        if collection_rewrite_scope is not None:
            from .collection_trial import verify_rewrite

            evidence["collection_rewrite"] = verify_rewrite(
                ws, dest, collection_rewrite_scope, key, ir, resolution["bindings"], cases, evidence, plan_hash=digest(plan),
            )
        if src.get("blueprint_schema_version") == 2:
            from ..graph.runtime_environment import (
                basic_verification,
                binding_environment,
            )

            evidence["basic_verification"] = basic_verification(
                ws.root, src["graph"], {"bindings": capability_evidence}, binding_environment(ws.root)
            )
        record = {
            "status": "verified",
            "validation": validation,
            "workflow_id": task.name,
            "draft_id": key,
            "build_id": build,
            "archive_sha256": sha256(path),
            "archive": str(path),
            "plan_hash": digest(plan),
            "bindings_hash": digest(resolution["bindings"]),
            "capability_evidence": capability_evidence,
            "evidence": evidence,
        }
        record["builder_receipt"] = admission(ir, record["archive_sha256"], validation, evidence)
        if coverage is not None and executes_cases:
            record["completion_cases"] = {
                "coverage_hash": digest(coverage), "cases_hash": digest(cases), "input_hash": case_input_hash,
            }
        record["install_hash"] = digest(record)
        atomic_json(dest / "verification.json", record)
        return record
    except Exception as exc:
        atomic_json(
            dest / "verification.json",
            {
                "status": "blocked",
                "validation": validation,
                "build_id": build,
                "reason": str(exc)[:1500],
            },
        )
        if isinstance(exc, FlowError) and exc.code == "GRAPH_UNSUPPORTED":
            raise
        if pending_installation is not None:
            if isinstance(exc, subprocess.TimeoutExpired) or deadline is not None and monotonic() >= deadline:
                raise FlowError("WORKER_TIMEOUT", "首次安裝的隔離載入檢查已達時間上限，可沿原定稿續作。",
                                draft_id=key, build_id=build) from exc
            if isinstance(exc, FlowError):
                raise
        raise FlowError(
            "INVALID_CONFIGURATION",
            "草稿已保存；請修訂後再試做",
            draft_id=key,
            build_id=build,
            reason=str(exc)[:1500],
        ) from exc


def _copy_trial_artifact(source, target):
    atomic_copy(Path(source), Path(target))
    shutil.copystat(source, target)
    return target


def _exercise_candidate(trial, workflow, dest, catalog, cases, deferred, *, repeat, plan_in_trial=False,
                         deadline=None, collect_cases=False, pending_installation=None):
    from time import monotonic

    if deferred is None and pending_installation is None:
        atomic_json(trial / "cases.json", cases)
    args = [
        sys.executable, "-I", "-X", "utf8", "-m", "flow_base.blueprints.trial",
        str(trial), workflow, str(dest / "trial-progress.json"),
    ]
    if pending_installation is not None:
        args.append("--verify-pending")
    elif deferred is not None:
        args.append("--verify-load")
    elif plan_in_trial:
        args.append("--plan-in-trial")
    if collect_cases:
        args.append("--collect-cases")
    env = worker_environment() | {"ROUTINEKEEL_HOST_CATALOG": str(catalog)}
    if sys.platform == "win32" and len(str(trial.parent)) < len(tempfile.gettempdir()):
        env.update(TEMP=str(trial.parent), TMP=str(trial.parent))
    timeout = 300 if deadline is None else min(300, deadline - monotonic())
    require(timeout > 0, "隔離試做已達時間上限。")
    proc = subprocess.run(
        args, cwd=trial, env=env,
        capture_output=True, timeout=timeout, check=False,
    )
    if not (trial / "result.json").is_file():
        from ..diagnostics import redact

        progress_path = dest / "trial-progress.json"
        progress = read_json(progress_path) if progress_path.is_file() else {}
        failure = {"passed": False, "code": "TRIAL_PROCESS_EXIT", "error": "隔離驗證程序退出且未回報結果。",
                   "exit_code": proc.returncode, "stderr": redact(proc.stderr.decode("utf-8", "replace")[-2000:]),
                   **{key: progress[key] for key in ("case", "phase") if key in progress}}
        atomic_json(dest / "trial-failure.json", failure)
        raise FlowError(failure["code"], failure["error"], exit_code=proc.returncode)
    evidence = read_json(trial / "result.json")
    evidence["studio_ir_and_record"] = "passed"
    if not evidence.get("passed"):
        atomic_json(dest / "trial-failure.json", evidence)
    require(proc.returncode == 0 and evidence.get("passed"),
            "候選包驗證失敗：" + evidence.get("error", ""))
    if pending_installation is not None:
        evidence["pending_installation"] = pending_installation
    elif deferred is not None:
        evidence["deferred_acceptance"] = deferred
    else:
        source = trial / "evidence"
        archive = retain_trial_evidence(source, dest, repeat=repeat) if plan_in_trial else None
        if archive is not None:
            evidence["artifact_archive"] = archive
        else:
            copy = _copy_trial_artifact if plan_in_trial else shutil.copy2
            shutil.copytree(source, dest / "trials", dirs_exist_ok=repeat, copy_function=copy)
    return evidence


def checked_candidate(ws, dest, expected, *, check_live=True, repair_evidence=False):
    record = read_json(dest / "verification.json")
    require(
        record.get("status") == "verified"
        and record.get("validation") == {"status": "PASS", "policy_version": POLICY_VERSION}
        and expected
        and record.get("install_hash") == expected
        and digest({k: v for k, v in record.items() if k != "install_hash"}) == expected,
        "需要同一建置的驗證收據",
    )
    # The static verifier below reads each wheel member to check both CRC and RECORD.
    manifest, files, modes, h = _read_archive(dest / "workflow.zip", verify_wheel_crc=False)
    require(
        record["archive_sha256"] == h and record["workflow_id"] == manifest.id,
        "候選包已變更",
    )
    if evidence := record["evidence"].get("artifact_archive"):
        verify_trial_evidence(dest, evidence, repair=repair_evidence)
    if record.get("completion_cases"):
        from ..evolution.comparison import case_content

        cases = read_json(dest / "cases.json")
        require(
            record["completion_cases"] == {
                "coverage_hash": digest(read_json(dest / "completion-cases.json")),
                "cases_hash": digest(cases),
                "input_hash": digest(case_content(ws.root, cases)),
            },
            "補強驗收案例或涵蓋證據已變更。",
        )
    ir = json.loads(files["workflow.ir.json"])
    validation = check_with_studio(
        ir, None, package_bytes=(
            json.loads(files["flow.json"].decode("utf-8")), files[manifest.package], manifest.python_module,
        ),
    )
    require(
        validation == record["validation"], validation.get("reason", "安裝前必要驗證未通過")
    )
    require(
        admission(ir, h, validation, record["evidence"]) == record.get("builder_receipt"),
        "需要同一來源、試做與套件的 Builder 收據",
    )
    bindings = read_json(dest / "resolution.json")["bindings"]
    require(digest(bindings) == record["bindings_hash"], "候選綁定證據已變更。")
    if not check_live:
        return record, manifest, files, modes, h, bindings
    if "blueprint_schema_version" in ir:
        from ..graph.builder import verify_pattern_admission
        from ..graph.capabilities import resolve_graph
        from ..graph.degradation import check_degradation

        require("pattern_rehearsal" not in ir["provenance"],
                "Pattern 回歸候選僅供試做，正式更新須另建工作流版本。")
        verify_pattern_admission(ir, ws.root)
        check_degradation(ws, record["draft_id"], ir["provenance"].get("degraded_delivery"))
        if record["evidence"].get("pending_installation"):
            with zipfile.ZipFile(io.BytesIO(files[manifest.package])) as wheel:
                plan = json.loads(wheel.read(manifest.python_module + "/plan.json"))
            require(plan.get("pending_bindings") is True and digest(plan) == record["plan_hash"],
                    "待補強的安裝驗證與套件不同。")
            return record, manifest, files, modes, h, bindings
        live = resolve_graph(
            ir, ws.root, require_model_measurement=not record["evidence"].get("deferred_acceptance")
        )
        require(
            live["status"] == "ready" and live["bindings"] == bindings,
            "Graph 能力綁定已變更",
        )
    else:
        from ..graph.capabilities import validate_bindings

        require(
            validate_bindings(ws.root, bindings) == record.get("capability_evidence", {}),
            "能力回執或權限已變更，請重新試做",
        )
        require(
            not any(b["kind"] == "fixture" for b in bindings.values()),
            "正式安裝需要目標宿主的實際能力證據",
        )
        bindings = {
            name: (
                {
                    **binding,
                    "authority_hash": record["capability_evidence"][name]["contract_hash"],
                }
                if binding["kind"] == "host_probe"
                else binding
            )
            for name, binding in bindings.items()
        }
    return record, manifest, files, modes, h, bindings


def install(ws, key, build, expected, *, approval=None):
    require(isinstance(build, str) and re.fullmatch("[a-f0-9]{32}", build), "建置識別碼無效")
    dest = draft_dir(ws, key) / "builds" / build
    reject_links(dest)
    with package_lock(ws):
        ensure_no_pending(ws)
        intent_path = dest / "installation-intent.json"
        receipt_path = dest / "installation.json"
        reject_links(intent_path)
        reject_links(receipt_path)
        intent = read_json(intent_path) if intent_path.is_file() else None
        if intent is not None and not isinstance(intent, dict):
            raise FlowError("RETRY_UNSAFE", "無法讀取原安裝意圖")
        if intent is not None and intent.get("install_hash") != expected:
            raise FlowError("IDEMPOTENCY_CONFLICT", "相同安裝操作鍵的套件指紋不同")
        record, manifest, files, modes, h, bindings = checked_candidate(ws, dest, expected, repair_evidence=True)
        pending_installation = record["evidence"].get("pending_installation")
        if pending_installation:
            from .completion_store import CompletionStore

            design = CompletionStore(ws.runtime).observe(pending_installation["work_id"])
            require(approval and approval["work_id"] == pending_installation["work_id"]
                    and pending_installation["approval_receipt_id"] in approval["receipt_ids"]
                    and design and design["status"] in {"finalizing", "finalized"}
                    and design.get("source_id") == key
                    and (design.get("approval_receipts") or {}).get("finalization") == pending_installation["approval_receipt_id"],
                    "待補強套件須沿用原定稿的有效安裝授權。")
        tasks = ws.discover(read_only=True)
        current = tasks.get(manifest.id)
        if intent is None and (current is None or current.manifest != manifest):
            from ..graph.records import check_source_import

            check_source_import(json.loads(files["workflow.ir.json"]))
        binding_path = ws.runtime.home / "blueprint_bindings" / (record["plan_hash"] + ".json")
        reject_links(binding_path)
        if current and current.manifest != manifest:
            require(
                not record["evidence"].get("deferred_acceptance") and not pending_installation,
                "先安裝待驗收適用於新流程；已安裝流程的換版仍須完成候選回歸。",
            )
            if not binding_path.exists():
                atomic_json(binding_path, bindings)
            return {
                "status": "update_required",
                "workflow_id": manifest.id,
                "archive": str(dest / "workflow.zip"),
                "from_version": current.manifest.version,
                "to_version": manifest.version,
            }
        require(
            not any(
                t.manifest.python_module == manifest.python_module and t.manifest.id != manifest.id
                for t in tasks.values()
            ),
            "流程模組名稱衝突",
        )
        if not pending_installation:
            _idle(ws)
        target = (
            current.folder
            if current
            else ws.workflows_root / ("FLOW_" + manifest.id if ws.nested_layout else manifest.id)
        )
        reject_links(target)
        require(current or not target.exists(), "目標資料夾已存在")
        if current:
            for name, body in files.items():
                file = target / name
                reject_links(file)
                require(
                    file.is_file() and sha256(file) == hashlib.sha256(body).hexdigest(),
                    "既有套件內容不同",
                )
        installation = {"workflow_id": manifest.id, "version": manifest.version,
                        "target": target.relative_to(ws.root).as_posix(), "build_id": build,
                        "package_sha256": h, "qualification_sha256": digest(record["evidence"]),
                        "install_hash": expected}
        identity = {"schema_version": 1, "issuer": "runtime", "stage": "package.install",
                    "operation_key": digest([key, build]), "input_sha256": digest(installation), **installation}
        if intent is not None and any(intent.get(field) != value for field, value in identity.items()):
            raise FlowError("IDEMPOTENCY_CONFLICT", "相同安裝操作鍵的範圍或目標不同")
        existing_receipt = read_json(receipt_path) if receipt_path.is_file() else None
        if existing_receipt is not None:
            if (not isinstance(existing_receipt, dict) or not current or existing_receipt.get("archive_sha256") != h
                    or existing_receipt.get("build_id") != build or existing_receipt.get("workflow_id") != manifest.id):
                raise FlowError("RETRY_UNSAFE", "原安裝收據與現有流程資料無法對帳")
            handoff = existing_receipt.get("handoff_receipt")
            if handoff is not None and (not isinstance(handoff, dict) or intent is None
                                        or handoff.get("parent_receipt_ids") != [intent.get("receipt_id")]
                                        or any(handoff.get(field) != value for field, value in identity.items())):
                raise FlowError("RETRY_UNSAFE", "原安裝收據與安裝意圖無法對帳")
            if not binding_path.is_file() or read_json(binding_path) != bindings:
                raise FlowError("RETRY_UNSAFE", "原安裝收據的執行綁定無法對帳")
            return {**existing_receipt, "status": "already_installed", "folder": str(target)}
        if intent is None:
            intent = {**identity, "receipt_id": "receipt_" + uuid.uuid4().hex,
                      "status": "intent", "created_at": datetime.now(UTC).isoformat(),
                      "parent_receipt_ids": approval["receipt_ids"] if approval else [],
                      "target_preexisted": bool(current)}
            if approval:
                intent["work_id"] = approval["work_id"]
            atomic_json(intent_path, intent)

        if not binding_path.is_file() or read_json(binding_path) != bindings:
            atomic_json(binding_path, bindings)
        if not current:
            with tempfile.TemporaryDirectory(prefix=".install-", dir=ws.root) as tmp:
                stage = Path(tmp) / "package"
                stage.mkdir()
                for name, body in files.items():
                    file = stage / name
                    atomic_bytes(file, body)
                    file.chmod(modes[name])
                    require(
                        sha256(file) == hashlib.sha256(body).hexdigest(),
                        "安裝前檔案驗證失敗",
                    )
                stage.rename(target)
        receipt = {
            "status": "already_installed" if intent["target_preexisted"] else "installed",
            "workflow_id": manifest.id,
            "version": manifest.version,
            "folder": str(target),
            "build_id": build,
            "archive_sha256": h,
            "handoff_receipt": {**identity, "receipt_id": "receipt_" + uuid.uuid4().hex,
                                "status": "committed", "created_at": datetime.now(UTC).isoformat(),
                                "parent_receipt_ids": [intent["receipt_id"]],
                                **({"work_id": intent["work_id"]} if "work_id" in intent else {})},
        }
        if pending := record["evidence"].get("deferred_acceptance"):
            from ..graph.execution_evidence import node_keys, required_nodes

            receipt["case_acceptance"] = {"status": "pending_real_runs", "cases": pending["cases"]}
            with zipfile.ZipFile(io.BytesIO(files[manifest.package])) as wheel:
                plan = json.loads(wheel.read(manifest.python_module + "/plan.json"))
            receipt["capability_acceptance"] = {
                "plan_sha256": record["plan_hash"], "required_nodes": required_nodes(plan),
                "equivalent_nodes": node_keys(plan, bindings),
            }
        if pending_installation:
            receipt["readiness"] = {"status": "awaiting_binding", "nodes": sorted(bindings)}
        if basic := record["evidence"].get("basic_verification"):
            receipt["basic_verification"] = basic
        atomic_json(receipt_path, receipt)
        return {**receipt, "status": "already_installed" if current else "installed"}
