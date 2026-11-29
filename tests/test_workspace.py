import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from flow_base.intent import local_intent, model_intent
from flow_base.runtime import FlowError, atomic_json, sha256
from flow_base.workspace import Workspace
from package_paths import RELEASE, WHEELS

ROOT = Path(__file__).resolve().parents[1]




def cli(workspace, *args, ok=True):
    env = dict(os.environ, PYTHONPATH=str(ROOT / 'flow_base/src'), PYTHONDONTWRITEBYTECODE='1')
    r = subprocess.run([sys.executable, '-m', 'flow_base', '--workspace', str(workspace), *map(str, args)],
                       env=env, capture_output=True, text=True, timeout=40, check=False)
    if ok:
        assert r.returncode == 0, r.stdout + r.stderr
    else:
        assert r.returncode != 0, r.stdout
    return json.loads(r.stdout)


def test_catalog_registers_flows_without_importing_tasks(workspace):
    data = cli(workspace, 'catalog')['result']
    assert len(data['tasks']) == 2
    assert (workspace / 'share_states/state.sqlite3').is_file()
    assert not (workspace / 'share_states/plugins').exists()
    assert all(row['flow_id'].startswith('flow_') for row in data['tasks'])


def test_base_alone_is_valid(tmp_path):
    assert cli(tmp_path, 'list')['result'] == []
    assert cli(tmp_path, 'run', '--task', 'ai_flow02', '--input', 'x', '--output', 'y', ok=False)['error']['code'] == 'TASK_UNKNOWN'


def test_two_task_packages_share_state_and_separate_logs(workspace):
    source = workspace / '測試 空格.txt'
    source.write_text('one runtime, multiple tasks\n')
    first = cli(workspace, 'run', '--task', 'ai_flow02', '--input', source, '--output', workspace/'copy')['result']
    again = cli(workspace, 'run', '--task', 'ai_flow02', '--input', source, '--output', workspace/'copy')['result']
    assert first['steps'][0]['status'] == 'executed'
    assert again['steps'][0]['status'] == 'cached'
    assert (workspace/'copy/artifacts/result.bin').read_bytes() == source.read_bytes()
    demo = cli(workspace, 'demo', '--task', 'ai_flow01', '--output', workspace/'demo')['result']
    assert demo['asr_executed'] is False
    assert (workspace/'demo/artifacts/subtitles.srt').is_file()
    runtime = Workspace(workspace).runtime
    with closing(runtime.connect()) as db:
        attempt = db.execute('SELECT attempt_id,status FROM step_attempts WHERE run_id=?',
                             (demo['run_id'],)).fetchone()
    assert attempt['status'] == 'succeeded'
    assert any(event['name'] == 'step.started' and event['step_attempt_id'] == attempt['attempt_id']
               for event in runtime.events(demo['run_id'], limit=100)['events'])
    assert any(event['name'] == 'step.finished' and event['step_attempt_id'] == attempt['attempt_id']
               for event in runtime.events(demo['run_id'], limit=100)['events'])
    assert (workspace/'share_states/state.sqlite3').is_file()
    assert first['flow_id'] == again['flow_id']
    assert first['run_id'] != again['run_id']
    assert first['job_id'] == again['job_id']
    assert (workspace/'share_logs'/first['flow_id']/first['run_id']/'report.json').is_file()
    assert not (workspace/'ai_flow02/.venv').exists()


def test_workspace_relocation_preserves_cache(workspace):
    (workspace/'data.txt').write_text('portable state')
    first = cli(workspace, 'run', '--task', 'ai_flow02', '--input', 'data.txt', '--output', 'out')['result']
    moved = workspace.parent / (workspace.name + '-moved')
    shutil.copytree(workspace, moved)
    second = cli(moved, 'run', '--task', 'ai_flow02', '--input', 'data.txt', '--output', 'out')['result']
    assert first['job_id'] == second['job_id']
    assert first['flow_id'] == second['flow_id'] and first['run_id'] != second['run_id']
    assert second['steps'][0]['status'] == 'cached'


def test_cache_corruption_recomputed(workspace):
    (workspace/'data.txt').write_text('correct')
    first = cli(workspace, 'run', '--task', 'ai_flow02', '--input', 'data.txt', '--output', 'out')['result']
    cache = workspace/'share_states/artifacts'/first['steps'][0]['cache_key']/'result.json'
    cache.write_text('corrupted')
    second = cli(workspace, 'run', '--task', 'ai_flow02', '--input', 'data.txt', '--output', 'out')['result']
    assert second['steps'][0]['status'] == 'executed'
    assert (workspace/'out/artifacts/result.bin').read_text() == 'correct'
    from flow_base.core.service import WorkflowService

    receipt = WorkflowService(workspace).inspect_efficiency(second["run_id"])
    decision, = receipt["cache_activity"]["steps"]
    assert decision["decision"] == "invalid_result"
    rules = {rule["rule_id"]: rule["verdict"] for rule in receipt["assessment"]["findings"]}
    assert rules["CACHE-06"] == "warning"


