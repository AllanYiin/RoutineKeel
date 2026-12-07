from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from pydantic import ValidationError

from flow_base.observability.recovery import SecondaryOperation

from . import __version__
from .core.service import WorkflowService
from .core.types import PlanRequest, StartRequest, SubmitRequest
from .diagnostics import cli_error
from .intent import Intent, local_intent, model_intent
from .observability.diagnostics import guard_secondary
from .runtime import FlowError, atomic_json, inspect_environment, read_json
from .workspace import Workspace


def parser():
    p = argparse.ArgumentParser(prog='flow_base', description='單一工作區、多個獨立工作流程。無參數啟動自然語言互動入口。')
    p.add_argument('--version', action='version', version=__version__)
    p.add_argument('--workspace', type=Path, help='工作區根目錄；啟動腳本會自動設定')
    commands = p.add_subparsers(dest='command')
    commands.add_parser('list', help='列出同層含 flow.json 的流程，不載入任務程式')
    commands.add_parser('ui', help='開啟本機圖形工作台；無圖形環境時仍可用 CLI')
    c = commands.add_parser('mcp-stdio', help='啟動可選的本機 MCP stdio 工具入口')
    c.add_argument('--workflow-tools', action='store_true', help='啟用工作流工具探索入口')
    c.add_argument('--named-workflow-tools', action='store_true', help='啟用可更新的具名工作流工具清單')
    c = commands.add_parser('workflow-tools', help='管理工作區的工作流工具登錄')
    controls = c.add_subparsers(dest='tool_operation', required=True)
    controls.add_parser('list', help='列出已登錄工具及可用狀態')
    action = controls.add_parser('preview', help='預覽已安裝的精確工作流版本')
    action.add_argument('workflow_reference')
    action = controls.add_parser('diagnose', help='查看工作流工具的提示快取用量證據')
    action.add_argument('--session-id')
    action.add_argument('--since')
    action.add_argument('--until')
    action = controls.add_parser('benchmark', help='重算已保存的同模型快取比較樣本')
    action.add_argument('samples', type=Path)
    action = controls.add_parser('enable', help='啟用已預覽的工作流工具契約')
    action.add_argument('workflow_reference')
    action.add_argument('--contract-sha256', required=True)
    action.add_argument('--record-version', required=True, type=int)
    for name, help_text in (('disable', '停用指定工具'), ('remove', '封存指定工具登錄')):
        action = controls.add_parser(name, help=help_text)
        action.add_argument('tool_ref')
        action.add_argument('--record-version', required=True, type=int)
    for name, help_text in (('plan', '預檢指定工作流工具'), ('submit', '依已查證的計畫入列')):
        action = controls.add_parser(name, help=help_text)
        action.add_argument('tool_ref')
        action.add_argument('--contract-sha256', required=True)
        action.add_argument('--input', required=True)
        action.add_argument('--output')
        action.add_argument('--case-id')
        action.add_argument('--online', action='store_true')
        if name == 'submit':
            action.add_argument('--execution-spec-hash', required=True)
            action.add_argument('--scope-sha256', required=True)
            action.add_argument('--repeat', action='store_true', help='沿可信的使用者重做指示開啟新操作')
    c = commands.add_parser('studio', help='桌面對話訪談、實際答覆與續編')
    c.add_argument('operation')
    c.add_argument('--payload', default='{}', help='操作參數 JSON')
    c = commands.add_parser('workflow-design', help='設計與定稿工作流，先用 host_contract 載入指引')
    c.add_argument('operation')
    c.add_argument('--work-id')
    guidance = c.add_mutually_exclusive_group()
    guidance.add_argument('--payload', type=Path, help='操作參數 JSON 檔')
    guidance.add_argument('--section', help='skill_section 的章節識別碼')
    c = commands.add_parser('queue-worker', help='另外啟動本機任務佇列 Worker；不由 MCP 派生')
    c.add_argument('--once', action='store_true', help='處理一件工作後退出；沒有工作時立即退出')
    c.add_argument('--poll-interval', type=float, default=0.5)
    c.add_argument('--idle-timeout', type=float, default=0.0, help='閒置多少秒後退出；0 表示持續等待')
    c = commands.add_parser('submit', help='驗證後把工作寫入持久化佇列，立即回傳 execution_id')
    c.add_argument('--task', required=True)
    c.add_argument('--input', type=Path, required=True)
    c.add_argument('--output', type=Path)
    c.add_argument('--config', type=Path)
    c.add_argument('--offline', action='store_true')
    c.add_argument('--idempotency-key')
    c.add_argument('--case-id')
    c.add_argument('--execution-spec-hash')
    for name in ('execution-status', 'execution-result', 'execution-cancel'):
        c = commands.add_parser(name, help='以 execution_id 查詢或取消佇列工作')
        c.add_argument('execution_id')
    from .codex_tokens import add_arguments
    add_arguments(commands.add_parser('tokens', help='讀取指定 Codex Session 的最新累計用量'))
    commands.add_parser('inspect', help='檢查作業系統、CPU、GPU、Python 與空間')
    c = commands.add_parser('efficiency', help='唯讀查詢工作流效率證據')
    efficiency_commands = c.add_subparsers(dest='operation', required=True)
    efficiency = efficiency_commands.add_parser(
        'inspect', help='查閱 Run 或設計工作的收據與涵蓋範圍',
    )
    target = efficiency.add_mutually_exclusive_group(required=True)
    target.add_argument('--run', dest='run_id')
    target.add_argument('--work', dest='work_id')
    target.add_argument('--model-routing', type=Path, help='模型路由、獨立案例及已結算 Run 的 JSON')
    efficiency.add_argument('--attempt', dest='attempt_id')
    efficiency.add_argument('--node', dest='node_path')
    pending = efficiency_commands.add_parser('pending-dispatches', help='列出可保留的待確認派送與額度')
    pending.add_argument('--cursor')
    pending.add_argument('--limit', type=int, default=100)
    c = commands.add_parser('action', help='呼叫流程自行宣告的能力；參數與驗證由流程包定義')
    c.add_argument('--task', required=True)
    c.add_argument('--name', required=True)
    c.add_argument('--params', type=Path, required=True, help='該能力的參數 JSON')
    commands.add_parser('catalog', help='提供宿主 Agent 的能力清單及 Intent Schema')
    c = commands.add_parser('history', help='查詢每次執行的 flow_id、run_id、job_id 與狀態')
    c.add_argument('--task')
    c.add_argument('--limit', type=int, default=30)
    c = commands.add_parser('chat', help='自然語言互動入口；每次先顯示可執行計畫')
    c.add_argument('--task', help='直接選擇流程名稱、資料夾或識別碼')
    c = commands.add_parser('launch', help='流程包的一鍵入口：準備所需資源並進入該流程')
    c.add_argument('--folder', type=Path, required=True)
    c.add_argument('--config', type=Path)
    c.add_argument('--offline', action='store_true')
    c.add_argument('--prepare-only', action='store_true', help='完成安裝檢查後結束，不進入互動')
    c.add_argument('--action', help='直接呼叫已宣告的流程能力，不先載入模型')
    c.add_argument('--params', type=Path, help='能力參數 JSON；未提供時使用空物件')
    for name in ('plan', 'prepare', 'verify', 'run', 'demo', 'cache-export', 'cache-import'):
        c = commands.add_parser(name)
        c.add_argument('--task', '--flow-id', dest='task', required=True, help='流程顯示名稱、資料夾名稱或 flow_id')
        c.add_argument('--config', type=Path, help='額外差異設定 JSON')
        c.add_argument('--input', type=Path, required=name in ('run', 'cache-import'))
        c.add_argument('--output', type=Path, required=name in ('demo', 'cache-export'),
                       help='預設為目前流程 outputs 內的工作資料夾；明確指定可另存')
        c.add_argument('--offline', action='store_true')
        if name in ('plan', 'run'):
            c.add_argument('--case-id')
        if name == 'run':
            c.add_argument('--execution-spec-hash')
        if name == 'cache-export':
            c.add_argument('--resource', action='append', required=True)
    c = commands.add_parser('ask', help='將自然語言轉成計畫；--execute 執行')
    c.add_argument('text')
    c.add_argument('--input', type=Path)
    c.add_argument('--output', type=Path)
    c.add_argument('--router', choices=['local', 'llm'], default='local')
    c.add_argument('--execute', action='store_true')
    c.add_argument('--offline', action='store_true')
    c = commands.add_parser('dispatch', help='接收宿主 Agent 產生的 Intent JSON')
    c.add_argument('--intent', type=Path, required=True)
    c.add_argument('--execute', action='store_true')
    c.add_argument('--offline', action='store_true')
    c = commands.add_parser('agent-workflow', help='探索已安裝工作流或接續工作')
    for field in ('execution-id','session-id','proposal-id'):
        c.add_argument('--'+field)
    c.add_argument('--case-action', choices=('open', 'status'))
    for field in ('case-id', 'work-id', 'workflow-id'):
        c.add_argument('--'+field)
    c = commands.add_parser('workflow-evolution', help='提出、比較與核准工作流修訂')
    c.add_argument('session_id')
    c.add_argument('operation', choices=['propose','get','prepare','prepare_efficiency','efficiency_waiver','finalize','export',
                                         'preview_cases','compare','recheck_cases','note_exception','activate','reject','rollback'])
    c.add_argument('--payload', type=Path, required=True)
    c = commands.add_parser('workflow-quality', help='預覽品質判定、保存回饋及版本化設定')
    c.add_argument('session_id')
    c.add_argument('operation', choices=['preview','feedback','history','save_profile','profiles'], nargs='?', default='preview')
    c.add_argument('--payload',type=Path)
    c = commands.add_parser('qualify-degradation', help='核對並核准另版的選用能力降級')
    c.add_argument('--draft-id', required=True)
    c.add_argument('--source-draft-id', required=True)
    c.add_argument('--execute', action='store_true')
    c = commands.add_parser('install-workflow', help='匯入工作流套件、試做或安裝已驗證版本')
    selector = c.add_mutually_exclusive_group(required=True)
    selector.add_argument('--archive', type=Path)
    selector.add_argument('--draft-id')
    c.add_argument('--member')
    c.add_argument('--offset', type=int, default=0)
    c.add_argument('--resolution', type=Path)
    c.add_argument('--cases', type=Path)
    c.add_argument('--build-id')
    c.add_argument('--install-hash')
    c.add_argument('--preflight-sha256', help='綁定匯入前預檢的套件與本機觀測')
    c = commands.add_parser('workflow-preflight', help='唯讀檢查工作流套件與本機環境')
    c.add_argument('--archive', type=Path, required=True)
    c = commands.add_parser('workflow-task', help='取得工作流待辦、回傳結果或退回重做')
    c.add_argument('session_id')
    c.add_argument('operation', choices=[
        'next', 'status', 'authorize', 'preview_authorizations', 'authorize_batch', 'decline', 'claim', 'stream_delta', 'complete',
        'reconcile', 'revise', 'retry', 'cancel', 'preview_rebind', 'activate_rebind',
    ], nargs='?', default='next')
    c.add_argument('--payload', type=Path)
    c = commands.add_parser('host-dispatch', help='由宿主執行指定的工具或模型待辦，或查詢原回執')
    c.add_argument('session_id')
    c.add_argument('task_id')
    c.add_argument('--stream', action='store_true', help='逐段輸出模型事件到 stderr，stdout 保留最終 JSON')
    c = commands.add_parser('host-dispatch-batch', help='預覽或執行選用的本機宿主工具批次')
    c.add_argument('session_id')
    c.add_argument('--tasks', type=Path, required=True, help='第 1 版 JSON 待辦清單')
    c.add_argument('--execute', action='store_true', help='執行同版預覽的批次')
    c.add_argument('--scope-sha256', help='預覽回傳的 scope_sha256')
    c = commands.add_parser('update-workflow', help='預覽或套用新版流程 ZIP，保留設定、成果及歷史')
    c.add_argument('--archive', type=Path, required=True)
    c.add_argument('--task', help='通常從附件識別；指定時須與附件的流程識別碼相符')
    c.add_argument('--execute', action='store_true')
    c.add_argument('--plan-hash', help='預覽回傳的 plan_hash，綁定附件與目前版本')
    c = commands.add_parser('rollback-workflow-update', help='透過更新備份回復流程套件')
    c.add_argument('update_id')
    commands.add_parser('recover-workflow-update', help='復原中斷的流程包更新；保留使用者資料')
    c = commands.add_parser('workflow-timeline', help='唯讀查詢工作、執行或 Run 的時間軸')
    selection = c.add_mutually_exclusive_group(required=True)
    selection.add_argument('--work-id')
    selection.add_argument('--execution-id')
    selection.add_argument('--run-id')
    c.add_argument('--version-reference', help='與 --work-id 搭配，縮小到 workflow_id@version')
    c.add_argument('--cursor')
    c.add_argument('--limit', type=int, default=50)
    c = commands.add_parser('evidence-bundle', help='預覽、匯出或離線查驗 Run 的可攜證據')
    evidence = c.add_subparsers(dest='evidence_operation', required=True)
    for operation in ('preview', 'export'):
        action = evidence.add_parser(operation)
        action.add_argument('--run-id', required=True)
        action.add_argument('--format', choices=('json', 'zip'), default='json')
        action.add_argument('--omit', action='append', default=[])
        action.add_argument('--output', type=Path, required=operation == 'export')
        action.add_argument('--proof-bundle', type=Path)
        action.add_argument('--proof-commit')
        action.add_argument('--proof-asset-sha256')
        if operation == 'export':
            action.add_argument('--scope-sha256', required=True)
    action = evidence.add_parser('verify')
    action.add_argument('--bundle', type=Path, required=True)
    action.add_argument('--artifact', action='append', default=[], metavar='ARTIFACT_ID=FILE')
    action.add_argument('--release-asset', type=Path)
    action.add_argument('--trusted-root', type=Path)
    action.add_argument('--expected-sha256')
    evidence.add_parser('cancel').add_argument('--scope-sha256', required=True)
    for name, help_text in (
        ('doctor', '唯讀檢查本機環境與狀態'),
        ('diagnose', '依 run_id 查執行、診斷與最後事件'),
        ('logs', '列出指定 Run 的本機紀錄'),
        ('explain-error', '依 error_id 或錯誤碼顯示白話說明'),
        ('export-diagnostics', '預覽或明確匯出已遮罩診斷')):
        c = commands.add_parser(name, help=help_text)
        c.add_argument('--format', choices=['human', 'json'], default='human')
        if name in {'diagnose', 'logs', 'export-diagnostics'}:
            c.add_argument('run_id')
        elif name == 'explain-error':
            c.add_argument('identifier')
        if name == 'logs':
            c.add_argument('--tail', type=int, default=0, help='明確顯示至多 100 行已遮罩 console 尾端')
        if name == 'export-diagnostics':
            c.add_argument('--output', type=Path, help='明確指定新的本機 JSON 檔案')
            c.add_argument('--confirm', action='store_true', help='已檢視預覽並確認匯出')
    return p


