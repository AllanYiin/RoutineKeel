"""Translate a pinned workflow tool invocation into the existing queue contract."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ..core.conversation_cases import cases_for
from ..core.types import PlanRequest, PlanResult, SubmitRequest
from ..outputs import reject_links
from ..runtime import FlowError, sha256
from .contracts import canonical_json, fingerprint

_SHA256 = re.compile(r"[a-f0-9]{64}")
_REQUEST_FIELDS = {"inputs", "config", "profile_id", "profile_revision"}
_PRIVATE_SOURCE_ROOTS = {"flow_base", "workflow_studio", "share_states", "share_logs"}
_REPEAT = re.compile(
    r"(?:重做(?:一次|這次工作)?|重新執行(?:一次|這次工作)?|rerun(?: this workflow)?)[。.!！]?",
    re.IGNORECASE,
)


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    source: str = Field(min_length=1, max_length=4096)
    output: str | None = Field(default=None, min_length=1, max_length=4096)
    offline: bool = True


class NamedInvocation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    execution_spec_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    arguments: dict
    case_id: str | None = None
    repeat: bool = False


def named_input_schema(contract):
    schema = NamedInvocation.model_json_schema()
    schema["properties"]["arguments"] = contract["input_schema"]
    return schema


@dataclass(frozen=True)
class ToolPlan:
    request: PlanRequest
    planned: PlanResult
    authority: dict
    blockers: list

    def reply(self):
        return {
            "execution_spec_hash": self.planned.execution_spec_hash,
            "scope_sha256": self.authority["scope_sha256"],
            "ready": bool(self.planned.execution_spec_hash and not self.blockers),
            "blockers": self.blockers,
        }


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate request field")
        result[key] = value
    return result


def _workspace_source(workspace, source):
    path = Path(source)
    reject_links(path)
    path = path.resolve()
    if not path.is_relative_to(workspace):
        raise FlowError("PERMISSION_DENIED", "來源超出工作區內的授權範圍。")
    relative = path.relative_to(workspace)
    if (
        not relative.parts
        or relative.parts[0].casefold() in _PRIVATE_SOURCE_ROOTS
        or any(part.startswith(".") for part in relative.parts)
    ):
        raise FlowError(
            "PERMISSION_DENIED", "工作流工具不可讀取工作區的設定、狀態或隱藏檔案。"
        )
    if not path.is_file():
        raise FlowError("INPUT_NOT_FOUND", "請提供工作區中存在的輸入檔案。")
    return path


def _materials(workspace, parent, inputs):
    pending = [(inputs, 0)]
    files = {}
    while pending:
        value, depth = pending.pop()
        if depth > 16:
            raise FlowError("INVALID_CONFIGURATION", "工作流輸入超過巢狀層數上限。")
        if isinstance(value, dict):
            if set(value) == {"$file"}:
                name = value["$file"]
                if not isinstance(name, str) or not name or "\x00" in name:
                    raise FlowError(
                        "INVALID_CONFIGURATION", "素材參照須提供工作區內的相對路徑。"
                    )
                relative = Path(name)
                if relative.anchor or ".." in relative.parts:
                    raise FlowError(
                        "PERMISSION_DENIED", "素材參照超出這次工作的授權路徑。"
                    )
                path = _workspace_source(workspace, parent / relative)
                files[path.relative_to(workspace).as_posix()] = sha256(path)
            else:
                pending.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            pending.extend((item, depth + 1) for item in value)
    return files


def source_fingerprint(workspace, source, source_kind):
    """Bind the primary source and the graph's declared material bytes."""
    source = _workspace_source(workspace, source)
    if source_kind == "workspace_file":
        return fingerprint({"source": sha256(source)})
    try:
        with source.open("rb") as stream:
            body = stream.read(1024**2 + 1)
        if len(body) > 1024**2:
            raise ValueError("request too large")
        request = json.loads(body, object_pairs_hook=_unique_object)
        canonical_json(request)
        if (
            not isinstance(request, dict)
            or not isinstance(request.get("inputs"), dict)
            or not set(request) <= _REQUEST_FIELDS
        ):
            raise ValueError("request envelope")
        if "profile_id" in request and type(request.get("profile_revision")) is not int:
            raise ValueError("profile revision")
    except (OSError, ValueError, TypeError, RecursionError) as error:
        raise FlowError(
            "INVALID_CONFIGURATION",
            "請提供包含 inputs 的有效工作流請求，並固定選用設定版本。",
        ) from error
    from hashlib import sha256 as hash_bytes

    return fingerprint(
        {
            "source": hash_bytes(body).hexdigest(),
            "materials": _materials(workspace, source.parent, request["inputs"]),
        }
    )