def test_legacy_cache_reuses_across_runs_but_not_across_an_authority_change(workspace):
    (workspace / "data.txt").write_text("scoped result", encoding="utf-8")
    options = ("run", "--task", "ai_flow02", "--input", "data.txt", "--output", "out")
    first = cli(workspace, *options)["result"]
    same_scope = cli(workspace, *options)["result"]
    assert first["run_id"] != same_scope["run_id"] and same_scope["steps"][0]["status"] == "cached"
    from flow_base.core.service import WorkflowService

    receipt = WorkflowService(workspace).inspect_efficiency(same_scope["run_id"])
    hit, = receipt["cache_activity"]["steps"]
    assert hit["decision"] == "hit" and hit["key_version"] == 2
    assert hit["key"] == same_scope["steps"][0]["cache_key"] and hit["cache_primary_bytes"] > 0
    rules = {rule["rule_id"]: rule["verdict"] for rule in receipt["assessment"]["findings"]}
    assert rules["CACHE-04"] == rules["CACHE-08"] == "pass"
    manifest = workspace / "ai_flow02" / "flow.json"
    before = json.loads(manifest.read_text(encoding="utf-8"))
    after = {**before, "llm_policy": "forbidden" if before.get("llm_policy") != "forbidden" else "optional"}
    atomic_json(manifest, after)
    changed_scope = cli(workspace, *options)["result"]
    assert changed_scope["steps"][0]["status"] == "executed"
    assert changed_scope["steps"][0]["cache_key"] != first["steps"][0]["cache_key"]
    assert Workspace(workspace).runtime.cached(first["steps"][0]["cache_key"]).is_file()


def test_cache_entries_cannot_resolve_outside_workspace_state(tmp_path):
    from flow_base.runtime import Runtime

    runtime = Runtime(tmp_path / "state")
    runtime.initialize()
    outside = tmp_path / "other"
    outside.write_text("outside the cache", encoding="utf-8")
    with closing(runtime.connect()) as db, db:
        for key, location in (("relative", "../other"), ("absolute", str(outside))):
            db.execute("INSERT INTO steps VALUES(?,?,?,?,?)",
                       (key, "done", location, sha256(outside), time.time()))
    assert runtime.cached("relative") is None
    assert runtime.cached("absolute") is None
    assert runtime.lookup_cache("relative") == (None, "invalid_scope")
    assert runtime.lookup_cache("absolute") == (None, "invalid_scope")


def test_changed_output_not_overwritten(workspace):
    (workspace/'data.txt').write_text('input')
    (workspace/'out').mkdir()
    (workspace/'out/keep').write_text('keep')
    result = cli(workspace, 'run', '--task', 'ai_flow02', '--input', 'data.txt', '--output', 'out', ok=False)
    assert result['error']['code'] == 'OUTPUT_EXISTS'


def test_natural_language_copy_executes(workspace):
    (workspace/'講義.txt').write_text('檔案內容')
    result = cli(workspace, 'ask', '複製「講義.txt」存到「輸出」', '--execute')['result']
    assert result['status'] == 'complete'
    assert (workspace/'輸出/artifacts/result.bin').read_text() == '檔案內容'


def test_natural_language_missing_file_no_execution(workspace):
    result = cli(workspace, 'ask', '幫我產生字幕', '--execute')['result']
    assert result['status'] == 'needs_input' and result['executed'] is False


def test_ambiguous_workflows_ask(workspace):
    intent = local_intent(Workspace(workspace), '複製影片並產生字幕')
    assert intent.task is None and intent.questions


def test_negated_task_does_not_execute(workspace):
    result = cli(workspace, 'ask', '不要產生字幕', '--execute')['result']
    assert result['status'] == 'needs_input'


def test_currency_never_guessed(workspace):
    intent = local_intent(Workspace(workspace), '字幕預算上限兩元')
    assert intent.questions and not intent.overrides


def test_subtitle_language_rules(workspace):
    intent = local_intent(Workspace(workspace), '將「課程.mp4」做成英文字幕，使用 CPU')
    assert intent.task == 'ai_flow01' and intent.input == '課程.mp4'
    assert intent.overrides['options']['language'] == 'en'


