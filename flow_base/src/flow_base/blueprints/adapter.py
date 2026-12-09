"""Trusted adapter shared by installed blueprint wheels; wheel data is never executable source."""

import shutil

from ..contracts import Workflow
from ..engine import Adapter as BaseAdapter
from ..outputs import reject_links
from ..runtime import FlowError, atomic_copy, atomic_json, digest, read_json
from .recipe import local_operations
from .sessions import Assets, Session, refs
from .source import require

ADAPTER_SOURCE = b"""from pathlib import Path
from flow_base.blueprints.adapter import BlueprintAdapter

class Adapter(BlueprintAdapter):
    package = Path(__file__).parent
"""
PENDING_ADAPTER_SOURCE = b"""from pathlib import Path
from flow_base.blueprints.adapter import PendingBlueprintAdapter

class Adapter(PendingBlueprintAdapter):
    package = Path(__file__).parent
"""


def workflow_module(workflow_id):
    if "-" in workflow_id:
        # Reserve the 0 prefix and escape both separators.
        return "rk_bp_0" + workflow_id.replace("_", "_u").replace("-", "_h")
    return "rk_bp_" + workflow_id


class BlueprintAdapter(BaseAdapter):
    package = None

    def __init__(self, package=None, *, plan=None):
        if package is not None:
            self.package = package
        self.plan_data = read_json(self.package / "plan.json") if plan is None else plan
        self.handlers = {"blueprint.advance": self.run_step}

    def configuration(self, overrides):
        require(not overrides, "請在本次輸入的 config 提供流程設定")
        return Workflow.model_validate(
            {
                "id": self.plan_data["workflow"],
                "steps": [
                    {
                        "id": "advance",
                        "handler": "blueprint.advance",
                        "cacheable": False,
                        "side_effects": "local_write",
                    }
                ],
            }
        )

    def binding_path(self, runtime):
        path = runtime.home / "blueprint_bindings" / (digest(self.plan_data) + ".json")
        reject_links(path)
        return path

    def verify(self, runtime, workflow):
        if self.plan_data["format"]==2:
            from ..graph.capabilities import resolve_graph
            path=self.binding_path(runtime)
            stored = read_json(path) if path.is_file() else None
            live = resolve_graph(
                self.plan_data["graph"], runtime.workspace_root, admission=stored, allow_waiting=True
            )
            intact = stored is not None and digest(stored) == self.plan_data["bindings_hash"]
            ok = intact and live["status"] == "ready" and live["fingerprint"] == self.plan_data["capability_fingerprint"]
            return {"ok": ok, "profile": "core", "missing": [] if ok else ["graph_bindings"],
                    **({"recoverable_bindings": True} if intact and not ok else {})}
        installed = local_operations()
        missing = {
            n["operation"]
            for n in self.plan_data["steps"]
            if n["operation"]
            and (
                n["operation"] not in installed
                or installed[n["operation"]].dist.version != n["operation_version"]
            )
        }
        path = self.binding_path(runtime)
        if not path.is_file():
            missing.add("host_bindings")
        else:
            for b in read_json(path).values():
                missing.update(
                    cmd for cmd in b.get("executables", []) if shutil.which(cmd) is None
                )
        return {"ok": not missing, "profile": "core", "missing": sorted(missing)}

    def plan(self, runtime, workflow, source=None, output=None):
        result = super().plan(runtime, workflow, source, output)
        preflight = self.verify(runtime, workflow)
        if not preflight["ok"]:
            from ..core.run_context import current

            recoverable = preflight.get("recoverable_bindings", False)
            if not recoverable or current(runtime) is None:
                result["blocked"].append({"code": "DEPENDENCY_UNAVAILABLE", "missing": preflight["missing"],
                                          **({"recoverable_bindings": True} if recoverable else {})})
        return result

    def run_step(self, ctx, step, dependencies, target):
        require(ctx.source.stat().st_size <= 1024**2, "工作輸入描述超過 1 MiB")
        request = read_json(ctx.source)
        plan = self.plan_data
        session_type=Session
        if plan["format"]==2:
            from ..graph.session import GraphSession
            session_type=GraphSession
        if plan["format"] == 2 and "rebind_activation" in request:
            session = session_type(ctx.runtime, "job_" + ctx.run_id.removeprefix("run_"))
            state = read_json(session.path)
            require(state.get("lineage", {}).get("scope_hash") == request["rebind_activation"]
                    and state["run_id"] == ctx.run_id and state["plan_hash"] == digest(plan),
                    "續做憑據與已啟用的 Run 不符。")
            result = session.interact("next", {}, workflow=plan["workflow"])
        elif "session_id" in request:
            session = session_type(ctx.runtime, request["session_id"])
            require(digest(plan)==digest(read_json(session.path)["plan"]),"工作執行版本已變更")
            result = session.interact("next", {}, workflow=plan["workflow"])
        else:
            bindings_path = self.binding_path(ctx.runtime)
            require(bindings_path.is_file(), "請先在此工作區完成工具綁定與驗證")
            bindings = read_json(bindings_path)
            result = session_type.begin(
                ctx.runtime,
                plan,
                request,
                ctx.source.parent,
                bindings,
                key=ctx.run_id.removeprefix("run_"),
                **({"offline": ctx.offline, "run_id": ctx.run_id} if plan["format"] == 2 else {}),
            )
        self.assets = Assets(ctx.runtime)
        atomic_json(target, result)
        return target

    def publish_outputs(self, terminal, output, workflow):
        from routinekeel_contracts.base_steps import DESIGN_KEY

        response = read_json(terminal)
        outputs = response.get("outputs")
        versioned_delivery = (
            self.plan_data["format"] == 2
            and DESIGN_KEY in self.plan_data["graph"]["quality_contract"]
        )
        if versioned_delivery:
            from ..outputs import clear_previous_named_results

            clear_previous_named_results(output)
        if outputs is not None:
            folder = output / "artifacts"
            atomic_json(folder / "results.json", outputs)
            for token in set(refs(outputs)):
                asset = self.assets.resolve(token)
                atomic_copy(asset, folder / asset.name)
        status = response["status"] if response["status"] in {"failed","cancelled"} else (
            "complete" if outputs is not None else "review_required"
        )
        report = {"status":status,"blueprint":response}
        if self.plan_data["format"]==2:
            business = response.get("result_status","not_evaluated")
            report.update(status=business if outputs is not None else status, graph_result_status=business,
                          graph_delivery_status="eligible" if business=="accepted" else "withheld")
            if versioned_delivery:
                from ..core.run_context import current
                from ..outputs import prepare_result_delivery

                delivery = prepare_result_delivery(output, current().run_id, outputs if business == "accepted" else None)
                if delivery:
                    report["result_delivery"] = delivery
        return report


