"""Workflow discovery, lifecycle reads and authorized evidence export."""
from __future__ import annotations

import re
from contextlib import closing
from pathlib import Path

from ..runtime import FlowError, read_json

RUN_ID = re.compile(r'^run_[a-f0-9]{32}$')


def doctor(service):
    from ..observability.commands import doctor

    return doctor(service.workspace)


def workflow_timeline(service, *, work_id=None, execution_id=None, run_id=None, version_reference=None,
                      cursor=None, limit=50):
    from ..observability.timeline import workflow_timeline

    return workflow_timeline(service.workspace, work_id=work_id, execution_id=execution_id,
                             run_id=run_id, version_reference=version_reference, cursor=cursor, limit=limit)


def list_workflows(service):
    from .agent import describe
    tasks=service.workspace.discover()
    return [{**t.manifest.model_dump(exclude={'sha256','package','defaults','rules'}),'flow_id':t.flow_id,
             'folder':t.folder.name,'invocation':describe(t, runtime=service.workspace.runtime)} for t in tasks.values()]


def evidence_bundle(service, operation, *, run_id=None, format='json', omit=(), destination=None,
                    scope_sha256=None, proof=None, bundle=None, artifacts=None, release_asset=None,
                    trusted_root=None, expected_sha256=None):
    from ..observability import evidence_bundle

    paths = service.authorized_external_paths
    if operation == 'preview':
        result, _, _ = evidence_bundle.preview(service.workspace, run_id, format=format, omit=omit,
                                               destination=destination, proof=proof, authorized=paths)
        return result
    if operation == 'export':
        return evidence_bundle.export(service.workspace, run_id, scope_sha256=scope_sha256, destination=destination,
                                      format=format, omit=omit, proof=proof, authorized=paths)
    if operation == 'verify':
        return evidence_bundle.verify(service.workspace, bundle, artifacts=artifacts, release_asset=release_asset,
                                      trusted_root=trusted_root, expected_sha256=expected_sha256, authorized=paths)
    if operation == 'cancel' and isinstance(scope_sha256, str) and re.fullmatch(r'[0-9a-f]{64}', scope_sha256):
        return {'status': 'cancelled', 'scope_sha256': scope_sha256}
    raise FlowError('INVALID_CONFIGURATION', '未知的可攜證據操作或缺少預覽指紋。')


def describe_workflow(service, workflow_id):
    from .agent import describe
    task = service.workspace.task(workflow_id)
    return {'contract_version': service.contract_version, 'flow_id': task.flow_id,
            'invocation':describe(task, runtime=service.workspace.runtime),
            'id': task.manifest.id, 'title': task.manifest.title,
            'version': task.manifest.version, 'description': task.manifest.description,
            'actions': list(task.manifest.actions), 'outputs': dict(task.manifest.outputs),
            'input_extensions': list(task.manifest.input_extensions)}


def history(service, task=None, limit=30):
    flow_id = service.workspace.task(task).flow_id if task else None
    return service.workspace.runtime.history(flow_id, max(1, min(limit, 1000)))


def get_workflow_status(service, execution_id):
    from ..graph.continuation import execution_view
    from .queue import TERMINAL, QueueStore

    row = QueueStore(service.workspace.runtime).get(execution_id)
    graph = execution_view(service.workspace.runtime, row['run_id']) or {}
    rebind = graph if 'root_run_id' in graph else None
    run_id = rebind['run_id'] if rebind else row['run_id']
    status = row['status']
    run = None
    if run_id:
        run = service.get_run_status(run_id)
        if rebind or run['execution_status'] in TERMINAL:
            status = run['execution_status']
    if rebind and rebind['status'] and status not in {'failed', 'cancelled', 'interrupted'}:
        status = rebind['status']
    progress = None
    current_step = None
    title = None
    if run_id:
        live = live_feedback(service.workspace.runtime, row['flow_id'], run_id)
        title = live.get('workflow_title')
        current_step = next((live[key] for key in ('graph_node', 'step_id', 'step')
                             if isinstance(live.get(key), str)), None)
        value = live.get('progress')
        if isinstance(value, dict):
            progress = {key: value[key] for key in ('completed', 'total')
                        if type(value.get(key)) in (int, float) and value[key] >= 0}
    step_progress = graph.get('step_progress')
    if step_progress is not None:
        current_step = next((row['step'] for row in step_progress['active_steps']), None)
    message = {
        'queued': '已排入佇列，等待 Worker 開始',
        'dispatching': 'Worker 已領取，正在準備執行',
        'waiting': '流程暫停，等待待辦處理',
        'succeeded': '執行完成',
        'failed': '執行失敗，請查看診斷',
        'interrupted': '執行已中斷',
        'cancelled': '執行已取消',
    }.get(status, '工作執行中')
    if status == 'succeeded' and step_progress and any(
        step['status'] == 'waiting' for step in step_progress['active_steps']
    ):
        message = '流程暫停，等待待辦處理'
        if current_step:
            message += '｜等候節點：' + current_step
    if status not in TERMINAL and current_step:
        message += '｜目前節點：' + current_step
    return {'contract_version': service.contract_version, 'execution_id': execution_id,
            'status': status, 'run_id': run_id, 'current_step': current_step,
            'display_text': message, 'workflow_title': title,
            'progress': progress, 'result_status': run['result_status'] if run else None,
            'delivery_status':run['delivery_status'] if run else None,
            'error_id': run['error_id'] if run else None,
            'error_code': row['error_code'], 'submitted_at': row['submitted_at'],
            'started_at': row['started_at'], 'finished_at': row['finished_at'],
            'poll_after_ms': None if status in TERMINAL else 1000,
            **{key: graph[key] for key in ('step_progress', 'feedback_events') if key in graph},
            **{key: rebind[key] for key in ('root_run_id', 'active_run_id', 'rebind_work_id', 'wait_reason') if rebind}}


