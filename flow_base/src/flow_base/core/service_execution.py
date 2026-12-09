"""Workflow execution, queue mutations, cancellation and retry."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from ..runtime import FlowError, atomic_json, read_json
from .conversation_cases import check_request_case
from .types import (
    PlanRequest,
    PlanResult,
    StartRequest,
    StartResult,
    SubmitRequest,
    SubmitResult,
)


def _binding_drift_only(plan):
    blockers = plan.get('blocked') or []
    return blockers and all(item.get('code') == 'DEPENDENCY_UNAVAILABLE' and item.get('recoverable_bindings') is True
                            for item in blockers)


def _require_workflow_activation(plan):
    blockers = plan.get('blocked') or []
    if any(item.get('code') == 'WORKFLOW_NOT_READY' for item in blockers):
        raise FlowError('WORKFLOW_NOT_READY', '流程已安裝，等待必要能力通過驗證。', blockers=blockers)


def prepare_workflow(service, task_id, *, overrides=None, offline=False):
    task = service.workspace.task(task_id)
    adapter = task.load(service.workspace.runtime)
    workflow = task.configuration(service.workspace.runtime, overrides or {})
    return adapter.prepare(service.workspace.runtime, workflow, offline)


def verify_workflow(service, task_id, *, overrides=None):
    task = service.workspace.task(task_id)
    adapter = task.load(service.workspace.runtime)
    workflow = task.configuration(service.workspace.runtime, overrides or {})
    return adapter.verify(service.workspace.runtime, workflow)


def launch_prepare(service, task_id, *, overrides=None, offline=False):
    """Prepare and verify one configured workflow for an interactive launcher."""
    task = service.workspace.task(task_id)
    adapter = task.load(service.workspace.runtime)
    workflow = task.configuration(service.workspace.runtime, overrides or {})
    description = list(adapter.describe(workflow)) if hasattr(adapter, 'describe') else []
    prepared = adapter.prepare(service.workspace.runtime, workflow, offline)
    verified = adapter.verify(service.workspace.runtime, workflow)
    if prepared.get('ok') is False or verified.get('ok') is False:
        raise FlowError('TASK_PREPARE', '流程環境驗證未通過', verification=verified)
    return {'description': description, 'prepared': prepared, 'verified': verified}


def demo_workflow(service, task_id, output, *, overrides=None):
    from ..engine import run_demo
    task = service.workspace.task(task_id)
    adapter = task.load(service.workspace.runtime)
    task.configuration(service.workspace.runtime, overrides or {})
    if not hasattr(adapter, 'demo'):
        raise FlowError('TASK_CAPABILITY', '此流程沒有示範能力')
    return run_demo(service.workspace.runtime, task, service._path(output, allow_external=True))


def invoke_action(service, task_id, name, parameters):
    if not isinstance(parameters, dict):
        raise FlowError('TASK_ACTION_PARAMETERS', '能力參數必須是 JSON object')
    task = service.workspace.task(task_id)
    return task.invoke_action(service.workspace.runtime, name, parameters)


def plan_workflow(service, request):
    request = PlanRequest.model_validate(request)
    case = check_request_case(service, request)
    source = service._path(request.source, allow_external=request.allow_external_paths)
    output = service._path(request.output, allow_external=request.allow_external_paths)
    try:
        json.dumps(request.overrides, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise FlowError('INVALID_CONFIGURATION', '計畫參數必須是可序列化的 JSON') from exc
    payload = {'workspace': str(service.workspace.root), 'task': request.task,
               'source': str(source) if source is not None else None,
               'output': str(output) if output is not None else None,
               'overrides': request.overrides, 'offline': request.offline}
    from ..execution.process import worker_environment
    with tempfile.TemporaryDirectory(prefix='routinekeel-service-plan-') as temporary:
        folder = Path(temporary)
        input_path, output_path = folder / 'request.json', folder / 'response.json'
        atomic_json(input_path, payload)
        env = worker_environment()
        env['FLOW_BASE_PLAN_READ_ONLY'] = '1'
        if os.environ.get("ROUTINEKEEL_HOST_CATALOG") or os.environ.get("ROUTINEKEEL_HOST_SOURCES"):
            from ..graph.capabilities import plan_probe_catalog
            env.update(plan_probe_catalog(service.workspace,request.task,folder/"public-tool-descriptors.json"))
        process = subprocess.run([sys.executable, '-B', '-m', 'flow_base.core.plan_probe',
                                  '--request', str(input_path), '--response', str(output_path)],
                                 cwd=folder, env=env, capture_output=True, timeout=40, check=False)
        if not output_path.is_file():
            from ..diagnostics import redact

            raise FlowError('PLAN_PROBE_FAILED', '隔離計畫程序未回報結果', exit_code=process.returncode,
                            stderr=redact(process.stderr.decode('utf-8', 'replace')[-2000:]))
        response = read_json(output_path)
    if not response.get('ok'):
        error = response.get('error') or {}
        raise FlowError(error.get('code', 'PLAN_PROBE_FAILED'),
                        error.get('message', '計畫未能完成'), **(error.get('details') or {}))
    result = response['result']
    if case:
        plan = result['plan']
        plan["conversation_case"] = {"case_id": case["case_id"], "intent": case["intent"]}
        plan["next_actions"] = (
            [{**action, "arguments": {**action["arguments"], "case_id": case["case_id"]}}
             for action in plan.get("next_actions", [])]
            if case["intent"] == "formal" and not plan.get("blocked") else []
        )
    return PlanResult.model_validate(result)


def start_workflow(service, request):
    from ..execution.supervisor import start_detached
    from ..outputs import choose_output

    request = StartRequest.model_validate(request)
    case = check_request_case(service, request, dispatch=True)
    if case:
        raise FlowError("CONVERSATION_QUEUE_REQUIRED", "正式對話案件請使用持久化提交入口")
    planned = service.plan_workflow(PlanRequest(**request.model_dump(exclude={'idempotency_key', 'expected_spec_hash'})))
    _require_workflow_activation(planned.plan)
    if planned.plan.get('blocked') and not _binding_drift_only(planned.plan):
        raise FlowError('PREFLIGHT_BLOCKED', '請先處理計畫中的阻礙', blockers=planned.plan['blocked'])
    if planned.execution_spec_hash is None:
        raise FlowError('PREFLIGHT_BLOCKED', '缺少可驗證的輸入或執行規格')
    if request.expected_spec_hash and planned.execution_spec_hash != request.expected_spec_hash:
        raise FlowError('RUN_SPEC_MISMATCH', '輸入或設定已改變；請重新檢查計畫')
    task = service.workspace.task(request.task)
    source = service._path(request.source, allow_external=request.allow_external_paths)
    output = service._path(request.output, allow_external=request.allow_external_paths)
    resolved_output = choose_output(service.workspace.runtime, task, source, output)
    launched = start_detached(service.workspace, task, None, source, resolved_output,
                              overrides=request.overrides, offline=request.offline,
                              idempotency_key=request.idempotency_key,
                              spec_hash=planned.execution_spec_hash)
    return StartResult(run_id=launched['run_id'], status=launched['status'],
                       submitted_at=datetime.now(UTC).isoformat(),
                       execution_spec_hash=planned.execution_spec_hash)


def submit_workflow(service, request):
    """Validate, persist and return an ID without launching code in this process."""
    request = SubmitRequest.model_validate(request)
    # Reject unauthorized attachments/inputs before creating any workspace state.
    service._path(request.source, allow_external=request.allow_external_paths)
    service._path(request.output, allow_external=request.allow_external_paths)
    return service._submit_workflow(request)


def _submit_workflow(service, request, *, planned_result=None, workflow_tool=None):
    from .queue import QueueStore

    request = SubmitRequest.model_validate(request)
    case = check_request_case(service, request, dispatch=True)
    planned = planned_result if planned_result is not None else service.plan_workflow(PlanRequest(**request.model_dump(
        exclude={'idempotency_key', 'expected_spec_hash'})))
    _require_workflow_activation(planned.plan)
    if (planned.plan.get('blocked') or not planned.plan.get('ready_to_prepare')) and (
        case or not _binding_drift_only(planned.plan)
    ):
        raise FlowError('PREFLIGHT_BLOCKED', '請先處理計畫中的阻礙',
                        blockers=planned.plan.get('blocked') or [])
    if not planned.execution_spec_hash:
        raise FlowError('PREFLIGHT_BLOCKED', '缺少可驗證的執行規格')
    if request.expected_spec_hash and request.expected_spec_hash != planned.execution_spec_hash:
        raise FlowError('RUN_SPEC_MISMATCH', '輸入或設定已改變；請重新檢查計畫')
    if case and check_request_case(service, request, dispatch=True) != case:
        raise FlowError("HOST_USER_EVENT_REQUIRED", "派送前使用者事件已變更，請重新接續案件")
    source = service._path(request.source, allow_external=request.allow_external_paths)
    output = service._path(planned.plan.get('output'), allow_external=request.allow_external_paths)
    if source is None or not source.is_file() or output is None:
        raise FlowError('INPUT_NOT_FOUND', '請提供現有的輸入檔案與成果位置')
    if not source.is_relative_to(service.workspace.root) or not output.is_relative_to(service.workspace.root):
        raise FlowError('PERMISSION_DENIED', '跨程序佇列只接受工作區內檔案與成果路徑')
    row = QueueStore(service.workspace.runtime).submit(
        workflow_id=request.task, flow_id=planned.plan['flow_id'], source=source,
        output=output, overrides=request.overrides, offline=request.offline,
        spec_hash=planned.execution_spec_hash, idempotency_key=request.idempotency_key,
        conversation_case=(
            {key: case[key] for key in ("case_id", "intent", "work_id", "active_user_event_id", "codex_thread_id")
             if key in case}
            if case else None
        ), workflow_tool=workflow_tool)
    return SubmitResult(execution_id=row['execution_id'], receipt_id=row['receipt_id'], status=row['status'],
                        run_id=row['run_id'], submitted_at=row['submitted_at'],
                        execution_spec_hash=row['execution_spec_hash'],
                        poll_after_ms=None if row['status'] in {'succeeded','failed','interrupted','cancelled'} else 1000)


def cancel_workflow(service, execution_id):
    from .queue import QueueStore

    row = QueueStore(service.workspace.runtime).cancel(execution_id)
    if row['run_id'] and row['status'] == 'cancel_requested':
        try:
            service.cancel_run(row['run_id'])
        except FlowError as exc:
            if exc.code != 'STATE_CONFLICT':
                raise
    status = service.get_workflow_status(execution_id)
    return {'execution_id': execution_id, 'status': status['status'],
            'run_id': status['run_id'],
            'confirmed_stopped': status['status'] == 'cancelled'}


def run_workflow_sync(service, request):
    return service._run_workflow_sync(request)


def _run_workflow_sync(service, request):
    request = StartRequest.model_validate(request)
    case = check_request_case(service, request, dispatch=True)
    if case:
        raise FlowError("CONVERSATION_QUEUE_REQUIRED", "正式對話案件請使用持久化提交入口")
    return run_registered_workflow(service, request)


def run_registered_workflow(service, request):
    """Internal invocation after the entry point's submission or continuation authorization."""
    from ..blueprints.adapter import PendingBlueprintAdapter
    from ..engine import run_workflow

    source = service._path(request.source, allow_external=request.allow_external_paths)
    output = service._path(request.output, allow_external=request.allow_external_paths)
    task = service.workspace.task(request.task)
    workflow = task.configuration(service.workspace.runtime, request.overrides)
    adapter = task.load(service.workspace.runtime)
    if isinstance(adapter, PendingBlueprintAdapter):
        adapter.require_activation(service.workspace.runtime)
    return run_workflow(service.workspace.runtime, task, workflow, source, output, offline=request.offline)