def route(workspace, intent, execute=False, offline=False, *, base_overrides=None):
    from .engine import merge
    from .outputs import choose_output
    service = WorkflowService(workspace, authorized_external_paths=[intent.input, intent.output])
    if not intent.task:
        questions = intent.questions or ['請指定工作流程。']
        return {'status': 'needs_input', 'intent': intent.model_dump(), 'questions': questions, 'executed': False}
    task = workspace.task(intent.task, read_only=not execute)
    task.validate_intent_overrides(intent.overrides)
    questions = list(intent.questions)
    if not intent.input:
        questions.append('請提供輸入檔案路徑，或使用 --input。')
    source = service._path(intent.input, allow_external=True) if intent.input else None
    output = choose_output(workspace.runtime, task, source, intent.output)
    if questions:
        return {'status': 'needs_input', 'intent': intent.model_dump(), 'questions': questions, 'executed': False}
    overrides = merge(base_overrides or {}, intent.overrides)
    if execute:
        return service.run_workflow_sync(StartRequest(task=task.manifest.id, source=source,
            output=output, overrides=overrides, offline=offline, allow_external_paths=True))
    planned = service.plan_workflow(PlanRequest(task=task.manifest.id, source=source,
        output=output, overrides=overrides, offline=offline, allow_external_paths=True))
    return {'status': 'planned', 'intent': intent.model_dump(), 'output': str(output),
            'plan': planned.plan, 'executed': False}