class PendingBlueprintAdapter(BlueprintAdapter):
    """Discover the installed version while keeping every execution entry closed."""

    def _delegate(self, runtime):
        from .activation import read_activation

        plan = read_activation(runtime, self.plan_data)
        return BlueprintAdapter(self.package, plan=plan) if plan is not None else None

    def verify(self, runtime, workflow):
        delegate = self._delegate(runtime)
        if delegate is not None:
            return delegate.verify(runtime, workflow)
        return {"ok": False, "profile": "core", "missing": ["workflow_activation"], "code": "WORKFLOW_NOT_READY"}

    def plan(self, runtime, workflow, source=None, output=None):
        delegate = self._delegate(runtime)
        if delegate is not None:
            return delegate.plan(runtime, workflow, source, output)
        plan = BaseAdapter.plan(self, runtime, workflow, source, output)
        plan["blocked"].append({"code": "WORKFLOW_NOT_READY", "missing": ["workflow_activation"]})
        plan["ready_to_prepare"] = False
        return plan

    def require_activation(self, runtime):
        if self._delegate(runtime) is None:
            raise FlowError("WORKFLOW_NOT_READY", "流程已安裝，等待必要能力通過驗證。")

    def pre_run(self, runtime, workflow, source, offline):
        self.require_activation(runtime)

    def run_step(self, ctx, step, dependencies, target):
        delegate = self._delegate(ctx.runtime)
        if delegate is None:
            raise FlowError("WORKFLOW_NOT_READY", "流程已安裝，等待必要能力通過驗證。")
        result = delegate.run_step(ctx, step, dependencies, target)
        self.assets = delegate.assets
        return result
