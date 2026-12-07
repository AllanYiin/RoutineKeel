"""Prepare named efficiency changes through the existing workflow proposal store."""

import hashlib
import io
import re
import zipfile

from ..blueprints.completion_store import CompletionStore
from ..blueprints.installer import recover_embedded_draft
from ..blueprints.source import inspect_blueprint, require
from ..evolution.proposals import append, current, root
from ..graph.installed import installed_graph
from ..graph.qualification import complete_bindings, describe_qualification
from ..graph.session import GraphSession
from ..runtime import FlowError, canonical, digest, read_json
from .collection_repair import ACTION as COLLECTION_ACTION
from .collection_repair import RULE as COLLECTION_RULE
from .collection_repair import eligible_fold
from .deterministic import BUILTIN_REPAIRS, deterministic_options, without_model_replies
from .repair_recipe import batch_uppercase, requalify_device

_ALLOWED_FINDINGS = {
    "batch_uppercase": {"TOOL-01", "GRAPH-01"},
    "requalify_device": {"DEV-02", "DEV-03"},
    COLLECTION_ACTION: {COLLECTION_RULE},
    **{action: {"LLM-01"} for action in BUILTIN_REPAIRS},
}
_DEVICE_KEYS = frozenset({"device", "actual_device", "observed_device"})


def prepare(service, origin, *, action, node_path, finding_ref, expected_version, request_id):
    require(isinstance(action, str) and action in _ALLOWED_FINDINGS, "無此具名效率修正。")
    require(isinstance(request_id, str) and 0 < len(request_id.strip()) <= 128, "需要修正請求識別碼。")
    require(isinstance(origin, str) and isinstance(node_path, str), "需要原工作及節點。")
    origin = graph_origin(origin)
    runtime = service.workspace.runtime
    original, observation, bindings = _original(service, origin, node_path)
    graph = original["graph"]
    workflow = graph["workflow"]
    require(expected_version == workflow["version"], "原工作流版本已變更。")
    identity = digest(["efficiency-repair", origin, original["draft_id"], node_path, action])
    folder = root(runtime, identity)
    fingerprint = digest([request_id, finding_ref, expected_version])
    with runtime.lock("evolution:" + identity, timeout=30):
        if folder.exists():
            saved = current(folder)
            require(saved["efficiency_repair"]["preparation_hash"] == fingerprint,
                    "此範圍已有同一修正提案；請沿原提案續作。")
            return saved

        if action == COLLECTION_ACTION:
            active = service.workspace.task(workflow["id"], read_only=True)
            require(bindings is not None and active.manifest.sha256 == original["wheel_sha256"]
                    and active.manifest.version == expected_version,
                    "集合改善只適用於這筆已完成 Run 的目前安裝版。")

        selected = next((entry for entry in observation["assessment"]["findings"]
                         if entry["finding_ref"] == finding_ref
                         and entry["rule_id"] in _ALLOWED_FINDINGS[action]), None)
        require(selected is not None, "效率發現已變更或與具名修正不符；請重讀原節點檢核。")
        if action == COLLECTION_ACTION:
            require(selected["evidence"]["node_path"] == node_path
                    and selected["evidence"]["source_sha256"] == original["draft_id"]
                    and selected["evidence"]["bindings_sha256"] == digest(bindings),
                    "集合建議的 Run、節點或來源綁定已變更。")
        require(selected.get("waiver", {}).get("status") != "active", "此效率發現已有生效中的例外。")
        rewrite, adapter = _candidate(graph, node_path, action, bindings)
        major, minor, patch = (int(part) for part in workflow["version"].split("."))
        rewrite["workflow"] = {**workflow, "version": f"{major}.{minor}.{patch + 1}",
                               "revision": workflow["revision"] + 1}
        rewrite["provenance"]["lineage"] = {
            "base_source_hash": original["draft_id"], "improvement_id": identity,
        }
        data, draft_id = _draft(rewrite, original["archive"])
        recover_embedded_draft(service.workspace, data, draft_id)
        body = {
            "proposal_id": identity, "session_id": origin, "workflow_id": workflow["id"],
            "base_version": expected_version, "base_wheel_hash": original["wheel_sha256"],
            "base_source_hash": original["draft_id"], "base_graph": graph,
            "category": "logic", "evidence": [], "candidate_key": draft_id,
            "candidate_version": rewrite["workflow"]["version"],
            "efficiency_repair": {"action": action, "node_path": node_path, "finding_ref": finding_ref,
                                  "preparation_hash": fingerprint, "source_scope": selected["scope"],
                                  "adapter": adapter},
        }
        if action in BUILTIN_REPAIRS:
            body["efficiency_repair"]["recorded_baseline"] = {
                "base_source_hash": original["draft_id"], "base_version": expected_version,
                "workflow_id": workflow["id"], "bindings_hash": digest(bindings), "node_path": node_path,
            }
        body = append(folder, body, "repair_qualifying")
        if action in BUILTIN_REPAIRS or action == COLLECTION_ACTION:
            from .paired_trial import isolated_bindings

            qualified = service.resolve_blueprint_capabilities(draft_id, offline=True)
            ready = qualified["status"] == "ready" and isolated_bindings(qualified["bindings"])
            result = {"verdict": "PASS" if ready else "needs_evidence", "scope": "isolated_builtin_binding",
                      "fingerprint": qualified["fingerprint"]}
            return append(folder, {**body, "qualification": result}, "exported" if ready else "repair_pending")
        try:
            qualified = _qualify(service, draft_id, node_path, adapter)
        except FlowError as error:
            return append(folder, {**body, "qualification_gap": {"code": error.code, "message": str(error)}},
                          "repair_pending")
        result = qualified["outcomes"][node_path]["report"]
        return append(folder, {**body, "qualification": result},
                      "exported" if result and result["verdict"] == "PASS" else "repair_pending")


