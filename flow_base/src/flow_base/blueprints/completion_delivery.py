"""Run a recorded completion trial in an independently resumable local worker."""

import argparse
import os
import re
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from subprocess import Popen

from ..evolution.comparison import case_content
from ..execution.process import worker_environment
from ..execution.supervisor import process_started_at
from ..outputs import reject_links
from ..runtime import FlowError, digest, read_json
from . import installer
from .completion_store import CompletionStore

RUNNING = {"trial_queued", "trialing", "installing"}


def trial_key(service, state):
    return digest(
        [
            state["draft_id"],
            state["capability_fingerprint"],
            state["intent"],
            state["offline"],
            case_content(
                service.workspace.root,
                [state["case_coverage"], state.get("legacy_recipe")],
            ),
            *([state["case_strategy"]] if state.get("case_strategy") else []),
            *([scope] if (scope := (state.get("origin") or {}).get("collection_rewrite_scope")) else []),
        ]
    )


def worker_alive(state):
    worker = state.get("trial", {})
    pid, started_at = worker.get("pid"), worker.get("started_at")
    return bool(
        type(pid) is int
        and started_at is not None
        and process_started_at(pid) == started_at
    )


def trial_progress(service, state):
    directory = (
        installer.draft_dir(service.workspace, state["draft_id"])
        / "builds"
        / state["trial"]["build_id"]
    )
    progress = directory / "trial-progress.json"
    reject_links(progress)
    try:
        snapshot = read_json(progress)
    except FileNotFoundError:
        snapshot = {}
    except PermissionError:
        snapshot = {"progress_available": False}
    return {**snapshot, "worker_alive": worker_alive(state)}


def queue_trial(service, state, record):
    if state["status"] not in {"ready_for_trial", *RUNNING}:
        return state
    pending = state.get("trial", {})
    key = trial_key(service, state)
    if pending.get("key") == key and not pending.get("outcome") and worker_alive(state):
        return {**state, "status": "trialing"}
    if (
        pending.get("key") == key
        and pending.get("outcome") == "verified"
        and state["intent"] == "build"
    ):
        return {**state, "status": "verified"}
    if pending.get("key") != key or pending.get("outcome") == "failed":
        pending = {"key": key, "build_id": uuid.uuid4().hex, "launch_attempts": 0}
        state = {
            key: value
            for key, value in state.items()
            if key not in {"candidate", "update_plan"}
        }
    if pending["launch_attempts"] >= 3:
        from .completion import _preflight

        return _preflight(
            service,
            {
                **state,
                "trial": {
                    **pending,
                    "outcome": "failed",
                    "reason": "本機試做程序多次中斷，請檢查環境再重試。",
                },
            },
        )
    pending = {**pending, "launch_attempts": pending["launch_attempts"] + 1}
    queued = record({**state, "status": "trial_queued", "trial": pending})
    runtime = service.workspace.runtime
    logs = runtime.logs / "blueprint-completion" / queued["work_id"]
    reject_links(logs)
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / (pending["build_id"] + ".log")
    reject_links(log)
    env = worker_environment()
    for name in ("ROUTINEKEEL_HOST_CATALOG", "ROUTINEKEEL_HOST_SOURCES", "ROUTINEKEEL_STUDIO_PYTHON"):
        if value := os.environ.get(name):
            env[name] = value
    kwargs = (
        {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_NO_WINDOW
        }
        if os.name == "nt"
        else {"start_new_session": True}
    )
    try:
        with log.open("ab") as output:
            process = Popen(
                [
                    sys.executable,
                    "-I",
                    "-X",
                    "utf8",
                    "-m",
                    "flow_base.blueprints.completion_delivery",
                    str(service.workspace.root),
                    queued["work_id"],
                    pending["build_id"],
                ],
                cwd=service.workspace.root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                close_fds=True,
                **kwargs,
            )
    except OSError as exc:
        from .completion import _preflight

        return _preflight(
            service,
            {
                **queued,
                "status": "needs_input",
                "trial": {
                    **pending,
                    "outcome": "failed",
                    "reason": "無法啟動本機試做程序。",
                    "code": type(exc).__name__,
                },
            },
        )
    return {
        **queued,
        "status": "trialing",
        "trial": {
            **pending,
            "pid": process.pid,
            "started_at": process_started_at(process.pid),
        },
    }


