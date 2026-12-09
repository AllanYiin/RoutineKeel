"""Emit Studio WorkflowIR 1.0 and tool signatures for the host-assisted lowering."""

import hashlib
import json

from ..runtime import digest

POLICY_VERSION = "blueprint-ir-record/1"


def check_with_studio(ir, registry, package=None, *, package_bytes=None):
    """Verify a package directory or its in-memory manifest, wheel and module."""
    try:
        from routinekeel_contracts.errors import StudioError
        from routinekeel_contracts.execution_review import step_paths
        from routinekeel_contracts.graph import Task
        from routinekeel_contracts.graph_validator import validate_blueprint
        from routinekeel_contracts.models import ToolSignature
        from routinekeel_contracts.package import (
            read_package_bytes,
            verify_package_bytes,
        )
        from routinekeel_contracts.validator import validate_ir
    except ImportError:
        return {"policy_version": POLICY_VERSION, "status": "NOT_RUN", "reason": "缺少必要的契約驗證器"}

    def check_registry(value):
        if is_graph:
            graph, _ = validate_blueprint(ir)
            if set(value["bindings"]) != {path for path, node in step_paths(graph) if isinstance(node, Task)}:
                raise StudioError("CONTRACT_MISMATCH", "Graph 與能力綁定不符")
        else:
            validate_ir(ir, {key: ToolSignature.model_validate(tool) for key, tool in value["tools"].items()})

    try:
        is_graph = ir.get("blueprint_schema_version") == 2
        if registry is not None:
            check_registry(registry)
        if package_bytes is None:
            manifest, wheel = read_package_bytes(package)
            module = manifest.get("module")
        else:
            manifest, wheel, module = package_bytes
        prefix = f"{module}/"
        needed = ["plan.json", "source.blueprint", "adapter.py"] if is_graph else []
        if registry is None:
            needed.append("tool-signatures.json")
        members = verify_package_bytes(manifest, wheel, members=[prefix + name for name in needed])
        if registry is None:
            registry = json.loads(members[prefix + "tool-signatures.json"])
            check_registry(registry)
        if is_graph:
            from .adapter import ADAPTER_SOURCE, PENDING_ADAPTER_SOURCE

            plan = json.loads(members[prefix + "plan.json"])
            pending = plan.get("pending_bindings") is True
            adapter = PENDING_ADAPTER_SOURCE if pending else ADAPTER_SOURCE
            if (plan.get("format") != 2 or plan.get("graph") != ir or plan.get("graph_hash") != digest(ir)
                    or plan.get("bindings_hash") != digest(registry["bindings"])
                    or plan.get("source_hash") != hashlib.sha256(members[prefix + "source.blueprint"]).hexdigest()
                    or members[prefix + "adapter.py"] != adapter
                    or pending and any(value != {"provider": "awaiting_binding"} for value in registry["bindings"].values())):
                raise StudioError("CONTRACT_MISMATCH", "安裝包與已驗證藍圖、綁定或受控執行器不同")
    except StudioError as exc:
        return {"policy_version": POLICY_VERSION, "status": "FAIL", "reason": exc.code}
    except Exception as exc:  # noqa: BLE001 -- any unexpected verifier failure blocks installation
        return {"policy_version": POLICY_VERSION, "status": "FAIL", "reason": type(exc).__name__}
    return {"policy_version": POLICY_VERSION, "status": "PASS"}


def studio_ir(source, plan):
    schemas = plan["contracts"]
    ports = {}

    def port(name):
        key = "p_" + digest(name)[:16]
        ports[key] = name
        schema = schemas.get(name, {}).get("schema", {})
        kind = schema.get("type", "string")
        return key, {
            "type": kind,
            "required": True,
            "schema_id": "s_" + digest(schema)[:16],
        }

    inputs = dict(port(n) for n in plan["inputs"])
    refs = {n: "input://" + port(n)[0] for n in plan["inputs"]}
    signatures, nodes, evidence = {}, [], []
    platforms = ["windows", "macos", "linux"]
    for i, step in enumerate(plan["steps"]):
        node_id = f"step_{i + 1}"
        tool = "blueprint." + node_id
        kind = {"host": "model_inference", "human": "human_approval"}.get(
            step["mode"], "deterministic"
        )
        side = "external" if step["mode"] == "external" else "local_write"
        in_ports = dict(port(n) for n in step["inputs"])
        out_ports = dict(port(n) for n in step["outputs"])
        bindings = {
            port(n)[0]: {"source": refs[n], "port": port(n)[1]} for n in step["inputs"]
        }
        for name in step["outputs"]:
            refs[name] = f"artifact://{node_id}/" + port(name)[0]
        signature = {
            "tool_id": tool,
            "version": "1.0.0",
            "inputs": in_ports,
            "outputs": out_ports,
            "kind": kind,
            "side_effects": side,
            "platforms": platforms,
        }
        signatures[tool + "@1.0.0"] = signature
        evidence.append(
            {
                "id": node_id,
                "source_id": plan["source_hash"],
                "source_version": 1,
                "evidence_locator": f"workflow.definition.json#/steps/{i}",
                "claim": step["title"],
                "confidence_label": "observed",
            }
        )
        nodes.append(
            {
                "id": node_id,
                "kind": kind,
                "tool": tool,
                "tool_version": "1.0.0",
                "depends_on": [nodes[-1]["id"]] if nodes else [],
                "inputs": bindings,
                "outputs": out_ports,
                "parameters": {
                    "source_step": step["id"],
                    "recipe_hash": digest(step),
                    "review": step["review"],
                },
                "preconditions": [],
                "postconditions": [
                    {"operator": "exists", "reference": refs[n]}
                    for n in step["outputs"]
                ],
                "side_effects": side,
                "retry_policy": {"mode": "never", "max_attempts": 1},
                "cache_policy": {"mode": "none", "fingerprint_fields": []},
                "platform_requirements": platforms,
                "resources": {"network": False, "disk_mb": 0, "memory_mb": 0},
                "timeout_seconds": 120,
                "evidence_refs": [node_id],
            }
        )
    ir = {
        "ir_version": "1.0",
        "workflow_id": plan["workflow"],
        "revision": 1,
        "goal": {
            "description": source["manifest"]["title"],
            "success_criteria": plan["final_outputs"],
        },
        "inputs": inputs,
        "secrets": [],
        "nodes": nodes,
        "outputs": {port(n)[0]: refs[n] for n in plan["final_outputs"]},
        "evidence": evidence,
    }
    return ir, {"ports": ports, "tools": signatures}
