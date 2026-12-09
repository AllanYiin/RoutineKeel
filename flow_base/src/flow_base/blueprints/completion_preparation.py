"""Use trusted preparation recipes for otherwise compatible missing adapters."""

import json
import os
import subprocess
import sys
from contextlib import redirect_stdout
from functools import partial
from pathlib import Path

from pydantic import ValidationError
from routinekeel_contracts.bindings import ImplementationAdapter
from routinekeel_contracts.graph_validator import validate_blueprint
from routinekeel_contracts.pattern_composition import (
    graph_requirements,
    graph_task_paths,
)

from ..graph.capabilities import capability_observation, host_inventory_path
from ..graph.portable import _contract_rejections
from ..graph.preparation import (
    adapter_recipe,
    load_recipe,
    preparation_id,
    prepare_recipe,
    read_preparation,
)
from ..graph.toolchain_plan import observed_tools, search_toolchains
from ..runtime import FlowError, canonical
from .binding_operations import BindingOperation, BindingOperations

_GRANT_FIELDS = ("portable", "preparation", "destination", "receipt_id", "version", "inputs", "outputs",
                 "network", "side_effect", "permissions", "platforms", "resources")


def preparation_candidates(task, rule, rejections, catalog, offline):
    """Only list verified host grants for recipes compatible with this node."""
    candidates = {}
    for item in rejections:
        if item["code"] != "DEPENDENCY_NOT_INSTALLED" or not item.get("recipe_id"):
            continue
        record = catalog.get(item["tool"], {})
        if record.get("allowed") is not True or record.get("preparation_allowed") is not True:
            continue
        try:
            adapter = ImplementationAdapter.model_validate(record.get("portable"))
            recipe = adapter_recipe(record, adapter)
        except (ValidationError, FlowError):
            continue
        if rule.portability == "pinned" and rule.pinned_adapter != adapter.ref:
            continue
        if recipe is not None and not _contract_rejections(adapter, task, rule, offline, record.get("destination")):
            candidates[preparation_id(recipe)] = (adapter, recipe)
    return candidates


def _prepare_authorized(workspace, configuration, approved, recipe, offline):
    """Recheck the launcher grant after acquiring a slot and before preparing any files."""
    current_path = host_inventory_path(workspace.root)
    catalog, observation = capability_observation(workspace.root)
    record = catalog.get(recipe.tool, {})
    if (observation["status"] != "current" or current_path is None
            or current_path.resolve() != configuration or record.get("allowed") is not True
            or record.get("preparation_allowed") is not True
            or any(record.get(key) != approved.get(key) for key in _GRANT_FIELDS)):
        raise FlowError("PREPARATION_AUTHORIZATION_CHANGED", "安裝配方、來源或授權已變更，請沿原工作重查。")
    download_allowed = approved.get("download_allowed") is True and record.get("download_allowed") is True
    return prepare_recipe(workspace.runtime, recipe, configuration.parent,
                          download_allowed=download_allowed, offline=offline)


def _prepare_in_job(workspace, configuration, approved, recipe, offline):
    from ..execution.process import exchange_in_job, worker_environment

    fields = (*_GRANT_FIELDS, "download_allowed")
    payload = canonical({"configuration": str(configuration), "approved": {key: approved.get(key) for key in fields},
                         "recipe": recipe.model_dump(mode="json"), "offline": offline}).encode()
    if len(payload) > 2 * 1024**2:
        raise FlowError("TOOLCHAIN_PREPARATION_BLOCKED", "隔離程序的配方資料超出大小限制。")
    env = worker_environment()
    for name in ("ROUTINEKEEL_HOST_CATALOG", "ROUTINEKEEL_HOST_SOURCES"):
        if value := os.environ.get(name):
            env[name] = value
    try:
        code, raw = exchange_in_job([sys.executable, "-I", "-X", "utf8", "-m", __name__, str(workspace.root)], payload,
                                    cwd=workspace.root, env=env, timeout=900)
        reply = json.loads(raw)
    except subprocess.TimeoutExpired as exc:
        raise FlowError("TOOLCHAIN_PREPARATION_TIMEOUT", "此能力的背景準備已達時間上限。") from exc
    except (OSError, ValueError) as exc:
        raise FlowError("TOOLCHAIN_PREPARATION_BLOCKED", "能力準備的隔離程序未回覆。") from exc
    if not isinstance(reply, dict):
        raise FlowError("TOOLCHAIN_PREPARATION_BLOCKED", "能力準備未取得可用的操作收據。")
    if error := reply.get("error"):
        raise FlowError(error["code"], error["message"], **error["details"])
    if code != 0 or not isinstance(reply.get("result"), dict):
        raise FlowError("TOOLCHAIN_PREPARATION_BLOCKED", "能力準備未取得可用的操作收據。")
    return reply["result"]


