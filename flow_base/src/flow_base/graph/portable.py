"""Resolve portable requirements from observed local and desktop tool inventories."""

import json
import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache, cached_property
from hashlib import sha256
from importlib.metadata import entry_points

from pydantic import TypeAdapter, ValidationError
from routinekeel_contracts.adapter_sdk import ENTRY_POINT_GROUP, supports_sdk_version
from routinekeel_contracts.bindings import ImplementationAdapter
from routinekeel_contracts.domain_assets import CapabilityRequirement, content_hash
from routinekeel_contracts.graph import GraphPort
from routinekeel_contracts.graph_validator import compatible
from routinekeel_contracts.pattern_composition import graph_requirements  # noqa: F401

from ..runtime import FlowError

ADAPTER_GROUP = ENTRY_POINT_GROUP
GRAPH_PORT = TypeAdapter(GraphPort)
_BINDING_INVENTORY = ContextVar("binding_inventory", default=None)


def binding_batch_enabled():
    return os.environ.get("ROUTINEKEEL_BINDING_BATCH_ENABLED") == "1" and not binding_batch_rollback()


def binding_batch_rollback():
    return os.environ.get("ROUTINEKEEL_BINDING_BATCH_DISABLED") == "1"


def binding_slots():
    configured = os.environ.get("ROUTINEKEEL_BINDING_SLOTS", "4")
    if configured not in {"1", "2", "3", "4"}:
        raise FlowError("INVALID_CONFIGURATION", "ROUTINEKEEL_BINDING_SLOTS 必須為 1 到 4。")
    return int(configured)


class _LocalInventory:
    @cached_property
    def entries(self):
        return tuple(entry_points(group=ADAPTER_GROUP))

    @cached_property
    def tools(self):
        return _read_installed_local_tools(self.entries)

    @cached_property
    def implementation(self):
        def inspect(tool, distribution, version):
            return _inspect_entry(self.entries, tool, distribution, version)
        return cache(inspect)

    @cached_property
    def toolchains(self):
        return {}


@contextmanager
def binding_inventory():
    """Pin local discovery while resolving one read-only binding round."""
    if _BINDING_INVENTORY.get() is not None or not binding_batch_enabled():
        yield
        return
    token = _BINDING_INVENTORY.set(_LocalInventory())
    try:
        yield
    finally:
        _BINDING_INVENTORY.reset(token)


def local_entry(adapter):
    if adapter.locus != "local_runtime" or not adapter.distribution:
        return None
    inventory = _BINDING_INVENTORY.get()
    key = adapter.tool, adapter.distribution, adapter.provider_version
    if inventory is not None:
        return inventory.implementation(*key)
    return _inspect_entry(entry_points(group=ADAPTER_GROUP), *key)


def _inspect_entry(entries, tool, distribution, version):
    matches = [
        entry
        for entry in entries
        if entry.name == tool
        and entry.dist is not None
        and entry.dist.name == distribution
        and entry.dist.version == version
    ]
    if len(matches) != 1:
        return None
    entry = matches[0]
    record = entry.dist.read_text("RECORD")
    if not record:
        return None
    source = entry.dist.locate_file(entry.module.replace(".", "/") + ".py")
    try:
        if not source.is_file() or source.is_symlink() or source.stat().st_size > 2 * 1024**2:
            return None
        code_hash = sha256(source.read_bytes()).hexdigest()
    except OSError:
        return None
    return entry, content_hash([entry.name, entry.value, record, code_hash])


def toolchain_material(workspace, observation, include_pending, read):
    inventory = _BINDING_INVENTORY.get()
    if inventory is None:
        return read()
    key = str(workspace), id(observation), include_pending
    if key not in inventory.toolchains:
        inventory.toolchains[key] = (observation, tuple(read()))
    return iter(inventory.toolchains[key][1])


