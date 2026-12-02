"""Check installed provenance requirements against the actual Graph execution."""
from __future__ import annotations

from routinekeel_contracts.errors import StudioError
from routinekeel_contracts.references import parse_reference

from ..runtime import FlowError, digest
from .external import read_observation


def requires_design_review(graph):
    policy = graph["quality_contract"].get("production_provenance")
    return isinstance(policy, dict) and bool(policy.get("review_checks")) and not graph["provenance"].get("design_review")


def production_provider_rules(graph):
    policy = graph["quality_contract"].get("production_provenance")
    providers = policy.get("providers") if isinstance(policy, dict) else None
    return providers if isinstance(providers, dict) else {}


def matches_production_provider(binding, rule):
    if not isinstance(rule, dict):
        return False
    tool = rule.get("tool")
    version = rule.get("tool_version")
    identity = ("source_id", "provider_tool")
    pinned = any(key in rule for key in identity)
    return (
        isinstance(tool, str) and bool(tool.strip())
        and isinstance(version, str) and bool(version.strip())
        and version.strip() != "pending-qualification"
        and binding.get("provider") == "desktop_host"
        and binding.get("tool") == tool
        and binding.get("version") == version
        and (not pinned or all(
            isinstance(rule.get(key), str) and bool(rule[key].strip()) and binding.get(key) == rule[key]
            for key in identity
        ))
    )


def production_binding_gaps(graph, bindings):
    return [
        _binding_gap(node)
        for node, rule in production_provider_rules(graph).items()
        if not matches_production_provider(bindings.get(node, {}), rule)
    ]


def _binding_gap(node):
    return {
        "code": "PRODUCTION_PROVIDER_BINDING_REQUIRED",
        "node": node,
        "reason": "正式製作須使用已核定的供應商工具、版本及已指定的宿主來源。",
    }


def require_production_binding(graph, bindings, *, node_id=None):
    if node_id is None:
        gap = next(iter(production_binding_gaps(graph, bindings)), None)
    else:
        rules = production_provider_rules(graph)
        gap = _binding_gap(node_id) if (
            node_id in rules and not matches_production_provider(bindings.get(node_id, {}), rules[node_id])
        ) else None
    if gap:
        raise FlowError(gap["code"], gap["reason"], node=gap["node"])


def _check(name, status):
    return {"id": "production/" + name, "evaluator": "execution_provenance", "version": "1",
            "status": status, "severity": "required", "on_failure": "reject"}


def _latest_evidence(state, node_id, record):
    return next((entry["evidence"] for entry in reversed(state["history"])
                 if entry["step"] == node_id and entry["attempt"] == record["attempt"]), {})


def _verified_outputs(record):
    values = record.get("outputs")
    return (record.get("status") == "succeeded" and isinstance(values, dict)
            and digest(values) == record.get("outputs_hash"))


def _producer(runtime, state, node_id, rule):
    record = state["nodes"].get(node_id, {})
    if not _verified_outputs(record):
        return "not_run"
    if not matches_production_provider(state["bindings"].get(node_id, {}), rule):
        return "fail"
    evidence = _latest_evidence(state, node_id, record)
    if evidence.get("kind") != "host_receipt" or evidence.get("simulation"):
        return "fail"
    if rule.get("approval_required") and not record.get("decision", {}).get("host_approval", {}).get("user_event_id"):
        return "not_run"
    try:
        observed = read_observation(runtime.workspace_root, evidence["observation_key"], evidence["scope_hash"])
    except (FlowError, KeyError, TypeError, OSError, ValueError):
        return "not_run"
    if observed is None:
        return "not_run"
    if (
        observed["outcome"] != "succeeded"
        or observed["provider_receipt"] != evidence.get("receipt")
        or observed["outputs_hash"] != record["outputs_hash"]
    ):
        return "fail"
    return "pass"


def _reference(source):
    try:
        ref = parse_reference(source)
    except (StudioError, ValueError, TypeError):
        return None
    return ref if ref.scheme == "artifact" else None


def _source(state, source):
    ref = _reference(source)
    if ref is None:
        return None
    row = state["nodes"].get(ref.owner, {})
    return row["outputs"].get(ref.port) if _verified_outputs(row) else None


def _consumer(state, node_id, required, *, external):
    record = state["nodes"].get(node_id, {})
    if not _verified_outputs(record):
        return "not_run"
    evidence = _latest_evidence(state, node_id, record)
    expected = {"host_receipt"} if external else {"local_execution", "join"}
    if evidence.get("kind") not in expected:
        return "fail"
    if evidence["kind"] == "join" and evidence.get("policy") != "selected_branch":
        return "fail"
    actual = record.get("consumed_inputs", {})
    for port, source in required.items():
        value = _source(state, source)
        if value is None or actual.get(port) != {"source": source, "sha256": digest(value)}:
            return "fail"
        if evidence["kind"] == "join" and record["outputs"].get(port) != value:
            return "fail"
    return "pass"