def prepare_missing_adapters(service, state, checkpoint, *, retry=False):
    from ..graph.production_provenance import production_provider_rules

    workspace = service.workspace
    graph, _ = validate_blueprint(
        service.install_workflow(draft_id=state["draft_id"])["source"]["graph"]
    )
    tasks, rules = graph_task_paths(graph), graph_requirements(graph)
    providers = production_provider_rules({"quality_contract": graph.quality_contract})
    catalog, observation = capability_observation(workspace.root)
    if observation["status"] != "current":
        return state
    configuration = host_inventory_path(workspace.root)
    results = dict(state.get("preparations", {}))
    store = BindingOperations.for_work(workspace.runtime, state)
    prepare = _prepare_in_job if store.foreach else _prepare_authorized
    if configuration is None:
        return state
    configuration = configuration.resolve()
    jobs = {}
    planned = []
    preparations = {}

    def current_preparation(op_id, recipe):
        if op_id not in preparations:
            try:
                preparations[op_id] = read_preparation(workspace.runtime, recipe)
            except FlowError:
                preparations[op_id] = None
        return preparations[op_id]

    for gap in state["gaps"]:
        node = gap["location"]
        choice = state.get("binding_selections", {}).get(node, {})
        requested = choice.get("preparation_id")
        if (
            gap["kind"] != "capability"
            or node not in rules
            or node in providers
            or not rules[node].required and not choice
            or rules[node].portability == "unresolved"
            or not requested and any(item["allowed"] for item in gap["candidates"])
        ):
            continue
        eligible = preparation_candidates(tasks[node], rules[node], gap.get("candidate_rejections", []),
                                          catalog, state["offline"])
        if requested:
            selected = eligible.get(requested)
            if selected is None or selected[0].ref != choice.get("adapter"):
                continue
            candidates = {requested: selected[1]}
        elif not eligible:
            candidates = _prerequisites(
                tasks[node], rules[node], workspace.root, catalog, state["offline"]
            )
        elif len(eligible) > 1:
            continue
        else:
            candidates = {op_id: recipe for op_id, (_, recipe) in eligible.items()}
        for op_id, recipe in sorted(candidates.items()):
            verified = results.get(node, {}).get("verified_operations", {})
            if op_id in verified:
                if current_preparation(op_id, recipe) == verified[op_id]:
                    continue
                verified = {key: receipt for key, receipt in verified.items() if key != op_id}
            results[node] = {
                "operation_id": op_id,
                "recipe_id": recipe.id,
                "status": "preparing",
                "verified_operations": verified,
            }
            operation = BindingOperation("prepare", op_id)
            jobs.setdefault(operation.id, (
                operation, partial(prepare, workspace, configuration, catalog[recipe.tool], recipe, state["offline"]),
                lambda _receipt: True,
            ))
            planned.append((node, op_id, recipe, operation.id))
    if jobs:
        checkpoint({**state, "status": "preparing", "preparations": dict(results)})
        store.register([job[0] for job in jobs.values()])
        checks = {operation_id: (op_id, recipe) for _node, op_id, recipe, operation_id in planned}
        for operation_id, (op_id, recipe) in checks.items():
            if current_preparation(op_id, recipe) is None:
                store.invalidate(operation_id)
        prepared = store.run(list(jobs.values()), retry_failed=retry)
        for node, op_id, recipe, operation_id in planned:
            receipt = prepared.get(operation_id)
            if receipt is None:
                continue
            outcome = receipt.get("operation_error")
            if outcome:
                results[node] = {
                    **results[node],
                    "status": "blocked",
                    "operation_id": op_id,
                    "recipe_id": recipe.id,
                    "code": outcome["code"],
                    "reason": outcome["message"],
                    **({"diagnostic": outcome["details"]} if outcome["details"] else {}),
                }
            else:
                previous = results[node]
                verified = {**previous.get("verified_operations", {}), op_id: receipt}
                if previous["status"] == "blocked":
                    results[node] = {**previous, "verified_operations": verified}
                else:
                    results[node] = {
                        "operation_id": op_id, "recipe_id": recipe.id, "status": "prepared",
                        "receipt": receipt, "verified_operations": verified,
                    }
        checkpoint({**state, "status": "needs_input", "preparations": dict(results)})
    return {**state, "preparations": results} if results != state.get("preparations", {}) else state


def _prerequisites(task, rule, workspace, catalog, offline):
    operations = list(observed_tools(workspace, catalog, include_pending=True))
    pending = {
        (item.adapter.ref, item.proof): load_recipe(item.binding["preparation"])
        for item in operations
        if item.binding.get("preparation_pending")
    }
    if not pending:
        return {}
    planning = search_toolchains(task, rule, operations, offline=offline)
    if planning["status"] != "proposed":
        return {}
    candidates = {}
    for plan in planning["plans"]:
        recipes = [
            pending[(step["adapter"], step["implementation_hash"])]
            for step in plan["steps"]
            if (step["adapter"], step["implementation_hash"]) in pending
        ]
        selected = {preparation_id(recipe): recipe for recipe in recipes}
        candidates[tuple(sorted(selected))] = selected
    return next(iter(candidates.values())) if len(candidates) == 1 else {}


def _run_preparation_worker():
    from ..workspace import Workspace

    try:
        request = json.loads(sys.stdin.buffer.read(2 * 1024**2 + 1))
        approved = request["approved"]
        adapter = ImplementationAdapter.model_validate(approved["portable"])
        recipe = adapter_recipe(approved, adapter)
        if recipe is None or recipe.model_dump(mode="json") != request["recipe"]:
            raise FlowError("PREPARATION_AUTHORIZATION_CHANGED", "隔離程序的配方與原授權不符。")
        with redirect_stdout(sys.stderr):
            result = _prepare_authorized(Workspace(sys.argv[1]), Path(request["configuration"]), approved,
                                         recipe, request["offline"] is not False)
        print(canonical({"result": result}))
    except FlowError as exc:
        print(canonical(exc.as_dict()))


if __name__ == "__main__":
    _run_preparation_worker()
