"""Capability evidence from successful, published workflow runs."""

import platform
import re

from ..outputs import reject_links
from ..runtime import atomic_json, digest, read_json
from .runtime_environment import binding_environment


def required_nodes(plan, prefix=""):
    nodes = {
        prefix + node["id"]
        for node in plan["graph"]["nodes"]
        if node["kind"] == "task"
        and (node.get("capability_requirement") or {}).get("required", True)
    }
    for name, child in plan.get("children", {}).items():
        nodes.update(required_nodes(child, prefix + name + "/"))
    return sorted(nodes)


def node_keys(plan, bindings, prefix="", parent=None):
    """Pin facts to the step, its prerequisites and the concrete implementation."""
    graph = plan["graph"]
    scope = [plan["workflow"], plan["version"], graph["inputs"], graph["quality_contract"], parent]
    nodes = {node["id"]: node for node in graph["nodes"]}
    keys, required = {}, {}
    for name in plan["order"]:
        node = nodes[name]
        path = prefix + name
        binding = {key: value for key, value in bindings.get(path, {}).items() if key != "lock_hash"}
        dependencies = [keys[dependency] for dependency in plan.get("dependencies", {}).get(name, [])]
        identity = digest([scope, path, node, binding, dependencies])
        keys[name] = identity
        if node["kind"] == "task" and (node.get("capability_requirement") or {}).get("required", True):
            required[path] = identity
        if child := plan.get("children", {}).get(name):
            required.update(node_keys(child, bindings, path + "/", identity))
    return required


def _file(runtime, plan_hash):
    if not isinstance(plan_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", plan_hash):
        raise ValueError("invalid workflow plan fingerprint")
    environment = binding_environment(runtime.workspace_root)["runtime_id"]
    path = (
        runtime.home
        / "execution_capability_evidence"
        / digest([plan_hash, environment, platform.version()])
    )
    reject_links(path)
    return path


def progress(runtime, plan_hash, required, equivalent=None):
    path = _file(runtime, plan_hash)
    observed = read_json(path) if path.is_file() else {}
    for node, identity in (equivalent or {}).items():
        if node not in observed:
            prior = _file(runtime, identity)
            if prior.is_file():
                observed.update(read_json(prior))
    verified = [
        {"node": node, **observed[node]} for node in required if node in observed
    ]
    pending = [node for node in required if node not in observed]
    return {
        "status": "basic_verified"
        if not verified
        else "partially_verified"
        if pending
        else "fully_verified",
        "verified": verified,
        "pending": pending,
    }


def _successful_nodes(runtime, state, prefix=""):
    from .session import GraphSession

    simulated = {
        (row["step"], row["attempt"])
        for row in state.get("history", [])
        if row.get("evidence", {}).get("simulation") is True
    }
    for node in state["plan"]["graph"]["nodes"]:
        key = node["id"]
        observed = state["nodes"][key]
        if observed["status"] != "succeeded":
            continue
        if (
            node["kind"] == "task"
            and observed.get("outputs_hash") == digest(observed.get("outputs", {}))
            and (key, observed["attempt"]) not in simulated
        ):
            yield (
                prefix + key,
                {
                    "inputs_sha256": observed.get("inputs_hash"),
                    "outputs_sha256": observed["outputs_hash"],
                    "binding_sha256": digest(state["bindings"][key]),
                    "session_id": state["session_id"],
                },
            )
        elif key in state["plan"].get("children", {}):
            plan_hash = digest(state["plan"]["children"][key])
            for child in observed.get("loop", {}).get("items", []):
                session = GraphSession(runtime, child["child_session"])
                reject_links(session.path)
                if not session.path.is_file():
                    continue
                snapshot = read_json(session.path)
                if (
                    snapshot.get("owner_session") == state["session_id"]
                    and snapshot["plan_hash"] == plan_hash
                ):
                    yield from _successful_nodes(runtime, snapshot, prefix + key + "/")


def record_published_run(runtime, report, run_id):
    from .session import GraphSession

    view = report.get("blueprint", {})
    if report.get("graph_result_status") != "accepted" or not view.get(
        "case_acceptance"
    ):
        return
    session = GraphSession(runtime, view["session_id"])
    reject_links(session.path)
    state = read_json(session.path)
    plan = state["plan"]
    plan_hash = state["plan_hash"]
    if (
        state.get("run_id") != run_id
        or plan_hash != digest(plan)
        or plan["bindings_hash"] != digest(state["bindings"])
        or "deferred_acceptance" not in plan
    ):
        return
    required = required_nodes(plan)
    equivalent = node_keys(plan, state["bindings"])
    facts = dict(_successful_nodes(runtime, state))
    path = _file(runtime, plan_hash)
    with runtime.lock("execution-capability:" + path.name):
        observed = read_json(path) if path.is_file() else {}
        for node in required:
            if node in facts and node not in observed:
                observed[node] = {**facts[node], "run_id": run_id}
                if node in equivalent:
                    prior = _file(runtime, equivalent[node])
                    atomic_json(prior, {node: observed[node]})
        atomic_json(path, observed)
        view["capability_acceptance"] = progress(runtime, plan_hash, required, equivalent)
