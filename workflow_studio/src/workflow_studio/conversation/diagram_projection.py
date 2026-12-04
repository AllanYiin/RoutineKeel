"""Project validated graph semantics before serializing a Studio diagram."""

import json
import re
from collections import defaultdict
from functools import cache

from routinekeel_contracts.base_steps import BOUNDARIES, TASKS
from routinekeel_contracts.execution_review import step_paths
from routinekeel_contracts.graph_validator import validate_structure
from routinekeel_contracts.references import parse_reference

from ..contracts import StudioError
from ..imports.n8n_graph import imported_node
from .interviews import digest

PROJECTION_VERSION = 2
ITERATION_KINDS = {"foreach", "repeat_until"}
ROUTE_LABELS = {"true": "成立", "false": "不成立", "default": "不成立（預設）", "error": "無法判定"}
SHAPES = {"task": ('["', '"]'), "decision": ('{"', '"}'), "terminal": ('(["', '"])')}
STEP_LABELS = {
    "task": "任務步驟",
    "human_review": "人工校閱",
    "switch": "分支判斷",
    "join": "彙整結果",
    "foreach": "逐項處理",
    "repeat_until": "重複檢查",
}


def _safe_label(value):
    # Use entities rather than allowing user content to become Mermaid syntax.
    value = " ".join(value.split())
    return re.sub(r'[#;"<>&`|\\{}\[\]]', lambda match: f"#{ord(match[0])};", value)


def normalize_diagram_labels(model, labels, *, inherited=False):
    if labels is None:
        return {}
    if not isinstance(labels, dict) or labels.keys() - {"steps", "ports"}:
        raise StudioError("INPUT_INVALID", "diagram_labels 須以 steps、ports 提供顯示名稱。")
    steps = dict(step_paths(model))
    ports = set(model.inputs) | set(model.outputs)
    for node in steps.values():
        ports.update(node.outputs)
        ports.update(name.rsplit("/", 1)[-1] for name, _ in _source_ports(node))
        if node.kind in ITERATION_KINDS:
            ports.update(node.body.inputs)
        if node.kind in {"switch", "repeat_until"} and node.condition.field:
            ports.add(node.condition.field)
    known_keys = {"steps": steps.keys(), "ports": ports}
    normalized = {}
    for group, entries in labels.items():
        if not isinstance(entries, dict) or any(
            not isinstance(key, str)
            or not isinstance(value, str)
            or not value.strip()
            or len(value) > 120
            for key, value in entries.items()
        ):
            raise StudioError("INPUT_INVALID", "流程圖顯示名稱須為 1 至 120 字的文字。")
        if not inherited and entries.keys() - known_keys[group]:
            raise StudioError(
                "INPUT_INVALID", "流程圖顯示名稱對應到不存在的步驟、資料埠或判斷欄位。"
            )
        current = {
            key: " ".join(value.split())
            for key, value in entries.items()
            if key in known_keys[group]
        }
        if current:
            normalized[group] = current
    return normalized


