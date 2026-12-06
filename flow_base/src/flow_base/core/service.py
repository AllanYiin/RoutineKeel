"""Local WorkflowService shared by CLI and optional adapters; no HTTP server."""
from __future__ import annotations

from pathlib import Path

from ..package_updates import package_operation
from ..runtime import FlowError
from ..workspace import Workspace
from . import service_design, service_execution, service_packages, service_queries
from .service_queries import RUN_ID
from .types import (
    PlanRequest,
    PlanResult,
    StartRequest,
    StartResult,
    SubmitRequest,
    SubmitResult,
)

__all__ = ["RUN_ID", "PlanRequest", "PlanResult", "StartRequest", "StartResult", "SubmitRequest", "SubmitResult",
           "WorkflowService"]


class WorkflowService:
    contract_version = '1.0'

    def __init__(self, project_path, *, authorized_external_paths=(), user_turn_source=None):
        self.workspace = project_path if isinstance(project_path, Workspace) else Workspace(Path(project_path))
        self.user_turn_source = user_turn_source
        def authorized(path):
            candidate = Path(path).expanduser()
            return (candidate if candidate.is_absolute() else self.workspace.root / candidate).resolve()
        self.authorized_external_paths = frozenset(authorized(path)
                                                    for path in authorized_external_paths if path is not None)

    def open_project(self, project_path):
        """Select a local workspace without creating state or loading task code."""
        self.workspace = Workspace(Path(project_path))
        self.authorized_external_paths = frozenset()
        tasks = self.workspace.discover(read_only=True)
        return {'contract_version': self.contract_version, 'project_path': str(self.workspace.root),
                'exists': self.workspace.root.is_dir(), 'workflow_count': len(tasks)}

    def doctor(self):
        return service_queries.doctor(self)

    def workflow_timeline(self, *, work_id=None, execution_id=None, run_id=None, version_reference=None,
                          cursor=None, limit=50):
        return service_queries.workflow_timeline(
            self, work_id=work_id, execution_id=execution_id, run_id=run_id,
            version_reference=version_reference, cursor=cursor, limit=limit,
        )

    def list_workflows(self):
        return service_queries.list_workflows(self)

    @property
    def workflow_tools(self):
        from ..dynamic_tools.registry import WorkflowToolRegistry

        return WorkflowToolRegistry(self.workspace)

    @property
    def prompt_tool_loader(self):
        from ..adapters.prompt_tool_loading import PromptToolLoader

        return PromptToolLoader(self)

    @property
    def prompt_cache(self):
        from ..efficiency.prompt_cache import PromptCacheStore

        return PromptCacheStore(self.workspace)

    def plan_workflow_tool(self, tool_ref, contract_sha256, arguments, *, case_id=None):
        from ..dynamic_tools.invocation import plan_workflow_tool

        return plan_workflow_tool(self, tool_ref, contract_sha256, arguments, case_id)

    @package_operation
    def submit_workflow_tool(self, tool_ref, contract_sha256, execution_spec_hash, scope_sha256, arguments, *, case_id=None,
                             repeat=False):
        from ..dynamic_tools.invocation import submit_workflow_tool

        return submit_workflow_tool(self, tool_ref, contract_sha256, execution_spec_hash, scope_sha256, arguments,
                                    case_id, repeat=repeat)

    def agent_workflow(self, **identifiers):
        if identifiers.get("case_action") is not None:
            from .conversation_cases import case_view
            return case_view(self, identifiers["case_action"], case_id=identifiers.get("case_id"),
                             work_id=identifiers.get("work_id"), workflow_id=identifiers.get("workflow_id"))
        return service_design.agent_workflow(self, **{
            key: value for key, value in identifiers.items() if key in {"execution_id", "session_id", "proposal_id"}
        })

    def _preflight_archive(self, archive):
        return service_packages._preflight_archive(self, archive)

    def workflow_preflight(self, archive):
        return service_packages.workflow_preflight(self, archive)

    def evidence_bundle(self, operation, *, run_id=None, format='json', omit=(), destination=None,
                        scope_sha256=None, proof=None, bundle=None, artifacts=None, release_asset=None,
                        trusted_root=None, expected_sha256=None):
        return service_queries.evidence_bundle(
            self, operation, run_id=run_id, format=format, omit=omit, destination=destination,
            scope_sha256=scope_sha256, proof=proof, bundle=bundle, artifacts=artifacts,
            release_asset=release_asset, trusted_root=trusted_root,
            expected_sha256=expected_sha256,
        )

    def preflight_install_sha256(self, archive, expected):
        return service_packages.preflight_install_sha256(self, archive, expected)

    def install_workflow(self, *, archive=None, draft_id=None, resolution=None, cases=None,
                         build_id=None, install_hash=None, member=None, offset=0, _approval=None,
                         preflight_sha256=None):
        return service_packages.install_workflow(
            self, archive=archive, draft_id=draft_id, resolution=resolution, cases=cases,
            build_id=build_id, install_hash=install_hash, member=member, offset=offset,
            _approval=_approval, preflight_sha256=preflight_sha256,
        )

    def blueprint_completion(self, operation, work_id=None, payload=None):
        return service_design.blueprint_completion(self, operation, work_id, payload)

    def workflow_design(self, operation, work_id=None, payload=None):
        return service_design.workflow_design(self, operation, work_id, payload)

    def resolve_blueprint_capabilities(self, draft_id, *, offline=False, planning_search=None):
        return service_design.resolve_blueprint_capabilities(
            self, draft_id, offline=offline, planning_search=planning_search,
        )

    def _blueprint_readiness(self, draft_id, *, offline=False, planning_search=None, tool_snapshot=None,
                             defer_case_acceptance=False):
        return service_design._blueprint_readiness(
            self, draft_id, offline=offline, planning_search=planning_search, tool_snapshot=tool_snapshot,
            defer_case_acceptance=defer_case_acceptance,
        )

    def preview_binding_qualification(self, draft_id, selections):
        return service_design.preview_binding_qualification(self, draft_id, selections)

    @package_operation
    def qualify_blueprint_bindings(self, draft_id, selections, review):
        return service_design.qualify_blueprint_bindings(self, draft_id, selections, review)

    def preview_blueprint_degradation(self, source_draft_id, draft_id):
        return service_design.preview_blueprint_degradation(self, source_draft_id, draft_id)

    @package_operation
    def approve_blueprint_degradation(self, source_draft_id, draft_id, review):
        return service_design.approve_blueprint_degradation(self, source_draft_id, draft_id, review)

    def workflow_evolution(self, session_id, operation, payload=None):
        return service_design.workflow_evolution(self, session_id, operation, payload)

    def workflow_quality(self,session_id,operation="preview",payload=None):
        return service_design.workflow_quality(self, session_id, operation, payload)

    def blueprint_task(self, session_id, operation='next', payload=None):
        return service_design.blueprint_task(self, session_id, operation, payload)

    def preview_workflow_update(self, archive, *, task=None):
        return service_packages.preview_workflow_update(self, archive, task=task)

    def update_workflow(self, archive, *, plan_hash, task=None):
        return service_packages.update_workflow(self, archive, plan_hash=plan_hash, task=task)

    def rollback_workflow_update(self, update_id):
        return service_packages.rollback_workflow_update(self, update_id)

    def recover_workflow_update(self):
        return service_packages.recover_workflow_update(self)

    def describe_workflow(self, workflow_id):
        return service_queries.describe_workflow(self, workflow_id)

    def history(self, task=None, limit=30):
        return service_queries.history(self, task, limit)

    @package_operation
    def prepare_workflow(self, task_id, *, overrides=None, offline=False):
        return service_execution.prepare_workflow(self, task_id, overrides=overrides, offline=offline)

    @package_operation
    def verify_workflow(self, task_id, *, overrides=None):
        return service_execution.verify_workflow(self, task_id, overrides=overrides)

    @package_operation
    def launch_prepare(self, task_id, *, overrides=None, offline=False):
        """Prepare and verify one configured workflow for an interactive launcher."""
        return service_execution.launch_prepare(self, task_id, overrides=overrides, offline=offline)

    @package_operation
    def demo_workflow(self, task_id, output, *, overrides=None):
        return service_execution.demo_workflow(self, task_id, output, overrides=overrides)

    @package_operation
    def invoke_action(self, task_id, name, parameters):
        return service_execution.invoke_action(self, task_id, name, parameters)

    @package_operation
    def transfer_cache(self, task_id, *, direction, source=None, output=None, resources=None, overrides=None):
        return service_packages.transfer_cache(
            self, task_id, direction=direction, source=source, output=output,
            resources=resources, overrides=overrides,
        )

    def _path(self, value, *, allow_external):
        if value is None:
            return None
        path = Path(value).expanduser()
        path = (path if path.is_absolute() else self.workspace.root / path).resolve()
        if not path.is_relative_to(self.workspace.root) and not (
                allow_external and path in self.authorized_external_paths):
            raise FlowError('PERMISSION_DENIED', 'Service 未授權讀寫工作區以外的路徑')
        return path

    def plan_workflow(self, request):
        return service_execution.plan_workflow(self, request)

    @package_operation
    def start_workflow(self, request):
        return service_execution.start_workflow(self, request)

    def submit_workflow(self, request):
        """Validate, persist and return an ID without launching code in this process."""
        return service_execution.submit_workflow(self, request)

    @package_operation
    def _submit_workflow(self, request):
        return service_execution._submit_workflow(self, request)

    def get_workflow_status(self, execution_id):
        return service_queries.get_workflow_status(self, execution_id)

    def get_workflow_result(self, execution_id):
        return service_queries.get_workflow_result(self, execution_id)

    def cancel_workflow(self, execution_id):
        return service_execution.cancel_workflow(self, execution_id)

    @package_operation
    def run_workflow_sync(self, request):
        return service_execution.run_workflow_sync(self, request)

    def _run_workflow_sync(self, request):
        return service_execution._run_workflow_sync(self, request)

    def _read_run(self, run_id, query):
        return service_queries._read_run(self, run_id, query)

    def _known_run(self, run_id):
        return service_queries._known_run(self, run_id)

    def get_run_status(self, run_id):
        return service_queries.get_run_status(self, run_id)

    def list_run_events(self, run_id, cursor=None, limit=100):
        return service_queries.list_run_events(self, run_id, cursor, limit)

    def inspect_efficiency(self, run_id=None, *, work_id=None, attempt_id=None, node_path=None, model_routing=None):
        return service_queries.inspect_efficiency(
            self, run_id, work_id=work_id, attempt_id=attempt_id, node_path=node_path,
            model_routing=model_routing,
        )

    def pending_dispatches(self, *, cursor=None, limit=100):
        return service_queries.pending_dispatches(self, cursor=cursor, limit=limit)

    def cancel_run(self, run_id, reason='user'):
        return service_execution.cancel_run(self, run_id, reason)

    def diagnose_run(self, run_id):
        return service_queries.diagnose_run(self, run_id)

    def list_run_artifacts(self, run_id):
        return service_queries.list_run_artifacts(self, run_id)

    def export_diagnostics(self, run_id, target, include_raw=False):
        return service_queries.export_diagnostics(self, run_id, target, include_raw)

    def retry_run(self, run_id, policy='safe'):
        return service_execution.retry_run(self, run_id, policy)