def test_intent_cannot_supply_code(workspace):
    atomic_json(workspace/'intent.json', {'task':'ai_flow01', 'input':'x.mp4', 'overrides': {'profile_project':'/tmp/evil'}})
    result = cli(workspace, 'dispatch', '--intent', workspace/'intent.json', '--execute', ok=False)
    assert result['error']['code'] == 'INTENT_PARAMETER'


def test_intent_cannot_add_unknown_task(workspace):
    atomic_json(workspace/'intent.json', {'task': 'ai_flow999', 'input': 'x.txt'})
    assert cli(workspace, 'dispatch', '--intent', workspace/'intent.json', ok=False)['error']['code'] == 'TASK_UNKNOWN'


def test_unconfigured_polish_is_not_silently_skipped(workspace):
    result = cli(workspace, 'ask', '字幕請潤飾', '--input', 'x.mp4')
    assert result['result']['status'] == 'needs_input'


def test_task_wheel_tamper_is_detected(workspace):
    wheel = next((workspace/'ai_flow02').glob('*.whl'))
    wheel.write_bytes(wheel.read_bytes() + b'alteration')
    result = cli(workspace, 'plan', '--task', 'ai_flow02', ok=False)
    assert result['error']['code'] == 'TASK_INTEGRITY'


def test_archive_escape_is_rejected(workspace):
    folder = workspace/'ai_flow02'
    manifest = json.loads((folder/'flow.json').read_text())
    wheel = folder/manifest['package']
    with zipfile.ZipFile(wheel, 'w') as z:
        z.writestr('../escape', 'bad')
    manifest['sha256'] = sha256(wheel)
    atomic_json(folder/'flow.json', manifest)
    assert cli(workspace, 'plan', '--task', 'ai_flow02', ok=False)['error']['code'] == 'TASK_ARCHIVE'
    assert not (workspace/'escape').exists()


def test_plugin_cache_tamper_is_repaired(workspace):
    cli(workspace, 'prepare', '--task', 'ai_flow02')
    file = next((workspace/'share_states/plugins').glob('*/ai_flow02/adapter.py'))
    file.write_text('raise RuntimeError("tamper")')
    assert cli(workspace, 'prepare', '--task', 'ai_flow02')['result']['ok']
    assert 'tamper' not in file.read_text()


def test_router_cache_and_budget(workspace):
    config = {'enabled': True, 'model': 'test', 'pricing_verified': True, 'pricing_note': 'test only',
                  'input_usd_per_million': 1, 'output_usd_per_million': 2, 'budget_usd': 0.25}
    atomic_json(workspace/'share_states/settings/router.json', config)
    calls = []
    def transport(*_):
        calls.append(1)
        return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'task':'ai_flow02','input':'x.txt'})}}],
                'usage': {'prompt_tokens':100, 'completion_tokens':20}}
    ws = Workspace(workspace)
    model_intent(ws, 'copy x.txt', transport=transport, selected=ws.task('ai_flow02'))
    _, usage = model_intent(ws, 'copy x.txt', transport=transport, selected=ws.task('ai_flow02'))
    assert len(calls) == 1 and usage['calls'] == 1
    config['budget_usd'] = 0.000001
    atomic_json(workspace/'share_states/settings/router.json', config)
    with pytest.raises(FlowError, match='budget'):
        model_intent(ws, 'different request', transport=transport, selected=ws.task('ai_flow02'))
    assert len(calls) == 1