def _reachable_producers(providers, consumers, released):
    sources = {node_id: [_reference(value) for value in row.values()] for node_id, row in consumers.items()}
    pending = [_reference(source) for source in released.values()]
    if any(ref is None for row in [pending, *sources.values()] for ref in row):
        return False
    seen = set()
    while pending:
        ref = pending.pop()
        if ref.owner not in seen:
            seen.add(ref.owner)
            pending.extend(sources.get(ref.owner, []))
    return set(providers) <= seen


def _selected_route(state, switch_id):
    record = state["nodes"].get(switch_id, {})
    if not _verified_outputs(record):
        return None
    selected = record.get("selected_route")
    value = _source(state, record.get("condition_source"))
    if type(value) is not bool or digest(value) != record.get("condition_hash"):
        return None
    return selected if selected == str(value).lower() else None


def _resolved_rules(state, providers, consumers):
    active = {}
    for node, rule in providers.items():
        condition = rule.get("when")
        if condition is not None:
            if not isinstance(condition, dict) or condition.get("route") not in {"true", "false"}:
                return None
            selected = _selected_route(state, condition.get("switch"))
            if selected is None:
                return None
            if selected != condition["route"]:
                continue
        active[node] = rule

    inputs = {}
    for node, ports in consumers.items():
        inputs[node] = {}
        for port, source in ports.items():
            if isinstance(source, dict):
                selected = _selected_route(state, source.get("switch"))
                routes = source.get("routes")
                if selected is None or not isinstance(routes, dict) or set(routes) != {"true", "false"}:
                    return None
                source = routes[selected]
            inputs[node][port] = source
    return active, inputs


def production_checks(runtime, state, outputs):
    contract = state["plan"]["graph"]["quality_contract"]
    policy = contract.get("production_provenance")
    if policy is None:
        return []
    required = {"version", "providers", "consumers", "released_outputs"}
    if not isinstance(policy, dict) or policy.get("version") != 1 or not required <= set(policy) <= required | {"review_checks"}:
        return [_check("contract", "not_run")]
    review_checks = policy.get("review_checks")
    if review_checks is not None and (
        not isinstance(review_checks, list) or not review_checks
        or not all(isinstance(item, str) and item.strip() and "\n" not in item for item in review_checks)
        or len(review_checks) != len(set(review_checks))
        or not contract.get("review_policy", {}).get("required")
        or contract["review_policy"].get("approved_node")
    ):
        return [_check("contract", "not_run")]
    providers, consumers, released = (policy[key] for key in ("providers", "consumers", "released_outputs"))
    if (
        not all(isinstance(row, dict) and row for row in (providers, consumers, released))
        or not all(isinstance(row, dict) and row.get("tool") and row.get("tool_version") for row in providers.values())
        or not all(isinstance(row, dict) and row for row in consumers.values())
    ):
        return [_check("contract", "not_run")]
    resolved = _resolved_rules(state, providers, consumers)
    if resolved is None or not _reachable_producers(*resolved, released):
        return [_check("contract", "not_run")]
    active, inputs = resolved
    checks = [_check("provider/" + node, _producer(runtime, state, node, rule)) for node, rule in active.items()]
    if active and all(check["status"] == "pass" for check in checks):
        ids = {digest([rule["tool"], _latest_evidence(state, node, state["nodes"][node])["receipt"]])
               for node, rule in active.items()}
        checks.append(_check("provider_receipts", "pass" if len(ids) == len(active) else "fail"))
    checks.extend(_check("consumer/" + node, _consumer(state, node, rule, external=node in active))
                  for node, rule in inputs.items())
    for name, source in released.items():
        actual = _source(state, source)
        match = actual is not None and outputs.get(name) == actual
        checks.append(_check("output/" + name, "pass" if match else "fail"))
    return checks


def validate_production_review(contract, user_text, host_review):
    policy = contract.get("production_provenance")
    checks = policy.get("review_checks") if isinstance(policy, dict) else None
    if not checks:
        return ()
    if not host_review:
        raise FlowError("HOST_USER_EVENT_REQUIRED", "成片逐項驗收須取得宿主實際的使用者回覆")
    observations = {}
    for line in user_text.splitlines():
        name, separator, verdict = line.strip().rstrip("。").replace(":", "：").partition("：")
        if separator:
            observations.setdefault(name.strip(), []).append(verdict.strip())
    missing = [check for check in checks if observations.get(check) != ["通過"]]
    if missing:
        raise FlowError("QUALITY_PENDING", "成片仍有未確認的逐項驗收", checks=missing)
    return tuple(checks)
