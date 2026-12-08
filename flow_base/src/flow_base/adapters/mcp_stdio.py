"""Optional MCP stdio facade. WorkflowService owns every policy and state change."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from pydantic import ValidationError
from routinekeel_contracts.runtime_environment import product_upgrade_error

from .. import __version__
from ..blueprints.host_skill import ENTRY_INSTRUCTION
from ..core.service import WorkflowService
from ..core.types import PlanRequest, SubmitRequest
from ..observability.errors import explain_exception
from ..runtime import FlowError
from ..studio import StudioBridge

LOG = logging.getLogger(__name__)
SUBMISSION_ERRORS = {
    'payload_fields': '請依 host_contract 的定稿範例填寫欄位。question_id 和 scope_hash 須放在 answers。',
    'decision': '定稿 decision 須為 approve 或 decline。',
    'shown_diagram_sha256': '請重新展示這一版定稿的 Mermaid 流程圖。',
}


def create_server(workspace: Path | str, *, user_turn_source=None, workflow_tools=False,
                  named_workflow_tools=False, codex_host_tools=None):
    try:
        from mcp.server import MCPServer
    except ImportError as exc:
        raise FlowError('DEPENDENCY_UNAVAILABLE', 'MCP 選配套件未安裝；請安裝 flow_base[mcp]') from exc

    service = WorkflowService(workspace, user_turn_source=user_turn_source)
    studio = StudioBridge(service.workspace.root)
    if codex_host_tools is not None and user_turn_source is None:
        raise FlowError('INVALID_CONFIGURATION', 'Codex 派送須使用同一宿主的原生使用者事件。')

    @asynccontextmanager
    async def lifespan(server):
        try:
            if named_workflow_tools:
                from anyio import create_task_group

                async with create_task_group() as group:
                    group.start_soon(server.watch_catalog)
                    try:
                        yield
                    finally:
                        group.cancel_scope.cancel()
            else:
                yield
        finally:
            studio.close()

    def result(call, *, allow_pending=False):
        if not allow_pending and (error := product_upgrade_error(service.workspace.root)):
            return {'ok': False, 'error': {**error, 'error_id': None}}
        try:
            with studio.activate():
                return {'ok': True, 'result': call()}
        except FlowError as exc:
            explanation = explain_exception(exc)
            message = SUBMISSION_ERRORS.get(exc.details.get('submission_error'), explanation['user_message'])
            details = {}
            if exc.code == "WORKFLOW_NOT_READY" and service.user_turn_source is not None:
                from ..diagnostics import redact
                details = {"details": redact(exc.details)}
            return {'ok': False, 'error': {'code': exc.code,
                    'message': message,
                    'error_id': getattr(exc, 'error_id', None), **details}}
        except (ValidationError, ValueError, TypeError) as exc:
            LOG.info('MCP input rejected: %s', type(exc).__name__)
            return {'ok': False, 'error': {'code': 'INVALID_CONFIGURATION',
                    'message': '請檢查工具參數格式與必填欄位。', 'error_id': None}}
        except Exception as exc:
            LOG.exception('MCP tool failed: %s', type(exc).__name__)
            return {'ok': False, 'error': {'code': 'UNEXPECTED_INTERNAL_ERROR',
                    'message': '本機工具發生未預期錯誤；請查看本機診斷紀錄。', 'error_id': None}}

    options = {}
    server_type = MCPServer
    if named_workflow_tools:
        from .mcp_workflow_tools import NamedWorkflowServer

        server_type = NamedWorkflowServer
        options = {'service': service, 'envelope': result}
    server = server_type('RoutineKeel', version=__version__, instructions=(
        ENTRY_INSTRUCTION + ' '
        'Relay actual user replies through native questions or the same chat as text. '
        'Run a finalized workflow by workflow_id@version or use the installed workflow ID. '
        'Use authorized paths inside this local workspace.'
    ), lifespan=lifespan, **options)
    @server.tool()
    def doctor() -> dict:
        """Inspect local runtime, Worker leases, queued age, SQLite visibility, and product integrity."""
        return result(service.doctor, allow_pending=True)

    @server.tool()
    def workflow_timeline(work_id: str | None = None, execution_id: str | None = None, run_id: str | None = None,
                          version_reference: str | None = None, cursor: str | None = None, limit: int = 50) -> dict:
        """Read lifecycle evidence for exactly one work, execution, or Run ID."""
        return result(lambda: service.workflow_timeline(work_id=work_id, execution_id=execution_id,
                                                        run_id=run_id, version_reference=version_reference,
                                                        cursor=cursor, limit=limit),
                      allow_pending=True)

    @server.tool()
    def workflow_preflight(archive: str) -> dict:
        """Read a local workflow ZIP's compatibility and permission declarations without executing it."""
        return result(lambda: service.workflow_preflight(archive), allow_pending=True)

    @server.tool()
    def evidence_bundle(operation: str, run_id: str | None = None, format: str = 'json',
                        omit: list[str] | None = None, destination: str | None = None,
                        scope_sha256: str | None = None, proof: dict | None = None,
                        bundle: str | None = None, artifacts: dict[str, str] | None = None,
                        release_asset: str | None = None, trusted_root: str | None = None,
                        expected_sha256: str | None = None) -> dict:
        """Preview, export or verify a minimal local Run evidence bundle. Export requires the displayed scope hash."""
        return result(lambda: service.evidence_bundle(operation, run_id=run_id, format=format, omit=omit or (),
                      destination=destination, scope_sha256=scope_sha256, proof=proof, bundle=bundle,
                      artifacts=artifacts, release_asset=release_asset, trusted_root=trusted_root,
                      expected_sha256=expected_sha256), allow_pending=True)

    @server.tool()
    def list_workflows() -> dict:
        """List installed workflows in the selected local workspace."""
        return result(service.list_workflows)

    @server.tool()
    def describe_workflow(workflow_id: str) -> dict:
        """Describe one installed workflow and its declared capabilities."""
        return result(lambda: service.describe_workflow(workflow_id))

    if workflow_tools or named_workflow_tools:
        @server.tool()
        def search_workflow_tools(query: str | None = None, cursor: str | None = None, limit: int = 10) -> dict:
            """Find enabled workflow tool versions in this workspace without preparing or starting a Run."""
            return result(lambda: service.workflow_tools.search(query, cursor, limit))

        @server.tool()
        def describe_workflow_tool(tool_ref: str) -> dict:
            """Read the pinned input contract of one enabled workflow tool before preflight."""
            return result(lambda: service.workflow_tools.describe(tool_ref))

        @server.tool()
        def plan_workflow_tool(tool_ref: str, contract_sha256: str, arguments: dict, case_id: str | None = None) -> dict:
            """Preflight a pinned workflow tool using authorized workspace source and output paths."""
            return result(lambda: service.plan_workflow_tool(tool_ref, contract_sha256, arguments, case_id=case_id))

        @server.tool()
        def submit_workflow_tool(tool_ref: str, contract_sha256: str, execution_spec_hash: str, scope_sha256: str,
                                 arguments: dict, case_id: str | None = None, repeat: bool = False) -> dict:
            """Queue a verified workflow tool plan. Returns a durable execution and receipt ID."""
            return result(lambda: service.submit_workflow_tool(tool_ref, contract_sha256, execution_spec_hash,
                                                               scope_sha256, arguments, case_id=case_id, repeat=repeat))

    @server.tool()
    def install_workflow(archive: str | None = None, draft_id: str | None = None,
                         resolution: dict | None = None, cases: list[dict] | None = None,
                         build_id: str | None = None, install_hash: str | None = None,
                         member: str | None = None, offset: int = 0, preflight_sha256: str | None = None) -> dict:
        """Import a local workflow package, trial its configuration, or install a verified build by hash."""
        return result(lambda: service.install_workflow(archive=archive, draft_id=draft_id,
            resolution=resolution, cases=cases, build_id=build_id, install_hash=install_hash,
            member=member, offset=offset, preflight_sha256=preflight_sha256))

    @server.tool()
    def workflow_design(operation: str, work_id: str | None = None, payload: dict | None = None) -> dict:
        """Design, revise or deliver a workflow. Begin with host_contract and read the current skill_section."""
        return result(lambda: service.workflow_design(operation, work_id, payload))

    @server.tool()
    def workflow_task(session_id: str, operation: str = 'next', payload: dict | None = None) -> dict:
        """Read the next pinned task, claim an external action, submit evidence, or revise a step."""
        return result(lambda: service.blueprint_task(session_id, operation, payload))

    if codex_host_tools is not None:
        @server.tool()
        async def dispatch_codex_task(session_id: str, task_id: str, scope_hash: str) -> dict:
            """Dispatch the exact authorized pending task using this owning Codex host."""
            if error := product_upgrade_error(service.workspace.root):
                return {'ok': False, 'error': {**error, 'error_id': None}}
            try:
                with studio.activate():
                    dispatched = await codex_host_tools.dispatch(service, session_id, task_id, scope_hash)
                return {'ok': True, 'result': dispatched}
            except FlowError as exc:
                return {'ok': False, 'error': {'code': exc.code,
                        'message': explain_exception(exc)['user_message'],
                        'error_id': getattr(exc, 'error_id', None)}}

    @server.tool()
    def preview_workflow_update(archive: str, workflow_id: str | None = None) -> dict:
        """Inspect a user-provided workflow ZIP inside the workspace, without running its code."""
        return result(lambda: service.preview_workflow_update(archive, task=workflow_id))

    @server.tool()
    def update_workflow(archive: str, plan_hash: str, workflow_id: str | None = None) -> dict:
        """Apply the user's requested update with the preview plan_hash. Preserve local settings and outputs."""
        return result(lambda: service.update_workflow(archive, plan_hash=plan_hash, task=workflow_id))

    @server.tool()
    def rollback_workflow_update(update_id: str) -> dict:
        """Restore package files from one recorded update when the user requests rollback."""
        return result(lambda: service.rollback_workflow_update(update_id))

    @server.tool()
    def recover_workflow_update() -> dict:
        """Restore the old package after an interrupted update; never delete user data."""
        return result(service.recover_workflow_update)

    @server.tool()
    def plan_workflow(workflow_id: str, source: str | None = None, output: str | None = None,
                      overrides: dict | None = None, offline: bool = False, case_id: str | None = None) -> dict:
        """Preview a workflow without modifying workspace state."""
        return result(lambda: service.plan_workflow(PlanRequest(
            task=workflow_id, source=source, output=output,
            overrides=overrides or {}, offline=offline, case_id=case_id)).model_dump())

    @server.tool()
    def submit_workflow(workflow_id: str, source: str, output: str | None = None,
                        overrides: dict | None = None, offline: bool = False,
                        idempotency_key: str | None = None,
                        execution_spec_hash: str | None = None, case_id: str | None = None) -> dict:
        """Persist a queued request and return execution_id before any Run exists."""
        return result(lambda: service.submit_workflow(SubmitRequest(
            task=workflow_id, source=source, output=output, overrides=overrides or {},
            offline=offline, idempotency_key=idempotency_key,
            expected_spec_hash=execution_spec_hash, case_id=case_id)).model_dump())

    @server.tool()
    def get_workflow_status(execution_id: str) -> dict:
        """Read durable queue and Run state with an explicit execution_id."""
        return result(lambda: service.get_workflow_status(execution_id))

    @server.tool()
    def efficiency_inspect(run_id: str | None = None, work_id: str | None = None,
                           attempt_id: str | None = None, node_path: str | None = None,
                           model_routing: dict | None = None) -> dict:
        """Read Run, design work, or matched model-routing evidence from settled runs."""
        return result(lambda: service.inspect_efficiency(run_id, work_id=work_id,
                                                         attempt_id=attempt_id, node_path=node_path,
                                                         model_routing=model_routing))

    @server.tool()
    def efficiency_pending_dispatches(cursor: str | None = None, limit: int = 100) -> dict:
        """Read a recovery page of pending dispatches and their held budget."""
        return result(lambda: service.pending_dispatches(cursor=cursor, limit=limit))

    @server.tool()
    def get_workflow_result(execution_id: str) -> dict:
        """Return verified artifact metadata and human review status after completion."""
        return result(lambda: service.get_workflow_result(execution_id))

    @server.tool()
    def cancel_workflow(execution_id: str) -> dict:
        """Cancel queued work or request cooperative stop for an active Run."""
        return result(lambda: service.cancel_workflow(execution_id))

    from .studio_tools import register
    @server.tool()
    def agent_workflow(execution_id:str|None=None,session_id:str|None=None,proposal_id:str|None=None,
                       case_action:str|None=None,case_id:str|None=None,work_id:str|None=None,
                       workflow_id:str|None=None)->dict:
        """Discover installed workflows or reconnect to a persisted execution, job or version proposal."""
        return result(lambda:service.agent_workflow(execution_id=execution_id,session_id=session_id,
                                                    proposal_id=proposal_id,case_action=case_action,case_id=case_id,
                                                    work_id=work_id,workflow_id=workflow_id))

    @server.tool()
    def workflow_evolution(session_id: str, operation: str, payload: dict) -> dict:
        """Propose a workflow revision from feedback, compare candidates or record a desktop decision."""
        return result(lambda: service.workflow_evolution(session_id, operation, payload))

    @server.tool()
    def workflow_quality(session_id:str,operation:str="preview",payload:dict | None=None) -> dict:
        """Preview a graph result and record version-bound feedback from this desktop conversation."""
        return result(lambda:service.workflow_quality(session_id,operation,payload))
    register(server, service.workspace.root, result)
    return server


def run_stdio(workspace: Path | str, *, user_turn_source=None, workflow_tools=False,
              named_workflow_tools=False, codex_host_tools=None) -> None:
    create_server(workspace, user_turn_source=user_turn_source, workflow_tools=workflow_tools,
                  named_workflow_tools=named_workflow_tools, codex_host_tools=codex_host_tools).run(transport='stdio')
