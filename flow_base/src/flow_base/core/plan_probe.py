"""One-shot read-only planner; the task wheel is extracted only to a temp dir."""
from __future__ import annotations

import argparse
import sqlite3
import tempfile
import traceback
from pathlib import Path

from pydantic import ValidationError

from ..runtime import FlowError, Runtime, atomic_json, read_json
from ..storage.readonly import capture_state, connect_state, query_state
from ..workspace import Workspace


class ReadOnlyRuntime(Runtime):
    def __init__(self, home, temporary):
        super().__init__(home)
        self._state_copy = Path(temporary) / 'state.sqlite3'
        self._state_observation = None

    def initialize(self):
        return None

    def _observe(self):
        if self._state_observation is None:
            self._state_observation = capture_state(self.home / 'state.sqlite3', self._state_copy)
        return self._state_observation

    def read_state(self, query):
        return query_state(self._state_copy, self._observe(), query)

    def connect(self):
        observation = self._observe()
        if observation.code == 'DB_NOT_INITIALIZED':
            raise FlowError('PLAN_NO_STATE', '尚無狀態資料庫；plan 不會建立資料庫')
        if observation.code:
            raise FlowError(observation.code, '無法唯讀取得狀態資料庫', source=observation.source())
        return connect_state(self._state_copy)

    def lookup_cache(self, key):
        if self._observe().code is not None:
            return None, 'unknown'
        try:
            return super().lookup_cache(key)
        except sqlite3.Error:
            return None, 'unknown'

    def _blocked(self, *_args, **_kwargs):
        raise FlowError('PLAN_SIDE_EFFECT', 'plan 只允許唯讀查詢，不可準備環境或執行 Worker')

    register_flow = start_run = update_run = remember = prepare_profile = worker = lock = state_lock = _blocked


def probe(request, temporary, *, include_submission=True):
    from ..engine import _execution_identity, _execution_spec_hash, plan
    from ..outputs import choose_output

    workspace = Workspace(Path(request['workspace']))
    workspace.runtime = ReadOnlyRuntime(workspace.runtime.home, temporary)
    workspace.runtime.logs = Path(temporary) / 'logs'
    task = workspace.task(request['task'], read_only=True)
    cache_root = Path(temporary) / 'plugins'
    cache_root.mkdir()
    task.load(workspace.runtime, cache_root=cache_root)
    workflow = task.configuration(workspace.runtime, request.get('overrides') or {})
    source = Path(request['source']) if request.get('source') else None
    output = Path(request['output']) if request.get('output') else None
    result = plan(workspace.runtime, task, workflow, source, output)
    result['flow_id_source'] = task.flow_id_source
    if task.flow_id_status == 'unavailable':
        result['blocked'].append({'code': task.flow_id_source['code'], 'message': '無法確認工作流的正式身分。'})
        result['ready_to_prepare'] = False
    if not include_submission:
        return {'plan': result}
    from .agent import describe
    result["invocation"]=describe(task, runtime=workspace.runtime)
    resolved_output = choose_output(workspace.runtime, task, source, output)
    fingerprint = None
    if task.flow_id is not None and source is not None and source.is_file() and resolved_output is not None:
        _, input_hash, _ = _execution_identity(workspace.runtime, task, source, resolved_output)
        fingerprint = _execution_spec_hash(workspace.runtime, task, workflow, input_hash,
                                           resolved_output, bool(request.get('offline')))
    blockers = result.get("blocked") or []
    hard_blocked = any(item.get("recoverable_bindings") is not True for item in blockers)
    result["next_actions"]=([] if hard_blocked or not fingerprint else
        [{"tool":"submit_workflow","arguments":{"workflow_id":getattr(task, "version_reference", task.manifest.id),"source":str(source),
          "output":str(output) if output else None,"overrides":request.get("overrides") or {},
          "offline":bool(request.get("offline")),"execution_spec_hash":fingerprint}}])
    return {'plan': result, 'execution_spec_hash': fingerprint,
            'flow_id_status': task.flow_id_status,
            'estimates_status': 'declared' if result.get('estimates') else 'unknown'}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--response', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        request = read_json(args.request)
        with tempfile.TemporaryDirectory(prefix='routinekeel-plan-') as temporary:
            result = probe(request, temporary)
        atomic_json(args.response, {'ok': True, 'result': result})
        return 0
    except FlowError as exc:
        from ..diagnostics import redact
        atomic_json(args.response, {'ok': False, 'error': {'code': exc.code,
                    'message': redact(str(exc)), 'details': redact(exc.details)}})
        return 2
    except (ValidationError, ValueError, OSError, KeyError, ImportError) as exc:
        atomic_json(args.response, {'ok': False, 'error': {'code': 'INPUT_OR_ENVIRONMENT',
                    'message': '計畫輸入、流程設定或本機環境未通過檢查。',
                    'details': {'exception_type': type(exc).__name__}}})
        return 2
    except Exception as exc:  # noqa: BLE001 -- the isolated planning process returns a structured error to its caller
        atomic_json(args.response, {'ok': False, 'error': {'code': 'PLAN_PROBE_FAILED',
                    'message': '隔離計畫程序未能完成；請查本機診斷。',
                    'details': {'exception_type': type(exc).__name__,
                                'frames': [{'function': frame.name, 'line': frame.lineno}
                                           for frame in traceback.extract_tb(exc.__traceback__)]}}})
        return 3


if __name__ == '__main__':
    raise SystemExit(main())