def live_feedback(runtime, flow_id, run_id):
    try:
        value = read_json(runtime.logs / flow_id / run_id / 'live_progress.json')
    except (OSError, ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def get_workflow_result(service, execution_id):
    status = service.get_workflow_status(execution_id)
    from .queue import QueueStore
    case = QueueStore(service.workspace.runtime).conversation_case(execution_id)
    if case or service.user_turn_source is not None:
        from .conversation_delivery import conversation_result
        return conversation_result(service, status, case)
    lineage = {key: status[key] for key in ('root_run_id', 'active_run_id', 'rebind_work_id', 'wait_reason') if key in status}
    if status['status'] != 'succeeded':
        return {'execution_id': execution_id, 'status': status['status'],
                'run_id': status['run_id'], 'result_available': False,
                'result_status': status['result_status'], 'error_id': status['error_id'],
                'error_code': status['error_code'], **lineage}
    result = {'execution_id': execution_id, 'status': 'succeeded',
            'run_id': status['run_id'], 'result_available': True,
            'result_status': status['result_status'],
            'delivery_status':status['delivery_status'],
              'artifacts': service.list_run_artifacts(status['run_id']), **lineage}
    from .agent import from_run
    session_id = from_run(service.workspace.runtime,status['run_id'])
    if session_id:
        result['blueprint_session_id'] = session_id
    return result


def _read_run(service, run_id, query):
    if not RUN_ID.fullmatch(run_id):
        raise FlowError('RUN_UNKNOWN', '請提供有效的 Run ID')
    observation = service.workspace.runtime.read_state(lambda db: query(db, run_id))
    if observation.code == 'DB_NOT_INITIALIZED':
        raise FlowError('RUN_UNKNOWN', '找不到指定 Run', run_id=run_id)
    if observation.code:
        raise FlowError(observation.code, '無法唯讀確認 Run 資料', source=observation.source())
    if observation.value is None:
        raise FlowError('RUN_UNKNOWN', '找不到指定 Run', run_id=run_id)
    return observation


def _known_run(service, run_id):
    return service._read_run(run_id, lambda db, identity: db.execute(
        'SELECT flow_id FROM runs WHERE run_id=?', (identity,)).fetchone()).value[0]


def get_run_status(service, run_id):
    def read_status(db, identity):
        legacy = db.execute('SELECT status FROM runs WHERE run_id=?', (identity,)).fetchone()
        if legacy is None:
            return None
        has_executions = db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='run_executions'").fetchone()
        execution = None
        if has_executions:
            execution = db.execute('SELECT execution_status,execution_spec_hash,result_status,delivery_status,'
                                   'state_version,error_id FROM run_executions WHERE run_id=?', (identity,)).fetchone()
        return legacy['status'], execution

    observation = service._read_run(run_id, read_status)
    legacy_status, execution = observation.value
    return {'contract_version': service.contract_version, 'run_id': run_id,
            'execution_status': execution['execution_status'] if execution else 'legacy_unknown',
            'execution_spec_hash': execution['execution_spec_hash'] if execution else None,
            'result_status': execution['result_status'] if execution else None,
            'delivery_status': execution['delivery_status'] if execution else None,
            'state_version': execution['state_version'] if execution else None,
            'error_id': execution['error_id'] if execution else None,
            'legacy_status': legacy_status, 'run_id_source': observation.source()}


def list_run_events(service, run_id, cursor=None, limit=100):
    if not 1 <= limit <= 1000:
        raise FlowError('INVALID_CONFIGURATION', '事件頁數必須介於 1 與 1000')
    from ..observability.events import EventRecorder

    observation = service._read_run(run_id, lambda db, identity: db.execute(
        'SELECT flow_id FROM runs WHERE run_id=?', (identity,)).fetchone())
    runtime = service.workspace.runtime
    recorder = EventRecorder(None, run_id, runtime.logs / observation.value['flow_id'] / run_id)
    return {**recorder.read(cursor=cursor, limit=limit), 'run_id_source': observation.source()}


def inspect_efficiency(service, run_id=None, *, work_id=None, attempt_id=None, node_path=None, model_routing=None):
    from ..efficiency.waivers import annotate

    if (sum(value is not None for value in (run_id, work_id, model_routing)) != 1
            or (run_id is None and (attempt_id is not None or node_path is not None))):
        raise FlowError("INVALID_CONFIGURATION", "請指定一項 Run、設計工作或模型路由比較。節點及 Attempt 屬於 Run。")
    if model_routing is not None:
        from ..efficiency.model_routing import inspect_model_routing

        return inspect_model_routing(service.workspace, model_routing)
    if work_id is not None:
        from ..efficiency.work import inspect_work

        result = inspect_work(service.workspace.runtime, work_id)
        annotate(service.workspace.runtime, result["assessment"])
        return result

    from ..efficiency.assessment import assess_run
    from ..efficiency.budget import inspect_run_limits
    from ..efficiency.cache_activity import inspect_cache_activity
    from ..efficiency.cost_accounting import cost_accounting, delivery_denominator
    from ..efficiency.device import inspect_devices
    from ..efficiency.evidence import inspect_usage
    from ..efficiency.graph import inspect_graph_usage
    from ..efficiency.operation_metrics import inspect_operations
    from ..efficiency.scheduling import inspect_queue
    from ..efficiency.worker_metrics import inspect_performance
    from ..observability.commands import _logdir

    if attempt_id is not None and (
        not isinstance(attempt_id, str) or not re.fullmatch(r"attempt_[a-f0-9]{32}", attempt_id)
    ):
        raise FlowError("INVALID_CONFIGURATION", "請提供有效的 Step Attempt ID")
    if node_path is not None and (not isinstance(node_path, str) or not 0 < len(node_path) <= 256):
        raise FlowError("INVALID_CONFIGURATION", "請提供已登記的 Graph 節點路徑")
    flow_id = service._known_run(run_id)
    logdir = _logdir(service.workspace.runtime, flow_id, run_id)
    devices, device_coverage = inspect_devices(logdir, run_id, attempt_id=attempt_id)
    graph = inspect_graph_usage(service.workspace.runtime, run_id)
    if attempt_id is not None and graph.get("step_attempt_id") != attempt_id:
        graph = None
    graph_node = None
    if node_path:
        nodes = [node for node in (graph or {}).get("nodes", []) if node["node_path"] == node_path]
        if len(nodes) != 1:
            raise FlowError("INVALID_CONFIGURATION", "此 Run 的保留證據中沒有指定 Graph 節點")
        graph_node = nodes[0]["graph_session_id"], nodes[0]["graph_node_id"]
        devices = [row for row in devices
                   if (row.get("graph_session_id"), row.get("graph_node_id")) == graph_node]
        if not devices and device_coverage != "partial":
            device_coverage = "unknown"
        graph["nodes"] = nodes
        graph["external_operations"] = [row for row in graph["external_operations"] if row["node_path"] == node_path]
        static_path = re.sub(r"\[\d+\]", "", node_path)
        graph["expansion_estimates"] = [row for row in graph.get("expansion_estimates", [])
                                        if row["node_path"] == static_path]
    if graph is not None:
        devices.extend({
            "scope": "graph_node", "observed_device": None, "device_verdict": node["device_verdict"],
            "graph_session_id": node["graph_session_id"], "graph_node_id": node["graph_node_id"],
            "graph_attempt": node["attempt"], "step_attempt_id": graph.get("step_attempt_id"),
            "cache_evidence": node["cache_evidence"], "event_id": None,
        } for node in graph["nodes"] if node["device_verdict"] == "not_applicable")
    if devices and device_coverage == "unknown":
        device_coverage = "observed"
    result = {
        "run_id": run_id,
        "step_attempt_id": attempt_id,
        "dispatch_budget": inspect_run_limits(service.workspace.runtime, run_id, node=graph_node),
        "worker_devices": devices,
        "device_coverage": device_coverage,
        "worker_performance": inspect_performance(logdir, run_id, attempt_id=attempt_id, graph_node=graph_node),
        "operation_activity": inspect_operations(logdir, run_id, attempt_id=attempt_id, graph_node=graph_node),
        **inspect_usage(logdir, run_id, attempt_id=attempt_id, graph_node=graph_node),
    }
    if graph is not None:
        result["graph"] = graph
    if graph_node is None:
        result["cache_activity"] = inspect_cache_activity(logdir, run_id, attempt_id=attempt_id)
    if attempt_id is None and node_path is None:
        result["queue_observation"] = inspect_queue(service.workspace.runtime, logdir, run_id)
    if node_path is not None:
        result["node_path"] = node_path
    if attempt_id is None and node_path is None:
        delivery = delivery_denominator(service.workspace.runtime, run_id,
                                        link_graph=bool(graph and graph.get("evidence_watermark")),
                                        terminal_graph=(graph or {}).get("terminal_state"))
    else:
        delivery = {"state": "filtered_scope", "qualified_deliveries": None}
    result["cost_accounting"] = cost_accounting(result, delivery)
    result["assessment"] = assess_run(result)
    annotate(service.workspace.runtime, result["assessment"])
    return result


def pending_dispatches(service, *, cursor=None, limit=100):
    from ..efficiency.budget import inspect_pending_dispatches

    return inspect_pending_dispatches(service.workspace.runtime, cursor=cursor, limit=limit)


def diagnose_run(service, run_id):
    from ..observability.commands import diagnose
    service._known_run(run_id)
    return diagnose(service.workspace.runtime, run_id)


def list_run_artifacts(service, run_id, *, formal=False):
    from ..runtime import sha256
    from ..storage.delivery import verify_version
    from .lifecycle import resolve_manifest_reference
    service._known_run(run_id)
    with closing(service.workspace.runtime.connect()) as db:
        row = db.execute(
            "SELECT d.delivery_id,d.status,a.manifest_json,a.manifest_sha256,r.output "
            "FROM deliveries d JOIN artifact_sets a ON a.artifact_set_id=d.artifact_set_id "
            "JOIN runs r ON r.run_id=d.run_id "
            "WHERE d.run_id=? AND (d.status='published' OR (?=0 AND d.status='superseded')) "
            "ORDER BY d.published_at DESC LIMIT 1", (run_id, int(formal)),
        ).fetchone()
        if row is None and not formal and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='graph_previews'").fetchone():
            row=db.execute("""SELECT 'preview_'||p.run_id AS delivery_id,'preview' AS status,p.path AS manifest_json,r.output,p.manifest_sha256
                    FROM graph_previews p JOIN runs r USING(run_id) WHERE p.run_id=?""",(run_id,)).fetchone()
    if row is None:
        return []
    manifest_path = resolve_manifest_reference(service.workspace.runtime, row['manifest_json'])
    if (formal or row['status'] == 'preview') and (
        not manifest_path.is_file() or sha256(manifest_path) != row['manifest_sha256']
    ):
        raise FlowError('DELIVERY_INVALID', '交付清單指紋與原始版本不符')
    if not manifest_path.is_relative_to(service.workspace.root):
        from ..storage.delivery import delivery_root
        output = Path(row['output']).resolve()
        if output not in service.authorized_external_paths or not manifest_path.is_relative_to(delivery_root(output)):
            raise FlowError('PERMISSION_DENIED', '交付版本位於未授權的工作區外路徑')
    manifest = read_json(manifest_path)
    if formal and (manifest_path.name != 'delivery-manifest.json' or manifest.get('run_id') != run_id):
        raise FlowError('DELIVERY_INVALID', '交付清單不屬於本次正式 Run')
    if manifest_path.name not in {'delivery-manifest.json', 'deliverables.json', 'report.json'}:
        raise FlowError('DELIVERY_INVALID', '未識別的交付清單格式')
    if manifest_path.name == 'delivery-manifest.json' and not verify_version(manifest_path.parent):
        raise FlowError('DELIVERY_INVALID', '版本化交付已遺失或變更')
    if manifest_path.name == 'deliverables.json':
        root = manifest_path.parent.resolve()
        for item in manifest.get('files', []):
            target = (root / item['path']).resolve()
            if (not target.is_relative_to(root) or not target.is_file() or
                    target.stat().st_size != item['size_bytes'] or sha256(target) != item['sha256']):
                raise FlowError('DELIVERY_INVALID', '交付索引所列檔案已變更')
    if manifest_path.name == 'report.json':
        return [{'delivery_id': row['delivery_id'], 'delivery_status': row['status'],
                 'path': 'report.json', 'size_bytes': manifest_path.stat().st_size,
                 'sha256': sha256(manifest_path)}]
    return [{'delivery_id': row['delivery_id'], 'delivery_status': row['status'],
             'path': item['path'], 'size_bytes': item['size_bytes'], 'sha256': item['sha256']}
            for item in manifest.get('files', [])]


def export_diagnostics(service, run_id, target, include_raw=False):
    from ..observability.commands import export_preview
    service._known_run(run_id)
    if include_raw:
        raise FlowError('PERMISSION_DENIED', 'Service 只允許匯出已遮罩診斷')
    destination = service._path(target, allow_external=True)
    return export_preview(service.workspace.runtime, run_id, destination=destination, confirm=True)
