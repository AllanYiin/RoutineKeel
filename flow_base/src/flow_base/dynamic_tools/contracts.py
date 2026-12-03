"""Build a bounded, deterministic public contract without loading workflow code."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import zipfile

from routinekeel_contracts.base_steps import DESIGN_KEY, DOCUMENT_INDEXES
from routinekeel_contracts.errors import StudioError
from routinekeel_contracts.package import verify_package

from ..blueprints.adapter import workflow_module
from ..graph.installed import installed_graph
from ..outputs import reject_links
from ..runtime import FlowError

CANONICAL_VERSION = 1
REFERENCE = re.compile(r"([A-Za-z][A-Za-z0-9_.-]{0,127})@([0-9]+\.[0-9]+\.[0-9]+)")
TOOL_REFERENCE = re.compile(r"rk_[a-z0-9_]{1,24}_[a-f0-9]{24}")
_MAX_PACKAGE_BYTES = 32 * 1024**2


def canonical_json(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def fingerprint(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def workflow_reference(reference):
    match = (
        REFERENCE.fullmatch(reference)
        if isinstance(reference, str) and len(reference) <= 160
        else None
    )
    if match is None:
        raise FlowError("INVALID_CONFIGURATION", "請提供明確的 workflow_id@version。")
    return match.groups()


def installed_task(workspace, reference):
    workflow_id, workflow_version = workflow_reference(reference)
    task = workspace.discover(read_only=True).get(workflow_id)
    if task is None or task.manifest.version != workflow_version:
        raise FlowError(
            "TOOL_CONTRACT_STALE", "此工作流版本目前未安裝。請重新查看可用流程。"
        )
    reject_links(task.folder)
    return task


def _display_name(title):
    if (
        not title.strip()
        or len(title) > 100
        or any(unicodedata.category(character).startswith("C") for character in title)
        or any(character in title for character in ("/", "\\", "<", ">", "`"))
    ):
        raise FlowError("TOOL_SCHEMA_UNSUPPORTED", "工作流顯示名稱無法安全投影。")
    return title.strip()


def _public_schema(source_description):
    return {
        "type": "object",
        "properties": {
            "source": {
                "type": "string",
                "minLength": 1,
                "maxLength": 4096,
                "description": source_description,
            },
            "output": {
                "type": "string",
                "minLength": 1,
                "maxLength": 4096,
                "description": "Output directory inside the local workspace.",
            },
            "offline": {
                "type": "boolean",
                "description": "Use the workflow's offline mode.",
            },
        },
        "required": ["source"],
        "additionalProperties": False,
    }


def _public_port(port):
    result = {"type": port["type"], "required": port.get("required", True)}
    if port.get("items") is not None:
        result["items"] = _public_port(port["items"])
    return result


def _check_installed_package(workspace, task):
    manifest = task.manifest
    wheel = task.folder / manifest.package
    reject_links(wheel)
    try:
        if wheel.stat().st_size > _MAX_PACKAGE_BYTES:
            raise FlowError(
                "TOOL_SCHEMA_UNSUPPORTED", "工作流套件超過工具投影的讀取上限。"
            )
        with zipfile.ZipFile(wheel) as archive:
            members = archive.infolist()
            if (
                len(members) > 3000
                or sum(member.file_size for member in members) > _MAX_PACKAGE_BYTES
            ):
                raise FlowError(
                    "TOOL_SCHEMA_UNSUPPORTED", "工作流套件超過工具投影的讀取上限。"
                )
        if manifest.python_module != workflow_module(manifest.id):
            captured = verify_package(task.folder)
            if captured["sha256"] != manifest.sha256:
                raise FlowError("TASK_INTEGRITY", "驗證期間工作流套件已變更。")
    except (StudioError, OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        raise FlowError(
            "TASK_INTEGRITY", "已安裝的工作流套件未通過完整性驗證。"
        ) from error
    if manifest.python_module == workflow_module(manifest.id):
        evidence = installed_graph(workspace.root, f"{manifest.id}@{manifest.version}")
        graph = evidence["graph"]
        ports = {
            name: _public_port(port)
            for name, port in graph["inputs"].items()
            if name != DOCUMENT_INDEXES or DESIGN_KEY not in graph["quality_contract"]
        }
        return evidence["wheel_sha256"], {"kind": "graph_request_json", "ports": ports}
    if (manifest.id, manifest.python_module) == ("ai_flow02", "ai_flow02") and (
        manifest.input_extensions and not manifest.parameter_paths
    ):
        # Existing first-party file-copy packages provide this public file interface.
        # The package is still subject to the normal workflow policy at invocation.
        return manifest.sha256, {
            "kind": "workspace_file",
            "extensions": manifest.input_extensions,
        }
    raise FlowError("TOOL_SCHEMA_UNSUPPORTED", "此版本沒有可投影的公開輸入契約。")


def compile_installed(workspace, reference):
    task = installed_task(workspace, reference)
    manifest = task.manifest
    wheel_sha256, source_contract = _check_installed_package(workspace, task)
    install_sha256 = fingerprint(
        {"manifest": manifest.model_dump(mode="json"), "wheel_sha256": wheel_sha256}
    )
    revision = fingerprint(
        {"install_sha256": install_sha256, "canonical_version": CANONICAL_VERSION}
    )
    name = re.sub(r"[^a-z0-9]+", "_", manifest.id.lower()).strip("_")[:24]
    tool_ref = f"rk_{name}_{revision[:24]}"
    description_for_source = "Source file inside the local workspace."
    if source_contract["kind"] == "graph_request_json":
        description_for_source = "Graph request JSON file inside the workspace. Supply the declared ports under inputs."
    schema = _public_schema(description_for_source)
    description = "Run a verified local RoutineKeel workflow by its pinned version after preflight."
    core = {"name": tool_ref, "description": description, "input_schema": schema}
    contract = {
        "tool_ref": tool_ref,
        "contract_rev": revision,
        "workflow_id": manifest.id,
        "workflow_version": manifest.version,
        "display_name": _display_name(manifest.title),
        "description": description,
        "input_schema": schema,
        "source_contract": source_contract,
        "result_kind": "workflow_execution_receipt",
        "effect_class": "requires_workflow_policy",
        "install_sha256": install_sha256,
        "schema_sha256": fingerprint(core),
    }
    if len(canonical_json(contract).encode("utf-8")) > 32 * 1024:
        raise FlowError("TOOL_SCHEMA_UNSUPPORTED", "工作流工具契約超過讀取上限。")
    contract["contract_sha256"] = fingerprint(contract)
    return task, contract
