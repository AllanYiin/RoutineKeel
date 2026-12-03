"""Append trusted workflow tools to requests owned by a RoutineKeel host adapter."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from ..dynamic_tools.contracts import TOOL_REFERENCE, fingerprint
from ..dynamic_tools.invocation import named_input_schema
from ..dynamic_tools.session import ToolSessionStore
from ..runtime import FlowError

_RENDERER_REVISION = 1
_REQUEST_REF = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_HISTORY_FIELD = {"openai_responses": "input", "anthropic_messages": "messages"}
_PREFIX_FIELDS = {
    "openai_responses": (
        "instructions",
        "tool_choice",
        "parallel_tool_calls",
        "reasoning",
    ),
    "anthropic_messages": ("system", "tool_choice", "betas", "thinking"),
}


@dataclass(frozen=True)
class HostToolCapabilities:
    product: str
    version: str
    protocol: str
    transport: str
    model: str
    provider: str
    owns_request: bool
    supports_append: bool
    supports_resume: bool
    evidence_ref: str | None = None

    @property
    def append_ready(self):
        return (
            self.owns_request
            and self.supports_append
            and self.provider in _HISTORY_FIELD
            and bool(
                self.version and self.protocol and self.model and self.evidence_ref
            )
        )

    def fingerprint(self):
        return fingerprint([_RENDERER_REVISION, asdict(self)])


@dataclass(frozen=True)
class PreparedToolRequest:
    request_ref: str
    mode: str
    state: str
    body: dict | None
    fallback_reason: str | None = None


def _request_parts(host, body):
    history = body.get(_HISTORY_FIELD[host.provider])
    tools = body.get("tools", [])
    if (
        body.get("model") != host.model
        or not isinstance(history, list)
        or not isinstance(tools, list)
        or any(not isinstance(tool, dict) for tool in tools)
    ):
        raise FlowError(
            "TOOL_SESSION_UNVERIFIED", "宿主須使用已查證的模型及可驗證的完整對話歷史。"
        )
    if host.provider == "openai_responses" and (
        body.get("previous_response_id") or body.get("conversation")
    ):
        raise FlowError(
            "TOOL_SESSION_UNVERIFIED", "目前追加配接器須能查證完整的原始對話項目。"
        )
    if host.provider == "anthropic_messages" and (
        "inline-tools-2026-09-15" not in (body.get("betas") or [])
        or not any(tool.get("defer_loading") is not True for tool in tools)
    ):
        raise FlowError(
            "TOOL_SESSION_UNVERIFIED",
            "Claude API 追加工具需要已驗證的功能及固定核心工具。",
        )
    prefix = {name: body.get(name) for name in _PREFIX_FIELDS[host.provider]}
    text = body.get("text")
    if (
        host.provider == "openai_responses"
        and isinstance(text, dict)
        and text.get("format") is not None
    ):
        prefix["text.format"] = text["format"]
    return tools, prefix, history


def _can_append_at_tail(provider, history):
    if provider != "anthropic_messages":
        return True
    # Consecutive system messages share the placement rule of the whole section.
    for message in reversed(history):
        if not isinstance(message, dict):
            return False
        if message.get("role") != "system":
            return message.get("role") == "user"
    return False


def _append_item(provider, contract):
    name = contract["tool_ref"]
    description = (
        contract["description"] + " First use plan_workflow_tool to get its plan scope."
    )
    arguments = named_input_schema(contract)
    if provider == "openai_responses":
        return {
            "type": "additional_tools",
            "role": "developer",
            "tools": [
                {
                    "type": "function",
                    "name": name,
                    "description": description,
                    "parameters": arguments,
                    "strict": False,
                }
            ],
        }
    return {
        "role": "system",
        "content": [
            {
                "type": "tool_addition",
                "tool": {
                    "type": "tool_definition",
                    "definition": {
                        "name": name,
                        "description": description,
                        "input_schema": arguments,
                    },
                },
            }
        ],
    }


class PromptToolLoader:
    """Trusted host entry point. Sending and verifying provider responses belong to the caller."""

    def __init__(self, service):
        self.service = service
        self.store = ToolSessionStore(service.workspace)

    def begin(self, owner, host, body, *, replacing=None):
        if not host.append_ready:
            raise FlowError(
                "TOOL_SESSION_UNVERIFIED", "這個宿主請使用固定 MCP 入口探索工作流工具。"
            )
        tools, prefix, history = _request_parts(host, body)
        return self.store.begin(
            owner,
            host.fingerprint(),
            self._policy(),
            tools,
            prefix,
            history,
            replacing=replacing,
        )

    @staticmethod
    def _policy():
        return fingerprint(["append-only", _RENDERER_REVISION, 4, 16])

    def prepare(self, owner, key, host, request_ref, body, selected=()):
        if not host.append_ready:
            return PreparedToolRequest(
                request_ref,
                "fixed_mcp",
                "unavailable",
                None,
                "host_capability_unverified",
            )
        if not isinstance(request_ref, str) or not _REQUEST_REF.fullmatch(request_ref):
            raise FlowError("INVALID_CONFIGURATION", "需要不重複的受管宿主請求識別。")
        tools, prefix, history = _request_parts(host, body)
        selected = tuple(selected)
        if any(
            not isinstance(reference, str) or not TOOL_REFERENCE.fullmatch(reference)
            for reference in selected
        ):
            raise FlowError(
                "INVALID_CONFIGURATION", "請選擇清冊中有效的工作流工具識別。"
            )
        selected = tuple(dict.fromkeys(selected))
        if len(selected) > 4:
            return PreparedToolRequest(
                request_ref, "fixed_mcp", "unavailable", None, "TOOL_APPEND_LIMIT"
            )
        core_names = {tool.get("name") for tool in tools}
        definitions = []
        for tool_ref in selected:
            if tool_ref in core_names:
                raise FlowError("TOOL_PREFIX_CHANGED", "工具追加名稱與固定核心相同。")
            contract = self.service.workflow_tools.describe(tool_ref)
            definitions.append(
                (
                    tool_ref,
                    contract["schema_sha256"],
                    _append_item(host.provider, contract),
                )
            )
        try:
            staged = self.store.prepare(
                owner,
                key,
                host.fingerprint(),
                self._policy(),
                request_ref,
                tools,
                prefix,
                history,
                definitions,
                allow_new_items=_can_append_at_tail(host.provider, history),
            )
        except FlowError as error:
            if error.code not in {
                "TOOL_APPEND_LIMIT",
                "TOOL_APPEND_POSITION_UNSUPPORTED",
                "TOOL_PREFIX_CHANGED",
            }:
                raise
            return PreparedToolRequest(
                request_ref, "fixed_mcp", "unavailable", None, error.code
            )
        payload = {
            **body,
            _HISTORY_FIELD[host.provider]: [*history, *staged["items"]],
            "stream": True,
        }
        return PreparedToolRequest(request_ref, "append_only", staged["state"], payload)

    def mark_dispatched(self, owner, key, host, prepared):
        if prepared.mode != "append_only" or prepared.body is None:
            return False
        if prepared.body.get("stream") is not True:
            raise FlowError("INVALID_CONFIGURATION", "管理式模型請求須保留串流輸出。")
        return self.store.transition(
            owner,
            key,
            host.fingerprint(),
            prepared.request_ref,
            "dispatched",
            sent_parts=_request_parts(host, prepared.body),
        )

    def settle(self, owner, key, host, request_ref, evidence, *, accepted):
        outcome = "confirmed" if accepted else "rejected_before_dispatch"
        if (
            not isinstance(evidence, dict)
            or not isinstance(evidence.get("provider_request_ref"), str)
            or not _REQUEST_REF.fullmatch(evidence["provider_request_ref"])
            or evidence.get("outcome") != outcome
        ):
            raise FlowError("TOOL_SESSION_UNVERIFIED", "缺少能查證的供應商請求回執。")
        return self.store.transition(
            owner,
            key,
            host.fingerprint(),
            request_ref,
            "confirmed" if accepted else "rejected",
            evidence=evidence,
        )

    def resume(self, owner, key, host):
        if not host.supports_resume or not host.append_ready:
            raise FlowError("TOOL_SESSION_UNVERIFIED", "原宿主沒有可驗證的續接能力。")
        return self.store.view(owner, key, host.fingerprint())

    def record_cache_usage(
        self,
        owner,
        key,
        host,
        request_ref,
        evidence,
        *,
        observed_at,
        usage=None,
        timing=None,
        tool_usage=None,
        pricing=None,
        reported_cost_micro_usd=None,
    ):
        measures = self.store.cache_measurement(
            owner, key, host.fingerprint(), request_ref, evidence
        )
        if not isinstance(evidence, dict) or not evidence.get("provider_request_ref"):
            raise FlowError("TOOL_SESSION_UNVERIFIED", "缺少要對應的原始模型請求。")
        return self.service.prompt_cache.record(
            host.provider,
            evidence["provider_request_ref"],
            "append_only",
            observed_at=observed_at,
            session_id=key.session_id,
            epoch=key.epoch,
            usage=usage,
            timing=timing,
            tools={**(tool_usage or {}), **measures},
            pricing=pricing,
            reported_cost_micro_usd=reported_cost_micro_usd,
        )

    def close(self, owner, key, host):
        self.store.close(owner, key, host.fingerprint())