def chat(workspace, selected=None, *, overrides=None, offline=False):
    print('flow_base：請描述需求。/list 列流程、/input 路徑 補輸入、/output 路徑 改輸出、/router llm 啟用已設定模型、/quit 離開。預設為離線常用語句模式。')
    available = WorkflowService(workspace).list_workflows()
    if selected:
        print('目前流程：' + selected.manifest.title)
        print('請輸入 /input 檔案路徑，或描述需求；檢查計畫後輸入 /run 開始。')
        for example in selected.manifest.examples[:2]:
            print('例如：' + example)
    elif available:
        print('可用流程：' + '、'.join(f"{t['title']}（{t['folder']}）" for t in available))
    else:
        print('尚未放入流程包。請把含 flow.json 的流程資料夾放在 flow_base 同一層，再重新開啟。')
    pending = None
    draft = Intent(task=selected.manifest.id) if selected else None
    router = 'local'
    while True:
        try:
            line = input('> ').strip()
        except EOFError:
            break
        if line in {'/quit', '/exit'}:
            break
        try:
            if line == '/list':
                emit(WorkflowService(workspace).list_workflows())
            elif line in {'/router llm', '/router local'}:
                if line == '/router llm' and selected and selected.manifest.llm_policy == 'forbidden':
                    raise FlowError('LOCAL_LLM_FORBIDDEN', '這個流程禁止 LLM API 呼叫；請用本機語句模式。')
                if offline and line == '/router llm':
                    raise FlowError('OFFLINE_LLM', '離線模式不能啟用 LLM 路由')
                router = line.split()[1]
                pending = None
                print('路由模式：' + router)
            elif line.startswith(('/input ', '/output ')):
                if draft is None:
                    print('請先描述要執行的流程。')
                    continue
                field, value = line.split(' ', 1)
                setattr(draft, field[1:], value.strip().strip('"「」'))
                result = route(workspace, draft, offline=offline, base_overrides=overrides)
                emit(result)
                pending = draft if result['status'] == 'planned' and result['plan']['ready_to_prepare'] else None
                if pending:
                    print('輸入 /run 執行這個計畫。')
            elif line == '/run':
                if pending is None:
                    print('請先輸入需求並取得完整計畫。')
                else:
                    emit(route(workspace, pending, execute=True, offline=offline, base_overrides=overrides))
                    pending = None
            elif line:
                intent = model_intent(workspace, line, selected=selected)[0] if router == 'llm' else local_intent(workspace, line, selected=selected)
                draft = intent
                result = route(workspace, intent, offline=offline, base_overrides=overrides)
                emit(result)
                pending = intent if result['status'] == 'planned' and result['plan']['ready_to_prepare'] else None
                if pending:
                    print('輸入 /run 執行這個計畫，或輸入新的需求。')
        except (FlowError, ValueError, OSError, KeyError) as exc:
            pending = None
            emit_error(workspace.runtime, exc)
    return {'status': 'closed'}