def _plan(service, tool_ref, contract_sha256, arguments, case_id):
    contract, record_version = service.workflow_tools.invocation_contract(tool_ref)
    if (
        not isinstance(contract_sha256, str)
        or not _SHA256.fullmatch(contract_sha256)
        or contract["contract_sha256"] != contract_sha256
    ):
        raise FlowError("TOOL_CONTRACT_STALE", "工具契約與先前所見不同，請重新查看。")
    if (
        not isinstance(arguments, dict)
        or len(canonical_json(arguments).encode("utf-8")) > 64 * 1024
    ):
        raise FlowError("INVALID_CONFIGURATION", "工作流工具參數格式或大小不符。")
    values = Arguments.model_validate(arguments)
    case = None
    target = contract["workflow_id"]
    reference = f"{target}@{contract['workflow_version']}"
    if case_id is not None or service.user_turn_source is not None:
        if case_id is None:
            raise FlowError(
                "CONVERSATION_CASE_REQUIRED", "請先開啟這次工作的正式案件。"
            )
        case = cases_for(service).current_case(case_id)
        selected = case.get("workflow_id")
        if case.get("work_id") is not None or selected == reference:
            exact = service.workspace.task(reference, read_only=True)
            if (
                fingerprint(
                    {
                        "manifest": exact.manifest.model_dump(mode="json"),
                        "wheel_sha256": exact.manifest.sha256,
                    }
                )
                != contract["install_sha256"]
            ):
                raise FlowError(
                    "TOOL_CONTRACT_STALE", "案件版本與工作區啟用的工具契約不符。"
                )
            target = reference

    source = service._path(values.source, allow_external=False)
    source_kind = contract["source_contract"]["kind"]
    material_hash = source_fingerprint(service.workspace.root, source, source_kind)
    request = PlanRequest(
        task=target,
        source=source,
        output=values.output,
        offline=values.offline,
        case_id=case_id,
    )
    planned = service.plan_workflow(request)
    if material_hash != source_fingerprint(service.workspace.root, source, source_kind):
        raise FlowError("RUN_SPEC_MISMATCH", "預檢期間工作流輸入已改變，請重新檢查。")
    blockers = [
        {"code": item.get("code", "PREFLIGHT_BLOCKED")}
        for item in planned.plan.get("blocked", [])
    ]
    if not planned.plan.get("ready_to_prepare") and not blockers:
        blockers.append({"code": "PREFLIGHT_BLOCKED"})
    if source_kind != "workspace_file" and case is None:
        blockers.append({"code": "HOST_USER_EVENT_REQUIRED"})

    authority = {
        "tool_ref": tool_ref,
        "contract_sha256": contract_sha256,
        "record_version": record_version,
        "source_kind": source_kind,
        "material_sha256": material_hash,
    }
    authority["scope_sha256"] = fingerprint(
        {
            **authority,
            "workspace": str(service.workspace.root),
            "case_id": case_id,
            "task": target,
            "execution_spec_hash": planned.execution_spec_hash,
        }
    )
    return ToolPlan(request, planned, authority, blockers)


def plan_workflow_tool(service, tool_ref, contract_sha256, arguments, case_id=None):
    return _plan(service, tool_ref, contract_sha256, arguments, case_id).reply()


def submit_workflow_tool(
    service,
    tool_ref,
    contract_sha256,
    execution_spec_hash,
    scope_sha256,
    arguments,
    case_id=None,
    *,
    repeat=False,
):
    plan = _plan(service, tool_ref, contract_sha256, arguments, case_id)
    if not plan.reply()["ready"]:
        raise FlowError(
            plan.blockers[0]["code"] if plan.blockers else "PREFLIGHT_BLOCKED",
            "工作流工具的預檢或必需授權尚未完成。",
        )
    if (
        execution_spec_hash != plan.planned.execution_spec_hash
        or scope_sha256 != plan.authority["scope_sha256"]
    ):
        raise FlowError("RUN_SPEC_MISMATCH", "目前輸入或工作範圍已變更，請重新預檢。")
    repeat_scope = None
    if repeat:
        if case_id is None:
            raise FlowError(
                "HOST_USER_EVENT_REQUIRED", "重新執行需要宿主原生使用者事件。"
            )
        store = cases_for(service)
        store.current_case(case_id)
        if not _REPEAT.fullmatch(store.turn.text.strip()):
            raise FlowError(
                "HOST_USER_EVENT_REQUIRED", "目前的使用者事件沒有明示重做這次工作。"
            )
        proof = store.attest(
            "workflow_tool.repeat",
            case_id,
            {"scope_sha256": scope_sha256},
            store.turn.text,
        )
        repeat_scope = (proof["session_id"], proof["user_event_id"])
    operation_key = "workflow-tool:" + fingerprint(
        [plan.authority["scope_sha256"], repeat_scope]
    )
    request = SubmitRequest(
        **plan.request.model_dump(),
        expected_spec_hash=execution_spec_hash,
        idempotency_key=operation_key,
    )
    from ..core.service_execution import _submit_workflow

    return _submit_workflow(
        service, request, planned_result=plan.planned, workflow_tool=plan.authority
    ).model_dump()