def installed_local_tools():
    """Read descriptors shipped by installed, offline portable adapter packages."""
    inventory = _BINDING_INVENTORY.get()
    if inventory is not None:
        return inventory.tools
    return _read_installed_local_tools(entry_points(group=ADAPTER_GROUP))


def _read_installed_local_tools(entries):
    records = {}
    duplicate_names = set()
    for entry in entries:
        if entry.dist is None:
            continue
        manifest = entry.module.replace(".", "/") + ".adapters.json"
        if not any(item.as_posix() == manifest for item in entry.dist.files or ()):
            continue
        path = entry.dist.locate_file(manifest)
        try:
            if path.is_symlink() or path.stat().st_size > 128 * 1024:
                continue
            spec = json.loads(path.read_bytes())[entry.name]
            adapter = ImplementationAdapter.model_validate(spec)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if (
            adapter.tool != entry.name
            or adapter.distribution != entry.dist.name
            or adapter.provider_version != entry.dist.version
            or adapter.locus != "local_runtime"
            or adapter.network
            or adapter.permissions
            or adapter.max_cost_micro_usd
            or adapter.side_effect not in {"none", "local_write"}
        ):
            continue
        if entry.name in records:
            duplicate_names.add(entry.name)
        records[entry.name] = {
            "tool": entry.name,
            "version": entry.dist.version,
            "receipt_id": content_hash(spec),
            "observed": "installed_package",
            "allowed": True,
            "available": True,
            "platforms": adapter.platforms,
            "permissions": [],
            "network": False,
            "side_effect": adapter.side_effect,
            "inputs": {key: GRAPH_PORT.dump_python(port, mode="json", exclude_none=True)
                       for key, port in adapter.inputs.items()},
            "outputs": {key: GRAPH_PORT.dump_python(port, mode="json", exclude_none=True)
                        for key, port in adapter.outputs.items()},
            "portable": spec,
        }
    return {name: record for name, record in records.items() if name not in duplicate_names}


def _builtin(node, rule, workspace):
    from .capabilities import BUILTINS, resolve_task

    if node.capability not in BUILTINS or rule.version not in {None, "1.0.0"}:
        return None
    if node.capability_version not in {"1", "1.0.0"}:
        return None
    try:
        binding = resolve_task(node.model_copy(update={"capability_version": "1"}), workspace)
    except FlowError:
        return None
    tool_id = "routinekeel." + node.capability.replace(".", "_")
    adapter = ImplementationAdapter(
        id=tool_id,
        version="1.0.0",
        capability=rule.capability,
        capability_version="1.0.0",
        provider_version="1",
        locus="local_runtime",
        tool=node.capability,
        inputs={key: item.port.model_dump() for key, item in node.inputs.items()},
        outputs={key: port.model_dump() for key, port in node.outputs.items()},
        permissions=[],
        side_effect="none",
        network=False,
        platforms=[sys.platform],
        max_cost_micro_usd=0,
    )
    return adapter, binding, binding["fingerprint"], True