def launch(workspace, args):
    import uuid
    task = workspace.task_at(args.folder)
    runtime = workspace.runtime
    service = WorkflowService(workspace)
    if args.action:
        parameters = read_json(args.params) if args.params else {}
        if not isinstance(parameters, dict):
            raise FlowError('TASK_ACTION_PARAMETERS', '能力參數必須是 JSON object')
        print('正在執行流程能力：' + args.action, file=sys.stderr, flush=True)
        return service.invoke_action(task.manifest.id, args.action, parameters)
    launch_id = 'launch_' + uuid.uuid4().hex
    state_path = runtime.home / 'launcher' / (launch_id + '.json')
    state = {'launch_id': launch_id, 'flow_id': task.flow_id, 'title': task.manifest.title, 'status': 'preparing'}
    atomic_json(state_path, state)
    try:
        config = read_json(args.config) if args.config else {}
        print('正在準備流程：' + task.manifest.title, flush=True)
        launched = service.launch_prepare(task.manifest.id, overrides=config, offline=args.offline)
        for line in launched['description']:
            print(line, flush=True)
        prepared, verified = launched['prepared'], launched['verified']
    except (Exception, KeyboardInterrupt) as exc:
        primary = cli_error(runtime, exc)
        state.update(status='failed', error=primary['error'])
        diagnostic = primary['error']['diagnostic']
        guard_secondary(exc, diagnostic, 'launcher_state', lambda: atomic_json(state_path, state), runtime=runtime)
        guard_secondary(exc, diagnostic, 'launcher_log',
                        lambda: atomic_json(runtime.logs / 'launcher' / (launch_id + '.json'), state), runtime=runtime)
        guard_secondary(exc, diagnostic, 'launcher_notice',
                        lambda: print('流程準備失敗；排除錯誤後重新開啟同一入口即可。紀錄：' + str(state_path), file=sys.stderr),
                        runtime=runtime)
        raise
    state.update(status='ready')
    atomic_json(state_path, state)
    print('流程準備完成：' + task.manifest.title, flush=True)
    if args.prepare_only:
        return {'status': 'ready', 'flow_id': task.flow_id, 'prepared': prepared, 'verified': verified}
    return chat(workspace, task, overrides=config, offline=args.offline)


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def emit_error(runtime, exc, code=None, *, human=False):
    """A broken diagnostic or output channel cannot replace the original error."""
    with SecondaryOperation('cli_error', catch=BaseException) as diagnostic_write:
        result = cli_error(runtime, exc, code)
    if diagnostic_write.error is not None:
        original_code = exc.code if isinstance(exc, FlowError) else type(exc).__name__
        result = {'ok': False, 'error': {'code': code or original_code,
                  'message': '錯誤診斷暫時無法保存', 'details': {}, 'diagnostic': {'error_id': 'unavailable'}}}
    with SecondaryOperation('display CLI error', catch=BaseException) as error_display:
        if human:
            error = result['error']
            explanation = error.get('user_explanation', {})
            print(explanation.get('user_title', '流程無法啟動') + '。')
            blockers = error.get('details', {}).get('blockers', [])
            if isinstance(blockers, list) and len(blockers) == 1 and isinstance(blockers[0], dict) and blockers[0].get('code') == 'DISK_SPACE':
                required = blockers[0].get('required')
                if isinstance(required, (int, float)) and required > 0:
                    print(f'準備流程前，工作區所在磁碟需有約 {required / 1_000_000_000:.1f} GB 可用空間。')
            else:
                print(explanation.get('user_message', '請查看執行紀錄。'))
            for action in explanation.get('suggested_actions', []):
                print('• ' + action)
            if error.get('code') != 'PREFLIGHT_BLOCKED':
                print('問題代碼：' + error.get('code', 'UNKNOWN'))
            print('錯誤編號：' + error.get('diagnostic', {}).get('error_id', 'unavailable'))
        else:
            emit(result)
    if error_display.error is not None:
        with SecondaryOperation('print', catch=BaseException):
            print(f"{result['error']['code']}: {result['error']['diagnostic']['error_id']}", file=sys.stderr)
    return result


