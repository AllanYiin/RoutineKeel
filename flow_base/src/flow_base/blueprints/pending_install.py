"""First-install the immutable source, then activate its separate qualified plan."""

import io
import json
import zipfile
from datetime import UTC, datetime
from time import monotonic

from ..runtime import digest, read_json
from . import installer
from .activation import activate
from .completion_store import CompletionStore
from .source import require


def _approval(design):
    return {"work_id": design["work_id"], "receipt_ids": [design["approval_receipts"]["finalization"]]}


def pending_candidate(service, design):
    legacy = design.get("finalization_attempt", {}).get("timing_source") == "legacy_committed_approval"
    if design.get("pending_installation") or not legacy and any(
        choice["key"] == "case_strategy" and choice["value"] == "synthetic_trial"
        for choice in design.get("confirmed_choices", [])
    ):
        return None
    workspace = service.workspace
    source = design["source_id"]
    approval = _approval(design)
    build = digest(["pending-installation", source, approval])[:32]
    dest = installer.draft_dir(workspace, source) / "builds" / build
    workflow_id = design["version_reference"].partition("@")[0]
    if workflow_id in workspace.discover(read_only=True) and not (dest / "installation-intent.json").is_file():
        return None
    expected = {"work_id": design["work_id"], "approval_receipt_id": approval["receipt_ids"][0]}
    record = dest / "verification.json"
    if record.is_file():
        previous = read_json(record)
        if previous.get("status") == "verified":
            require(previous["evidence"].get("pending_installation") == expected, "待補強候選的原定稿證據不符。")
            return previous
    remaining = (datetime.fromisoformat(design["finalization_attempt"]["deadline_at"]) - datetime.now(UTC)).total_seconds()
    return installer.verify(workspace, source, {}, [], build_id=build, offline=True,
                            deadline=monotonic() + (remaining if remaining > 0 else 540), pending_installation=expected)


def install_pending(service, design, candidate):
    return installer.install(service.workspace, design["source_id"], candidate["build_id"], candidate["install_hash"],
                             approval=_approval(design))


def attach_pending_receipt(runtime, design):
    """Carry the qualified evidence of a previously accepted design into activation."""
    work_id = design["completion_id"]
    receipt_id = design["pending_installation"]["handoff_receipt"]["receipt_id"]
    store = CompletionStore(runtime)
    with (runtime.state_lock("blueprint-binding-drive:" + work_id, timeout=10),
          runtime.lock("blueprint-completion:" + work_id, timeout=10)):
        state = store.observe(work_id)
        if state is None:
            return
        origin = state.get("origin") or {}
        if origin.get("pending_installation_receipt_id") == receipt_id:
            return
        require(state["intent"] == "install" and state["draft_id"] == design["source_id"]
                and origin.get("workflow_design_id") == design["work_id"]
                and (state.get("case_strategy") or {}).get("mode") == "observe_runtime"
                and state["status"] in {"needs_input", "ready_for_trial", "needs_source"},
                "原補強工作已變更，請核對既有安裝與執行資格。")
        amended = {**state, "revision": state["revision"] + 1, "updated_at": datetime.now(UTC).isoformat(),
                   "origin": {**origin, "foreach_binding": True, "pending_installation_receipt_id": receipt_id,
                              "finalization_receipt_id": design["approval_receipts"]["finalization"]}}
        store.save(amended, f"internal:adopt-pending:{receipt_id}", digest([work_id, receipt_id]))


def _plan(manifest, files):
    with zipfile.ZipFile(io.BytesIO(files[manifest.package])) as wheel:
        return json.loads(wheel.read(manifest.python_module + "/plan.json"))


def activate_pending(service, design, candidate):
    workspace = service.workspace
    source = design["source_id"]
    installation = design["pending_installation"]
    source_dir = installer.draft_dir(workspace, source) / "builds"
    pending_build = installation["build_id"]
    pending_hash = installation["handoff_receipt"]["install_hash"]
    recovered = installer.install(workspace, source, pending_build, pending_hash, approval=_approval(design))
    require(recovered["handoff_receipt"] == installation["handoff_receipt"], "首次安裝收據已變更。")
    pending_record, pending_manifest, pending_files, *_ = installer.checked_candidate(
        workspace, source_dir / pending_build, pending_hash, check_live=False,
    )
    require(pending_record["evidence"].get("pending_installation"), "首次安裝缺少待補強驗證。")
    record, manifest, files, _modes, archive_hash, bindings = installer.checked_candidate(
        workspace, source_dir / candidate["build_id"], candidate["install_hash"], repair_evidence=True,
    )
    require(archive_hash == candidate["archive_sha256"] and not record["evidence"].get("pending_installation"),
            "執行資格候選的指紋不符。")
    plan = _plan(manifest, files)
    activation = activate(workspace.runtime, _plan(pending_manifest, pending_files), plan, bindings,
                          installation=installation, candidate=record)
    result = {**installation, "readiness": {"status": "ready", "activation_receipt_id": activation}}
    if deferred := record["evidence"].get("deferred_acceptance"):
        from ..graph.execution_evidence import node_keys, required_nodes

        result["case_acceptance"] = {"status": "pending_real_runs", "cases": deferred["cases"]}
        result["capability_acceptance"] = {"plan_sha256": record["plan_hash"],
                                           "required_nodes": required_nodes(plan), "equivalent_nodes": node_keys(plan, bindings)}
    return result