def graph_origin(origin):
    if isinstance(origin, str) and re.fullmatch(r"run_[a-f0-9]{32}", origin):
        return "job_" + origin[4:]
    return origin


def _original(service, origin, node):
    from ..blueprints.installer import draft_dir, read_archive

    runtime = service.workspace.runtime
    if origin.startswith("job_"):
        session = GraphSession(runtime, origin)
        require(session.path.is_file(), "找不到原始 Run。")
        state = read_json(session.path)
        plan = state["plan"]
        require(plan.get("format") == 2 and state.get("run_id") and not state.get("owner_session"),
                "需使用原始 Graph 主 Run 的證據。")
        original = installed_graph(service.workspace.root, f"{plan['workflow']}@{plan['version']}",
                                   include_source=True)
        require(plan["source_hash"] == original["blueprint_sha256"], "原 Run 與目前執行版本不同。")
        observation = service.inspect_efficiency(state["run_id"], node_path=node)
        draft = original["blueprint_sha256"]
        archive = original["source"]
        bindings = state["bindings"]
    else:
        require(origin.startswith(("design_", "completion_")), "請提供 Graph Run 或原設計工作識別碼。")
        observation = service.inspect_efficiency(work_id=origin)
        work = CompletionStore(runtime).read(origin, read_only=True)
        draft = work.get("source_id") or work.get("draft_id")
        require(isinstance(draft, str), "原工作尚無鎖定的藍圖來源。")
        archive = read_archive(draft_dir(service.workspace, draft) / "source.zip")
        bindings = None
        original = {}
    source, _ = inspect_blueprint(archive)
    require(source["source_hash"] == draft and source.get("blueprint_schema_version") == 2,
            "原來源指紋或 Graph 格式不符。")
    if not original:
        workflow = source["graph"]["workflow"]
        installed = service.workspace.discover(read_only=True).get(workflow["id"])
        if installed is not None:
            active = installed_graph(service.workspace.root, f"{workflow['id']}@{workflow['version']}")
            require(active["blueprint_sha256"] == draft, "原設計工作與正式版指紋不同。")
            original = active
    recover_embedded_draft(service.workspace, archive, draft)
    return {"graph": source["graph"], "archive": archive, "draft_id": draft,
            "wheel_sha256": original.get("wheel_sha256")}, observation, bindings