def diagnostic_command(workspace, args):
    from .observability.commands import (
        diagnose,
        explain_error_id,
        export_preview,
        human_text,
        logs,
    )
    runtime = workspace.runtime

    def doctor_error(exc, code):
        from .observability.errors import explain_exception

        explanation = explain_exception(exc)
        if args.format == 'json':
            emit({'ok': False, 'error': {'code': code, 'message': explanation['user_message'],
                                        'diagnostic': {'error_id': 'unavailable'}}})
        else:
            print(explanation['user_message'], file=sys.stderr)
            print('錯誤編號：unavailable', file=sys.stderr)

    try:
        if args.command == 'doctor':
            result = WorkflowService(workspace).doctor()
        elif args.command == 'diagnose':
            result = diagnose(runtime, args.run_id)
        elif args.command == 'logs':
            result = logs(runtime, args.run_id, tail=args.tail)
        elif args.command == 'explain-error':
            result = explain_error_id(runtime, args.identifier)
        else:
            result = export_preview(runtime, args.run_id,
                                    destination=args.output, confirm=args.confirm)
        if args.format == 'json':
            emit({'ok': True, 'result': result})
        else:
            print(human_text(args.command, result))
        return 1 if (args.command == 'doctor' and result.get('status') == 'needs_attention') or (
            args.command == 'diagnose' and result.get('execution_status') in {'failed','interrupted','cancelled'}) else 0
    except FlowError as exc:
        if args.command == 'doctor':
            doctor_error(exc, exc.code)
            return 2
        if args.format == 'json':
            emit_error(runtime, exc)
        else:
            with SecondaryOperation('cli_error', catch=BaseException) as diagnostic_write:
                error = cli_error(runtime, exc)
                explanation = error['error'].get('user_explanation') or {}
                error_id = error['error']['diagnostic']['error_id']
            if diagnostic_write.error is not None:
                from .observability.errors import explain_exception
                explanation = explain_exception(exc)
                error_id = 'unavailable'
            print('問題：' + explanation.get('user_title', '診斷查詢失敗'), file=sys.stderr)
            print(explanation.get('user_message', '請記下錯誤編號。'), file=sys.stderr)
            if explanation.get('suggested_actions'):
                print('下一步：' + explanation['suggested_actions'][0], file=sys.stderr)
            print('錯誤編號：' + error_id, file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 -- the command boundary emits a diagnostic and a failure exit code
        if args.command == 'doctor':
            doctor_error(exc, 'UNEXPECTED_ERROR')
            return 3
        if args.format == 'json':
            emit_error(runtime, exc, 'UNEXPECTED_ERROR')
        else:
            with SecondaryOperation('cli_error', catch=BaseException) as diagnostic_write:
                result = cli_error(runtime, exc, 'UNEXPECTED_ERROR')
                error_id = result['error']['diagnostic']['error_id']
            if diagnostic_write.error is not None:
                error_id = 'unavailable'
            print('診斷功能發生未預期錯誤；請記下錯誤編號交給維護者。', file=sys.stderr)
            print('錯誤編號：' + error_id, file=sys.stderr)
        return 3


def _workflow_payload(args, default=None):
    if args.section is not None:
        if args.operation != 'skill_section':
            raise FlowError('INVALID_CONFIGURATION', '--section 只適用於 skill_section。')
        return {'section': args.section}
    return read_json(args.payload) if args.payload else default


def main(argv=None, *, user_turn_source=None, codex_host_tools=None):
    arguments = sys.argv[1:] if argv is None else list(argv)
    index = 0
    if arguments and arguments[0] == '--workspace':
        index = 2
    elif arguments and arguments[0].startswith('--workspace='):
        index = 1
    retired = {
        'blueprint-completion': 'workflow-design host_contract',
        'blueprint-task': 'workflow-task',
        'resolve-blueprint': 'workflow-design plan_tools',
        'qualify-blueprint': 'workflow-design resolve',
    }
    if index < len(arguments) and arguments[index] in retired:
        print(json.dumps({'ok': False, 'error': {
            'code': 'WORKFLOW_COMMAND_RETIRED', 'message': '舊入口已退場，請使用工作流入口。',
            'next_action': retired[arguments[index]],
        }}, ensure_ascii=False))
        return 2
    from routinekeel_contracts.runtime_environment import product_upgrade_error

    args = parser().parse_args(arguments)
    workspace = Workspace(args.workspace)
    runtime = workspace.runtime
    command = args.command or ('chat' if sys.stdin.isatty() else 'list')
    if command == 'evidence-bundle':
        return evidence_cli(workspace, args)
    if command not in {'doctor', 'workflow-timeline', 'workflow-preflight', 'mcp-stdio'} and (
            error := product_upgrade_error(workspace.root)):
        emit({'ok': False, 'error': error})
        return 2
    if command == 'workflow-preflight' or (command == 'install-workflow' and args.archive is not None
                                           and args.preflight_sha256 is not None):
        from .workflow_sources import checked_package_path

        try:
            args.archive = checked_package_path(workspace.root / args.archive.expanduser())
        except FlowError as exc:
            emit(exc.as_dict())
            return 2
    service = WorkflowService(workspace, authorized_external_paths=[
        getattr(args, 'input', None), getattr(args, 'output', None), getattr(args, 'archive', None)],
        user_turn_source=user_turn_source)
    try:
        if command == 'studio':
            from .studio import studio_request, studio_terminal
            params = json.loads(args.payload)
            if not isinstance(params,dict):
                raise ValueError('訪談請求須為 JSON 物件')
            if args.operation == 'stream':
                return studio_terminal(workspace.root, params, operation=args.operation)
            send = studio_request(workspace.root, args.operation, params)
            print(json.dumps({'ok':True, 'result':send},ensure_ascii=False))
            return 0
        if command == 'ui':
            try:
                from .ui.app import run_ui
                run_ui(workspace.root)
                return 0
            except Exception as exc:
                if isinstance(exc, (ImportError, OSError)) or type(exc).__name__ == 'TclError':
                    print('本機圖形介面無法啟動；可使用原有 CLI。' + str(exc), file=sys.stderr)
                    return 2
                raise
        if command == 'mcp-stdio':
            from .adapters.mcp_stdio import run_stdio
            try:
                run_stdio(workspace.root, user_turn_source=user_turn_source, workflow_tools=args.workflow_tools,
                          named_workflow_tools=args.named_workflow_tools, codex_host_tools=codex_host_tools)
                return 0
            except FlowError as exc:
                print(f'{exc.code}: {exc}', file=sys.stderr)
                return 2
        if command == 'tokens':
            from .codex_tokens import query
            result = query(args)
        elif command == 'workflow-timeline':
            try:
                result = service.workflow_timeline(work_id=args.work_id, execution_id=args.execution_id,
                                                   run_id=args.run_id, version_reference=args.version_reference,
                                                   cursor=args.cursor, limit=args.limit)
            except FlowError as exc:
                emit({'ok': False, 'error': {'code': exc.code, 'message': str(exc)}})
                return 2
            except Exception:  # noqa: BLE001 -- read-only query errors must not write diagnostics
                emit({'ok': False, 'error': {'code': 'UNEXPECTED_ERROR', 'message': '無法完成唯讀時間軸查詢。'}})
                return 3
        elif command == 'efficiency':
            try:
                if args.operation == 'pending-dispatches':
                    result = service.pending_dispatches(cursor=args.cursor, limit=args.limit)
                else:
                    comparison = None
                    if args.model_routing is not None:
                        if not args.model_routing.is_file() or args.model_routing.stat().st_size > 2 * 1024**2:
                            raise FlowError("INVALID_CONFIGURATION", "請提供不超過 2 MiB 的模型路由比較 JSON。")
                        try:
                            comparison = read_json(args.model_routing)
                        except (OSError, ValueError) as exc:
                            raise FlowError("INVALID_CONFIGURATION", "無法讀取模型路由比較 JSON。") from exc
                        if not isinstance(comparison, dict):
                            raise FlowError("INVALID_CONFIGURATION", "模型路由比較 JSON 須為物件。")
                    result = service.inspect_efficiency(args.run_id, work_id=args.work_id,
                                                        attempt_id=args.attempt_id, node_path=args.node_path,
                                                        model_routing=comparison)
            except FlowError as exc:
                emit({'ok': False, 'error': {'code': exc.code, 'message': str(exc)}})
                return 2
        elif command == 'workflow-tools':
            from getpass import getuser

            from .dynamic_tools.contracts import fingerprint

            registry = service.workflow_tools
            if args.tool_operation == 'preview':
                result = registry.preview(args.workflow_reference)
            elif args.tool_operation == 'list':
                result = registry.list_exposures()
            elif args.tool_operation == 'diagnose':
                result = service.prompt_cache.diagnose(session_id=args.session_id, since=args.since, until=args.until)
            elif args.tool_operation == 'benchmark':
                from .efficiency.prompt_cache_trial import evaluate_prompt_cache_trial

                result = evaluate_prompt_cache_trial(read_json(service._path(args.samples, allow_external=False)))
            elif args.tool_operation in {'plan', 'submit'}:
                params = {'source': args.input, 'output': args.output, 'offline': not args.online}
                if args.tool_operation == 'plan':
                    result = service.plan_workflow_tool(args.tool_ref, args.contract_sha256, params, case_id=args.case_id)
                else:
                    result = service.submit_workflow_tool(args.tool_ref, args.contract_sha256, args.execution_spec_hash,
                                                          args.scope_sha256, params, case_id=args.case_id, repeat=args.repeat)
            else:
                actor_ref = fingerprint(['local_cli', str(workspace.root), getuser()])
                if args.tool_operation == 'enable':
                    result = registry.enable(args.workflow_reference, args.contract_sha256, args.record_version, actor_ref)
                else:
                    result = registry.deactivate(args.tool_ref, args.record_version, actor_ref,
                                                 remove=args.tool_operation == 'remove')
        elif command == 'list':
            result = service.list_workflows()
        elif command == 'catalog':
            result = {'runtime_api': '0.2', 'tasks': service.list_workflows(), 'intent_schema': Intent.model_json_schema(),
                      'execution': 'dispatch --intent intent.json --execute', 'policy': 'Select installed IDs and declared parameter_paths only; no generated code.'}
        elif command in {'doctor', 'diagnose', 'logs', 'explain-error', 'export-diagnostics'}:
            return diagnostic_command(workspace, args)
        elif command == 'agent-workflow':
            result = service.agent_workflow(execution_id=args.execution_id, session_id=args.session_id,
                                            proposal_id=args.proposal_id, case_action=args.case_action,
                                            case_id=args.case_id, work_id=args.work_id, workflow_id=args.workflow_id)
        elif command == 'workflow-evolution':
            result = service.workflow_evolution(args.session_id,args.operation,read_json(args.payload))
        elif command == 'workflow-quality':
            result=service.workflow_quality(args.session_id,args.operation,read_json(args.payload) if args.payload else {})
        elif command == 'qualify-degradation':
            result = service.preview_blueprint_degradation(args.source_draft_id, args.draft_id)
            if args.execute:
                from secrets import token_hex

                from routinekeel_contracts.console import interactive_console

                from .graph.qualification import BindingReview

                if not interactive_console():
                    raise FlowError('USER_CONFIRMATION_REQUIRED', '請在本機互動終端確認資格檢查。')
                challenge = token_hex(4)
                print(json.dumps(result, ensure_ascii=False, indent=2), file=sys.stderr)
                print(f'輸入 {challenge} 核准這份試做與綁定。', file=sys.stderr)
                if input().strip() != challenge:
                    raise FlowError('USER_CONFIRMATION_REQUIRED', '這次資格檢查未獲確認。')
                review = BindingReview(result["request_hash"], challenge)
                result = service.approve_blueprint_degradation(args.source_draft_id, args.draft_id, review)
        elif command == 'workflow-preflight':
            try:
                result = service.workflow_preflight(args.archive)
            except FlowError as exc:
                from .observability.errors import explain_exception

                emit({'ok': False, 'error': {'code': exc.code, 'message': explain_exception(exc)['user_message'],
                                            'error_id': None}})
                return 2
            except Exception:  # noqa: BLE001 -- preflight must not write diagnostics on failure
                emit({'ok': False, 'error': {'code': 'UNEXPECTED_ERROR', 'message': '無法完成唯讀套件預檢。'}})
                return 3
        elif command == 'install-workflow':
            if args.archive is None:
                result = service.install_workflow(draft_id=args.draft_id,
                    resolution=read_json(args.resolution) if args.resolution else None,
                    cases=read_json(args.cases) if args.cases else None, build_id=args.build_id,
                    install_hash=args.install_hash, member=args.member, offset=args.offset,
                    preflight_sha256=args.preflight_sha256)
            else:
                from .blueprints.installer import read_archive
                from .outputs import reject_links

                if any(value is not None for value in (args.resolution, args.cases, args.build_id, args.install_hash, args.member)):
                    raise FlowError('INVALID_CONFIGURATION', '請先匯入工作流，再依工作的目前版本接續。')
                supplied = args.archive.expanduser()
                reject_links(supplied if supplied.is_absolute() else workspace.root / supplied)
                archive = service._path(supplied, allow_external=True)
                checksum = (service.preflight_install_sha256(supplied, args.preflight_sha256)
                            if args.preflight_sha256 is not None else hashlib.sha256(read_archive(archive)).hexdigest())
                result = service.workflow_design('import_workflow', payload={
                    'archive': str(archive), 'archive_sha256': checksum,
                    'intent': 'install', 'request_id': 'install-workflow:' + checksum,
                })
        elif command == 'workflow-design':
            result = service.workflow_design(args.operation, args.work_id, _workflow_payload(args))
        elif command == 'workflow-task':
            result = service.blueprint_task(args.session_id, args.operation,
                                           read_json(args.payload) if args.payload else None)
        elif command == 'host-dispatch':
            import asyncio

            from .adapters.host_dispatch import dispatch_host

            def model_delta(event):
                print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)

            result = asyncio.run(dispatch_host(service, args.session_id, args.task_id,
                                               on_delta=model_delta if args.stream else None))
        elif command == 'host-dispatch-batch':
            import asyncio

            from .adapters.host_dispatch_batch import dispatch_batch, read_batch_tasks

            def batch_event(event):
                print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)

            report = asyncio.run(dispatch_batch(
                service, args.session_id, read_batch_tasks(args.tasks), execute=args.execute,
                scope_sha256=args.scope_sha256, on_event=batch_event,
            ))
            ok = report['batch_status'] in {'ready', 'completed'}
            emit({'ok': ok, 'result': report})
            return 0 if ok else (130 if report['batch_status'] == 'cancelled' else 2)
        elif command == 'update-workflow':
            if args.execute:
                if not args.plan_hash:
                    raise FlowError('INVALID_CONFIGURATION', '套用更新前須預覽並提供 --plan-hash')
                result = service.update_workflow(args.archive, plan_hash=args.plan_hash, task=args.task)
            else:
                result = service.preview_workflow_update(args.archive, task=args.task)
        elif command == 'rollback-workflow-update':
            result = service.rollback_workflow_update(args.update_id)
        elif command == 'recover-workflow-update':
            result = service.recover_workflow_update()
        elif command == 'inspect':
            result = inspect_environment(runtime.home)
        elif command == 'action':
            parameters = read_json(args.params)
            result = service.invoke_action(args.task, args.name, parameters)
        elif command == 'history':
            result = service.history(args.task, args.limit)
        elif command == 'queue-worker':
            from .execution.queue_worker import run_queue_worker
            result = run_queue_worker(workspace.root, once=args.once,
                                      poll_interval=args.poll_interval,
                                      idle_timeout=args.idle_timeout)
        elif command == 'submit':
            config = read_json(args.config) if args.config else {}
            result = service.submit_workflow(SubmitRequest(
                task=args.task, source=args.input, output=args.output,
                overrides=config, offline=args.offline,
                idempotency_key=args.idempotency_key, expected_spec_hash=args.execution_spec_hash,
                case_id=args.case_id)).model_dump()
        elif command == 'execution-status':
            result = service.get_workflow_status(args.execution_id)
        elif command == 'execution-result':
            result = service.get_workflow_result(args.execution_id)
        elif command == 'execution-cancel':
            result = service.cancel_workflow(args.execution_id)
        elif command == 'chat':
            result = chat(workspace, workspace.task(args.task) if args.task else None)
        elif command == 'launch':
            result = launch(workspace, args)
        elif command in {'ask', 'dispatch'}:
            usage = None
            if command == 'dispatch':
                intent = Intent.model_validate(read_json(args.intent))
            elif args.router == 'llm':
                if args.offline:
                    raise FlowError('OFFLINE_LLM', 'LLM routing is unavailable offline')
                intent, usage = model_intent(workspace, args.text, source=args.input, output=args.output)
            else:
                intent = local_intent(workspace, args.text, source=args.input, output=args.output)
            result = route(workspace, intent, args.execute, args.offline)
            if usage:
                result['routing_usage'] = usage
            if command == 'ask' and args.router == 'local':
                result['routing_mode'] = 'offline_phrase_rules'
                result['routing_note'] = '常用語句比對並非完整語意理解；複雜需求請用宿主 Agent dispatch 或 --router llm。執行前請檢查參數。'
        elif command == 'plan':
            config = read_json(args.config) if args.config else {}
            planned = service.plan_workflow(PlanRequest(task=args.task, source=args.input,
                output=args.output, overrides=config, offline=args.offline,
                allow_external_paths=True, case_id=args.case_id))
            result = planned.plan
            if args.case_id:
                result = {**result, 'execution_spec_hash': planned.execution_spec_hash}
        elif command == 'run':
            config = read_json(args.config) if args.config else {}
            result = service.run_workflow_sync(StartRequest(task=args.task, source=args.input,
                output=args.output, overrides=config, offline=args.offline,
                allow_external_paths=True, case_id=args.case_id, expected_spec_hash=args.execution_spec_hash))
        elif command == 'prepare':
            config = read_json(args.config) if args.config else {}
            result = service.prepare_workflow(args.task, overrides=config, offline=args.offline)
        elif command == 'verify':
            config = read_json(args.config) if args.config else {}
            result = service.verify_workflow(args.task, overrides=config)
        elif command == 'demo':
            config = read_json(args.config) if args.config else {}
            result = service.demo_workflow(args.task, args.output, overrides=config)
        elif command == 'cache-export':
            config = read_json(args.config) if args.config else {}
            result = service.transfer_cache(args.task, direction='export', output=args.output,
                                            resources=args.resource, overrides=config)
        elif command == 'cache-import':
            config = read_json(args.config) if args.config else {}
            result = service.transfer_cache(args.task, direction='import', source=args.input,
                                            overrides=config)
        else:
            raise FlowError('INVALID_CONFIGURATION', '未知命令')
        emit({'ok': True, 'result': result})
        return 0
    except FlowError as exc:
        emit_error(runtime, exc, human=command == 'launch')
        return 2
    except (ValidationError, ValueError, OSError, KeyError, ImportError) as exc:
        emit_error(runtime, exc, 'INPUT_OR_ENVIRONMENT')
        return 2
    except KeyboardInterrupt as exc:
        emit_error(runtime, exc, 'INTERRUPTED')
        return 130
    except Exception as exc:  # noqa: BLE001 -- the command boundary emits a diagnostic and a failure exit code
        emit_error(runtime, exc, 'UNEXPECTED_ERROR')
        return 1


