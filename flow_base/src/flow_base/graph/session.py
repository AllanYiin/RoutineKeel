"""Run validated pure-data nodes. Checkpoints use the Runtime's existing job namespace."""

import uuid
from contextlib import nullcontext
from datetime import UTC, datetime
from time import time

from routinekeel_contracts.base_steps import (
    CRITIC,
    DESIGN_KEY,
    DOCUMENT_INDEXES,
    JUDGE,
    MODEL_STEPS,
    REVISER,
    ModelReview,
)
from routinekeel_contracts.graph import COLLECTION_COMBINE, COLLECTION_PREFIX_SUM
from routinekeel_contracts.references import parse_reference

from ..blueprints.sessions import ASSET, Session, refs
from ..blueprints.source import require
from ..efficiency import collection_enabled
from ..presentation import ACTIVE, GRAPH_NODE_LABELS
from ..runtime import FlowError, atomic_json, digest, read_json
from .capabilities import BUILTINS, resolve_graph
from .collection_arithmetic import combine, integer_prefix_sum
from .collection_bridge import BRIDGES, execute_bridge
from .collection_run import (
    collection_has_inflight,
    collection_items_page,
    collection_progress,
    collection_results_page,
    drive_collections,
    prepare_collection,
    request_item_retry,
)
from .controls import PREDICATE_CAPABILITY, gate_map, predicate_value, readiness
from .production_provenance import require_production_binding
from .records import CAPABILITY as RECORD_CAPABILITY
from .records import assign


def checked_value(value, port):
    from math import isfinite

    typ = port["type"]
    valid = {
        "string": isinstance(value, str),
        "integer": type(value) is int,
        "number": type(value) in (int, float) and (not isinstance(value, float) or isfinite(value)),
        "array": isinstance(value, list),
        "object": isinstance(value, dict),
        "boolean": type(value) is bool,
        "null": value is None,
        "file": isinstance(value, str) and ASSET.fullmatch(value) is not None,
        "json": True,
    }
    require(valid[typ], "值與資料埠型別不符：" + typ)
    if typ == "array" and port.get("items"):
        for item in value:
            checked_value(item, port["items"])
    return value


def graph_run_status(state):
    nodes = state["nodes"]
    handled = {key for node in nodes.values() if node["status"] == "succeeded"
               for key in node.get("handled_failures", [])}
    if state.get("cancelled"):
        return "cancelled"
    if any(node["status"] == "failed" and key not in handled for key, node in nodes.items()):
        return "failed"
    if state.get("pending_tasks") or state.get("rebind", {}).get("status") == "needed":
        return "waiting"
    if all(node["status"] in {"succeeded", "skipped"} or key in handled for key, node in nodes.items()):
        return "complete"
    return "failed" if any(node["status"] == "failed" for node in nodes.values()) else "running"


_NODE_FAILURE_EVENTS = {
    "declined", "iteration_stopped", "model_output_invalid", "model_review_invalid",
    "model_revision_invalid", "output_check_failed", "reconciled", "resource_overrun", "toolchain_failed",
}


def _feedback_event(event):
    return "failed" if event in _NODE_FAILURE_EVENTS else event


def graph_feedback(state):
    events = []
    for row in reversed(state.get("audit", [])):
        event = _feedback_event(row["event"])
        if row["node_id"] is not None and event in GRAPH_NODE_LABELS:
            events.append({
                "sequence": row["sequence"], "step": row["node_id"], "event": event,
                "label": GRAPH_NODE_LABELS[event],
            })
            if len(events) == 12:
                break
    return list(reversed(events))


def graph_progress_page(session_id, state, payload):
    limit = payload.get("limit", 50)
    if "node_path" in payload:
        if "result_cursor" in payload:
            require(set(payload) <= {"node_path", "result_cursor", "limit"} and type(limit) is int and 1 <= limit <= 200,
                    "集合結果查詢參數不符")
            return collection_results_page(session_id, state, payload["node_path"], payload["result_cursor"], limit)
        require(set(payload) <= {"node_path", "item_cursor", "limit"} and type(limit) is int and 1 <= limit <= 200,
                "集合進度查詢參數不符")
        return collection_items_page(session_id, state, payload["node_path"], payload.get("item_cursor"), limit)
    cursor = payload.get("cursor")
    require(set(payload) <= {"cursor", "limit"} and type(limit) is int and 1 <= limit <= 200,
            "流程進度查詢參數不符")
    audit = state.get("audit", [])
    high_watermark = len(audit)
    start = 0
    reset_required = False
    if cursor is not None:
        require(isinstance(cursor, dict) and cursor.keys() == {"session_id", "sequence"}
                and isinstance(cursor.get("session_id"), str)
                and type(cursor.get("sequence")) is int and cursor["sequence"] >= 0,
                "流程進度游標格式不符")
        reset_required = cursor["session_id"] != session_id or cursor["sequence"] > high_watermark
        # A continuation has a fresh sequence space. Its current state is the new starting point.
        start = high_watermark if reset_required else cursor["sequence"]
    stop = min(start + limit, high_watermark)
    events = []
    for row in audit[start:stop]:
        node = row["node_id"]
        event = _feedback_event(row["event"])
        label = GRAPH_NODE_LABELS.get(event)
        if row["event"] in {"waiting", "iteration_waiting"}:
            event, label = "waiting", "等待下一步"
        if node is not None and label:
            events.append({"sequence": row["sequence"], "step": node, "event": event,
                           "label": label, "timestamp_utc": row["timestamp_utc"]})
    return {
        "session_id": session_id, "run_id": state.get("run_id"), "status": graph_run_status(state),
        "step_progress": graph_progress(state), "events": events,
        "next_cursor": {"session_id": session_id, "sequence": stop},
        "high_watermark": high_watermark, "has_more": stop < high_watermark,
        "reset_required": reset_required,
    }


def graph_progress(state):
    nodes = state["nodes"]
    active = [{"step": key, "status": row["status"]} for key, row in nodes.items()
              if row["status"] in {"ready", "running", "waiting"}]
    collections = {key: collection_progress(loop) for key, row in nodes.items()
                   if (loop := row.get("loop", {})).get("execution")}
    return {
        "total": len(nodes), "completed": sum(row["status"] == "succeeded" for row in nodes.values()),
        "skipped": sum(row["status"] == "skipped" for row in nodes.values()),
        "failed": sum(row["status"] == "failed" for row in nodes.values()),
        "active_steps": active[:8], "active_count": len(active),
        **({"collections": collections} if collections else {}),
    }


def pure_builtin_outputs(tool, values, outputs):
    value = next(iter(values.values()))
    if tool == "text.upper":
        value = value.upper()
    else:
        require(tool in {"text.copy", "json.identity"}, "尚未實作指定工具")
    return {next(iter(outputs)): value}


