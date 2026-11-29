"""Read selected routes, observed ports, and candidates for dependency review."""

from collections import defaultdict

from routinekeel_contracts.references import parse_reference

from ..runtime import digest


def _input_sources(node, records):
    sources = {name: port["source"] for name, port in node.get("inputs", {}).items()}
    if node["kind"] != "join":
        return sources
    if node["policy"] == "selected_branch":
        selected = records.get(node["switch"], {}).get("selected_route")
        return node["branches"].get(selected, {})
    if node["policy"] == "all_done":
        for name, fallback in node.get("fallbacks", {}).items():
            ref = parse_reference(sources[name])
            if ref.scheme == "artifact" and records.get(ref.owner, {}).get("status") != "succeeded":
                sources[name] = fallback
    return sources


def observed_consumers(plan, definitions, records):
    graph = plan.get("graph") or {}
    references = list(graph.get("outputs", {}).values())
    for item in graph.get("provenance", {}).get("pattern_compositions", []):
        references.extend(item.get("quality_outputs", {}).values())
    for key, node in definitions.items():
        if records.get(key, {}).get("status") != "succeeded":
            continue
        references.extend(_input_sources(node, records).values())
        references.extend(ref for ref in node.get("evidence", ()) if ref.startswith("artifact://"))
        kind = node["kind"]
        if kind == "switch":
            references.append(node["condition"]["source"])
        elif kind == "foreach":
            references.append(node["items"])
        elif kind == "repeat_until":
            references.append(node["initial"]["source"])
        elif kind == "join" and node["policy"] == "selected_branch" and not _input_sources(node, records):
            references.extend(value for branch in node["branches"].values() for value in branch.values())
    consumed = defaultdict(set)
    for source in references:
        ref = parse_reference(source)
        if ref.scheme == "artifact":
            consumed[ref.owner].add(ref.port)
    return consumed


def route_audit(state):
    running, skipped, succeeded = {}, set(), {}
    for event in state.get("audit") or ():
        key, status = event.get("node_id"), event.get("event")
        if status == "running":
            running[key] = event.get("sequence")
        elif status == "skipped" and event.get("reason") == "unselected_path":
            skipped.add(key)
        elif status == "succeeded":
            succeeded[key, event.get("attempt")] = event.get("sequence")
    return running, skipped, succeeded


def _route_evidence(state, node, record, completion, audit):
    if (record.get("status") != "succeeded" or completion.get("kind") != "route"
            or completion.get("selected") != record.get("selected_route")):
        return None
    selected = record["selected_route"]
    if selected not in node["routes"]:
        return None
    running, skipped, succeeded = audit
    boundary = succeeded.get((node["id"], record.get("attempt")))
    if type(boundary) is not int:
        return None
    targets = {key for branch, group in node["routes"].items() if branch != selected for key in group}
    records = state["nodes"]
    return {"selected": selected,
            "skipped_targets": sorted(key for key in targets if key in skipped and records[key]["status"] == "skipped"),
            "executed_after_selection": sorted(key for key in targets if type(running.get(key)) is int and running[key] > boundary)}


def _independent_links(node, state, definitions, bindings):
    # Only inspect simple pure tasks in branch-free sessions. Order can still be intentional.
    def plain_task(item, binding):
        return (item and item["kind"] == "task" and not item.get("preconditions") and not item.get("postconditions")
                and item.get("side_effect") == "none" and not item.get("permissions")
                and binding.get("provider") == "builtin" and binding.get("network") is False
                and binding.get("tool") in {"text.copy", "text.upper", "json.identity"})

    dependencies = state["plan"].get("dependencies")
    if not isinstance(dependencies, dict) or not node.get("depends_on") or not plain_task(node, bindings.get(node["id"], {})):
        return []
    if any(item["kind"] == "switch" for item in definitions.values()):
        return []
    references = {parse_reference(port["source"]).owner for port in node.get("inputs", {}).values()
                  if port["source"].startswith("artifact://")}
    candidates = []
    for parent in node["depends_on"]:
        if parent in references or not plain_task(definitions.get(parent), bindings.get(parent, {})):
            continue
        queue, seen = list(set(dependencies[node["id"]]) - {parent}), set()
        while queue and parent not in seen:
            key = queue.pop()
            if key not in seen:
                seen.add(key)
                queue.extend(dependencies.get(key, ()))
        if parent not in seen and state["nodes"][parent].get("status") == "succeeded":
            candidates.append(parent)
    return candidates


