"""Scope and meter bounded tool calls against already admitted Graph bindings."""

import asyncio
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from time import perf_counter_ns

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from routinekeel_contracts.domain_assets import canonical_json

from ..blueprints.sessions import refs
from ..blueprints.source import require
from ..efficiency import collection_enabled
from ..outputs import reject_links
from ..runtime import FlowError, atomic_json, digest
from .external import receipt_path

_PURE_BUILTINS = frozenset({"text.upper", "text.copy", "json.identity"})


class ToolContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    max_request_bytes: int = Field(ge=1_024, le=2 * 1024**2)
    output_fields: dict[str, list[str]] = Field(default_factory=dict)
    reuse_identical_results: bool = False
    required_output_fields: dict[str, list[str]] | None = None
    diagnostic_fields: dict[str, list[str]] | None = None

    @field_validator("output_fields", "required_output_fields", "diagnostic_fields")
    @classmethod
    def distinct_fields(cls, value):
        if value is not None and any(not fields or len(fields) != len(set(fields)) for fields in value.values()):
            raise ValueError("回填欄位需要非空且不重複的欄位名稱。")
        return value


class ToolMode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    tools: dict[str, str] = Field(min_length=1)
    max_rounds: int = Field(default=3, ge=2, le=3)
    max_tool_calls: int = Field(ge=1, le=12)
    context: ToolContext | None = None
    reuse_verified_pure_calls: bool | None = None

    @field_validator("tools")
    @classmethod
    def named_tools(cls, value):
        if not all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", alias)
                   and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", node) for alias, node in value.items()):
            raise ValueError("工具別名與節點識別碼無效")
        return value

    @model_validator(mode="after")
    def scoped_output_fields(self):
        if self.context is None:
            return self
        visible = self.context.output_fields
        required = self.context.required_output_fields or {}
        diagnostic = self.context.diagnostic_fields or {}
        if not (visible.keys() | required.keys() | diagnostic.keys()) <= self.tools.keys():
            raise ValueError("回填欄位須屬於已核准的工具。")
        for alias in self.tools:
            if alias in visible and not set(required.get(alias, ())) <= set(visible[alias]):
                raise ValueError("回填選欄須保留必要欄位：" + alias)
            if alias in diagnostic and (alias not in required
                    or set(diagnostic[alias]) & (set(required[alias]) | set(visible.get(alias, ())))):
                raise ValueError("省略診斷欄位時須指定必要欄位，且省略欄位不得同時回填：" + alias)
        return self


def bind_tools(nodes, bindings, model_key, mode):
    """Freeze sibling task contracts before showing the confirmation scope."""
    prefix = model_key.rpartition("/")[0]
    registry = {}
    policy = mode.get("context") or {}
    for alias, node_id in mode["tools"].items():
        key = f"{prefix}/{node_id}" if prefix else node_id
        node, binding = nodes.get(key), bindings.get(key, {})
        resources = binding.get("resources") or {}
        provider = binding.get("provider")
        executable = (
            provider == "builtin" and binding.get("tool") in _PURE_BUILTINS
            or provider == "portable_local" and binding.get("qualification_receipt")
            or provider == "desktop_host" and binding.get("source_id") and binding.get("provider_tool")
        )
        require(
            node is not None and node["kind"] == "task" and key != model_key and executable
            and binding.get("side_effect") == "none" and binding.get("network") is False
            and not binding.get("permissions") and not resources.get("model_calls")
            and not resources.get("cost_micro_usd"),
            "工具模式須引用已綁定、無副作用且符合離線範圍的本機或 MCP 節點：" + node_id,
        )
        fields = {field for option in ("output_fields", "required_output_fields", "diagnostic_fields")
                  for field in (policy.get(option) or {}).get(alias, ())}
        require(fields <= node["outputs"].keys(),
                "模型回填包含工具合約未宣告的輸出欄位：" + alias)
        registry[alias] = {"node": node, "binding": binding}
    return registry


def _port_schema(port):
    kind = port["type"]
    if kind == "json":
        return {}
    if kind == "file":
        return {"type": "string", "pattern": r"^asset:[a-f0-9]{64}\.[a-z0-9]{1,8}$"}
    schema = {"type": kind}
    if port.get("items") is not None:
        schema["items"] = _port_schema(port["items"])
    return schema