def _catalog_adapters(node, workspace, inventory, *, include_pending=False):
    from ..workspace import Workspace
    from .capabilities import resolve_task
    from .preparation import adapter_recipe, read_preparation

    observations = []
    rejected = []
    for name, record in sorted(inventory.items()):
        if not isinstance(record, dict) or "portable" not in record:
            continue
        identity = {"tool": name, "source_id": record.get("source_id")}
        resources = record.get("resources") or {}
        try:
            adapter = ImplementationAdapter.model_validate(record["portable"])
        except ValidationError:
            rejected.append({**identity, "code": "INVALID_ADAPTER_DESCRIPTOR", "field": "portable"})
            continue
        identity["adapter"] = adapter.ref
        if not supports_sdk_version(adapter.sdk_version):
            rejected.append({**identity, "code": "ADAPTER_SDK_UNSUPPORTED", "field": "sdk_version"})
            continue
        permissions = record.get("permissions", [])
        platforms = record.get("platforms", [])
        if (
            not record.get("receipt_id")
            or adapter.tool != name
            or adapter.provider_version != record.get("version")
            or not isinstance(permissions, list)
            or not all(isinstance(permission, str) for permission in permissions)
            or set(adapter.permissions) != set(permissions)
            or adapter.side_effect != record.get("side_effect")
            or adapter.network != record.get("network")
            or not isinstance(resources, dict)
            or adapter.max_cost_micro_usd != resources.get("cost_micro_usd", 0)
        ):
            rejected.append({**identity, "code": "OBSERVATION_MISMATCH", "field": "receipt"})
            continue
        if record.get("available") is not True:
            rejected.append({**identity, "code": "TOOL_UNAVAILABLE", "field": "available"})
            continue
        if not isinstance(platforms, list) or sys.platform not in platforms:
            rejected.append({**identity, "code": "PLATFORM_MISMATCH", "field": "platforms"})
            continue
        granted = record.get("allowed") is True
        if adapter.locus == "local_runtime":
            try:
                recipe = adapter_recipe(record, adapter)
                receipt = read_preparation(Workspace(workspace).runtime, recipe) if recipe else None
            except FlowError as error:
                rejected.append({**identity, "code": error.code, "field": "preparation"})
                continue
            installed = local_entry(adapter) if recipe is None else None
            pending = False
            if not receipt and not installed:
                rejected.append(
                    {
                        **identity,
                        "code": "DEPENDENCY_NOT_INSTALLED",
                        "field": "distribution",
                        **({"recipe_id": recipe.id} if recipe else {}),
                    }
                )
                pending = bool(
                    include_pending
                    and recipe is not None
                    and record.get("preparation_allowed") is True
                )
                if not pending:
                    continue
            if pending:
                proof = content_hash(["pending", recipe.model_dump(mode="json")])
            else:
                proof = content_hash(receipt) if receipt else installed[1]
            binding = {
                "provider": "portable_local",
                "tool": name,
                "version": adapter.provider_version,
                "permissions": adapter.permissions,
                "side_effect": adapter.side_effect,
                "network": adapter.network,
                "resources": record.get("resources", {}),
                "portable_adapter": adapter.model_dump(mode="json"),
                "implementation_hash": proof,
            }
            if recipe is not None:
                binding["preparation"] = recipe.model_dump(mode="json")
            if pending:
                binding["preparation_pending"] = True
            binding["fingerprint"] = content_hash(binding)
        else:
            if adapter.locus != "host_mediated":
                rejected.append({**identity, "code": "HOST_MEDIATION_REQUIRED", "field": "locus"})
                continue
            proof = content_hash(
                [record["receipt_id"], record.get("scope_hash"), adapter.model_dump()]
            )
            binding = None
            if granted:
                try:
                    concrete = node.model_copy(
                        update={
                            "capability": adapter.tool,
                            "capability_version": adapter.provider_version,
                        }
                    )
                    binding = resolve_task(concrete, workspace, catalog=inventory)
                except FlowError as error:
                    rejected.append({**identity, "code": error.code, "field": "binding"})
                    continue
                if binding["provider"] != "desktop_host":
                    rejected.append(
                        {**identity, "code": "HOST_MEDIATION_REQUIRED", "field": "provider"}
                    )
                    continue
                if profile := binding.get("model_profile"):
                    if adapter.model_version != profile["digest"]:
                        rejected.append({**identity, "code": "OBSERVATION_MISMATCH", "field": "model_version"})
                        continue
                    proof = content_hash([proof, profile, binding.get("result_schema"), resources])
        observations.append((adapter, binding, proof, granted, record.get("destination"), identity))
    return observations, rejected


