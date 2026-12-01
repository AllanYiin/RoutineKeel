"""Build and exercise installed Runtime, Studio, and contract wheels."""

import argparse
import asyncio
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ('flow_base', 'workflow_studio', 'flow_base/components/workflow_contracts')
PACKAGES = ('flow-base', 'workflow-studio', 'routinekeel-contracts')


def _run(args, **kwargs):
    return subprocess.run([str(value) for value in args], check=True, **kwargs)


def _sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _wheel_matrix(output):
    uv = shutil.which('uv')
    if uv is None:
        raise RuntimeError('Provide the pinned uv executable on PATH')
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with (tempfile.TemporaryDirectory(prefix='rk-wheel-') as temporary,
          tempfile.TemporaryDirectory(prefix='wheel-build-', dir=output.parent) as wheel_output):
        folder = Path(temporary)
        wheels = Path(wheel_output)
        for project in PROJECTS:
            _run([uv, 'build', '--wheel', '--python', sys.executable, '--out-dir', wheels, ROOT / project], cwd=ROOT)
        files = sorted(wheels.glob('*.whl'))
        if len(files) != len(PROJECTS):
            raise RuntimeError('Expected the three product wheel files')
        environment = folder / 'environment'
        _run([uv, 'venv', '--no-project', '--no-python-downloads', '--python', sys.executable, environment], cwd=folder)
        python = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        requirements = []
        for project, extras in (('flow_base', ['--extra', 'mcp']), ('workflow_studio', [])):
            target = folder / (project + '.txt')
            no_local = [entry for package in PACKAGES for entry in ('--no-emit-package', package)]
            _run([uv, 'export', '--locked', '--no-dev', '--project', ROOT / project, *extras, *no_local,
                  '--format', 'requirements.txt', '--output-file', target, '--quiet'], cwd=ROOT)
            requirements.extend(['-r', target])
        _run([uv, 'pip', 'install', '--python', python, '--require-hashes', *requirements], cwd=folder)
        _run([uv, 'pip', 'install', '--python', python, '--no-deps', *(path.as_uri() for path in files)], cwd=folder)
        _run([uv, 'pip', 'check', '--python', python], cwd=folder)
        report = subprocess.run([str(python), '-I', '-B', str(Path(__file__).resolve()), '--installed'],
                                cwd=folder, capture_output=True, encoding='utf-8', check=False)
        if report.returncode:
            raise RuntimeError('Installed wheel checks failed:\n' + report.stderr)
        result = json.loads(report.stdout)
        result['wheels'] = {path.name: _sha(path) for path in files}
    output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(f"Installed wheel checks passed on {result['platform']} / Python {result['python']}")


async def _mcp_doctor(base):
    from mcp import Client, StdioServerParameters

    async with Client(StdioServerParameters(command=base[0], args=[*base[1:], 'mcp-stdio'])) as client:
        response = await client.call_tool('doctor', {})
        if response.is_error:
            raise RuntimeError('The installed MCP tool reported an error')
        return json.loads(response.content[0].text)


def _installed():
    import filelock
    import routinekeel_contracts
    from flow_base.runtime import Runtime
    from flow_base.storage import migrations
    from workflow_studio.service import StudioService
    from workflow_studio.storage import sqlite as studio_sqlite

    import flow_base
    import workflow_studio

    prefix = Path(sys.prefix).resolve()
    for module in (filelock, flow_base, routinekeel_contracts, workflow_studio):
        if not Path(module.__file__).resolve().is_relative_to(prefix):
            raise RuntimeError(f'{module.__name__} was not imported from the wheel environment')
    if metadata.version('filelock') != '4.3.2':
        raise RuntimeError('The installed FileLock did not match the audited pin')
    root = Path.cwd() / 'workspace'
    runtime = Runtime(root / 'share_states')
    current = migrations.MIGRATIONS
    studio_version = studio_sqlite.SCHEMA_VERSION
    try:
        migrations.MIGRATIONS = current[:9]
        studio_sqlite.SCHEMA_VERSION = 19
        runtime.initialize(recover_runs=False)
        with closing(runtime.connect()) as db, db:
            db.execute("INSERT INTO flows VALUES('flow_fixture','fixture','1','hash','Fixture',1,1)")
        with StudioService.open_workspace(root) as studio:
            project = studio.projects.create('Wheel fixture')
    finally:
        migrations.MIGRATIONS = current
        studio_sqlite.SCHEMA_VERSION = studio_version
    runtime.initialize(recover_runs=False)
    with closing(runtime.connect()) as db:
        assert db.execute("SELECT task_id FROM flows WHERE flow_id='flow_fixture'").fetchone()[0] == 'fixture'
    with StudioService.open_workspace(root) as studio:
        assert studio.projects.get(project.project_id).name == 'Wheel fixture'
        assert studio.repository.schema_version == studio_version
    with runtime.state_lock('wheel-smoke', timeout=1):
        # A distinct FileLock instance must time out on the same workspace lock.
        try:
            with runtime.state_lock('wheel-smoke', timeout=0.1):
                raise AssertionError('A second instance acquired a held lock')
        except flow_base.runtime.FlowError as error:
            assert error.code == 'BUSY'
    with runtime.state_lock('wheel-smoke', timeout=1):
        pass

    base = [sys.executable, '-I', '-B', '-X', 'utf8', '-m', 'flow_base', '--workspace', str(root)]
    process = subprocess.run([*base, 'doctor', '--format=json'], capture_output=True, encoding='utf-8', check=False)
    cli = json.loads(process.stdout)
    mcp = asyncio.run(_mcp_doctor(base))
    assert process.returncode in (0, 1) and cli['ok'] and mcp['ok']
    for response in (cli, mcp):
        runtime_check = next(item for item in response['result']['checks'] if item['name'] == 'sqlite')
        assert runtime_check['source']['freshness'] == 'live'
        assert runtime_check['schema_version'] == current[-1].VERSION
    print(json.dumps({
        'platform': platform.system(), 'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version,
        'packages': {name: metadata.version(name) for name in (*PACKAGES, 'filelock')},
        'legacy_sources': {'runtime': 9, 'studio': 19},
        'checks': ['wheel_import', 'filelock_timeout', 'filelock_reacquire', 'legacy_runtime', 'legacy_studio', 'cli', 'mcp'],
    }))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output', type=Path)
    mode.add_argument('--installed', action='store_true')
    args = parser.parse_args()
    if args.installed:
        _installed()
    else:
        _wheel_matrix(args.output)


if __name__ == '__main__':
    main()
