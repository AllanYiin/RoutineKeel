"""Exercise the actual release archives after extracting into clean workspaces."""
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest
from package_paths import RELEASE, ROOT


def full_archive():
    return next(RELEASE.glob('RoutineKeel-workspace-*.zip'))


def test_shipped_subtitle_profiles_keep_filelock_aligned_with_product():
    with zipfile.ZipFile(full_archive()) as product:
        requirements = product.read('RoutineKeel/product-requirements.txt').decode('utf-8')
        locked = next(line.split('==', 1)[1].split()[0] for line in requirements.splitlines()
                      if line.startswith('filelock=='))
        example, = [name for name in product.namelist() if name.startswith('RoutineKeel/examples/workflows/flow_subtitles-')
                    and name.endswith('.zip')]
        exported = product.read(example)
    with zipfile.ZipFile(io.BytesIO(exported)) as workflow:
        wheel, = [name for name in workflow.namelist() if name.endswith('.whl')]
        bundled = workflow.read(wheel)
    with zipfile.ZipFile(io.BytesIO(bundled)) as package:
        for profile in ('asr-cpu', 'asr-cuda', 'demucs-cpu'):
            lock = tomllib.loads(package.read(f'ai_flow01/profiles/{profile}/uv.lock').decode('utf-8'))
            item, = [row for row in lock['package'] if row['name'] == 'filelock']
            assert item['version'] == locked, profile


@pytest.fixture
def extracted(tmp_path):
    target = tmp_path / '安裝位置 with spaces'
    with zipfile.ZipFile(full_archive()) as archive:
        archive.extractall(target)
    return target / 'RoutineKeel'


@pytest.fixture
def with_examples(extracted):
    for package in (extracted / 'examples/workflows').glob('*.zip'):
        with zipfile.ZipFile(package) as archive:
            archive.extractall(extracted)
    return extracted


def cli(workspace, *arguments, ok=True):
    wheel = next((workspace / 'flow_base').glob('flow_base-*.whl'))
    code = 'import sys;sys.path.insert(0,sys.argv.pop(1));from flow_base.cli import main;raise SystemExit(main())'
    command = [sys.executable, '-X', 'utf8', '-I', '-c', code, str(wheel), '--workspace', str(workspace), *map(str, arguments)]
    result = subprocess.run(command, cwd=workspace / 'workflow_studio', capture_output=True, text=True, encoding='utf-8', timeout=45, check=False)
    assert (result.returncode == 0) == ok, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_full_zip_contains_studio_runtime_and_two_uninstalled_examples():
    with zipfile.ZipFile(full_archive()) as archive:
        assert archive.testzip() is None
        names = set(archive.namelist())
        assert all(n.startswith('RoutineKeel/') for n in names)
        for folder in ['flow_base', 'flow_base/share_states', 'flow_base/share_logs', 'workflow_studio', 'workflows']:
            assert 'RoutineKeel/' + folder + '/' in names
        assert not any(n.startswith('RoutineKeel/blueprints/') for n in names)
        assert 'RoutineKeel/workflow_studio/studio.bat' in names
        assert {n for n in names if n.startswith('RoutineKeel/workflows/')} == {'RoutineKeel/workflows/'}
        assert not any(n.endswith('/flow.json') for n in names)
        assert not any(n.startswith('RoutineKeel/workflow_studio/runtime/') for n in names)
        assert 'RoutineKeel/workflow_studio/studio_bootstrap.py' not in names
        for component in ('flow_base', 'workflow_studio'):
            guide = archive.read(f'RoutineKeel/{component}/README.md').decode('utf-8')
            assert '共用 Python 環境' in guide
            assert 'start.sh --prepare-only' in guide
            assert '.studio-venv' not in guide
        examples = {Path(n).name for n in names if n.startswith('RoutineKeel/examples/workflows/')}
        assert len(examples) == 2
        assert {name.rsplit('-', 1)[0] for name in examples} == {'flow_copy', 'flow_subtitles'}
        assert not any(part in {'.venv', '.studio-venv', 'outputs', '.git', '__pycache__'} for name in names for part in name.split('/'))
        assert not any(name.endswith(('/settings.json', '/router.json', '/state.sqlite3', '/model.bin')) for name in names)
        assert all(name.endswith('/') for name in names if '/share_states/' in name or '/share_logs/' in name)
        assert archive.getinfo('RoutineKeel/flow_base/start.sh').external_attr >> 16 & 0o111