def _contract_rejections(adapter, node, rule, offline, destination):
    limits = rule.constraints
    checks = (
        ("CAPABILITY_MISMATCH", "capability", adapter.capability == rule.capability),
        ("VERSION_MISMATCH", "version", rule.accepts_version(adapter.capability_version)),
        (
            "LOCUS_MISMATCH",
            "execution_loci",
            not rule.execution_loci or adapter.locus in rule.execution_loci,
        ),
        ("PLATFORM_MISMATCH", "platforms", sys.platform in adapter.platforms),
        ("SIDE_EFFECT_MISMATCH", "side_effect", adapter.side_effect == node.side_effect),
        (
            "PERMISSION_SCOPE_MISMATCH",
            "permissions",
            set(adapter.permissions) == set(node.permissions),
        ),
        (
            "OFFLINE_REQUIRED",
            "network",
            not (offline or limits.offline_only) or not adapter.network,
        ),
        (
            "COST_LIMIT",
            "max_cost_micro_usd",
            adapter.max_cost_micro_usd <= limits.max_cost_micro_usd,
        ),
        (
            "CONTRACT_HASH_MISMATCH",
            "contract_hash",
            limits.contract_hash in {None, adapter.contract_hash},
        ),
        (
            "NUMERIC_REPRESENTATION_MISMATCH",
            "numeric_representation",
            limits.numeric_representation in {None, adapter.numeric_representation},
        ),
        (
            "LATENCY_LIMIT",
            "max_latency_ms",
            limits.max_latency_ms is None
            or (
                adapter.max_latency_ms is not None
                and adapter.max_latency_ms <= limits.max_latency_ms
            ),
        ),
        (
            "FRESHNESS_LIMIT",
            "max_data_age_seconds",
            limits.max_data_age_seconds is None
            or (
                adapter.max_data_age_seconds is not None
                and adapter.max_data_age_seconds <= limits.max_data_age_seconds
            ),
        ),
        (
            "ERROR_CONTRACT_MISMATCH",
            "error_codes",
            set(limits.error_codes) <= set(adapter.error_codes),
        ),
        ("INPUT_PORTS_MISMATCH", "inputs", adapter.inputs.keys() == node.inputs.keys()),
        ("OUTPUT_PORTS_MISMATCH", "outputs", adapter.outputs.keys() == node.outputs.keys()),
    )
    rejected = [(code, field) for code, field, matches in checks if not matches]
    for key in node.inputs.keys() & adapter.inputs.keys():
        if not compatible(node.inputs[key].port, adapter.inputs[key]):
            rejected.append(("INPUT_TYPE_MISMATCH", "inputs/" + key))
    for key in node.outputs.keys() & adapter.outputs.keys():
        if not compatible(adapter.outputs[key], node.outputs[key]):
            rejected.append(("OUTPUT_TYPE_MISMATCH", "outputs/" + key))
    for field, ports, semantics in (
        ("inputs", adapter.inputs, rule.input_semantics),
        ("outputs", adapter.outputs, rule.output_semantics),
    ):
        for key, expected in semantics.items():
            if key not in ports or ports[key].schema_id != expected:
                rejected.append(("PORT_SEMANTICS_MISMATCH", field + "/" + key))
    if rule.allowed_destinations and destination not in rule.allowed_destinations:
        rejected.append(("DESTINATION_NOT_ALLOWED", "destination"))
    return sorted(set(rejected))


def automatic_probe(candidate, binding, *, allow_local_write=False):
    if binding is None:
        return False
    resources = binding.get("resources") or {}
    return (
        candidate["allowed"]
        and candidate["locus"] == "local_runtime"
        and candidate["cost_micro_usd"] == 0
        and (
            binding["side_effect"] == "none" and not candidate["permission_scope"]
            or allow_local_write and binding["side_effect"] == "local_write"
        )
        and binding["network"] is False
        and not resources.get("network")
        and not resources.get("model_calls")
    )


