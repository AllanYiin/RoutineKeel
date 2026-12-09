"""Facts about the interpreter actually resolving workspace bindings."""

import os
import platform
import sys
from collections import defaultdict
from datetime import UTC, datetime
from functools import cache
from pathlib import Path, PurePosixPath

from routinekeel_contracts.runtime_environment import python_in, workspace_environment

from .. import __version__
from ..outputs import reject_links
from ..runtime import FlowError, digest, existing_parent, free_bytes, memory_info


def binding_environment(workspace):
    root = Path(workspace).resolve()
    expected = workspace_environment(root)
    prefix = Path(sys.prefix).resolve()
    result = {
        "workspace": str(root),
        "python_executable": str(Path(sys.executable).absolute()),
        "python_prefix": str(prefix),
        "python_version": platform.python_version(),
        "flow_base_version": __version__,
        "platform": sys.platform,
        "architecture": platform.machine(),
        "expected_python": str(python_in(expected)) if expected else None,
        "status": "ready" if expected is None or expected.resolve() == prefix else "mismatch",
    }
    return {**result, "runtime_id": digest(result)}


def runtime_mismatch(environment):
    return {
        "node": "runtime", "tool": "flow_base", "code": "RUNTIME_MISMATCH",
        "reason": "目前 Python 與工作區的 Runtime 不符。請使用這個工作區的底座啟動器後重驗。",
        "expected_python": environment["expected_python"],
        "actual_python": environment["python_executable"],
    }


def _volume_path(root, name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or "\\" in name or ":" in name:
        raise FlowError("INVALID_CONFIGURATION", "容量需求的路徑須位於工作區。")
    target = root.joinpath(*relative.parts)
    reject_links(target)
    return existing_parent(target)


def capacity_observations(workspace, requirements):
    """Observe once per resource scope, then evaluate every declared threshold."""
    root = Path(workspace).resolve()
    observed_at = datetime.now(UTC).isoformat()
    observations = {}
    checks = []
    parallel = defaultdict(list)

    @cache
    def disk_scope(name):
        path = _volume_path(root, name)
        device = os.stat(path).st_dev
        return (f"disk:{device}" if device else f"disk:{path}"), path

    if not isinstance(requirements, list) or len(requirements) > 1024:
        raise FlowError("INVALID_CONFIGURATION", "容量需求須為至多 1024 筆條件。")
    for requirement in requirements:
        if not isinstance(requirement, dict):
            raise FlowError("INVALID_CONFIGURATION", "容量需求須為具名物件。")
        kind = requirement.get("resource")
        needed = requirement.get("minimum_bytes")
        node = requirement.get("node")
        group = requirement.get("parallel_group")
        if (type(needed) is not int or not 0 <= needed < 2**63 or not isinstance(node, str) or not node
                or (group is not None and (not isinstance(group, str) or not group))):
            raise FlowError("INVALID_CONFIGURATION", "容量需求缺少節點或有效門檻。")
        if kind == "memory":
            key = "memory"
            if key not in observations:
                memory = memory_info()
                observations[key] = {**memory, "scope": "active_runtime"}
        elif kind == "disk":
            name = requirement.get("path")
            if not isinstance(name, str) or not name:
                raise FlowError("INVALID_CONFIGURATION", "磁碟需求須指定工作區內的路徑。")
            try:
                key, path = disk_scope(name)
                if key not in observations:
                    observations[key] = {
                        "available": free_bytes(path), "scope": "current_account",
                        "path": str(path.relative_to(root)), "source": "filesystem",
                    }
            except OSError:
                key = f"disk:unavailable:{name}"
                observations[key] = {"available": None, "path": name, "source": "unknown"}
        else:
            raise FlowError("INVALID_CONFIGURATION", "容量需求須為記憶體或磁碟。")
        available = observations[key]["available"]
        checks.append({
            "node": node, "resource": kind, "minimum_bytes": needed,
            **({"path": requirement["path"]} if kind == "disk" else {}),
            "observation": key, **_capacity_result(available, needed),
        })
        if group is not None:
            parallel[group, key].append((node, needed))
    combined = []
    for (group, key), members in parallel.items():
        needed = sum(size for _, size in members)
        combined.append({
            "parallel_group": group, "nodes": [node for node, _ in members],
            "observation": key, "minimum_bytes": needed,
            **_capacity_result(observations[key]["available"], needed),
        })
    return {"observed_at": observed_at, "observations": observations, "checks": checks,
            "parallel_checks": combined}


def _capacity_result(available, needed):
    return {
        "available_bytes": available,
        "status": "unknown" if available is None else "supported" if available >= needed else "insufficient",
    }


def check_execution_capacity(workspace, graph, node, parallel_nodes):
    requirements = graph["provenance"].get("resource_requirements", [])
    affected = [row for row in requirements if row["node"] == node]
    if not affected:
        return
    groups = {row["parallel_group"] for row in affected if "parallel_group" in row}
    affected.extend(row for row in requirements
                    if row["node"] != node and row["node"] in parallel_nodes and row.get("parallel_group") in groups)
    result = capacity_observations(workspace, affected)
    insufficient = [
        row for row in (*result["checks"], *result["parallel_checks"])
        if row["status"] == "insufficient"
    ]
    if insufficient:
        raise FlowError("RESOURCE_LIMIT", "目前的磁碟空間或記憶體不足以啟動這個步驟。",
                        node=node, capacity=insufficient)


def basic_verification(workspace, graph, resolved, environment):
    capacity = capacity_observations(workspace, graph["provenance"].get("resource_requirements", []))
    tools = []
    for node, binding in sorted(resolved["bindings"].items()):
        provider = binding["provider"]
        model = binding.get("model_profile")
        if model:
            kind = "model_as_tool"
        elif provider == "desktop_host":
            kind = "mcp" if binding.get("source_id") else "tool_calling"
        else:
            kind = {"builtin": "operating_system", "native": "cli", "portable_local": "code_as_tool"}.get(
                provider, provider
            )
        tools.append({
            "node": node, "kind": kind, "tool": binding.get("tool"),
            "version": binding.get("version"),
            "status": "awaiting_binding" if provider == "awaiting_binding" else "contract_observed",
            "binding_sha256": digest(binding),
            **({"model": {key: model[key] for key in ("model", "digest", "device", "quantization_level", "size_bytes")
                          if key in model}} if model else {}),
            **({"pricing": binding.get("pricing") or {"status": "unknown"}}
               if binding.get("pricing") or (binding.get("resources") or {}).get("cost_micro_usd", 0) > 0 else {}),
            **({"connection_receipt": binding["receipt_id"], "connection_status": "catalog_observed"}
               if kind == "mcp" and binding.get("receipt_id") else {}),
        })
    return {
        "schema_version": 1, "environment": {
            "id": environment["runtime_id"], "os_version": platform.version(),
            "platform": environment["platform"], "architecture": environment["architecture"],
            "python": environment["python_version"], "status": environment["status"],
        },
        "capacity": capacity, "tools": tools,
    }