def test_distributions_never_bundle_environment_or_models():
    import tomllib
    for name in ('flow_base', 'ai_flow01', 'ai_flow02'):
        archive_name = {'ai_flow01': 'flow_subtitles', 'ai_flow02': 'flow_copy'}.get(name, name)
        folder = {'ai_flow01': '課程影片產生字幕', 'ai_flow02': '檔案複製範例'}.get(name, name)
        project = ROOT / folder if name == 'flow_base' else ROOT / 'workflows' / ('FLOW_' + folder)
        version = tomllib.loads((project/'pyproject.toml').read_text())['project']['version']
        with zipfile.ZipFile(RELEASE/f'{archive_name}-{version}.zip') as z:
            folder = 'flow_base' if name == 'flow_base' else 'workflows/FLOW_' + folder
            allowed = set()
            if name == 'flow_base':
                allowed = {'workflows/', 'blueprints/'}
                for guide in (ROOT / 'blueprints/binding-guides').glob('*.json'):
                    member = guide.relative_to(ROOT).as_posix()
                    assert z.read(member) == guide.read_bytes()
                    allowed.add(member)
            assert all(n.startswith(folder + '/') or n in allowed for n in z.namelist())
            assert not any('.venv' in n.split('/') or n.endswith('model.bin') for n in z.namelist())
            assert z.testzip() is None
            assert z.getinfo(folder+'/run_app.sh').external_attr >> 16 & 0o111
            wheel = next(n for n in z.namelist() if n.endswith('.whl'))
            import hashlib
            wheel_hash = hashlib.sha256(z.read(wheel)).hexdigest()
            if name == 'flow_base':
                assert wheel_hash in z.read(folder+'/start.sh').decode('utf-8')
                assert wheel_hash in z.read(folder+'/start.ps1').decode('utf-8-sig')
                assert all(folder + '/' + entry in z.namelist() for entry in
                           ('queue_worker.bat', 'queue_worker.sh', 'queue_worker.command', 'mcp-local.md'))
            else:
                manifest = json.loads(z.read(folder+'/flow.json'))
                assert manifest['sha256'] == wheel_hash
                assert manifest['package'] == Path(wheel).name
            import io
            with zipfile.ZipFile(io.BytesIO(z.read(folder+'/source.zip'))) as source:
                assert not any('.venv' in n.split('/') for n in source.namelist())
                if name == 'flow_base':
                    assert any(n.endswith('specs/mcp-queue-v1.md') for n in source.namelist())
    version = tomllib.loads((ROOT/'flow_base/pyproject.toml').read_text())['project']['version']
    with zipfile.ZipFile(WHEELS/f'flow_base-{version}-py3-none-any.whl') as z:
        assert {'flow_base/core/queue.py', 'flow_base/execution/queue_worker.py',
                'flow_base/storage/migrations/v004.py'} <= set(z.namelist())
        assert not any(n.startswith(('ai_flow01/', 'ai_flow02/')) or 'subtitles' in n or
                       n.endswith('/worker.py') or 'profiles/' in n for n in z.namelist())


def test_failed_run_has_registered_ids(workspace):
    result = cli(workspace, 'run', '--task', 'ai_flow02', '--input', 'missing.txt', '--output', 'out', ok=False)
    details = result['error']['details']
    assert details['flow_id'].startswith('flow_') and details['run_id'].startswith('run_')
    rows = cli(workspace, 'history', '--task', 'ai_flow02')['result']
    assert rows[0]['run_id'] == details['run_id'] and rows[0]['status'] == 'failed'
    assert (workspace/'share_logs'/details['flow_id']/details['run_id']/'failure.json').is_file()


def test_update_preserves_flow_id(workspace):
    first = cli(workspace, 'list')['result']
    path = workspace/'ai_flow02/flow.json'
    manifest = json.loads(path.read_text())
    manifest['version'] = '0.2.9'
    atomic_json(path, manifest)
    after = cli(workspace, 'list')['result']
    assert first[1]['flow_id'] == after[1]['flow_id']
    assert after[1]['version'] == '0.2.9'


def test_concurrent_registration_only_creates_one_id(tmp_path):
    import concurrent.futures

    from flow_base.runtime import Runtime
    runtime = Runtime(tmp_path/'share_states')
    runtime.initialize()
    def register(_):
        return runtime.register_flow('ai_flow01', '0.2.0', 'x', 'test')
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(register, range(8)))
    assert len(set(ids)) == 1


def test_flow_id_is_an_executable_entry(workspace):
    (workspace/'input.txt').write_text('flow id dispatch')
    flow_id = next(t['flow_id'] for t in cli(workspace, 'list')['result'] if t['id'] == 'ai_flow02')
    result = cli(workspace, 'run', '--flow-id', flow_id, '--input', 'input.txt', '--output', 'out')['result']
    assert result['flow_id'] == flow_id and result['run_id'].startswith('run_')


def completed_run(service, run_id):
    # The supervisor is a fresh interpreter. Verify startup and the active work
    # separately so a cold import does not consume the execution deadline.
    deadline = time.monotonic() + 60
    status = service.get_run_status(run_id)
    while status["execution_status"] in {"created", "queued", "preparing"}:
        assert time.monotonic() < deadline, f"Supervisor did not start: {status}"
        time.sleep(0.1)
        status = service.get_run_status(run_id)
    deadline = time.monotonic() + 10
    while status["execution_status"] not in {"succeeded", "failed", "interrupted", "cancelled"}:
        assert time.monotonic() < deadline, f"Active run did not complete: {status}"
        time.sleep(0.1)
        status = service.get_run_status(run_id)
    return status
