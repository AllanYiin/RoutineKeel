import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

from runtime_fixtures import write_task

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('agent_guidance',ROOT/'tools/agent_guidance.py')
guide=importlib.util.module_from_spec(spec);spec.loader.exec_module(guide)


def test_guidance_keeps_domain_policy_out_of_base(tmp_path):
    base = tmp_path / 'flow_base'
    base.mkdir()
    flow = tmp_path / 'workflows' / '自訂 中文流程'
    flow.mkdir(parents=True)
    guide.write_workspace_guide(tmp_path)
    guide.write_package_guide(base,ROOT/'flow_base')
    scoped = tmp_path / 'scoped-guide'
    scoped.mkdir()
    (scoped / 'AGENTS.md').write_text(
        '測試階段 REQUIRED\n[共用契約](../../flow_base/AGENTS.md)\n', encoding='utf-8'
    )
    guide.write_package_guide(flow, scoped)
    common=(base/'AGENTS.md').read_text()
    domain=(flow/'AGENTS.md').read_text()
    assert 'catalog' in common and 'plan' in common and 'run' in common
    assert '測試階段 REQUIRED' not in common
    assert '測試階段 REQUIRED' in domain
    assert '../../flow_base/AGENTS.md' in domain
    assert (flow/'../../flow_base/AGENTS.md').resolve() == base/'AGENTS.md'
    assert '../../../flow_base' not in domain
    assert 'blueprint_completion host_contract' not in common
    assert 'skills/routinekeel-internal/SKILL.md' in common
    assert 'skills/mermaid-diagram/SKILL.md' in common
    assert 'skills/documa-evidence/SKILL.md' in common and 'Documa Skill Loader' in common
    assert 'workflow-design host_contract' in common
    assert '必要步驟未就緒時回報受阻' in common
    workspace_guide = (tmp_path/'AGENTS.md').read_text()
    assert 'flow_base/AGENTS.md' in workspace_guide
    assert '開啟或恢復' in workspace_guide and '內建技能' in workspace_guide


def test_agent_rules_are_scoped_and_reference_authoritative_files():
    import re

    candidates = [ROOT / 'AGENTS.md', ROOT / 'flow_base/AGENTS.md', ROOT / 'workflow_studio/AGENTS.md']
    assert not list(ROOT.glob('CLAUDE.md'))
    for path in candidates:
        content = path.read_text(encoding='utf-8')
        assert len(content.splitlines()) < 60, path
        assert not (path.parent / 'CLAUDE.md').exists()
        for reference in re.findall(r'\]\(([^)]+)\)', content):
            assert (path.parent / reference.split('#')[0]).exists(), (path, reference)
    assert 'host_contract' in candidates[0].read_text(encoding='utf-8')
    assert all('host_contract' not in path.read_text(encoding='utf-8') for path in candidates[1:])
    root_guide = candidates[0].read_text(encoding='utf-8')
    assert 'skills/mermaid-diagram/SKILL.md' in root_guide
    assert 'skills/documa-evidence/SKILL.md' in root_guide and 'Documa Skill Loader' in root_guide
    assert 'skills/routinekeel-internal/SKILL.md' in root_guide


def test_generic_flow_gets_guide_without_domain_source(tmp_path):
    guide.write_package_guide(tmp_path, tmp_path / 'generic-task')
    text=(tmp_path/'AGENTS.md').read_text()
    assert '../../flow_base/AGENTS.md' in text and 'large-v3' not in text


def test_agent_cli_from_task_directory_executes_selected_flow(tmp_path):
    task_dir=tmp_path/'中文 改名流程'
    write_task(task_dir)
    source=tmp_path/'input.txt';source.write_text('agent uses installed flow')
    output=tmp_path/'out'
    env=dict(os.environ,PYTHONPATH=str(ROOT/'flow_base/src'),PYTHONDONTWRITEBYTECODE='1')
    def call(*args):
        p=subprocess.run([sys.executable,'-m','flow_base','--workspace',str(tmp_path),*args],
             cwd=task_dir,env=env,text=True,capture_output=True,timeout=40, check=False)
        assert p.returncode==0,p.stdout+p.stderr
        return json.loads(p.stdout)['result']
    catalog=call('catalog');assert catalog['tasks'][0]['folder']==task_dir.name
    plan=call('plan','--task',task_dir.name,'--input',str(source),'--output',str(output))
    assert plan['blocked']==[]
    result=call('run','--task',task_dir.name,'--input',str(source),'--output',str(output))
    assert result['flow_id'] and result['run_id'] and result['steps'][0]['status']=='executed'
    assert (output/'artifacts/result.bin').read_text()==source.read_text()