def test_public_release_only_offers_full_product_and_workflow_packages():
    reports = json.loads((RELEASE / 'versions.json').read_text(encoding='utf-8'))
    combined = full_archive().name
    with zipfile.ZipFile(full_archive()) as full:
        assert {path.name for path in RELEASE.glob('*.zip')} == {report['file'] for report in reports}
        for report in reports:
            path = RELEASE / report['file']
            assert hashlib.sha256(path.read_bytes()).hexdigest() == report['sha256']
            if report['file'] == combined:
                continue
            assert report['folder'].startswith('workflows/')
            name = 'RoutineKeel/examples/workflows/' + report['file']
            assert full.read(name) == path.read_bytes()


def verify_manifest(folder):
    return subprocess.run(
        [sys.executable, '-B', str(ROOT / 'tools/verify_product_release.py'), '--release', str(folder), '--manifest-only'],
        check=False, capture_output=True, encoding='utf-8', timeout=30,
    )


def test_build_release_manifest_and_package_guides_agree():
    result = verify_manifest(RELEASE)
    assert result.returncode == 0, result.stderr
    facts = json.loads(result.stdout)
    assert f"RoutineKeel-workspace-{facts['version']}.zip" == full_archive().name
    assert facts['channel'] in {'candidate', 'release'}