def evidence_cli(workspace, args):
    from .observability.evidence_bundle import allowed_path

    operation = args.evidence_operation
    selected = []
    try:
        if operation == 'verify':
            artifacts = {}
            for assignment in args.artifact:
                name, separator, path = assignment.partition('=')
                if not separator or not path or name in artifacts:
                    raise FlowError('INVALID_CONFIGURATION', '成果使用不重複的 ARTIFACT_ID=FILE。')
                artifacts[name] = path
            selected = [args.bundle, args.release_asset, args.trusted_root, *artifacts.values()]
            request = {'bundle': args.bundle, 'artifacts': artifacts, 'release_asset': args.release_asset,
                       'trusted_root': args.trusted_root, 'expected_sha256': args.expected_sha256}
        elif operation == 'cancel':
            request = {'scope_sha256': args.scope_sha256}
        else:
            proof_values = [args.proof_bundle, args.proof_commit, args.proof_asset_sha256]
            proof = dict(zip(('bundle', 'commit', 'asset_sha256'), proof_values, strict=True)) if any(proof_values) else None
            selected = [args.output, args.proof_bundle]
            request = {'run_id': args.run_id, 'format': args.format, 'omit': args.omit, 'destination': args.output,
                       'scope_sha256': getattr(args, 'scope_sha256', None), 'proof': proof}
        granted = frozenset(Path(os.path.abspath(workspace.root / Path(value).expanduser()))
                            for value in selected if value is not None)
        for path in granted:
            allowed_path(workspace, path, granted)
        result = WorkflowService(workspace, authorized_external_paths=granted).evidence_bundle(operation, **request)
        emit({'ok': True, 'result': result})
        return 0
    except FlowError as exc:
        emit({'ok': False, 'error': {'code': exc.code, 'message': str(exc)}})
        return 2
    except KeyboardInterrupt:
        emit({'ok': False, 'error': {'code': 'INTERRUPTED', 'message': '證據操作已中斷。'}})
        return 130