class _Projection:
    def __init__(self, model, final, previous):
        self.workflow_id = model.workflow.id
        self.final = final
        self.previous = previous or {}
        self.nodes = {}
        self.edges = {}
        self.subflows = []
        self.implementation_nodes = set()

    def endpoint(self, path, role="step"):
        return "n_" + digest({"workflow": self.workflow_id, "path": path, "role": role})[:16]

    def node(self, path, label, *, role="step", owner="workflow", shape="task", source_ref=None):
        identifier = self.endpoint(path, role)
        row = {
            "id": identifier,
            "node_path": path,
            "role": role,
            "owner": owner,
            "shape": shape,
            "label": label,
            "source_ref": source_ref or path,
        }
        if self.nodes.setdefault(identifier, row) != row:
            raise StudioError("BLUEPRINT_BLOCKED", "流程圖節點識別碰撞。")
        return identifier

    def edge(self, start, end, kind, *, label="", condition_ref=None, from_port=None, to_port=None):
        row = {
            "from": start,
            "to": end,
            "kind": kind,
            "condition_ref": condition_ref,
            "from_port": from_port,
            "to_port": to_port,
        }
        identifier = "e_" + digest(row)[:16]
        row.update(id=identifier, label=label)
        if self.edges.setdefault(identifier, row) != row:
            raise StudioError("BLUEPRINT_BLOCKED", "流程圖連線識別碰撞。")

    def finish(self, model):
        if self.implementation_nodes:
            self._collapse_implementation()
        if any(
            edge["from"] not in self.nodes or edge["to"] not in self.nodes
            for edge in self.edges.values()
        ):
            raise StudioError("BLUEPRINT_BLOCKED", "流程圖有未宣告的連線端點。")
        payload = {
            "graph_sha256": digest(model.model_dump(mode="json", exclude_none=True)),
            "projection_version": PROJECTION_VERSION,
            "view": "final" if self.final else "draft",
            "nodes": self.continue_order("nodes", self.nodes),
            "edges": self.continue_order("edges", self.edges),
            "subflows": self.continue_order("subflows", {row["id"]: row for row in self.subflows}),
        }
        return {**payload, "projection_sha256": digest(payload)}

    def continue_order(self, kind, rows):
        retained = [row["id"] for row in self.previous.get(kind, []) if row["id"] in rows]
        added = sorted(rows.keys() - set(retained))
        return [rows[identifier] for identifier in retained + added]

    def _collapse_implementation(self):
        outgoing = defaultdict(list)
        for edge in self.edges.values():
            outgoing[edge["from"]].append(edge)
        hidden = self.implementation_nodes & outgoing.keys()

        @cache
        def visible_exits(start):
            pending = [start]
            visited, exits = set(), set()
            while pending:
                node = pending.pop()
                if node not in hidden:
                    exits.add(node)
                elif node not in visited:
                    visited.add(node)
                    pending.extend(edge["to"] for edge in outgoing[node])
            return exits

        original = self.edges
        self.edges = {}
        branch_routes = {
            (edge["from"], edge["to"]) for edge in original.values() if edge["kind"] == "branch"
        }
        for identifier, edge in original.items():
            if edge["from"] in hidden:
                continue
            if edge["to"] not in hidden:
                self.edges[identifier] = edge
                continue
            branch = edge["kind"] == "branch"
            if not branch and (edge["from"], edge["to"]) in branch_routes:
                continue
            for target in visible_exits(edge["to"]):
                self.edge(
                    edge["from"],
                    target,
                    "branch" if branch else "control",
                    label=edge["label"] if branch else "",
                    condition_ref=edge["condition_ref"] if branch else None,
                )
        for identifier in hidden:
            del self.nodes[identifier]
        for subflow in self.subflows:
            subflow["entry"] = sorted(
                {target for entry in subflow["entry"] for target in visible_exits(entry)}
            )


def _source_ports(node):
    sources = [(name, value.source) for name, value in node.inputs.items()]
    if node.kind == "switch":
        sources.append(("condition", node.condition.source))
    elif node.kind == "foreach":
        sources.append(("items", node.items))
    elif node.kind == "repeat_until":
        sources.append(("initial", node.initial.source))
    elif node.kind == "join":
        sources.extend(
            (f"{route}/{name}", ref)
            for route, ports in node.branches.items()
            for name, ref in ports.items()
        )
        sources.extend((f"fallback/{name}", ref) for name, ref in node.fallbacks.items())
    return sorted(sources)