class GraphSession(Session):
    @classmethod
    def begin(
        cls,
        runtime,
        plan,
        request,
        directory,
        bindings,
        *,
        key=None,
        offline=False,
        owner_session=None,
        owner_node=None,
        known_assets=(),
        run_id=None,
        iteration_cache_scope=None,
    ):
        session = cls(runtime, "job_" + (key or uuid.uuid4().hex))
        with runtime.lock("blueprint:" + session.id):
            if session.path.is_file():
                state = read_json(session.path)
                require(
                    state["plan_hash"] == digest(plan) and state["request_hash"] == digest(request),
                    "工作版本或輸入已變更",
                )
            else:
                require(
                    digest(plan["graph"]) == plan["graph_hash"]
                    and digest(bindings) == plan["bindings_hash"],
                    "Graph 或綁定指紋不符",
                )
                ports = plan["graph"]["inputs"]
                profile = None
                inputs = request["inputs"]
                if request.get("profile_id") is not None:
                    from ..quality import load_profile
                    profile = load_profile(runtime, plan["graph"], request["profile_id"], request.get("profile_revision"))
                    require(isinstance(inputs, dict), "工作輸入須為物件")
                    defaults = {name: value for name, value in profile["settings"].items() if name in ports}
                    inputs = {**defaults, **inputs}
                data = session.assets.ingest(inputs, directory, runtime.workspace_root, known_assets)
                require(isinstance(data, dict) and data.keys() <= ports.keys(), "輸入含有未知埠")
                derive_indexes = DESIGN_KEY in plan["graph"]["quality_contract"] and owner_session is None
                require(not derive_indexes or DOCUMENT_INDEXES not in data, "文件索引由底座派生")
                for name, port in ports.items():
                    if derive_indexes and name == DOCUMENT_INDEXES:
                        continue
                    require(name in data or not port.get("required", True), "缺少必要輸入：" + name)
                    if name in data:
                        checked_value(data[name], port)
                state = {
                    "session_id": session.id,
                    "owner_session": owner_session,
                    "plan": plan,
                    "plan_hash": digest(plan),
                    "request_hash": digest(request),
                    "offline": offline,
                    "inputs": data,
                    "inputs_hash": digest(data),
                    "config": request.get("config", {}),
                    "bindings": bindings,
                    "nodes": {
                        key: {
                            "instance_id": f"{session.id}/{key}",
                            "status": "pending",
                            "attempt": 0,
                        }
                        for key in plan["order"]
                    },
                    "history": [],
                    "audit": [],
                    "pending": None,
                }
                if owner_node is not None:
                    state["owner_node"] = owner_node
                if iteration_cache_scope is not None:
                    state["iteration_cache_scope"] = iteration_cache_scope
                if run_id is not None:
                    state["run_id"] = run_id
                    from ..core.run_context import current

                    run = current(runtime)
                    if collection_enabled() and run and run.run_id == run_id and run.attempt_id:
                        state["efficiency_step_attempt"] = run.attempt_id
                if profile is not None:
                    require(not (profile["settings"].keys() & state["config"].keys()),"工作設定與指定的設定版本重複")
                    state.update(profile=profile,config={**profile["settings"],**state["config"]})
                if derive_indexes:
                    from .documents import index_documents

                    indexes = index_documents(runtime, session.assets, data)
                    state[DOCUMENT_INDEXES] = indexes
                    if DOCUMENT_INDEXES in ports:
                        data[DOCUMENT_INDEXES] = indexes
                        state["inputs_hash"] = digest(data)
                atomic_json(session.path, state)
                if derive_indexes or "execution_review" in plan["graph"]["quality_contract"]:
                    session.checkpoint(state, None, "input_checked", inputs_hash=state["inputs_hash"])
                if state.get(DOCUMENT_INDEXES):
                    session.checkpoint(state, None, "documents_indexed", count=len(state[DOCUMENT_INDEXES]))
            result = session.advance(state)
        return drive_collections(session, result)

    @staticmethod
    def value(state, source):
        ref = parse_reference(source)
        if ref.scheme == "input":
            require(ref.owner in state["inputs"], "找不到輸入值：" + source)
            return state["inputs"][ref.owner]
        parent = state["nodes"][ref.owner]
        require(
            parent["status"] == "succeeded" and ref.port in parent["outputs"],
            "依賴產物尚未就緒：" + source,
        )
        require(digest(parent["outputs"]) == parent["outputs_hash"], "依賴產物指紋不同")
        return parent["outputs"][ref.port]

    @staticmethod
    def _append_audit(state, node_id, event, details):
        state["audit"].append(
            {
                "sequence": len(state["audit"]) + 1,
                "node_id": node_id,
                "event": event,
                "timestamp_utc": datetime.now(UTC).isoformat(),
                **details,
            }
        )

    def checkpoint(self, state, node_id, event, **details):
        self._append_audit(state, node_id, event, details)
        atomic_json(self.path, state)
        reporter = ACTIVE.get()
        feedback = _feedback_event(event)
        if (
            node_id is not None and feedback in GRAPH_NODE_LABELS and reporter is not None
            and reporter.run_id == state.get("run_id") and not state.get("owner_session")
        ):
            try:
                reporter.graph_node(node_id, feedback)
            except (FlowError, OSError, TimeoutError):
                # Progress output cannot invalidate an already persisted step.
                pass

    def cancellation(self, state):
        marker = self.folder / "cancel-request.json"
        if not marker.exists() or state.get("cancelled"):
            return bool(state.get("cancelled"))
        request = read_json(marker)
        require(request["plan_hash"] == state["plan_hash"], "取消請求的工作指紋不符")
        if any(w.get("claimed") for w in state.get("pending_tasks", {}).values()):
            return False
        if collection_has_inflight(state):
            return False
        children = {
            w["child_id"] for w in state.get("pending_tasks", {}).values() if w.get("child_id")
        }
        for child_id in children:
            child = GraphSession(self.runtime, child_id)
            view = child.interact("status", {})
            if view["status"] not in {"complete", "cancelled"}:
                child.interact(
                    "cancel", {"revision": view["revision"], "request_id": request["id"]}
                )
        for record in state["nodes"].values():
            if record["status"] not in {"succeeded", "failed", "skipped"}:
                record["status"] = "cancelled"
        state.update(cancelled=True, pending_tasks={})
        self.checkpoint(state, None, "cancel", request_id=request["id"])
        return True

    def request_cancel(self, payload):
        state = read_json(self.path)
        marker = self.folder / "cancel-request.json"
        identity = payload.get("request_id") or digest(payload)
        with self.runtime.lock("graph-cancel:" + self.id):
            if marker.exists():
                require(read_json(marker)["id"] == identity, "已有另一個取消請求")
            else:
                require(payload.get("revision") == digest(state), "工作版本已變更")
                require(self.view(state)["status"] != "complete", "已完成的工作不可取消")
                require(
                    not any(w.get("claimed") for w in state.get("pending_tasks", {}).values()),
                    "請先查核已領取的操作",
                )
                atomic_json(marker, {"id": identity, "plan_hash": state["plan_hash"]})
        try:
            with self.runtime.lock("blueprint:" + self.id, timeout=0):
                state = read_json(self.path)
                if self.cancellation(state):
                    return self.view(state)
                return {**self.view(state), "status": "cancel_requested"}
        except FlowError as exc:
            if exc.code != "BUSY":
                raise
            return {**self.view(state), "status": "cancel_requested"}

    def dependencies(self, state):
        deps = state["plan"].get("dependencies")
        if deps is None:
            from routinekeel_contracts.graph_validator import validate_blueprint

            deps = {}
            validate_blueprint(state["plan"]["graph"], dependencies=deps)
        return deps

    def complete_node(self, state, node, outputs, evidence):
        record = state["nodes"][node["id"]]
        capability = node.get("capability")
        try:
            require(
                isinstance(outputs, dict) and outputs.keys() == node["outputs"].keys(),
                "節點輸出埠不符",
            )
            for name, port in node["outputs"].items():
                checked_value(outputs[name], port)
            for reference in set(refs(outputs)):
                self.assets.resolve(reference)
        except FlowError:
            if capability not in MODEL_STEPS or evidence.get("kind") != "host_receipt":
                raise
            self.reject_model_output(state, node["id"], evidence, "MODEL_OUTPUT_INVALID")
            return
        if capability in {JUDGE, CRITIC}:
            from pydantic import ValidationError

            try:
                ModelReview.model_validate(outputs["verdict" if capability == JUDGE else "critique"])
            except ValidationError:
                self.reject_model_output(state, node["id"], evidence, "MODEL_REVIEW_INVALID")
                return
        if capability == REVISER:
            previous = self.value(state, node["inputs"]["candidate"]["source"])
            if type(previous) is not type(outputs["candidate"]):
                self.reject_model_output(state, node["id"], evidence, "MODEL_REVISION_INVALID")
                return
        policy = state["plan"]["graph"]["quality_contract"].get("execution_review")
        if policy:
            from ..quality import step_checks

            checked = step_checks(policy, node["id"], outputs)
            if checked:
                record["output_checks"] = checked
                if any(row["severity"] == "required" and row["status"] != "pass" for row in checked):
                    record.update(status="failed", error="WORKFLOW_CHECK_FAILED")
                    self.checkpoint(
                        state, node["id"], "output_check_failed",
                        check_ids=[row["id"] for row in checked if row["status"] != "pass"],
                    )
                    return
        if evidence.get("kind")=="review" and evidence.get("user_text"):
            record["user_reviewed"]=True
        record.update(status="succeeded", outputs=outputs, outputs_hash=digest(outputs))
        state["history"].append(
            {
                "step": node["id"],
                "attempt": record["attempt"],
                "outputs": outputs,
                "evidence": evidence,
            }
        )
        self.checkpoint(
            state,
            node["id"],
            "succeeded",
            attempt=record["attempt"],
            outputs_hash=record["outputs_hash"],
            **({"pending_corrections": [row["id"] for row in record["output_checks"]
                                        if row["status"] != "pass"]}
               if "output_checks" in record else {}),
        )

    def reject_model_output(self, state, node_id, evidence, code):
        record = state["nodes"][node_id]
        record.update(status="failed", error=code)
        if "receipt" in evidence:
            record["receipt"] = evidence["receipt"]
        self.checkpoint(state, node_id, code.lower())

    @staticmethod
    def _model_skill_documents(state, node_id):
        resources = state["bindings"].get(node_id, {}).get("resources") or {}
        if resources.get("model_calls", 0) > 0 or "model_call_batch" in resources:
            return state["plan"].get("skill_documents", {}).get(node_id)
        return None

    def wait_for(self, state, node, kind, values, *, persist=True, codex_quote=None):
        record = state["nodes"][node["id"]]
        identity = digest(
            [
                self.id,
                state["plan_hash"],
                node["id"],
                record["attempt"],
                record["inputs_hash"],
                kind,
            ]
        )
        task = {
            "id": identity,
            "step": node["id"],
            "kind": kind,
            "inputs": values,
            "inputs_hash": record["inputs_hash"],
            "prompt": node.get("prompt"),
            "outputs": node["outputs"],
        }
        documents = state["plan"].get("skill_documents", {}).get(node["id"])
        if documents:
            task["skill_documents"] = documents
        if kind == "route_review":
            task["prompt"] = "條件資料不足，請在對話選擇此步可以採用的路徑。"
            task["allowed_routes"] = list(node["routes"])
        if kind in {"authorize_external", "host", "external"}:
            from .external import scope_for

            parameters = node.get("parameters")
            binding = state["bindings"][node["id"]]
            if binding.get("host_transport") == "codex" and binding.get("payment_required"):
                from .pricing import current_codex_price

                approved = record.get("decision", {}).get("scope") or {}
                pricing = approved.get("pricing") if kind == "external" else (
                    codex_quote if codex_quote is not None else current_codex_price(self.runtime.workspace_root, binding)
                )
                binding = {**binding, "pricing": pricing or {"status": "unknown"}}
            scope, scope_hash = scope_for(
                self.id,
                node["id"],
                record["attempt"],
                binding,
                values,
                state["config"],
                parameters=parameters,
                skill_documents=self._model_skill_documents(state, node["id"]),
            )
            task.update(
                scope=scope,
                scope_hash=scope_hash,
                payload_hash=digest([values, parameters]) if parameters else digest(values),
                idempotency_key=digest([self.id, node["id"], record["attempt"], scope_hash]),
                claim_required=kind in {"external", "host"},
                claimed=False,
                prompt="請確認這次操作的工具、資料與範圍。"
                if kind == "authorize_external"
                else "等待宿主工具回執。",
            )
            if kind == "authorize_external" and scope.get("pricing"):
                from .pricing import require_current_price

                try:
                    require_current_price(scope)
                except FlowError as error:
                    task["authorization_hold"] = {"code": error.code, "reason": str(error)}
            if node.get("capability") in MODEL_STEPS:
                task["instructions"] = {
                    JUDGE: "依 rubric 評估候選成果，回傳 verdict 的 passed、rationale、findings。",
                    CRITIC: "依 rubric 找出可修正的問題，回傳 critique 的 passed、rationale、findings。",
                    REVISER: "依 critique 修訂候選成果，保留未被指出的內容及輸出資料型態。",
                }[node["capability"]]
        record["status"] = "waiting"
        state["pending_tasks"][identity] = task
        if persist:
            self.checkpoint(state, node["id"], "waiting", task_id=identity)
        else:
            self._append_audit(state, node["id"], "waiting", {"task_id": identity})

    def execute(self, state, node):
        key = node["id"]
        from .runtime_environment import check_execution_capacity

        check_execution_capacity(
            self.runtime.workspace_root, state["plan"]["graph"], key,
            {name for name, record in state["nodes"].items() if record["status"] in {"waiting", "running"}},
        )
        record = state["nodes"][key]
        bindings = node["inputs"]
        fallback_used = []
        if node["kind"] == "join":
            if node["policy"] == "selected_branch":
                chosen = state["nodes"][node["switch"]]["selected_route"]
                bindings = {
                    k: {"source": v, "port": node["outputs"][k]}
                    for k, v in node["branches"][chosen].items()
                }
            elif node["policy"] == "all_done":
                bindings = dict(bindings)
                for k, reference in node.get("fallbacks", {}).items():
                    ref = parse_reference(bindings[k]["source"])
                    if (
                        ref.scheme == "artifact"
                        and state["nodes"][ref.owner]["status"] != "succeeded"
                    ):
                        bindings[k] = {"source": reference, "port": node["outputs"][k]}
                        fallback_used.append(k)
        values = {
            k: checked_value(self.value(state, b["source"]), b["port"]) for k, b in bindings.items()
        }
        tested = (
            self.value(state, node["condition"]["source"]) if node["kind"] == "switch" else None
        )
        loop_node = node["kind"] in {"foreach", "repeat_until"}
        if loop_node:
            tested = self.value(
                state, node["items"] if node["kind"] == "foreach" else node["initial"]["source"]
            )
        record.update(
            status="running",
            attempt=record["attempt"] + (0 if "chain" in record or loop_node and "loop" in record else 1),
            inputs_hash=digest([values, tested, node["parameters"]])
            if node.get("parameters")
            else digest([values, tested]),
        )
        provenance = state["plan"]["graph"]["quality_contract"].get("production_provenance")
        consumers = provenance.get("consumers") if isinstance(provenance, dict) else None
        if isinstance(consumers, dict) and key in consumers:
            record["consumed_inputs"] = {
                name: {"source": bindings[name]["source"], "sha256": digest(value)}
                for name, value in values.items()
            }
        self.checkpoint(
            state, key, "running", attempt=record["attempt"], inputs_hash=record["inputs_hash"]
        )
        if loop_node:
            if node.get("execution"):
                return prepare_collection(self, state, node, tested)
            from .iterations import run_loop

            return run_loop(self, state, node)
        if node["kind"] == "human_review":
            self.wait_for(state, node, "human", values)
            return
        if node["kind"] == "switch":
            try:
                selected = (
                    "true"
                    if predicate_value(node["condition"], tested)
                    else ("false" if "false" in node["routes"] else "default")
                )
            except (TypeError, ValueError):
                policy = state["plan"]["graph"]["quality_contract"].get("execution_review", {})
                require(policy.get("mode") != "stop_on_error", "條件資料錯誤，依確認的交付模式停止")
                if node["on_error"] == "review_required":
                    self.wait_for(
                        state,
                        node,
                        "route_review",
                        {"condition_source": node["condition"]["source"]},
                    )
                    return
                require(node["on_error"] == "route", "條件資料錯誤，已停止此路徑")
                selected = "error"
            record.update(
                selected_route=selected,
                condition_source=node["condition"]["source"],
                condition_hash=digest(tested),
            )
            self.complete_node(state, node, {}, {"kind": "route", "selected": selected})
            return
        if node["kind"] == "join":
            parents = self.dependencies(state)[key]
            record["handled_failures"] = (
                [p for p in parents if state["nodes"][p]["status"] == "failed"]
                if node["policy"] == "all_done"
                else []
            )
            self.complete_node(
                state,
                node,
                values,
                {"kind": "join", "policy": node["policy"], "fallback_used": fallback_used},
            )
            return
        tool = node["capability"]
        binding = state["bindings"][key]
        require_production_binding(state["plan"]["graph"], state["bindings"], node_id=key)
        from .base_steps import LOCAL_STEPS, execute_local_step

        if tool in LOCAL_STEPS and binding["provider"] == "builtin":
            from ..observability.trace import span

            with span(graph_node=(self.id, key, record["attempt"])) if collection_enabled() else nullcontext():
                outputs, evidence = execute_local_step(self, tool, values, node["parameters"])
            self.complete_node(state, node, outputs, evidence)
            return
        if tool == REVISER and values["critique"]["passed"]:
            self.complete_node(state, node, {"candidate": values["candidate"]}, {"kind": "revision_not_required"})
            return
        if binding["provider"] == "portable_local" or (
            binding["provider"] == "toolchain"
            and all(child["provider"] in {"builtin", "portable_local"} and not child["network"]
                    for child in binding["chain_bindings"].values())
        ):
            from ..execution.deadline import expired, operation_deadline, remaining_time
            from ..observability.trace import span
            from .qualification import execute_local

            parameters = node.get("parameters", {})
            checkpoint_key = digest([key, binding.get("implementation_hash"), record["inputs_hash"], parameters])
            cancellation_marker = self.folder / "cancel-request.json"
            deadlines = []
            if state.get("owner_session"):
                self.root_authority(state, claim_deadlines=deadlines)
            trace = span(graph_node=(self.id, key, record["attempt"])) if collection_enabled() else nullcontext()
            with operation_deadline(min(deadlines) if deadlines else None), trace:
                remaining = remaining_time()
                if remaining is not None and remaining <= 0:
                    from ..efficiency.operation_metrics import record_operation

                    record_operation(self.runtime, "deadline", {"remaining_ms": remaining * 1000,
                                                                  "operation_started": False})
                    raise FlowError("TIME_LIMIT", "迭代期限已到，停止本機工作。")
                outputs = execute_local(
                    binding, node, values, parameters, workspace=self.runtime.workspace_root,
                    checkpoint_dir=self.folder / "local_checkpoints" / checkpoint_key,
                    cancel_requested=lambda: cancellation_marker.is_file() or expired(),
                )
                if expired():
                    raise FlowError("TIME_LIMIT", "本機工作超過迭代期限，保留檢查點。")
            if binding["provider"] == "toolchain":
                record["chain"] = {"spent": {"work": binding["resources"]["work"]}}
            self.complete_node(state, node, outputs, {
                "kind": "local_execution", "qualification_receipt": binding["qualification_receipt"],
            })
            if cancellation_marker.is_file():
                self.cancellation(state)
            return
        if binding["provider"] == "desktop_host":
            from .model_budget import require_verified_budget

            require_verified_budget(binding, values)
            elevated = (
                binding["side_effect"] == "external"
                or bool(binding.get("permissions"))
                or bool(binding.get("pricing"))
                or binding.get("payment_required") is True
                or (binding.get("resources") or {}).get("cost_micro_usd", 0) > 0
                or "model_call_batch" in (binding.get("resources") or {})
                or (binding.get("model_profile") or {}).get("device") == "gpu"
                or (binding.get("network", True) and self._model_skill_documents(state, key))
            )
            self.wait_for(state, node, "authorize_external" if elevated else "host", values)
            return
        if binding["provider"] == "toolchain":
            from .toolchain_run import run_host_chain

            return run_host_chain(self, state, node, binding, values)
        cache_key = None
        if (state.get("profile", {}).get("settings", {}).get("cache_pure_tasks") is True
                and binding["provider"]=="builtin" and node["side_effect"]=="none"):
            cache_scope = [tool, binding, values, node["outputs"], state["plan_hash"]]
            if node.get("parameters"):
                cache_scope.append(node["parameters"])
            cache_key = digest(cache_scope)
            for previous in state["nodes"].values():
                if previous.get("cache_key")==cache_key and previous["status"]=="succeeded":
                    require(digest(previous["outputs"])==previous["outputs_hash"],"純計算快取指紋不符")
                    self.complete_node(state,node,previous["outputs"],{"kind":"local_cache","source":previous["instance_id"]})
                    return
        if (state.get("iteration_cache_scope") and binding["provider"] == "builtin"
                and node["side_effect"] == "none" and tool in {"text.copy", "text.upper", "json.identity"}):
            from .base_steps import cached_step

            reusable, hit = cached_step(
                self.runtime, "graph.iteration.pure_task",
                [state["iteration_cache_scope"], state["plan_hash"], binding, values, node["outputs"]],
                lambda: {"outputs": pure_builtin_outputs(tool, values, node["outputs"]), "source": record["instance_id"]},
            )
            evidence = {"kind": "local_cache", "source": reusable["source"]} if hit else {"kind": "local_execution"}
            self.complete_node(state, node, reusable["outputs"], evidence)
            return
        if tool == RECORD_CAPABILITY:
            outputs = assign(values, node["parameters"])
        elif tool == PREDICATE_CAPABILITY:
            outputs = {"result": predicate_value(node["parameters"]["predicate"], values["value"])}
        elif tool == COLLECTION_COMBINE:
            outputs = {"result": combine(node["parameters"]["operation"], values["left"], values["right"])}
        elif tool == COLLECTION_PREFIX_SUM:
            outputs = {"result": integer_prefix_sum(values["item"])}
        elif tool in BRIDGES:
            outputs = execute_bridge(tool, values, node["parameters"])
        else:
            outputs = pure_builtin_outputs(tool, values, node["outputs"])
        if cache_key is not None:
            record["cache_key"]=cache_key
        self.complete_node(state, node, outputs, {"kind": "local_execution"})

    def advance(self, state):
        if state.get("lineage"):
            from .continuation import require_active_child

            require_active_child(self.runtime, state)
        graph = state["plan"]["graph"]
        require(
            digest(state["plan"]) == state["plan_hash"]
            and digest(graph) == state["plan"]["graph_hash"],
            "工作版本或 Graph 指紋已變更",
        )
        require(digest(state["bindings"]) == state["plan"]["bindings_hash"], "工作能力指紋已變更")
        if "inputs_hash" not in state:
            state["inputs_hash"] = digest(state["inputs"])
        require(digest(state["inputs"]) == state["inputs_hash"], "工作輸入指紋已變更")
        state.setdefault("pending_tasks", {})
        state.setdefault("requests", {})
        deps = self.dependencies(state)
        if state.get("cancelled"):
            return self.view(state)
        for key, record in state["nodes"].items():
            if record["status"] == "succeeded":
                require(
                    digest(record["outputs"]) == record["outputs_hash"],
                    "已完成的產物指紋不同：" + key,
                )
            if record["status"] == "running" and not record.get("loop", {}).get("execution"):
                record["status"] = "invalidated"
                self.checkpoint(state, key, "recovered_interruption")
        nested_lock = state.get("owner_session") and any(
            "lock_hash" in value for value in state["bindings"].values()
        )
        affected = set()
        if state.get("owner_node"):
            authority = self.root_authority(state)
            observed = resolve_graph(
                authority["plan"]["graph"], self.runtime.workspace_root,
                admission=authority["bindings"], allow_waiting=True,
            )
            require(observed["fingerprint"] == authority["plan"]["capability_fingerprint"], "工具鏈的能力或權限已變更")
        elif not nested_lock and any(r["status"] not in {"succeeded", "skipped"} for r in state["nodes"].values()):
            observed = resolve_graph(
                graph, self.runtime.workspace_root, admission=state["bindings"], allow_waiting=True
            )
            from .rebind import detect_rebind

            affected = detect_rebind(self, state, observed)
        gates = gate_map(graph)
        for node in graph["nodes"]:
            if self.cancellation(state) or self.stopped_on_error(state):
                break
            key = node["id"]
            if key in affected:
                continue
            record = state["nodes"][key]
            if record["status"] not in {"pending", "invalidated", "ready"}:
                continue
            disposition = readiness(node, state, deps[key], gates)
            if disposition == "skip":
                record["status"] = "skipped"
                self.checkpoint(state, key, "skipped", reason="unselected_path")
                continue
            if disposition != "ready":
                continue
            record["status"] = "ready"
            # Pure builtins can restart from pending. Persist ready with the
            # following running/failure boundary, before computing any output.
            binding = state["bindings"].get(key, {})
            if (binding.get("provider") == "builtin" and binding.get("tool") in BUILTINS
                    and binding.get("side_effect") == "none" and not binding.get("permissions")):
                self._append_audit(state, key, "ready", {})
            else:
                self.checkpoint(state, key, "ready")
            try:
                self.execute(state, node)
            except Exception as exc:  # noqa: BLE001 -- preserve the node failure checkpoint for adapter errors
                error = getattr(exc, "code", type(exc).__name__)
                if error in {"MODEL_BUDGET_CONFLICT", "MODEL_BUDGET_UNVERIFIED"} and state.get("run_id") and not state.get("owner_session"):
                    record.update(status="invalidated", error=error)
                    conflict = {"node": key, "code": error, **exc.details}
                    self.checkpoint(state, key, "model_budget_conflict", **conflict)
                    affected = detect_rebind(self, state, observed, budget_conflict=conflict)
                    continue
                if state.get("run_id") and not state.get("owner_session") and error in {
                    "BINDING_STALE", "CAPABILITY_UNAVAILABLE", "TOOLCHAIN_PREPARATION_BLOCKED", "TOOLCHAIN_CONSTRUCTION_BLOCKED",
                }:
                    observed = resolve_graph(graph, self.runtime.workspace_root, admission=state["bindings"],
                                             offline=state["offline"])
                    if observed["fingerprint"] != state["plan"]["capability_fingerprint"]:
                        from .rebind import detect_rebind

                        record.update(status="invalidated", error=error)
                        self.checkpoint(state, key, "binding_failed", reason=error)
                        affected = detect_rebind(self, state, observed)
                        continue
                record.update(status="failed", error=error)
                if error == "TOOLCHAIN_PREPARATION_BLOCKED" and isinstance(exc, FlowError) and exc.details:
                    record["diagnostic"] = exc.details
                self.checkpoint(state, key, "failed", error=record["error"])
        result=self.view(state)
        if result["status"]=="complete" and not state.get("owner_session") and not state.get("assessment_id"):
            from ..quality import assess
            state["assessment_id"]=assess(self.runtime,state,result["outputs"])
            self.checkpoint(state,None,"quality_assessed",assessment_id=state["assessment_id"])
            result=self.view(state)
        return result

    @staticmethod
    def stopped_on_error(state):
        policy = state["plan"]["graph"]["quality_contract"].get("execution_review", {})
        return bool(policy) and any(
            node["status"] == "failed" and (
                policy.get("mode") == "stop_on_error"
                or node.get("error") in {"WORKFLOW_CHECK_FAILED", "REVIEW_DECLINED"}
            )
            for node in state["nodes"].values()
        )

    def view(self, state):
        nodes = state["nodes"]
        waits = list(state.get("pending_tasks", {}).values())
        status = graph_run_status(state)
        progress = graph_progress(state)
        result = {
            "session_id": self.id,
            "workflow_id": state["plan"]["workflow"],
            "version": state["plan"]["version"],
            "status": status,
            "completed_steps": progress["completed"],
            "step_progress": progress,
            "feedback_events": graph_feedback(state),
            "pending": waits[0] if waits else None,
            "pending_tasks": waits,
            "revision": digest(state),
            "nodes": {key: {**row, "loop": {k: v for k, v in row["loop"].items() if k != "items"}}
                      if row.get("loop", {}).get("execution") else row for key, row in nodes.items()},
        }
        if state.get(DOCUMENT_INDEXES):
            result[DOCUMENT_INDEXES] = state[DOCUMENT_INDEXES]
        if acceptance := state["plan"].get("deferred_acceptance"):
            result["case_acceptance"] = {
                "status": "pending_real_runs", "run_id": state.get("run_id"),
                "cases": acceptance["cases"],
            }
            if status == "complete" and state.get("run_id"):
                from .execution_evidence import node_keys, progress, required_nodes

                result["capability_acceptance"] = progress(
                    self.runtime, state["plan_hash"], required_nodes(state["plan"]),
                    node_keys(state["plan"], state["bindings"]),
                )
        if state.get("lineage"):
            lineage = state["lineage"]
            result.update(root_run_id=lineage["root_run_id"], active_run_id=state["run_id"],
                          parent_run_id=lineage["parent_run_id"], rebind_work_id=lineage["rebind_work_id"])
        if any(p.get("claimed") for p in waits):
            result.update(code="RECONCILE_REQUIRED", next_action="reconcile")
        if state.get("rebind", {}).get("status") == "needed":
            impact = state["rebind"]
            result.update(root_run_id=state.get("lineage", {}).get("root_run_id", state["run_id"]), active_run_id=state["run_id"],
                          rebind_work_id=impact.get("work_id"), rebind=impact)
            if result.get("code") != "RECONCILE_REQUIRED":
                result.update(code="REBIND_REQUIRED", next_action="review_rebinding")
        if status == "complete":
            result["outputs"] = {
                k: self.value(state, ref) for k, ref in state["plan"]["final_outputs"].items()
            }
            if state.get("assessment_id") and not state.get("owner_session"):
                from ..quality import preview
                quality=preview(self.runtime,state["assessment_id"])
                result.update(outputs=quality["outputs"],assessment_id=quality["assessment_id"],
                              execution_status="succeeded",result_status=quality["result_status"],
                              quality_revision=quality["revision"],preview_id=quality["preview_id"],
                              delivery_status=quality["delivery_status"])
                if "execution_review" in state["plan"]["graph"]["quality_contract"]:
                    result["pending_corrections"] = [
                        check for check in quality["checks"]
                        if check["status"] == "fail" and check.get("follow_up")
                    ]
        return result

    def invalidate(self, state, key, *, retry_iteration=False, iteration_id=None, branch_alias=None):
        state.pop("assessment_id",None)
        target = key
        deps = self.dependencies(state)
        require(key in deps, "找不到要修訂的節點")
        affected = {key}
        for child in state["plan"]["order"]:
            if affected.intersection(deps[child]):
                affected.add(child)
        require(
            not any(
                w["step"] in affected and w.get("claimed") for w in state["pending_tasks"].values()
            ),
            "對外操作結果待查核，不可直接回修",
        )
        for node in state["plan"]["graph"]["nodes"]:
            if node["id"] in affected and node.get("side_effect") == "external":
                require(
                    state["nodes"][node["id"]]["status"] not in {"running", "succeeded"},
                    "對外操作不可自動重送",
                )
        node = next(node for node in state["plan"]["graph"]["nodes"] if node["id"] == target)
        require(iteration_id is None or retry_iteration and node.get("execution"), "此節點不接受集合項目識別")
        require(branch_alias is None or retry_iteration and node.get("execution", {}).get("mode") == "branch",
                "此節點不接受集合分支名稱")
        require(not any(state["nodes"][name]["status"] == "running"
                        and state["nodes"][name].get("loop", {}).get("execution") for name in affected),
                "請先完成或取消在途集合工作")
        for node_id in sorted(affected):
            previous = state["nodes"][node_id]
            if retry_iteration and node_id == target and previous.get("loop"):
                if previous["loop"].get("execution"):
                    request_item_retry(previous, node["execution"], iteration_id, branch_alias)
                    continue
                require(previous.get("error") == "CHILD_FAILED", "請重新檢視迭代上限或已停止的工作")
                previous.update(status="ready", retry_child=True)
                continue
            require(
                not previous.get("loop", {}).get("external_claim"), "此迭代已有對外記錄，不能倒帶"
            )
            require(not previous.get("chain", {}).get("external_claim"), "此工具鏈已有對外記錄，不能倒帶")
            require(
                not previous.get("external_claim")
                or previous.get("error") == "EXTERNAL_NOT_EXECUTED",
                "已領取的外部操作須先有未執行的獨立證據才可回修",
            )
            state["nodes"][node_id] = {
                "instance_id": f"{self.id}/{node_id}",
                "status": "invalidated",
                "attempt": state["nodes"][node_id]["attempt"],
            }
        state["pending_tasks"] = {
            i: w for i, w in state["pending_tasks"].items() if w["step"] not in affected
        }
        return sorted(affected)

    def interact(self, operation, payload, *, workflow=None, simulation=False):
        result = self._interact(operation, payload, workflow=workflow, simulation=simulation)
        if operation in {"status", "cancel", "claim", "stream_delta", "preview_authorizations"}:
            return result
        return drive_collections(self, result)

    def _interact(self, operation, payload, *, workflow=None, simulation=False):
        if operation == "status":
            return self.view(read_json(self.path))
        if operation == "cancel":
            return self.request_cancel(payload)
        if operation == "preview_authorizations":
            require(not payload, "授權預覽只接受工作識別碼。")
            with self.runtime.lock("blueprint:" + self.id):
                state = read_json(self.path)
                if not simulation and not state.get("handoff") and not state.get("cancelled"):
                    self._refresh_codex_quotes(state)
                return self._authorization_preview(state)
        with self.runtime.lock("blueprint:" + self.id):
            state = read_json(self.path)
            require(not state.get("handoff"), "這個原工作已保存續做交接，請從已啟用的工作接續。")
            if state.get("lineage"):
                from .continuation import require_active_child

                require_active_child(self.runtime, state)
            require(workflow is None or workflow == state["plan"]["workflow"], "工作流識別不符")
            if operation in {"next", "authorize", "authorize_batch", "claim"} and not simulation:
                self._refresh_codex_quotes(state)
            if operation == "next":
                if any(w.get("claimed") for w in state.get("pending_tasks", {}).values()):
                    return self.view(state)
                return self.advance(state)
            state.setdefault("requests", {})
            state.setdefault("pending_tasks", {})
            request_id = payload.get("request_id") or digest([operation, payload])
            stamp = digest([operation, payload])
            if request_id in state["requests"]:
                require(state["requests"][request_id] == stamp, "請求識別碼已用於不同操作")
                return self.view(state)
            require(payload.get("revision") == digest(state), "工作版本已更新，請重讀待辦")
            require(not state.get("cancelled"), "工作已取消")
            pending = state["pending_tasks"].get(payload.get("task_id"), {})
            if self.stopped_on_error(state) and operation not in {"revise", "retry", "cancel"}:
                require(
                    pending.get("claimed") and operation in {"stream_delta", "complete", "reconcile"},
                    "工作已因檢核或執行錯誤停止，請先回修失敗步驟",
                )
            if operation == "claim" and pending and state.get("run_id") and not state.get("owner_session"):
                from .rebind import detect_rebind

                observed = resolve_graph(state["plan"]["graph"], self.runtime.workspace_root, admission=state["bindings"])
                if pending["step"] in detect_rebind(self, state, observed):
                    return self.view(state)
            if pending.get("child_id") and operation not in {"cancel", "revise", "retry"}:
                from .iterations import forward_reply

                return forward_reply(
                    self, state, pending, operation, payload, request_id, stamp, simulation
                )
            if operation == "authorize_batch":
                return self._authorize_batch(state, payload, request_id, stamp, simulation)
            if operation in {"revise", "retry"}:
                key = payload.get("step")
                if operation == "retry":
                    target = state["nodes"].get(key, {})
                    require(
                        target.get("status") == "failed"
                        or target.get("status") == "succeeded" and target.get("loop", {}).get("execution")
                        and payload.get("iteration_id") is not None,
                        "只能重試失敗的節點或具名集合錯項",
                    )
                require(bool(payload.get("reason")), "請提供回修理由")
                changed = self.invalidate(state, key, retry_iteration=operation == "retry",
                                          iteration_id=payload.get("iteration_id"), branch_alias=payload.get("branch_alias"))
            elif operation == "decline" and pending.get("kind") == "human":
                evidence = payload.get("evidence") or {}
                require(isinstance(evidence.get("user_text"), str) and evidence["user_text"].strip(),
                        "請轉交拒絕此人工檢核的實際回覆")
                state["requests"][request_id] = stamp
                del state["pending_tasks"][pending["id"]]
                state["nodes"][pending["step"]].update(status="failed", error="REVIEW_DECLINED")
                self.checkpoint(state, pending["step"], "declined")
                return self.advance(state)
            elif operation in {"authorize", "decline", "claim", "reconcile", "stream_delta"} or (
                operation == "complete"
                and state["pending_tasks"].get(payload.get("task_id"), {}).get("kind")
                in {"host", "external"}
            ):
                return self.external_action(
                    state, operation, payload, request_id, stamp, simulation
                )
            elif operation == "complete":
                task = state["pending_tasks"].get(payload.get("task_id"))
                require(task is not None, "待辦不存在或工作版本已變更")
                node = next(n for n in state["plan"]["graph"]["nodes"] if n["id"] == task["step"])
                evidence = payload.get("evidence") or {}
                require(
                    task["kind"] in {"human", "route_review", "iteration_review"}
                    and isinstance(evidence.get("user_text"), str)
                    and evidence["user_text"].strip(),
                    "請轉交桌面對話中對此待辦的實際回覆",
                )
                outputs = payload.get("outputs", {})
                if task["kind"] == "iteration_review":
                    require(
                        evidence.get("decision") == "accept_manual_result",
                        "請明確確認修正後的交付；達到上限不能自動通過",
                    )
                    if (
                        node["kind"] == "repeat_until"
                        and node["condition"]["source"] == node["body"]["outputs"]["value"]
                    ):
                        require(
                            "value" in outputs
                            and predicate_value(node["condition"], outputs["value"]),
                            "修正後的狀態仍未通過品質條件",
                        )
                if task["kind"] == "route_review":
                    selected = payload.get("route")
                    require(selected in node["routes"], "請指定已宣告的路徑")
                    state["nodes"][node["id"]].update(
                        selected_route=selected,
                        route_reason="user_reply",
                        condition_source=node["condition"]["source"],
                    )
                require(
                    isinstance(outputs, dict) and outputs.keys() == node["outputs"].keys(),
                    "回覆的輸出欄位不符",
                )
                for k, port in node["outputs"].items():
                    checked_value(outputs[k], port)
                state["requests"][request_id] = stamp
                del state["pending_tasks"][task["id"]]
                self.complete_node(
                    state, node, outputs, {"kind": "review", "user_text": evidence["user_text"],
                                           **({"host_review": evidence["host_review"]}
                                              if "host_review" in evidence else {})}
                )
                return self.advance(state)
            else:
                require(False, "不支援的 Graph 工作操作")
            state["requests"][request_id] = stamp
            self.checkpoint(state, payload.get("step"), operation, affected=changed)
            return self.advance(state)

    def _refresh_codex_quotes(self, state):
        from .pricing import current_codex_price, require_current_price

        tasks = [task for task in state.get("pending_tasks", {}).values() if task["kind"] in {"authorize_external", "external"}
                 and not task.get("claimed") and not task.get("child_id")
                 and task["scope"].get("host_transport") == "codex" and task["scope"].get("payment_required")]
        if not tasks:
            return
        nodes = {node["id"]: node for node in state["plan"]["graph"]["nodes"]}
        for task in tasks:
            key = task["step"]
            price = current_codex_price(self.runtime.workspace_root, state["bindings"][key])
            if price == task["scope"]["pricing"]:
                try:
                    require_current_price(task["scope"])
                except FlowError:
                    if task.get("authorization_hold"):
                        continue
                else:
                    continue
            del state["pending_tasks"][task["id"]]
            self.wait_for(state, nodes[key], "authorize_external", task["inputs"], codex_quote=price)

    def _authorization_preview(self, state):
        tasks = [task for task in state["pending_tasks"].values()
                 if task["kind"] == "authorize_external" and not task.get("child_id")
                 and not task.get("authorization_hold")]
        decisions = [{"task_id": task["id"], "scope_hash": task["scope_hash"], "payload_hash": task["payload_hash"]}
                     for task in tasks]
        revision = digest(state)
        maxima = {}
        for task in tasks:
            scope = task["scope"]
            pricing = scope.get("pricing")
            if not pricing:
                continue
            limit = pricing.get("maximum_charge_microunits")
            if limit is None and pricing["currency"] == "USD":
                limit = scope["resources"].get("cost_micro_usd")
            if type(limit) is int:
                bucket = (scope.get("source_id") or scope["destination"], pricing["currency"])
                maxima[bucket] = maxima.get(bucket, 0) + limit
        return {
            "session_id": self.id, "revision": revision, "status": graph_run_status(state),
            "scope_hash": digest([self.id, revision, decisions]),
            "tasks": [{**decision, "scope": task["scope"]} for decision, task in zip(decisions, tasks, strict=True)],
            "maximums": [{"source": source, "currency": currency, "charge_microunits": amount}
                         for (source, currency), amount in sorted(maxima.items())],
        }

    def _authorize_batch(self, state, payload, request_id, stamp, simulation):
        preview = self._authorization_preview(state)
        require(preview["tasks"] and payload.get("scope_hash") == preview["scope_hash"]
                and isinstance(payload.get("user_text"), str) and payload["user_text"].strip(),
                "請提供這一批資料、費用和目的地的實際對話核准。")
        from .pricing import require_current_price

        graph = state["plan"]["graph"]
        tasks = [state["pending_tasks"][row["task_id"]] for row in preview["tasks"]]
        for task in tasks:
            require_production_binding(graph, state["bindings"], node_id=task["step"])
            if not simulation:
                require_current_price(task["scope"])
        nodes = {node["id"]: node for node in graph["nodes"]}
        for task in tasks:
            key = task["step"]
            state["nodes"][key]["decision"] = {
                "origin": "desktop_conversation", "task_id": task["id"], "scope": task["scope"],
                "scope_hash": task["scope_hash"], "payload_hash": task["payload_hash"],
                "batch_scope_hash": preview["scope_hash"], "revision": payload["revision"],
                "user_text": payload["user_text"], "decision": "authorize", "timestamp_utc": datetime.now(UTC).isoformat(),
                **({"host_approval": payload["host_approval"]} if "host_approval" in payload else {}),
            }
            del state["pending_tasks"][task["id"]]
            self.wait_for(state, nodes[key], "external", task["inputs"], persist=False)
        state["requests"][request_id] = stamp
        self.checkpoint(state, None, "external_batch_authorized", scope_hash=preview["scope_hash"], count=len(tasks))
        return self.view(state)

    def root_authority(self, state, *, claim_deadlines=None):
        authority = state
        owners = set()
        while authority.get("owner_session"):
            child, parent = authority, authority["owner_session"]
            require(parent not in owners, "子工作的綁定鏈包含循環")
            owners.add(parent)
            authority = read_json(GraphSession(self.runtime, parent).path)
            require(
                digest(authority["plan"]) == authority["plan_hash"]
                and digest(authority["bindings"]) == authority["plan"]["bindings_hash"],
                "父工作的綁定或執行計畫已變更",
            )
            if key := child.get("owner_node"):
                binding = authority["bindings"].get(key, {})
                entry = authority["nodes"].get(key, {}).get("chain", {})
                require(
                    binding.get("provider") == "toolchain"
                    and binding["chain_plan"] == child["plan"]
                    and binding["chain_bindings"] == child["bindings"]
                    and entry.get("child_session") == child["session_id"],
                    "工具鏈子工作與父節點的已驗證計畫不同。",
                )
            elif claim_deadlines is not None:
                from .iterations import iteration_deadline

                key, deadline = iteration_deadline(authority, child["session_id"])
                require(authority["plan"]["children"][key] == child["plan"], "迭代子工作計畫不同")
                claim_deadlines.append(deadline)
        return authority

    def external_action(self, state, operation, payload, request_id, stamp, simulation):
        from .external import read_observation

        task = state["pending_tasks"].get(payload.get("task_id"))
        require(task is not None, "待辦不存在或已完成")
        key = task["step"]
        graph = state["plan"]["graph"]
        node = next(n for n in graph["nodes"] if n["id"] == key)
        record = state["nodes"][key]
        if operation in {"authorize", "decline"}:
            allowed_kind = task["kind"] == "authorize_external" or (
                operation == "decline"
                and task["kind"] in {"human", "route_review", "iteration_review"}
            )
            require(
                allowed_kind
                and isinstance(payload.get("user_text"), str)
                and payload["user_text"].strip(),
                "需要這項操作實際的對話回覆",
            )
            if "scope_hash" in task:
                require(
                    payload.get("scope_hash") == task["scope_hash"]
                    and payload.get("payload_hash") == task["payload_hash"],
                    "核准資料或範圍不符",
                )
            if operation == "authorize":
                require_production_binding(graph, state["bindings"], node_id=key)
                if not simulation:
                    from .pricing import require_current_price

                    require_current_price(task["scope"])
            record["decision"] = {
                "origin": "desktop_conversation",
                "task_id": task["id"],
                "scope": task.get("scope"),
                "scope_hash": task.get("scope_hash"),
                "payload_hash": task.get("payload_hash", task["inputs_hash"]),
                "revision": payload["revision"],
                "user_text": payload["user_text"],
                "decision": operation,
                "timestamp_utc": datetime.now(UTC).isoformat(),
                **({"host_approval": payload["host_approval"]} if "host_approval" in payload else {}),
            }
            del state["pending_tasks"][task["id"]]
            state["requests"][request_id] = stamp
            if operation == "decline":
                record.update(status="failed", error="REVIEW_DECLINED")
                self.checkpoint(state, key, "declined")
            else:
                self.wait_for(state, node, "external", task["inputs"])
            return self.view(state)
        require(task["kind"] in {"host", "external"}, "此待辦不接受工具回執")
        if operation == "claim":
            require(not (self.folder / "cancel-request.json").exists(), "工作已要求取消")
            if task.get("claimed"):
                return self.view(state)
            require_production_binding(graph, state["bindings"], node_id=key)
            if not simulation:
                from .pricing import current_codex_price, require_current_price
                from .runtime_environment import check_execution_capacity

                require_current_price(task["scope"])
                if task["scope"].get("host_transport") == "codex" and task["scope"].get("payment_required"):
                    price = current_codex_price(self.runtime.workspace_root, state["bindings"][key])
                    if price != task["scope"]["pricing"]:
                        self._refresh_codex_quotes(state)
                        return self.view(state)
                check_execution_capacity(
                    self.runtime.workspace_root, graph, key,
                    {name for name, record in state["nodes"].items() if record["status"] in {"waiting", "running"}},
                )
            from .model_budget import require_verified_budget

            try:
                require_verified_budget(state["bindings"][key], task["inputs"])
            except FlowError as exc:
                if exc.code not in {"MODEL_BUDGET_CONFLICT", "MODEL_BUDGET_UNVERIFIED"} or not state.get("run_id") or state.get("owner_session"):
                    raise
                from .rebind import detect_rebind

                del state["pending_tasks"][task["id"]]
                record.update(status="invalidated", error=exc.code)
                state["requests"][request_id] = stamp
                conflict = {"node": key, "code": exc.code, **exc.details}
                self.checkpoint(state, key, "model_budget_conflict", **conflict)
                detect_rebind(self, state, {
                    "fingerprint": state["plan"]["capability_fingerprint"], "bindings": state["bindings"],
                }, budget_conflict=conflict)
                return self.view(state)
            require(
                simulation
                or not (state.get("offline") and state["bindings"][key].get("network", True)),
                "離線工作不能領取網路工具操作",
            )
            deadlines = []
            authority = self.root_authority(state, claim_deadlines=deadlines)
            deadline = min(deadlines) if deadlines else None
            if deadline is not None and time() >= deadline:
                raise FlowError("PROCESS_TIMEOUT", "迭代期限已到，停止新派送", scope=self.id, node=key)
            live = resolve_graph(
                authority["plan"]["graph"], self.runtime.workspace_root,
                admission=authority["bindings"],
            )
            require(
                live["fingerprint"] == authority["plan"]["capability_fingerprint"]
                or authority is state and state.get("rebind", {}).get("status") == "needed"
                and key not in state["rebind"]["affected"] and live["bindings"].get(key) == state["bindings"][key],
                "工具或權限已變更",
            )
            require(
                task["kind"] != "external"
                or record.get("decision", {}).get("scope_hash") == task["scope_hash"],
                "缺少本次操作核准",
            )
            skill_hash = task["scope"].get("skill_documents_hash")
            skill_documents = task.get("skill_documents") if skill_hash else None
            if skill_hash:
                require(digest(skill_documents) == skill_hash, "宿主模型的 Skill 內容與派送範圍不符")
            budget, limits, reserved = None, None, None
            if not simulation:
                from ..efficiency.host_budget import prepare_host_claim

                budget, limits, reserved = prepare_host_claim(self.runtime, authority.get("run_id"), task)
                if budget is not None:
                    require(reserved != "released", "此額度已釋出，須重新確認是否重試")
                    task["dispatch_budget"] = True
            task["claimed"] = True
            if task["kind"] == "external":
                record["external_claim"] = task["idempotency_key"]
            state["requests"][request_id] = stamp
            self.checkpoint(state, key, "claimed", idempotency_key=task["idempotency_key"])
            if budget is not None and (reserved != "reserved" or
                                       not budget.begin_send(task["idempotency_key"], limits=limits)):
                return self.view(state)
            arguments = task["inputs"]
            resources = task["scope"].get("resources") or {}
            if "model_call_batch" in resources:
                arguments = {**arguments, "model_budget": {
                    "scope_hash": task["scope_hash"], "idempotency_key": task["idempotency_key"],
                    "max_calls": resources["model_calls"],
                }}
            return {
                **self.view(state),
                "dispatch": {
                    "tool": task["scope"]["tool"],
                    **{
                        key: task["scope"][key]
                        for key in ("source_id", "provider_tool", "model_profile")
                        if key in task["scope"]
                    },
                    "arguments": arguments,
                    **({"instructions": task["instructions"]} if "instructions" in task else {}),
                    **({"skill_documents": skill_documents} if skill_hash else {}),
                    **(
                        {"parameters": task["scope"]["parameters"]}
                        if "parameters" in task["scope"]
                        else {}
                    ),
                    "idempotency_key": task["idempotency_key"],
                    "scope_hash": task["scope_hash"],
                    **({"deadline_epoch": deadline} if deadline is not None else {}),
                },
            }
        require(task.get("claimed"), "尚未領取此操作")
        if operation == "stream_delta":
            seq = task.get("delta_count", 0)
            text = payload.get("text")
            require(
                (task["scope"].get("resources") or {}).get("model_calls", 0) > 0
                and type(payload.get("sequence")) is int
                and payload["sequence"] == seq
                and isinstance(text, str)
                and 0 < len(text) <= 65536,
                "串流模型、序號或文字無效",
            )
            task["stream_hash"] = digest([task.get("stream_hash"), seq, text])
            task["delta_count"] = seq + 1
            state["requests"][request_id] = stamp
            self.checkpoint(
                state, key, "model_delta", sequence=seq, stream_hash=task["stream_hash"]
            )
            return {**self.view(state), "event": {"type": "delta", "sequence": seq, "text": text}}
        receipt = read_observation(
            self.runtime.workspace_root, task["idempotency_key"], task["scope_hash"]
        )
        if task.get("dispatch_budget") and not simulation:
            from ..efficiency.host_budget import reconcile_host_claim

            outcome = reconcile_host_claim(self.runtime, task, receipt)
            if receipt is None and outcome == "not_executed":
                record.update(status="failed", error="EXTERNAL_NOT_EXECUTED")
                del state["pending_tasks"][task["id"]]
                state["requests"][request_id] = stamp
                self.checkpoint(state, key, "reconciled", outcome=outcome)
                return self.advance(state)
        if receipt is None:
            return self.view(state)
        if not simulation and collection_enabled():
            from ..efficiency.children import retain_host_receipt

            retain_host_receipt(state, self.id, task, record["attempt"], receipt)
        resource = task["scope"].get("resources") or {}
        batched = "model_call_batch" in resource
        if batched:
            from .model_budget import usage_evidence

            measurement = receipt.get("measurement") or {}
            usage = receipt.get("usage") or {}
            require(
                usage_evidence(resource, measurement)
                and usage.get("model_calls") == measurement["model_calls"]
                and usage.get("cost_micro_usd") == 0,
                "缺少分批工具的獨立用量觀測，暫不接受回執",
            )
            record["usage"] = usage
            record["measurement"] = measurement
            if (usage["model_calls"] > resource["model_calls"]
                    or receipt["outcome"] == "succeeded" and (
                        usage["model_calls"] != resource["model_calls"] or any(
                            row["outcome"] != "succeeded" for row in measurement["batches"]
                        )
                    )):
                record.update(status="failed", error="MODEL_BUDGET_CONFLICT", receipt=receipt["provider_receipt"])
                del state["pending_tasks"][task["id"]]
                state["requests"][request_id] = stamp
                conflict = {
                    "node": key, "code": "MODEL_BUDGET_CONFLICT",
                    "tool": task["scope"]["tool"], "version": task["scope"]["version"],
                    "input_hash": task["inputs_hash"], "declared_model_calls": resource["model_calls"],
                    "observed_model_calls": usage["model_calls"],
                }
                self.checkpoint(state, key, "resource_overrun", **conflict)
                if state.get("run_id") and not state.get("owner_session"):
                    from .rebind import detect_rebind

                    record["status"] = "invalidated"
                    detect_rebind(self, state, {
                        "fingerprint": state["plan"]["capability_fingerprint"], "bindings": state["bindings"],
                    }, budget_conflict=conflict)
                return self.view(state)
        if task["scope"].get("pricing") and receipt["outcome"] != "not_executed" and not simulation:
            from .pricing import quote_settled

            usage = receipt.get("usage") or {}
            within_limit = quote_settled(task["scope"], usage)
            record["usage"] = usage
            if not within_limit:
                record.update(status="failed", error="RESOURCE_LIMIT", receipt=receipt["provider_receipt"])
                del state["pending_tasks"][task["id"]]
                state["requests"][request_id] = stamp
                self.checkpoint(state, key, "resource_overrun", usage=usage)
                return self.view(state)
        if receipt["outcome"] == "succeeded":
            outputs = receipt["outputs"]
            if resource.get("model_calls", 0) > 0 and (not batched or task.get("delta_count") or receipt.get("stream")):
                require(
                    task.get("delta_count", 0) > 0
                    and receipt.get("stream")
                    == {
                        "completed": True,
                        "count": task["delta_count"],
                        "hash": task["stream_hash"],
                    },
                    "模型串流尚未完整，暫不接受產物",
                )
            if resource.get("model_calls", 0) > 0 or resource.get("cost_micro_usd", 0) > 0:
                usage = receipt.get("usage") or {}
                require(
                    all(
                        type(usage.get(f)) is int and usage[f] >= 0 and type(resource.get(f)) is int
                        for f in ("model_calls", "cost_micro_usd")
                    ),
                    "用量缺失或超過已授權上限",
                )
                record["usage"] = usage
                if any(usage[f] > resource[f] for f in ("model_calls", "cost_micro_usd")):
                    record.update(
                        status="failed", error="RESOURCE_LIMIT", receipt=receipt["provider_receipt"]
                    )
                    del state["pending_tasks"][task["id"]]
                    state["requests"][request_id] = stamp
                    self.checkpoint(state, key, "resource_overrun", usage=usage)
                    return self.view(state)
            state["requests"][request_id] = stamp
            del state["pending_tasks"][task["id"]]
            self.complete_node(
                state,
                node,
                outputs,
                {"kind": "host_receipt", "receipt": receipt["provider_receipt"],
                 "observation_key": task["idempotency_key"], "scope_hash": task["scope_hash"],
                 "simulation": simulation},
            )
        else:
            del state["pending_tasks"][task["id"]]
            if "usage" in receipt:
                record["usage"] = receipt["usage"]
            record.update(
                status="failed",
                error="EXTERNAL_" + receipt["outcome"].upper(),
                receipt=receipt["provider_receipt"],
            )
            state["requests"][request_id] = stamp
            self.checkpoint(state, key, "reconciled", outcome=receipt["outcome"])
        return self.advance(state)