def cancel_run(service, run_id, reason='user'):
    from .lifecycle import RunStore
    if reason not in {'user', 'shutdown', 'superseded'}:
        raise FlowError('INVALID_CONFIGURATION', '取消原因不在允許清單')
    service._known_run(run_id)
    store = RunStore(service.workspace.runtime)
    store.request_cancel(run_id)
    state = store.get(run_id)
    return {'run_id': run_id, 'status': state['execution_status'],
            'confirmed_stopped': state['execution_status'] == 'cancelled'}


def retry_run(service, run_id, policy='safe'):
    if policy != 'safe':
        raise FlowError('INVALID_CONFIGURATION', '只支援 safe 重試政策')
    service._known_run(run_id)
    status = service.get_run_status(run_id)
    if status['execution_status'] not in {'failed', 'interrupted'}:
        raise FlowError('STATE_CONFLICT', '只有失敗或中斷的 Run 可安全評估重試')
    if status['delivery_status'] == 'published':
        raise FlowError('RETRY_UNSAFE', '此 Run 已正式交付，不能把未知副作用當作安全重試')
    with closing(service.workspace.runtime.connect()) as db:
        row = db.execute('SELECT r.flow_id,r.job_id,r.output,f.task_id FROM runs r JOIN flows f ON f.flow_id=r.flow_id WHERE r.run_id=?',
                         (run_id,)).fetchone()
    if row is None or not row['job_id']:
        raise FlowError('RETRY_UNSAFE', '找不到原工作規格')
    snapshot_path = service.workspace.runtime.home / 'jobs' / row['flow_id'] / row['job_id'] / 'snapshot.json'
    try:
        snapshot = read_json(snapshot_path)
    except (OSError, ValueError) as exc:
        raise FlowError('RETRY_UNSAFE', '原執行快照不足，請重新計畫') from exc
    readonly_task = service.workspace.task(row['task_id'], read_only=True)
    if snapshot.get('task_hash') != readonly_task.fingerprint:
        raise FlowError('RETRY_UNSAFE', '流程套件版本已改變，請重新計畫')
    workflow = snapshot.get('workflow')
    if not isinstance(workflow, dict) or any(step.get('side_effects') in {'local_write','external'} or
                                              step.get('retry_policy') == 'none'
                                              for step in workflow.get('steps', [])):
        raise FlowError('RETRY_UNSAFE', '流程含副作用或禁止重試的步驟')
    location = snapshot.get('source') or {}
    relative = location.get('workspace_relative')
    if not relative or '..' in Path(relative).parts:
        raise FlowError('RETRY_UNSAFE', '外部輸入需要重新確認授權與規格')
    source = (service.workspace.root / relative).resolve()
    output = Path(row['output']).resolve()
    if not source.is_relative_to(service.workspace.root) or not output.is_relative_to(service.workspace.root):
        raise FlowError('RETRY_UNSAFE', '工作區以外路徑需要人工重新確認')
    retry_key = 'retry:' + run_id
    with closing(service.workspace.runtime.connect()) as db:
        prior = db.execute('SELECT run_id,execution_spec_hash FROM run_executions WHERE idempotency_key=?',
                           (retry_key,)).fetchone()
    if prior is not None:
        spec_file = service.workspace.runtime.home / 'run_specs' / f"{prior['run_id']}.json"
        try:
            submitted = read_json(spec_file)
        except (OSError, ValueError) as exc:
            raise FlowError('RETRY_UNSAFE', '重試 Run 的提交規格不可驗證') from exc
        if (prior['execution_spec_hash'] != status['execution_spec_hash'] or
                submitted.get('task') != row['task_id'] or
                submitted.get('source') != str(source) or
                submitted.get('output') != str(output) or
                submitted.get('overrides') != workflow):
            raise FlowError('IDEMPOTENCY_CONFLICT', '既有重試 Run 的規格與原 Run 不符')
        return StartResult(run_id=prior['run_id'],
                           status=service.get_run_status(prior['run_id'])['execution_status'],
                           submitted_at=datetime.now(UTC).isoformat(),
                           execution_spec_hash=prior['execution_spec_hash'])
    for offline in (False, True):
        planned = service.plan_workflow(PlanRequest(task=row['task_id'], source=source, output=output,
                                                  overrides=workflow, offline=offline))
        if planned.execution_spec_hash == status['execution_spec_hash'] and not planned.plan.get('blocked'):
            return service.start_workflow(StartRequest(task=row['task_id'], source=source, output=output,
                overrides=workflow, offline=offline, idempotency_key=retry_key,
                expected_spec_hash=status['execution_spec_hash']))
    raise FlowError('RETRY_UNSAFE', '輸入、設定或依賴已改變，請重新計畫後提交新 Run')