def replacement_decision(key, node, workspace, *, offline=False, observation=None):
    """Diagnose replacements for a tool that was fixed by the source blueprint."""
    version = node.capability_version
    if version.isdecimal():
        version += ".0.0"
    try:
        rule = CapabilityRequirement(
            id=node.id,
            capability=node.capability,
            version=version,
            required=True,
            portability="flexible",
        )
    except ValidationError:
        return {"candidates": [], "rejections": []}
    decision, _ = resolve_requirement(key, node, rule, workspace, offline=offline, observation=observation)
    decision["candidates"] = [
        item
        for item in decision["candidates"]
        if (item["tool"], item["provider_version"]) != (node.capability, node.capability_version)
    ]
    return decision


def resolve_requirement(
    key,
    node,
    rule,
    workspace,
    *,
    offline=False,
    observation=None,
    workflow=None,
    selected_plan=None,
    planning_search=None,
    provider_rule=None,
):
    from .capabilities import capability_observation
    from .production_provenance import matches_production_provider

    candidates = []
    matches = {}
    built = _builtin(node, rule, workspace)
    inventory, snapshot = capability_observation(workspace, refresh=not offline) if observation is None else observation
    observed, rejected = _catalog_adapters(node, workspace, installed_local_tools() | inventory)
    if built:
        adapter = built[0]
        observed.insert(0, (*built, None, {"tool": adapter.tool, "adapter": adapter.ref}))
    if rule.portability != "unresolved":
        for adapter, binding, evidence, granted, destination, identity in observed:
            if provider_rule is not None:
                observed_provider = binding
                if binding is None and adapter.locus == "host_mediated":
                    record = inventory.get(adapter.tool, {})
                    observed_provider = {
                        "provider": "desktop_host", "tool": adapter.tool, "version": record.get("version"),
                        "source_id": record.get("source_id"), "provider_tool": record.get("provider_tool"),
                    }
                if not matches_production_provider(observed_provider or {}, provider_rule):
                    rejected.append({**identity, "code": "PRODUCTION_PROVIDER_BINDING_REQUIRED",
                                     "field": "production_provenance"})
                    continue
            if rule.portability == "pinned" and adapter.ref != rule.pinned_adapter:
                rejected.append({**identity, "code": "PINNED_ADAPTER_MISMATCH", "field": "adapter"})
                continue
            failures = _contract_rejections(adapter, node, rule, offline, destination)
            if failures:
                rejected.extend(
                    {**identity, "code": code, "field": field} for code, field in failures
                )
                continue
            descriptor = adapter.model_dump(mode="json")
            schema_hash = content_hash([descriptor["inputs"], descriptor["outputs"]])
            extended = node.capability_requirement is not None or bool(
                rule.version_range or rule.allowed_destinations
            )
            scope = [sys.platform, adapter.locus, evidence, descriptor]
            if extended:
                scope.append(destination)
            resources = (binding or {}).get("resources") or {}
            if "model_call_batch" in resources:
                scope.append(resources)
            environment = content_hash(scope)
            candidate = {
                "adapter": adapter.ref,
                "adapter_id": adapter.id,
                "tool": adapter.tool,
                "provider_version": adapter.provider_version,
                "model_version": adapter.model_version,
                "locus": adapter.locus,
                "schema_hash": schema_hash,
                "environment_fingerprint": environment,
                "implementation_hash": evidence,
                "permission_scope": sorted(adapter.permissions),
                "cost_micro_usd": adapter.max_cost_micro_usd,
                "contract_match": True,
                "behavioral_verdict": "NOT_RUN",
                "allowed": granted,
            }
            if extended:
                candidate["capability_version"] = adapter.capability_version
            if (binding or {}).get("preparation") and not binding.get("preparation_pending"):
                from .preparation import load_recipe, preparation_id

                candidate["preparation_id"] = preparation_id(load_recipe(binding["preparation"]))
            if "model_call_batch" in resources or resources.get("model_calls", 0) > 0:
                candidate["model_budget"] = resources
            if not granted:
                rejected.append({**identity, "code": "PERMISSION_DENIED", "field": "authorization"})
            if adapter.ref in matches:
                raise FlowError("PATTERN_DEPENDENCY_CONFLICT", "環境清冊有重複的 Adapter 版本。")
            matches[adapter.ref] = (candidate, binding)
            candidates.append(candidate)
    planning = None
    if provider_rule is None and workflow is not None and (
        selected_plan is not None
        or rule.portability == "flexible"
        and rule.required
        and not any(candidate["allowed"] for candidate in candidates)
    ):
        from routinekeel_contracts.errors import StudioError

        from .toolchain_plan import chain_candidate, observed_tools, search_toolchains

        operations = list(observed_tools(workspace, inventory))
        if selected_plan is not None:
            result = {"status": "proposed", "plans": [selected_plan], "evaluated": 0}
        elif planning_search is not None:
            result = planning_search(key, node, rule, operations, snapshot, offline=offline)
        else:
            result = search_toolchains(node, rule, operations, offline=offline)
        compiled, failures = [], []
        for plan in result["plans"]:
            try:
                candidate, binding = chain_candidate(
                    node,
                    rule,
                    plan,
                    operations,
                    workflow,
                    workspace,
                    offline=offline,
                )
                if candidate["adapter"] in matches:
                    raise FlowError(
                        "PATTERN_DEPENDENCY_CONFLICT", "工具鏈與現有 Adapter 識別重複。"
                    )
            except (FlowError, StudioError) as error:
                failures.append(
                    {"plan_id": plan["plan_id"], "code": error.code, "reason": str(error)}
                )
                continue
            compiled.append(candidate["toolchain_plan"])
            candidates.append(candidate)
            matches[candidate["adapter"]] = (candidate, binding)
        planning = {**result, "plans": compiled, "observation_id": snapshot["id"]}
        if compiled and result["status"] == "no_chain":
            planning["status"] = "proposed"
        if failures:
            planning["rejections"] = failures
            if result["status"] == "proposed" and not compiled:
                planning["status"] = "compile_blocked"
    candidates.sort(
        key=lambda row: (
            not row["allowed"],
            row["locus"] != "local_runtime",
            row["cost_micro_usd"],
            row["adapter"],
        )
    )
    if any(candidate["allowed"] for candidate in candidates):
        status, code = "needs_qualification", "BINDING_NEEDS_QUALIFICATION"
    elif candidates:
        status, code = "needs_permission", "PERMISSION_DENIED"
    elif rule.portability == "unresolved":
        status, code = "blocked", "CAPABILITY_UNAVAILABLE"
    elif rule.portability == "pinned":
        status, code = "needs_installation", "PINNED_DEPENDENCY_MISSING"
    elif not rule.required:
        status, code = "blocked", "OPTIONAL_DECISION_REQUIRED"
    elif node.capability_requirement is not None and snapshot["status"] == "current":
        code = (
            "CAPABILITY_UNAVAILABLE"
            if any(row["code"] == "DEPENDENCY_NOT_INSTALLED" for row in rejected)
            else "NO_CANDIDATE"
        )
        status = "needs_installation" if code == "CAPABILITY_UNAVAILABLE" else "blocked"
    else:
        status, code = "needs_installation", "CAPABILITY_UNAVAILABLE"
    return {
        "node": key,
        "requirement_id": rule.id,
        "capability": rule.capability,
        "capability_version": rule.version,
        "required": rule.required,
        "portability": rule.portability,
        "status": status,
        "code": code,
        "candidates": candidates,
        "automatic_candidates": [
            item["adapter"]
            for item in candidates
            if automatic_probe(item, matches[item["adapter"]][1])
        ],
        "installation_allowed": False,
        "catalog_unavailable": snapshot["status"] != "current",
        "observation": snapshot,
        "rejections": rejected,
        "fallback_contract": rule.fallback_contract,
        **({"toolchain_planning": planning} if planning is not None else {}),
    }, matches