def _join_cardinality(node, record, records, state, completion):
    if completion.get("kind") != "join" or record.get("status") != "succeeded":
        return None
    sources = _input_sources(node, records)
    outputs = record.get("outputs")
    if not isinstance(outputs, dict) or digest(outputs) != record.get("outputs_hash") or sources.keys() != outputs.keys():
        return None
    values = {}
    for name, source in sources.items():
        ref = parse_reference(source)
        if ref.scheme == "input":
            values[name] = state["inputs"][ref.owner]
        else:
            parent = records[ref.owner]
            if parent.get("status") != "succeeded" or digest(parent.get("outputs")) != parent.get("outputs_hash"):
                return None
            values[name] = parent["outputs"][ref.port]
    if digest([values, None]) != record.get("inputs_hash"):
        return None
    ports = [{"port": name, "source_items": len(values[name]), "output_items": len(output)}
             for name, output in outputs.items() if isinstance(values[name], list) and isinstance(output, list)]
    return {"policy": node["policy"], "array_ports": ports} if ports else None


def _foreach_cardinality(node, record):
    loop = record.get("loop") or {}
    completed, entries = loop.get("index"), loop.get("items")
    outputs = record.get("outputs") or {}
    if (record.get("status") != "succeeded" or not isinstance(entries, list) or type(completed) is not int
            or len(entries) != completed or not isinstance(outputs.get("results"), list)
            or digest(outputs) != record.get("outputs_hash")):
        return None
    return {"completed_items": completed, "output_items": len(outputs["results"]), "declared_limit": node["max_items"]}


def route_observation(state, node, record, completion, definitions, bindings, consumed, audit):
    kind = node.get("kind")
    evidence = {}
    if kind == "switch" and (route := _route_evidence(state, node, record, completion, audit)):
        evidence["route_selection"] = route
    if kind == "join" and (join := _join_cardinality(node, record, state["nodes"], state, completion)):
        evidence["join_cardinality"] = join
    if kind == "foreach" and (fanout := _foreach_cardinality(node, record)):
        evidence["foreach_cardinality"] = fanout
    if kind == "task" and record.get("status") == "succeeded":
        if links := _independent_links(node, state, definitions, bindings):
            evidence["order_only_candidates"] = links
        usage = record.get("usage") or {}
        if consumed is not None and not record.get("output_checks") and any(
            type(usage.get(field)) is int and usage[field] > 0 for field in ("model_calls", "cost_micro_usd")
        ):
            unused = set(record.get("outputs", {})) - consumed.get(node["id"], set())
            if unused:
                evidence["unused_costed_ports"] = sorted(unused)
    return evidence


def route_findings(report):
    graph = report.get("graph") or {}
    groups = {name: [{"node_path": row["node_path"], "evidence": row[name]} for row in graph.get("nodes", ()) if row.get(name)]
              for name in ("route_selection", "join_cardinality", "foreach_cardinality",
                           "order_only_candidates", "unused_costed_ports")}
    routes, joins = groups["route_selection"], groups["join_cardinality"]
    waste = any(row["evidence"]["executed_after_selection"] for row in routes) or groups["unused_costed_ports"]
    skipped = any(row["evidence"]["skipped_targets"] for row in routes)
    fanout = any(port["output_items"] > port["source_items"] for row in joins for port in row["evidence"]["array_ports"])
    loops = groups["foreach_cardinality"]
    overrun = any(row["evidence"]["output_items"] > row["evidence"]["completed_items"] for row in loops)
    return [
        {"rule_id": "GRAPH-05", "rule_version": 1, "scope": "observed_graph_routes_and_consumers",
         "verdict": "warning" if waste else "pass" if skipped else "needs_evidence",
         "evidence": {"route_selections": routes, "unused_costed_ports": groups["unused_costed_ports"]}},
        {"rule_id": "GRAPH-06", "rule_version": 1, "scope": "pure_task_ordering_candidates",
         "verdict": "warning" if groups["order_only_candidates"] else "needs_evidence",
         "evidence": {"order_only_candidates": groups["order_only_candidates"]}},
        {"rule_id": "GRAPH-07", "rule_version": 1, "scope": "observed_graph_cardinality",
         "verdict": "warning" if fanout or overrun else "pass" if joins or loops else "needs_evidence",
         "evidence": {"joins": joins, "foreach": loops}},
    ]
