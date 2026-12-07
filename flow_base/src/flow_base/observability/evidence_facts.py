"""Select the public data for one Run from its authoritative local records."""

import hashlib
import json
import re
from pathlib import PurePosixPath

from ..core.lifecycle import TERMINAL
from ..outputs import reject_links
from ..runtime import FlowError
from .timeline_sources import Snapshot

SHA256 = re.compile(r"[0-9a-f]{64}")
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
SEMANTIC_VERSION = re.compile(r"[0-9]{1,12}\.[0-9]{1,12}\.[0-9]{1,12}")
RECEIPT = re.compile(r"receipt_[0-9a-f]{32}")
REPORT_LIMIT = 2 * 1024**2
FILES_LIMIT = 2048
DELIVERY_FILES = {"report.json", "deliverables.json", "delivery-manifest.json", "docs/run-summary.md"}


def checked_text(value, pattern):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def bounded_bytes(path, limit):
    reject_links(path)
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Invalid evidence file or size")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Evidence exceeds limit")
    return data


def local_member(root, relative):
    if not isinstance(relative, str) or not relative or len(relative) > 512 or "\\" in relative or ":" in relative:
        raise ValueError("Invalid relative evidence member")
    path = PurePosixPath(relative)
    if path.is_absolute() or path.as_posix() != relative or ".." in path.parts or not path.parts:
        raise ValueError("Invalid relative evidence member")
    selected = root.joinpath(*path.parts)
    reject_links(selected)
    return selected


def semantic_model_usage(view, run_id):
    prefix = run_id + ":"
    rows = view.rows("requests", "id,job,response,charged",
                     "id IN (SELECT id FROM requests WHERE substr(job,1,?)=? AND length(response)<=? "
                     "ORDER BY created,id LIMIT 200)", (len(prefix), prefix, 65536))
    result = []
    for row in rows:
        try:
            receipt = json.loads(row["response"])
        except (ValueError, TypeError, RecursionError):
            continue
        step = receipt.get("semantic_step") if isinstance(receipt, dict) else None
        if not isinstance(step, dict):
            continue
        step_id = checked_text(row["job"][len(prefix):], ID)
        request_id = checked_text(row["id"], ID)
        name = checked_text(step.get("id"), ID)
        version = checked_text(step.get("version"), SEMANTIC_VERSION)
        schema = checked_text(step.get("schema_sha256"), SHA256)
        if not all((step_id, request_id, name, version, schema)):
            continue
        units = receipt.get("usage")
        units = units if isinstance(units, dict) else {}
        fields = {key: units[key] for key in ("prompt_tokens", "completion_tokens")
                  if type(units.get(key)) is int and units[key] >= 0}
        charge = row["charged"]
        result.append({"request_id": request_id, "step_id": step_id, "semantic_step": name, "version": version,
                       "schema_sha256": schema, "usage": fields,
                       "charged_micro_usd": charge if type(charge) is int and charge >= 0 else None})
    return result


def run_records(db, run_id):
    view = Snapshot(db, None)
    selected = {run_id}
    legacy = next(iter(view.matching("runs", "run_id", selected, "run_id,flow_id,status")), {})
    run = next(iter(view.matching("run_executions", "run_id", selected,
                                  "run_id,revision_id,execution_spec_hash,execution_status,result_status,delivery_status")), {})
    if not legacy and not run:
        return None
    revision = next(iter(view.matching("workflow_revisions", "revision_id", {run["revision_id"]},
                                       "flow_id,manifest_hash,package_hash,contract_version")), {}) if run else {}
    flow = revision.get("flow_id") or legacy.get("flow_id")
    task = next(iter(view.matching("flows", "flow_id", {flow}, "task_id")), {}) if flow else {}
    deliveries = view.rows("deliveries", "delivery_id,artifact_set_id,status,published_at",
                           "run_id=? AND status IN ('published','superseded')", (run_id,))
    delivery = max(deliveries, key=lambda row: (row["published_at"] or "", row["delivery_id"]), default={})
    artifact = next(iter(view.matching("artifact_sets", "artifact_set_id", {delivery["artifact_set_id"]},
                                       "manifest_json,manifest_sha256")), {}) if delivery else {}
    receipts = view.rows("handoff_receipts", "receipt_id,issuer,stage,status,parent_receipt_ids_json",
                         "status='committed' AND json_extract(evidence_json, '$.run_id')=?", (run_id,))
    quality_accepted = bool(view.matching("graph_published", "run_id", selected, "run_id"))
    return legacy, run, revision, task, delivery, artifact, receipts, quality_accepted, semantic_model_usage(view, run_id)