def _candidate(graph, node, action, bindings):
    if action == COLLECTION_ACTION:
        selection = eligible_fold(graph)
        require(selection is not None and node == graph["nodes"][0]["id"],
                "找不到符合原本順序、成果及啟動權限的集合改寫。")
        candidate, _, _ = selection
        return {**candidate, "provenance": dict(graph["provenance"])}, None
    if action == "batch_uppercase":
        candidate, adapter = batch_uppercase(graph, node, bindings)
        target = next(value for value in candidate["nodes"] if value["id"] == node)
        maximum = target["parameters"]["max_items"]
        suites = candidate["quality_contract"].setdefault("adapter_cases", {})
        suites[node] = [_batch_case(count) for count in sorted({0, 1, maximum})]
        return candidate, adapter
    if action in BUILTIN_REPAIRS:
        from copy import deepcopy

        candidate = deepcopy(graph)
        target = next((value for value in candidate["nodes"] if value["id"] == node), {})
        require(bindings is not None and action in deterministic_options(target, bindings.get(node, {})),
                "確定性替代需要同版已完成的本機模型節點及相容的輸入與輸出。")
        require(not any(node in composition.get("members", {})
                        for composition in graph["provenance"].get("pattern_compositions", [])),
                "此節點屬於已確認的 Pattern，須保留原成員及授權。")
        tool = BUILTIN_REPAIRS[action]
        target.update(capability=tool, capability_version="1")
        quality = candidate["quality_contract"]
        quality["golden_cases"] = without_model_replies(quality.get("golden_cases", []), node)
        return candidate, tool
    original = next((value for value in graph["nodes"] if value["id"] == node), {})
    rule = original.get("capability_requirement") or {}
    selected = rule.get("pinned_adapter")
    if bindings is not None:
        adapter = bindings.get(node, {}).get("portable_adapter", {})
        selected = f"{adapter.get('id')}@{adapter.get('version')}" if adapter else None
    candidate, adapter = requalify_device(graph, node, selected)
    device = original["parameters"]["device"]
    suites = graph["quality_contract"].get("adapter_cases", {})
    witnesses = suites.get(node) or suites.get(rule.get("id"), [])
    require(witnesses and all(_case_checks_device(case, device) for case in witnesses),
            "重驗案例須有可核對的實際裝置預期。")
    return candidate, adapter


def _case_checks_device(case, device):
    expected = case.get("expected")
    if expected is not None:
        return _exact_device(expected, device)
    return any((key in _DEVICE_KEYS and _required_value(schema, device)) or _schema_device(schema, device)
               for key, schema in (case.get("expected_schema") or {}).items())


def _exact_device(value, device):
    if isinstance(value, list):
        return any(_exact_device(entry, device) for entry in value)
    return isinstance(value, dict) and any(
        (key in _DEVICE_KEYS and entry == device) or _exact_device(entry, device)
        for key, entry in value.items()
    )


def _required_value(schema, device):
    return isinstance(schema, dict) and (schema.get("const") == device or schema.get("enum") == [device])


def _schema_device(schema, device):
    if not isinstance(schema, dict):
        return False
    if "const" in schema and _exact_device(schema["const"], device):
        return True
    required, properties = schema.get("required", []), schema.get("properties", {})
    min_contains = schema.get("minContains", 1)
    min_items = schema.get("minItems", 0)
    return (
        schema.get("type") == "object" and any(
            (key in _DEVICE_KEYS and _required_value(properties.get(key), device))
            or _schema_device(properties.get(key), device) for key in required
        )
        or schema.get("type") == "array" and (
            type(min_contains) is int and min_contains > 0 and _schema_device(schema.get("contains"), device)
            or type(min_items) is int and min_items > 0 and _schema_device(schema.get("items"), device)
        )
        or any(_schema_device(value, device) for value in schema.get("allOf", []))
    )


def _batch_case(count):
    items = [f"Straße 測試 {index}" for index in range(count)]
    return {"id": f"sequence-{count}", "inputs": {"items": items},
            "expected_schema": {
                "results": {"const": [item.upper() for item in items]},
                "batch_receipt": {"type": "object", "required": ["submitted", "succeeded", "failed"],
                                  "properties": {"submitted": {"const": count}, "succeeded": {"const": count},
                                                 "failed": {"const": 0}}},
            }}


def _draft(graph, archive):
    _, members = inspect_blueprint(archive)
    members["blueprint.json"] = canonical(graph).encode("utf-8")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as bundle:
        for name, data in sorted(members.items()):
            bundle.writestr(zipfile.ZipInfo("repair/" + name), data, compress_type=zipfile.ZIP_DEFLATED)
    payload = output.getvalue()
    return payload, hashlib.sha256(payload).hexdigest()


def _qualify(service, draft, node, adapter):
    selection = {node: adapter}
    workspace = service.workspace
    scope = describe_qualification(workspace, draft, selection)
    require(scope["local_only"], "具名修正只可自動重驗已配置的本機作用域。")
    return complete_bindings(workspace, draft, selection, {}, offline=True)