def tool_definitions(registry):
    tools = []
    for alias, entry in registry.items():
        ports = {name: item["port"] for name, item in entry["node"]["inputs"].items()}
        capability = entry["binding"]["tool"]
        description = {
            "text.upper": "Convert the source string to uppercase and return result.",
            "text.copy": "Copy the source string and return result.",
            "json.identity": "Return the supplied JSON value unchanged.",
        }.get(capability, capability)
        tools.append({"type": "function", "function": {"name": alias, "description": description, "parameters": {
            "type": "object", "properties": {name: _port_schema(port) for name, port in ports.items()},
            "required": [name for name, port in ports.items() if port.get("required", True)],
            "additionalProperties": False,
        }}})
    return tools


class ToolRoundJournal:
    """Only the outer Graph claim owner may create and update this operation journal."""

    def __init__(self, workspace, task, mode, *, deadline=None):
        path = receipt_path(workspace, task["idempotency_key"])
        self.path = path.with_suffix(".tool-rounds.json")
        reject_links(self.path)
        self.workspace = workspace
        self.operation_key = task["idempotency_key"]
        self.deadline = deadline
        self.registry = task["scope"]["tool_registry"]
        self.context = mode.get("context")
        self.reuse_verified_pure_calls = mode.get("reuse_verified_pure_calls") is True
        self.observe = collection_enabled()
        self.started_ns = perf_counter_ns()
        self.visible_results = {}
        self.reply_projections = {}
        self.asset_refs = set(refs(task["inputs"]))
        self.max_rounds = min(mode["max_rounds"], task["scope"]["resources"]["model_calls"])
        self.max_tool_calls = mode["max_tool_calls"]
        self.state = {"scope_hash": task["scope_hash"], "model_requests": [], "tool_requests": {}}
        require(not self.path.exists(), "此工具循環已有派送紀錄，須依原操作查詢。")

    def _save(self):
        atomic_json(self.path, self.state)

    def begin_model_call(self, context_observation=None):
        requests = self.state["model_requests"]
        require(len(requests) < self.max_rounds, "已達模型輪次或呼叫額度。")
        entry = {"outcome": "unknown"}
        if context_observation is not None:
            entry["context"] = context_observation
        requests.append(entry)
        self._save()

    def end_model_call(self, usage, *, first_delta_ms=None, finish=None):
        entry = self.state["model_requests"][-1]
        entry.update(outcome="observed", usage=usage)
        if first_delta_ms is not None and "context" in entry:
            entry["context"]["first_delta_ms"] = first_delta_ms
        if finish is not None:
            entry["finish"] = finish
        self._save()

    def reject_round(self, error):
        self.state["rejection"] = {"code": error.code, "reason": str(error)}
        if error.code == "MODEL_CONTEXT_REQUIRED_FIELDS":
            self.state["context_rejection"] = "missing_required_output"
        self._save()

    def reject_context(self, request_bytes):
        limit = self.context["max_request_bytes"]
        self.state["context_limit"] = {"request_bytes": request_bytes, "limit_bytes": limit}
        self._save()

    def reject_token_budget(self, estimate):
        self.state["token_budget_refusal"] = estimate
        self._save()

    def note_context_shortfall(self, issue):
        self.state["token_budget_shortfall"] = issue
        self._save()

    def measure_projections(self, messages):
        included = {message["tool_call_id"] for message in messages if message["role"] == "tool"}
        projections = [row for ident, row in self.reply_projections.items() if ident in included]
        if not projections:
            return None
        return {"replies": len(projections), **{field: sum(row[field] for row in projections) for field in (
            "required_fields", "retained_fields", "diagnostic_fields_omitted", "diagnostic_bytes_omitted",
        )}}

    @property
    def usage(self):
        model_requests = self.state["model_requests"]
        return {"model_calls": len(model_requests), "cost_micro_usd": 0,
                "tool_calls": len(self.state["tool_requests"]),
                **{name: sum(row.get("usage", {}).get(name, 0) for row in model_requests)
                   for name in ("prompt_tokens", "completion_tokens")}}

    def dispatch_tools(self, proposals):
        from jsonschema import Draft202012Validator

        require(0 < len(proposals) <= 4, "單輪最多四個工具提議。")
        require(len(self.state["model_requests"]) < self.max_rounds, "剩餘額度不足以將工具結果回填模型。")
        schemas = {item["function"]["name"]: item["function"]["parameters"]
                   for item in tool_definitions(self.registry)}
        history = self.state["tool_requests"]
        approved, new = {}, {}
        for proposal in proposals:
            ident, name, arguments = proposal["id"], proposal["function"]["name"], proposal["function"]["arguments"]
            require(name in schemas, "模型提出未獲核准的工具。")
            require(Draft202012Validator(schemas[name]).is_valid(arguments), "模型工具參數與合約不符。")
            require(set(refs(arguments)) <= self.asset_refs, "模型工具參數引用未授權的素材。")
            signature = digest([name, arguments])
            existing = history.get(ident) or new.get(ident)
            require(existing is None or signature == existing["signature"], "同一工具 ID 附有不一致的參數。")
            if existing is None:
                new[ident] = {"name": name, "signature": signature, "outcome": "unknown", "arguments": arguments,
                              "operation_key": digest([self.operation_key, ident, signature])}
                if self.observe:
                    from ..efficiency.tool_observation import submitted_tool

                    new[ident]["tool_observation"] = submitted_tool(
                        self.registry[name]["binding"], arguments, ordinal=len(history) + len(new),
                    )
            approved[ident] = name
        require(len(history) + len(new) <= self.max_tool_calls, "已超出本次工具呼叫額度。")
        require(all(history.get(ident, {}).get("outcome", "succeeded") == "succeeded" for ident in approved),
                "工具已有未確認或失敗的操作，須查原回執。")
        if new:
            self._dispatch_new(history, new)
        return self._replies(approved, history)

    def _dispatch_new(self, history, new):
        physical, reused = {}, {}
        previous = {}
        if self.reuse_verified_pure_calls:
            for entry in history.values():
                if (entry["outcome"] == "succeeded" and "reused_from" not in entry and "outputs" in entry
                        and digest(entry["outputs"]) == entry.get("outputs_hash")):
                    previous.setdefault(entry["signature"], entry)
        for ident, entry in new.items():
            binding = self.registry[entry["name"]]["binding"]
            if (self.reuse_verified_pure_calls and binding["provider"] == "builtin"
                    and binding["tool"] in _PURE_BUILTINS):
                source = previous.setdefault(entry["signature"], entry)
                if source is not entry:
                    entry["reused_from"] = source["operation_key"]
                    reused[ident] = source
                    continue
            physical[ident] = entry
        history.update(new)
        self._save()
        if physical:
            self._execute(physical)
        for ident, source in reused.items():
            entry = new[ident]
            entry["outcome"] = source["outcome"]
            if source["outcome"] == "succeeded":
                entry.update(outputs=source["outputs"], outputs_hash=source["outputs_hash"])
            elif "error" in source:
                entry["error"] = source["error"]
        if reused:
            self._save()
        if any(entry["outcome"] == "unknown" for entry in new.values()):
            raise FlowError("TOOL_RESULT_UNKNOWN", "MCP 工具已有領取且結果不明，須查原回執。")
        require(all(entry["outcome"] == "succeeded" for entry in new.values()), "已派送的工具未全部完成。")

    def _replies(self, approved, history):
        replies, allowed_refs = [], set()
        policy = self.context or {}
        requested = policy.get("output_fields", {})
        required = policy.get("required_output_fields") or {}
        diagnostics = policy.get("diagnostic_fields") or {}
        # Commit the visible state only after every projection has been validated.
        visible = self.visible_results.copy()
        projections = {}
        for ident, name in approved.items():
            output = history[ident]["outputs"]
            fields = requested.get(name)
            must_keep = set(required.get(name, ()))
            if must_keep and (not isinstance(output, dict) or not must_keep <= output.keys()):
                raise FlowError("MODEL_CONTEXT_REQUIRED_FIELDS", "工具結果缺少必要回填欄位，已保留原回執。")
            omissions = {key: output[key] for key in diagnostics.get(name, ()) if key in output}
            if fields is not None:
                require(isinstance(output, dict) and set(fields) <= output.keys(),
                        "工具結果缺少已核准的回填欄位。")
                selected = {field: output[field] for field in fields}
            elif omissions:
                selected = {field: value for field, value in output.items() if field not in omissions}
            else:
                selected = output
            if must_keep and (not isinstance(selected, dict) or not must_keep <= selected.keys()):
                raise FlowError("MODEL_CONTEXT_REQUIRED_FIELDS", "工具結果缺少必要回填欄位，已保留原回執。")
            if must_keep:
                projections[ident] = {"required_fields": len(must_keep), "retained_fields": len(must_keep),
                                      "diagnostic_fields_omitted": len(omissions),
                                      "diagnostic_bytes_omitted": len(canonical_json(omissions)) - 2}
            output = selected
            allowed_refs.update(refs(output))
            content = canonical_json(output)
            if policy.get("reuse_identical_results"):
                identity = name, digest(output)
                previous = visible.setdefault(identity, ident)
                content = canonical_json({"value": output})
                if previous != ident:
                    reference = canonical_json({"$same_tool_result_as": previous})
                    if len(reference) < len(content):
                        content = reference
            replies.append({"role": "tool", "tool_name": name, "tool_call_id": ident,
                            "content": content.decode("utf-8")})
        self.visible_results = visible
        self.reply_projections.update(projections)
        self.asset_refs.update(allowed_refs)
        return replies

    def _execute(self, entries):
        round_number = len(self.state["model_requests"])

        def invoke(target, entry):
            started = perf_counter_ns() - self.started_ns
            try:
                result, error = self._invoke(target, entry), None
            except Exception as exc:  # noqa: BLE001 - Persist each tool outcome independently.
                result, error = None, exc
            return result, error, started, perf_counter_ns() - self.started_ns

        with ThreadPoolExecutor(max_workers=len(entries)) as pool:
            futures = {}
            for entry in entries.values():
                target = self.registry[entry["name"]]
                futures[pool.submit(invoke, target, entry)] = entry
            for future in as_completed(futures):
                entry = futures[future]
                result, error, started, finished = future.result()
                if self.observe and round_number:
                    entry["dispatch_window"] = {"round": round_number, "start_ns": started, "end_ns": finished}
                try:
                    if error is not None:
                        raise error
                    outcome, outputs, receipt, children = result
                    if receipt:
                        entry["provider_receipt"] = receipt
                    if children is not None:
                        entry["provider_usage"] = children
                    entry.update(outcome=outcome, outputs=outputs, outputs_hash=digest(outputs))
                    if outcome == "succeeded" and "tool_observation" in entry:
                        from ..efficiency.tool_observation import received_tool

                        entry["tool_observation"] = received_tool(entry["tool_observation"], outputs, entry["outputs_hash"])
                except Exception as error:  # noqa: BLE001 - Persist each tool outcome independently.
                    code = getattr(error, "code", type(error).__name__)
                    entry.update(outcome="unknown" if code == "TOOL_RESULT_UNKNOWN" else "failed", error=code)
                self._save()

    def _invoke(self, target, entry):
        from ..adapters.host_dispatch import dispatch_remaining

        if dispatch_remaining(self.deadline) == 0:
            raise FlowError("PROCESS_TIMEOUT", "迭代期限已到，停止工具派送")
        arguments = deepcopy(entry["arguments"])
        if target["binding"]["provider"] == "desktop_host":
            from ..adapters.host_dispatch import invoke_model_tool_mcp

            return asyncio.run(invoke_model_tool_mcp(self.workspace, target, arguments, entry["operation_key"],
                                                      deadline=self.deadline))
        from .qualification import execute_local

        outputs = execute_local(target["binding"], target["node"], arguments,
                                deepcopy(target["node"].get("parameters", {})), workspace=self.workspace)
        children = ({"coverage": "observed_local", "provider_requests": 0, "requests": []}
                    if collection_enabled() and target["binding"]["provider"] == "builtin" else None)
        return "succeeded", outputs, None, children