def delivery_facts(root, run_id, artifact):
    if not artifact or not checked_text(artifact.get("manifest_sha256"), SHA256):
        return [], {}, "delivery_evidence_missing"
    try:
        reference = json.loads(artifact["manifest_json"])
        if not isinstance(reference, dict) or not reference.get("workspace_relative"):
            return [], {}, "external_delivery_not_selected"
        path = local_member(root, reference["workspace_relative"])
        data = bounded_bytes(path, REPORT_LIMIT)
        if hashlib.sha256(data).hexdigest() != artifact["manifest_sha256"]:
            return [], {}, "delivery_manifest_changed"
        manifest = json.loads(data)
        if manifest.get("schema_version") != 1 or manifest.get("run_id") != run_id or "files" not in manifest:
            return [], {}, "delivery_manifest_incomplete"
        rows = manifest["files"]
        if not isinstance(rows, list) or len(rows) > FILES_LIMIT:
            return [], {}, "delivery_manifest_incomplete"
        indexed = {row["path"]: row for row in rows}
        if len(indexed) != len(rows):
            return [], {}, "delivery_manifest_incomplete"
        digests = []
        for number, (name, row) in enumerate(sorted(indexed.items()), start=1):
            checksum, size = row.get("sha256"), row.get("size_bytes")
            if not checked_text(checksum, SHA256) or type(size) is not int or size < 0:
                return [], {}, "delivery_manifest_incomplete"
            if name not in DELIVERY_FILES:
                digests.append({"artifact_id": f"artifact_{number}", "sha256": checksum, "size_bytes": size})
        report = {}
    except (FlowError, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return [], {}, "delivery_manifest_unavailable"
    if "report.json" in indexed:
        try:
            data = bounded_bytes(local_member(path.parent, "report.json"), REPORT_LIMIT)
            if hashlib.sha256(data).hexdigest() == indexed["report.json"]["sha256"]:
                value = json.loads(data)
                if isinstance(value, dict) and value.get("run_id") == run_id:
                    report = value
        except (FlowError, OSError, ValueError, RecursionError):
            pass
    return digests, report, None if digests else "artifact_fingerprints_missing"


def public_versions(report):
    prepared = report.get("prepared")
    prepared = prepared if isinstance(prepared, dict) else {}
    tools, models = {}, {}
    for key in ("runtime", "python", "ffmpeg", "torch", "faster_whisper", "ctranslate2"):
        value = checked_text(prepared.get(key), ID)
        if value is not None:
            tools[key] = value
    runtime_version = checked_text(report.get("runtime"), ID)
    if runtime_version:
        tools["runtime"] = runtime_version
    model = checked_text(prepared.get("model"), ID)
    revision = checked_text(prepared.get("model_revision"), ID)
    if model and revision:
        models[model] = revision
    return {"tools": tools, "models": models}


def public_receipts(rows):
    supported = {"run.reserve", "queue.submit", "queue.claim", "queue.link_run", "delivery.publish",
                 "delivery.approve", "run.approve"}
    result = []
    for row in rows:
        if (row["stage"] in supported and row["issuer"] in {"runtime", "worker", "studio"}
                and checked_text(row["receipt_id"], RECEIPT)):
            try:
                parents = json.loads(row["parent_receipt_ids_json"])
            except (TypeError, ValueError):
                parents = []
            if not isinstance(parents, list):
                parents = []
            result.append({"id": row["receipt_id"], "issuer": row["issuer"], "stage": row["stage"],
                           "parent_ids": sorted(key for key in parents if checked_text(key, RECEIPT))})
    return sorted(result, key=lambda row: row["id"])


def run_evidence(workspace, run_id):
    if not isinstance(run_id, str) or not re.fullmatch(r"run_[a-zA-Z0-9_-]{1,80}", run_id):
        raise FlowError("INVALID_CONFIGURATION", "請提供本機 Run 的識別碼。")
    observed = workspace.runtime.read_state(lambda db: run_records(db, run_id))
    if observed.code:
        raise FlowError(observed.code, "暫時無法唯讀取得 Run 的資料。")
    if observed.value is None:
        raise FlowError("RUN_UNKNOWN", "找不到指定 Run。")
    legacy, run, revision, task, delivery, artifact, rows, quality_accepted, semantic_usage = observed.value
    digests, report, missing_delivery = delivery_facts(workspace.root, run_id, artifact)
    snapshot = report.get("snapshot")
    snapshot = snapshot if isinstance(snapshot, dict) and snapshot.get("run_id") == run_id else {}
    package = checked_text(snapshot.get("package_sha256"), SHA256)
    # Historical rows sometimes copied the manifest fingerprint into package_hash.
    if package is None and revision.get("package_hash") != revision.get("manifest_hash"):
        package = checked_text(revision.get("package_hash"), SHA256)
    identities = {"run_id": run_id, "workflow_id": checked_text(task.get("task_id") or snapshot.get("task"), ID),
                  "workflow_version": checked_text(snapshot.get("task_version") or revision.get("contract_version"), ID)}
    fingerprints = {"workflow_sha256": checked_text(snapshot.get("task_hash") or revision.get("manifest_hash"), SHA256),
                    "package_sha256": package, "spec_sha256": checked_text(run.get("execution_spec_hash"), SHA256)}
    input_sha = checked_text(snapshot.get("input_hash"), SHA256)
    receipts = public_receipts(rows)
    recorded_status = run.get("execution_status")
    legacy_status = {"complete": "succeeded", "starting": "preparing"}.get(legacy.get("status"), legacy.get("status"))
    status = recorded_status if recorded_status in TERMINAL else legacy_status if legacy_status in TERMINAL else "unfinished"
    facts = {"identifiers": identities, "workflow": fingerprints,
             "execution": {"status": status, "delivery_status": delivery.get("status", "unknown")},
             "inputs": [{"sha256": input_sha}] if input_sha else [], "artifacts": digests,
             "capabilities": public_versions({**snapshot, "runtime": report.get("runtime", snapshot.get("runtime"))}),
             "approval": {"status": "recorded" if any(row["stage"] in {"delivery.approve", "run.approve"}
                                                         for row in receipts) else "unknown",
                          "publication_decision": "accepted" if quality_accepted else "unknown"},
             "receipts": receipts}
    if semantic_usage:
        facts["semantic_model_usage"] = semantic_usage
    missing = [key for key, value in fingerprints.items() if value is None]
    if not input_sha:
        missing.append("input_fingerprint_missing")
    if missing_delivery:
        missing.append(missing_delivery)
    if recorded_status != "succeeded" or not delivery:
        missing.append("terminal_delivery_evidence_missing")
    return facts, missing