@pytest.mark.parametrize(('change', 'message'), [
    ('readme', 'Product README version or channel mismatch'),
    ('product', 'Product manifest version, schema or channel mismatch'),
    ('product_schema', 'Product manifest version, schema or channel mismatch'),
    ('components', 'Release manifest product component list mismatch'),
    ('duplicate_component', 'Release manifest product component list mismatch'),
    ('requirements_digest', 'Product manifest is missing a required asset digest'),
    ('duplicate_zip_member', 'Duplicate ZIP member'),
    ('name', 'must list the same unique files'),
    ('digest', 'Public asset metadata or checksum mismatch'),
    ('extra', 'must list the same unique files'),
])
def test_release_manifest_fails_early_when_public_assets_drift(tmp_path, change, message):
    candidate = tmp_path / 'release'
    shutil.copytree(RELEASE, candidate)
    path = candidate / full_archive().name
    if change == 'name':
        path.rename(candidate / 'RoutineKeel-workspace-0.0.0.zip')
    elif change == 'extra':
        path.with_name('unexpected.zip').write_bytes(b'additional public asset')
    elif change == 'digest':
        with path.open('ab') as stream:
            stream.write(b'changed')
    elif change in {'components', 'duplicate_component'}:
        listing = candidate / 'versions.json'
        rows = json.loads(listing.read_text(encoding='utf-8'))
        row, = [r for r in rows if r['file'] == path.name]
        if change == 'components':
            row['components'].remove('workflow_studio')
        else:
            row['components'].append('workflow_studio')
        listing.write_text(json.dumps(rows), encoding='utf-8')
    else:
        original = path.read_bytes()
        with zipfile.ZipFile(io.BytesIO(original)) as source, zipfile.ZipFile(path, 'w') as changed:
            for item in source.infolist():
                content = source.read(item)
                if change == 'readme' and item.filename == 'RoutineKeel/README.md':
                    content = content.replace(path.stem.removeprefix('RoutineKeel-workspace-').encode(), b'0.0.0', 1)
                if item.filename == 'RoutineKeel/routinekeel-product.json':
                    manifest = json.loads(content)
                    if change == 'product':
                        manifest['version'] = '0.0.0'
                    elif change == 'product_schema':
                        manifest['schema_version'] = 2
                    elif change == 'requirements_digest':
                        del manifest['files'][manifest['requirements']]
                    content = json.dumps(manifest).encode()
                changed.writestr(item, content)
            if change == 'duplicate_zip_member':
                with pytest.warns(UserWarning, match='Duplicate name'):
                    changed.writestr('RoutineKeel/README.md', source.read('RoutineKeel/README.md'))
        listing = candidate / 'versions.json'
        rows = json.loads(listing.read_text(encoding='utf-8'))
        row, = [r for r in rows if r['file'] == path.name]
        row.update(bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        listing.write_text(json.dumps(rows), encoding='utf-8')
        (candidate / 'SHA256SUMS').write_text(
            ''.join(f"{r['sha256']}  {r['file']}\n" for r in rows), encoding='utf-8',
        )
    result = verify_manifest(candidate)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stderr


def test_product_manifest_covers_shared_bootstrap_lock_and_wheels():
    with zipfile.ZipFile(full_archive()) as archive:
        product = json.loads(archive.read('RoutineKeel/routinekeel-product.json'))
        assert product['schema_version'] == 1
        assert product['components']['flow-base'] == product['version']
        assert product['components']['workflow-studio'] == product['version']
        assert len(product['wheels']) == 3
        assert product['documa_prepare'] == 'flow_base/documa/prepare.py'
        assert sum(name.startswith('flow_base/documa/documa-0.9.0-cp310-cp310-')
                   for name in product['files']) == 3
        for name, digest in product['files'].items():
            assert hashlib.sha256(archive.read('RoutineKeel/' + name)).hexdigest() == digest
        requirements = archive.read('RoutineKeel/' + product['requirements']).decode('utf-8')
        assert 'mcp==' in requirements and 'pillow==' in requirements
        assert '--hash=sha256:' in requirements and not any(
            line.startswith(('-e ', '../')) or 'file://' in line for line in requirements.splitlines()
        )
        assert 'RoutineKeel/start.ps1' in archive.namelist()
        assert archive.getinfo('RoutineKeel/start.sh').external_attr >> 16 & 0o111
        studio_wheel, = [name for name in product['wheels'] if name.startswith('workflow_studio/')]
        with zipfile.ZipFile(io.BytesIO(archive.read('RoutineKeel/' + studio_wheel))) as studio:
            guide = json.loads(studio.read('workflow_studio/data/workflow_guides/course-video-subtitles.json'))
            assert guide['workflow'] == 'course-video-subtitles'


def test_packaged_studio_defaults_to_conversation_without_native_ui(extracted):
    wheel = next((extracted / 'workflow_studio').glob('workflow_studio-*.whl'))
    with zipfile.ZipFile(wheel) as package:
        assert not any(name.startswith('workflow_studio/ui/') for name in package.namelist())
    assert not list((extracted / 'workflow_studio').glob('open_studio.*'))
    code = '''
import importlib.abc, sys
sys.path.insert(0, sys.argv.pop(1))
class NoTk(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args):
        if fullname == "tkinter" or fullname.startswith("tkinter."):
            raise AssertionError("Tk must not be loaded")
sys.meta_path.insert(0, NoTk())
from workflow_studio.__main__ import main
raise SystemExit(main())
'''
    result = subprocess.run([sys.executable, '-X', 'utf8', '-I', '-c', code, str(wheel)],
                            cwd=extracted, capture_output=True, text=True, encoding='utf-8', timeout=15, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['result']['mode'] == 'host_conversation'


def test_bundled_host_skill_available_from_packaged_cli_and_both_component_guides(extracted):
    relative = Path('skills/routinekeel-internal')
    host = cli(extracted, 'workflow-design', 'host_contract')['result']
    contract = host['host_skill']
    assert contract['first_section'] == 'design'
    for component in ('flow_base', 'workflow_studio'):
        skill = extracted / component / relative
        assert (skill / 'SKILL.md').read_bytes() == contract['entry'].encode('utf-8')
        guide = (extracted / component / 'AGENTS.md').read_text(encoding='utf-8')
        assert (relative / 'SKILL.md').as_posix() in guide
        for key in ('diagram_skill', 'document_skill', 'skill_loader'):
            assert hashlib.sha256((extracted / component / host[key]['path']).read_bytes()).hexdigest() == host[key]['entry_sha256']
            assert host[key]['path'] in guide
    if shutil.which('documa'):
        chapter = cli(extracted, 'workflow-design', 'skill_section', '--section', 'delivery')['result']
        assert '工具綁定補強操作表' in chapter['content']
        assert (extracted / 'flow_base' / relative / chapter['member']).read_text(encoding='utf-8') == chapter['content']
    bad = cli(extracted, 'workflow-design', 'skill_section', '--section', '../SKILL.md', ok=False)
    assert bad['error']['code'] == 'INVALID_CONFIGURATION'


def test_clean_catalog_then_opt_in_example_execution_and_cache(extracted):
    assert not list((extracted / 'workflows').iterdir())
    assert not list((extracted / 'flow_base/share_states').iterdir())
    assert not list((extracted / 'flow_base/share_logs').iterdir())
    assert cli(extracted, 'catalog')['result']['tasks'] == []
    assert not list((extracted / 'flow_base/share_states').iterdir())
    example, = (extracted / 'examples/workflows').glob('flow_copy-*.zip')
    with zipfile.ZipFile(example) as archive:
        archive.extractall(extracted)
    assert [row['folder'] for row in cli(extracted, 'catalog')['result']['tasks']] == [
        'FLOW_檔案複製範例'
    ]
    source = extracted / 'workflows/FLOW_檔案複製範例/測試 input.txt'
    source.write_text('實際發行包：解壓、計畫、執行、快取。\n', encoding='utf-8')
    plan = cli(extracted, 'plan', '--task', 'ai_flow02', '--input', source)['result']
    assert plan['blocked'] == []
    output = Path(plan['output'])
    assert output.parent == source.parent / 'outputs'
    first = cli(extracted, 'run', '--task', 'ai_flow02', '--input', source)['result']
    second = cli(extracted, 'run', '--task', 'ai_flow02', '--input', source)['result']
    assert first['steps'][0]['status'] == 'executed'
    assert second['steps'][0]['status'] == 'cached'
    assert first['job_id'] == second['job_id']
    assert (output / 'artifacts/result.bin').read_bytes() == source.read_bytes()
    assert (extracted / 'flow_base/share_states/state.sqlite3').is_file()
    assert (extracted / 'flow_base/share_logs' / first['flow_id'] / first['run_id'] / 'report.json').is_file()
    assert not (extracted / 'share_states').exists()
    assert not (extracted / 'share_logs').exists()


@pytest.mark.parametrize('private_studio', [False, True], ids=['product', 'legacy-test-package'])
def test_packaged_runtime_has_the_mandatory_validator(extracted, private_studio):
    if private_studio:
        private, = (RELEASE.parent / 'components').glob('workflow-studio-*.zip')
        folder = extracted.parent / 'workflow_studio/runtime'
        with zipfile.ZipFile(private) as archive:
            for name in archive.namelist():
                if name.startswith('workflow_studio/runtime/') and name.endswith('.whl'):
                    archive.extract(name, extracted.parent)
    else:
        folder = extracted / 'flow_base'
    base_wheel, = folder.glob('flow_base-*.whl')
    contracts_wheel, = folder.glob('routinekeel_contracts-*.whl')
    code = """
import sys
sys.path[:0] = sys.argv[1:3]
from flow_base.blueprints.ir import check_with_studio
from routinekeel_contracts import validator
assert validator.__file__.startswith(sys.argv[2])
assert check_with_studio({}, {"tools": {}}, None)["status"] == "FAIL"
assert not any(name.startswith("workflow_studio") for name in sys.modules)
"""
    subprocess.run([sys.executable, '-I', '-c', code, str(base_wheel), str(contracts_wheel)],
                   cwd=extracted, check=True, timeout=20)


@pytest.mark.parametrize('relative', [
    'workflows', 'flow_base/share_states/job', 'flow_base/share_logs/job',
    'blueprints/job', 'workflow_studio/job',
    'workflows/FLOW_課程影片產生字幕/outputs/job',
])
def test_clean_release_protects_shared_directories_and_other_flows(with_examples, relative):
    extracted = with_examples
    source = extracted / 'input.txt'
    source.write_text('do not overwrite other workflows', encoding='utf-8')
    result = cli(extracted, 'plan', '--task', 'ai_flow02', '--input', source,
                 '--output', extracted / relative, ok=False)
    assert result['error']['code'] == 'OUTPUT_PROTECTED'


def test_nested_launch_folder_must_belong_to_workflows(with_examples):
    from flow_base.runtime import FlowError
    from flow_base.workspace import Workspace
    ws = Workspace(with_examples)
    assert ws.task_at(with_examples / 'workflows/FLOW_檔案複製範例').manifest.id == 'ai_flow02'
    with pytest.raises(FlowError, match='流程目錄'):
        ws.task_at(with_examples / 'workflow_studio')


@pytest.mark.parametrize('nested', [False, True])
def test_subtitle_review_resolves_relative_output_and_import_at_workspace(tmp_path, monkeypatch, nested):
    from ai_flow01.adapter import Adapter
    from flow_base.runtime import Runtime
    if nested:
        (tmp_path / 'workflows').mkdir()
    home = tmp_path / ('flow_base/share_states' if nested else 'share_states')
    runtime = Runtime(home)
    output = 'workflows/FLOW_字幕/outputs/job' if nested else '字幕/outputs/job'
    (tmp_path / output).mkdir(parents=True)
    adapter = Adapter()
    observed = {}

    def review(runtime, directory, operation, **parameters):
        observed.update(directory=directory, operation=operation, parameters=parameters)
        return {'status': 'REVIEW_REQUIRED'}

    monkeypatch.setattr(adapter, 'review_operation', review)
    adapter.invoke_action(runtime, 'review-import', {'output': output, 'csv_path': '填答.csv'})
    assert observed['directory'] == tmp_path / output
    assert observed['parameters']['csv_path'] == str(tmp_path / '填答.csv')