def _record(store, current, **changes):
    revision = current["revision"] + 1
    state = {
        **current,
        **changes,
        "revision": revision,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    return store.save(
        state, f"internal:{revision}", digest([current["trial"]["build_id"], revision])
    )


def _candidate(service, state):
    trial = state["trial"]
    key, build_id = state["draft_id"], trial["build_id"]
    if trial_key(service, state) != trial["key"]:
        raise FlowError("REVISION_CONFLICT", "試做素材已變更，請依目前版本重驗。")
    directory = installer.draft_dir(service.workspace, key) / "builds" / build_id
    read = directory / "verification.json"
    reject_links(read)
    if read.is_file():
        candidate = read_json(read)
        if candidate["status"] == "verified":
            if (
                (scope := (state.get("origin") or {}).get("collection_rewrite_scope"))
                and candidate.get("evidence", {}).get("collection_rewrite", {}).get("scope_sha256")
                != scope
            ):
                raise FlowError("REVISION_CONFLICT", "現有試做缺少同一集合改寫的收據。")
            installer.checked_candidate(
                service.workspace, directory, candidate["install_hash"], repair_evidence=True
            )
            return candidate
        raise FlowError(
            "INVALID_CONFIGURATION", candidate.get("reason", "候選試做未通過。")
        )
    legacy = state.get("legacy_recipe")
    resolution = (
        legacy["resolution"]
        if legacy
        else {"capability_fingerprint": state["capability_fingerprint"]}
    )
    return installer.verify(
        service.workspace,
        key,
        resolution,
        legacy["cases"] if legacy else None,
        build_id=build_id,
        coverage=None if legacy else state["case_coverage"],
        offline=state["offline"],
        plan_in_trial=bool((state.get("origin") or {}).get("workflow_design_id")),
        collection_rewrite_scope=(state.get("origin") or {}).get("collection_rewrite_scope"),
        deferred_acceptance=(
            {
                "approval_sha256": digest(state["case_strategy"]),
                "case_scope": state["case_review"]["scope_hash"],
                "cases": state["case_review"]["cases"],
            }
            if state.get("case_strategy", {}).get("mode") == "observe_runtime" else None
        ),
    )


def _explain_failure(service, state, exc):
    directory = (
        installer.draft_dir(service.workspace, state["draft_id"])
        / "builds"
        / state["trial"]["build_id"]
    )
    evidence_path = directory / "trial-failure.json"
    reject_links(evidence_path)
    evidence = read_json(evidence_path) if evidence_path.is_file() else {}
    return {
        "outcome": "failed",
        "code": evidence.get("code", getattr(exc, "code", type(exc).__name__)),
        "reason": evidence.get(
            "error", getattr(exc, "details", {}).get("reason", str(exc))
        )[:1000],
        **{key: evidence[key] for key in ("case", "phase") if key in evidence},
    }


def _deliver(service, store, state, candidate):
    trial = {**state["trial"], "outcome": "verified"}
    status = "verified" if state["intent"] == "build" else "installing"
    state = _record(store, state, status=status, candidate=candidate, trial=trial)
    if state["intent"] == "build":
        return
    _install(service, store, state, candidate)


def _install(service, store, state, candidate):
    try:
        origin = state.get("origin") or {}
        parent = state.get("installation_approval_receipt_id") or origin.get("finalization_receipt_id")
        parents = [identifier for identifier in (parent, state.get("build_receipt_id")) if identifier]
        approval = ({"work_id": origin.get("workflow_design_id") or state["work_id"], "receipt_ids": parents}
                    if parents else None)
        design_id = origin.get("workflow_design_id")
        design = store.observe(design_id) if design_id and origin.get("foreach_binding") else None
        if pending_id := origin.get("pending_installation_receipt_id"):
            from .pending_install import activate_pending
            from .source import require

            require(design and design.get("pending_installation", {}).get("handoff_receipt", {}).get("receipt_id") == pending_id,
                    "找不到執行資格對應的原安裝回執。")
            result = activate_pending(service, design, candidate)
        else:
            result = service.install_workflow(
                draft_id=state["draft_id"],
                build_id=candidate["build_id"],
                install_hash=candidate["install_hash"],
                _approval=approval,
            )
        if result["status"] == "update_required":
            from .completion_update import update_details

            plan = service.preview_workflow_update(
                candidate["archive"], task=state["workflow_id"]
            )
            _record(
                store,
                state,
                status="needs_update",
                update_plan=plan,
                update=update_details(service, state, plan),
                **({"installation": {"status": "awaiting_update", "build_id": candidate["build_id"]}}
                   if (state.get("origin") or {}).get("workflow_design_id") else {}),
            )
        else:
            _record(store, state, status="installed", installation=result)
    except (FlowError, OSError) as exc:
        if (state.get("origin") or {}).get("workflow_design_id"):
            from ..diagnostics import redact

            _record(store, state, status="install_blocked", installation={
                "status": "blocked", "code": getattr(exc, "code", type(exc).__name__),
                "message": redact(str(exc))[:1000], "build_id": candidate["build_id"],
            })
        else:
            _fail(service, store, state, exc, phase="install")


def install_workflow_design(service, store, design):
    """Continue only the installation of the already verified design candidate."""
    work_id = design["completion_id"]
    runtime = service.workspace.runtime
    with (
        runtime.lock("blueprint-binding-drive:" + work_id, timeout=10),
        runtime.lock("blueprint-completion:" + work_id, timeout=10),
    ):
        state = store.read(work_id)
        candidate = state.get("candidate", {})
        verified = design.get("finalized", candidate)
        if ((state.get("origin") or {}).get("workflow_design_id") != design["work_id"]
                or state.get("draft_id") != design["source_id"]
                or candidate.get("status") != "verified"
                or any(candidate.get(key) != verified[key] for key in ("build_id", "install_hash", "archive_sha256"))):
            raise FlowError("REVISION_CONFLICT", "安裝候選已變更，請重新讀取工作流版本。")
        if state["status"] in {"installed", "needs_update"}:
            return state
        approval = design.get("installation_approval")
        if state["intent"] != "install" and approval is None:
            raise FlowError("INVALID_CONFIGURATION", "請先確認此版本的安裝。")
        if state["status"] not in {"verified", "install_blocked", "installing"} and not (
            state["status"] == "needs_input" and state.get("trial", {}).get("phase") == "install"
        ):
            raise FlowError("REVISION_CONFLICT", "目前的候選無法接續安裝。")
        approval_receipt = design.get("approval_receipts", {}).get("installation_approval")
        state = _record(store, state, intent="install", status="installing", gaps=[],
                        **({"installation_approval_receipt_id": approval_receipt} if approval_receipt else {}),
                        trial={**state["trial"], "outcome": "verified"},
                        installation={"status": "installing", "build_id": candidate["build_id"]})
        _install(service, store, state, candidate)
        return store.read(work_id)


def _fail(service, store, state, exc, **details):
    from .completion import _preflight

    trial = {**state["trial"], **_explain_failure(service, state, exc), **details}
    derived = _preflight(service, {**state, "trial": trial})
    process_retry = False
    if trial["code"] == "TRIAL_PROCESS_EXIT" and not state.get("trial_process_retry"):
        # A fresh isolated trial cannot resend production provider requests.
        recovered = _preflight(service, {**state, "trial": {}})
        if recovered["status"] == "ready_for_trial":
            process_retry = True
            derived = {**recovered, "trial_process_retry": {
                key: trial[key] for key in ("build_id", "code", "case", "phase") if key in trial
            }}
    if derived["status"] == "ready_for_trial":
        changes = {
            key: value
            for key, value in derived.items()
            if key not in {"revision", "updated_at"}
        }
        retries = state.get("environment_retries", 0)
        if process_retry or retries < 3:

            def save_checkpoint(snapshot):
                current = store.read(state["work_id"])
                delta = {
                    key: value
                    for key, value in snapshot.items()
                    if key not in {"revision", "updated_at"}
                }
                return _record(store, current, **delta)

            restarted = queue_trial(
                service,
                {**changes, "environment_retries": retries if process_retry else retries + 1},
                save_checkpoint,
            )
            save_checkpoint(restarted)
            return
        derived = _preflight(
            service,
            {
                **changes,
                "trial": {
                    **trial,
                    "key": trial_key(service, derived),
                    "reason": "建置期間目標環境反覆變動，請核對後重驗。",
                },
            },
        )
    state_changes = {
        key: value
        for key, value in derived.items()
        if key not in {"revision", "updated_at"}
    }
    _record(store, state, **state_changes)


def _design_allows_delivery(store, state):
    origin = state.get("origin") or {}
    design_id = origin.get("workflow_design_id")
    if not design_id:
        return True
    design = store.observe(design_id)
    if not design:
        return not origin.get("foreach_binding")
    return not design.get("async_finalization") or (
        design["status"] in {"finalizing", "finalized"} and design.get("source_id") == state["draft_id"]
    )


def run_trial(service, work_id, build_id):
    runtime = service.workspace.runtime
    store = CompletionStore(runtime)
    lock = "blueprint-completion:" + work_id
    with runtime.lock("blueprint-trial:" + build_id, timeout=0):
        with runtime.lock(lock, timeout=30):
            state = store.read(work_id)
            if (
                state.get("trial", {}).get("build_id") != build_id
                or state["status"] not in RUNNING
                or not _design_allows_delivery(store, state)
            ):
                return
        try:
            candidate = _candidate(service, state)
        except (FlowError, OSError, ValueError) as exc:
            with runtime.lock(lock, timeout=30):
                current = store.read(work_id)
                if (
                    current["status"] in RUNNING
                    and current["trial"]["build_id"] == build_id
                ):
                    _fail(service, store, current, exc)
            return
        delivered = None
        with runtime.lock(lock, timeout=30):
            current = store.read(work_id)
            if (
                current["status"] in RUNNING
                and current["trial"]["build_id"] == build_id
                and _design_allows_delivery(store, current)
            ):
                _deliver(service, store, current, candidate)
                delivered = store.read(work_id, read_only=True)
        if delivered is not None:
            from .workflow_design import publish_async_finalization

            publish_async_finalization(service, delivered)


def main():
    from ..core.service import WorkflowService

    parser = argparse.ArgumentParser()
    parser.add_argument("workspace")
    parser.add_argument("work_id")
    parser.add_argument("build_id")
    args = parser.parse_args()
    if not re.fullmatch(r"completion_[0-9a-f]{32}", args.work_id) or not re.fullmatch(
        r"[0-9a-f]{32}", args.build_id
    ):
        parser.error("invalid completion work or build id")
    try:
        run_trial(WorkflowService(args.workspace), args.work_id, args.build_id)
    except FlowError as exc:
        if exc.code != "BUSY":
            raise


if __name__ == "__main__":
    main()