def project_diagram(model, *, final, diagram_labels=None, previous=None):
    view = _Projection(model, final, previous)
    diagram_labels = diagram_labels or {}
    step_labels = diagram_labels.get("steps", {})
    port_labels = diagram_labels.get("ports", {})
    prior_labels = {
        row["node_path"]: row["label"].partition(" · ")[0]
        for row in view.previous.get("nodes", [])
        if row["role"] == "step"
    }
    default_name = re.compile(rf"(?:{'|'.join(STEP_LABELS.values())}) ([1-9][0-9]{{0,8}})")
    next_number = 1 + max(
        (
            int(match[1])
            for label in prior_labels.values()
            if (match := default_name.fullmatch(label))
        ),
        default=0,
    )
    names = {}
    for path, node in sorted(step_paths(model)):
        base = TASKS.get(getattr(node, "capability", None))
        label = step_labels.get(path) or (base[0] if base else None)
        if not label:
            prefix = STEP_LABELS[node.kind] + " "
            prior = prior_labels.get(path, "")
            if prior.startswith(prefix) and default_name.fullmatch(prior):
                label = prior
            else:
                label = f"{prefix}{next_number}"
                next_number += 1
        names[path] = label
    policy = model.quality_contract.get("execution_review", {})
    checks = policy.get("critical_steps", {}) if final else {}
    strict = policy.get("mode") == "stop_on_error"

    def source_label(source, prefix):
        ref = parse_reference(source)
        if ref.scheme == "artifact":
            if ref.port in port_labels:
                return port_labels[ref.port]
            name = names[prefix + ref.owner]
            return f"{name}的輸出資料"
        return port_labels.get(ref.owner, "輸入資料")

    def predicate_label(condition, prefix, *, redacted=False):
        source = source_label(condition.source, prefix)
        if condition.field:
            source += "的" + port_labels.get(condition.field, "判斷欄位")
        comparison = {"equals": "等於", "less_than": "小於", "greater_than": "大於"}[condition.op]
        if redacted:
            value = "本機來源判斷值"
        elif isinstance(condition.value, bool):
            value = "是" if condition.value else "否"
        else:
            value = json.dumps(condition.value, ensure_ascii=False)
        return f"{source} {comparison} {value}"

    def data_edge(start, end, from_port, to_port):
        source = port_labels.get(from_port)
        target = port_labels.get(to_port.rsplit("/", 1)[-1])
        label = (
            f"{source or '來源資料'} → {target or '接收資料'}" if source or target else "傳遞資料"
        )
        view.edge(start, end, "data", label=label, from_port=from_port, to_port=to_port)

    def shared(role, label, shape="task"):
        return view.node(
            "@keel", "底座 · " + label, role=role, owner="base", shape=shape, source_ref=role
        )

    root_input = view.node("@workflow", "任務輸入", role="input", shape="terminal")
    root_output = view.node("@workflow", "任務輸出", role="output", shape="terminal")
    if final:
        input_check = shared("base.input.check", BOUNDARIES["base.input.check"][0], "terminal")
        documa = shared("base.document.index", BOUNDARIES["base.document.index"][0])
        output_check = shared("base.output.check", BOUNDARIES["base.output.check"][0])
        delivery = shared(
            "base.delivery.prepare", BOUNDARIES["base.delivery.prepare"][0], "terminal"
        )
        preview = shared("preview", "保留可用預覽與評估", "terminal")
        view.edge(
            input_check, documa, "branch", label="含文件", condition_ref="base.input.has_documents"
        )
        view.edge(
            input_check,
            root_input,
            "branch",
            label="無文件",
            condition_ref="base.input.no_documents",
        )
        view.edge(documa, root_input, "control")
        view.edge(root_output, output_check, "control")
        view.edge(
            output_check,
            delivery,
            "branch",
            label="符合交付條件",
            condition_ref="base.output.passed",
        )
        view.edge(
            output_check,
            preview,
            "error",
            label="交付未通過",
            condition_ref="base.output.not_passed",
        )

    def render(graph, prefix="", *, enter="", iteration_end=None):
        dependencies = {}
        validate_structure(graph, max_nodes=401, dependencies=dependencies, extended=True)
        completed = {
            node.id: view.endpoint(
                prefix + node.id, "exit" if node.kind in ITERATION_KINDS else "step"
            )
            for node in graph.nodes
        }
        routes = {
            (node.id, target): route
            for node in graph.nodes
            if node.kind == "switch"
            for route, targets in node.routes.items()
            for target in targets
        }
        entry_nodes = sorted(
            view.endpoint(prefix + node.id) for node in graph.nodes if not dependencies[node.id]
        )
        if iteration_end is not None:
            view.subflows.append(
                {"id": view.endpoint(prefix[:-1]), "entry": entry_nodes, "exits": [iteration_end]}
            )
        for node in graph.nodes:
            path = prefix + node.id
            review = checks.get(path, {})
            base = getattr(node, "capability", None) in TASKS
            owner = "base" if final and base else "workflow"
            label = names[path]
            if final and base:
                label = "底座 · " + label
            if node.kind == "human_review":
                label += " · 人工等待"
            if review.get("machine"):
                label += " · 機器檢核"
            if review.get("human"):
                label += " · 須人工校閱"
            shape = "decision" if node.kind == "switch" or node.kind in ITERATION_KINDS else "task"
            if node.kind == "switch":
                predicate = predicate_label(
                    node.condition, prefix, redacted=imported_node(node.id, model.provenance)
                )
                label += f" · {predicate}？"
            elif node.kind == "foreach":
                label += (
                    f" · {source_label(node.items, prefix)}還有下一項？最多 {node.max_items} 項"
                )
            elif node.kind == "repeat_until":
                label += f" · 可進入下一輪？最多 {node.max_iterations} 輪"
            elif node.kind == "join":
                joins = {
                    "all_success": "全成功",
                    "all_done": "皆已結束",
                    "selected_branch": "僅合併選中分支",
                }
                label += f" · {joins[node.policy]}"
            step = view.node(path, label, owner=owner, shape=shape)
            if not final and base and path not in step_labels:
                view.implementation_nodes.add(step)
            if node.kind == "switch" and (strict or node.on_error != "route"):
                action = (
                    "等待人工判斷"
                    if node.on_error == "review_required" and not strict
                    else "停止此路徑"
                )
                error = view.node(path, action, role="invalid_condition", shape="terminal")
                view.edge(step, error, "error", label="無法判定", condition_ref=f"{path}:error")
            if review.get("human") or any(
                not rule.get("tolerate") for rule in review.get("machine", [])
            ):
                view.edge(
                    completed[node.id],
                    shared("check_failed", "停止並保存檢核證據", "terminal"),
                    "error",
                    label="檢核未通過",
                )
            if any(rule.get("tolerate") for rule in review.get("machine", [])):
                view.edge(
                    completed[node.id],
                    shared("correction", "保存待修與校閱事項"),
                    "event",
                    label="容許偏差",
                )

            connected = set()
            for name, source in _source_ports(node):
                reference = parse_reference(source)
                if reference.scheme == "artifact":
                    parent = reference.owner
                    if strict and routes.get((parent, node.id)) == "error":
                        continue
                    data_edge(completed[parent], step, reference.port, name)
                    connected.add(parent)
                elif reference.scheme == "input":
                    origin = view.endpoint(prefix[:-1]) if prefix else root_input
                    data_edge(origin, step, reference.owner, name)
            for parent in sorted(dependencies[node.id]):
                route = routes.get((parent, node.id))
                if strict and route == "error":
                    continue
                if route:
                    view.edge(
                        completed[parent],
                        step,
                        "branch",
                        label=ROUTE_LABELS[route],
                        condition_ref=f"{prefix}{parent}:{route}",
                    )
                elif parent not in connected:
                    view.edge(completed[parent], step, "control")
            if not dependencies[node.id]:
                if prefix:
                    view.edge(
                        view.endpoint(prefix[:-1]),
                        step,
                        "branch",
                        label=enter,
                        condition_ref=f"{prefix[:-1]}:iterate",
                    )
                else:
                    view.edge(root_input, step, "control")
            if node.kind in ITERATION_KINDS:
                loop(node, path, step)

        if iteration_end is not None:
            has_successor = {parent for parents in dependencies.values() for parent in parents}
            for node in graph.nodes:
                if node.id not in has_successor:
                    view.edge(completed[node.id], iteration_end, "control")
        else:
            for name, value in sorted(graph.outputs.items()):
                reference = parse_reference(value)
                origin = (
                    completed[reference.owner] if reference.scheme == "artifact" else root_input
                )
                from_port = reference.port if reference.scheme == "artifact" else reference.owner
                data_edge(origin, root_output, from_port, name)

    def loop(node, path, step):
        each = node.kind == "foreach"
        strategy = node.on_item_failure if each else node.on_limit
        collect_errors = strategy == "collect_errors" and not strict
        stop = "等待人工審核" if strategy == "review_required" and not strict else "停止此路徑"
        limits = f"{node.limits.timeout_seconds} 秒或資源上限"
        if not each and node.progress:
            limits += f"或連續 {node.progress.max_no_new_rounds} 輪無新進展"
        limit = view.node(path, f"{limits} · {stop}", role="limit", shape="terminal")
        view.edge(
            step,
            limit,
            "error",
            label="超限或不可收集的失敗" if collect_errors else "超限或子流程失敗",
            condition_ref=f"{path}:limit",
        )
        if each:
            summary = "彙整結果與可收集的失敗項目" if collect_errors else "彙整每項結果"
            finished = view.node(path, summary, role="exit")
            end_round = view.node(path, "本項子流程結束", role="round_end")
            view.edge(
                step, finished, "branch", label="項目處理完畢", condition_ref=f"{path}:exhausted"
            )
            view.edge(end_round, step, "back")
        else:
            finished = view.node(path, "輸出已達標的值", role="exit")
            end_round = view.node(
                path,
                predicate_label(node.condition, path + "/") + "？",
                role="round_end",
                shape="decision",
            )
            view.edge(
                end_round, finished, "branch", label="已達標", condition_ref=f"{path}:satisfied"
            )
            view.edge(end_round, step, "back", label="未達標", condition_ref=f"{path}:unsatisfied")
            if node.condition.source == node.body.outputs.get("value"):
                view.edge(
                    step,
                    finished,
                    "branch",
                    label="初始值已達標",
                    condition_ref=f"{path}:initial_satisfied",
                )
        render(
            node.body, path + "/", enter="有下一項" if each else "執行本輪", iteration_end=end_round
        )

    render(model)
    return view.finish(model)


def render_mermaid(projection):
    lines = [
        "flowchart TD",
        "  accTitle: 工作流流程圖",
        "  accDescr: 使用具名分支及退出條件呈現當版工作流。",
        "  classDef workflowStep fill:#dbeafe,stroke:#1d4ed8,stroke-width:2px,color:#102a52",
    ]
    if projection["view"] == "final":
        lines.append(
            "  classDef baseStep fill:#fef3c7,stroke:#92400e,stroke-width:2px,stroke-dasharray:5 3,color:#492b00"
        )
    for node in projection["nodes"]:
        left, right = SHAPES[node["shape"]]
        style = "baseStep" if node["owner"] == "base" else "workflowStep"
        lines.append(f"  {node['id']}{left}{_safe_label(node['label'])}{right}:::{style}")
    for edge in projection["edges"]:
        label = edge["label"]
        if edge["kind"] == "data" and not label:
            label = f"{edge['from_port']} → {edge['to_port']}"
        arrow = "-.->" if edge["kind"] == "event" else "-->"
        if label:
            arrow += f'|"{_safe_label(label)}"|'
        lines.append(f"  {edge['from']} {arrow} {edge['to']}")
    return "\n".join(lines)
