"""Collect isolated, counterbalanced RK03 samples from two installed Runtime releases."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter_ns

from runtime_adoption_gate import MIN_PAIRS, SCENARIOS
from runtime_adoption_probe import digest, elapsed_ms, observation
from verify_product_baseline import extract, file_hash, release_package

PROBE = Path(__file__).with_name('runtime_adoption_probe.py').resolve()
ISOLATED_ENV_VARS = {
    'CODEX_THREAD_ID', 'FLOW_BASE_CODEX_THREAD_ID', 'FLOW_BASE_CODEX_SESSION_FILE',
    'FLOW_BASE_WORKSPACE', 'FLOW_BASE_HOME', 'ROUTINEKEEL_STUDIO_PYTHON', 'ROUTINEKEEL_HOST_CATALOG',
    'VIRTUAL_ENV', 'PYTHONPATH', 'UV_CACHE_DIR', 'UV_PYTHON_INSTALL_DIR', 'UV_PROJECT_ENVIRONMENT',
    'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'AZURE_OPENAI_API_KEY', 'GOOGLE_API_KEY',
    'GEMINI_API_KEY', 'TAVILY_API_KEY', 'OLLAMA_HOST',
}
METADATA = '''
from importlib.metadata import version
import json, sqlite3, sys
print(json.dumps({'runtime': version('flow-base'), 'mcp': version('mcp'),
                  'python': sys.version.split()[0], 'sqlite': sqlite3.sqlite_version}))
'''


@dataclass(frozen=True)
class Release:
    archive: Path
    version: str
    sha256: str
    lock_sha256: str
    runtime_python: Path
    studio_python: Path
    integrated: bool


def read_release(directory, version, installation):
    sums = {name: checksum for checksum, name in (row.split(maxsplit=1) for row in
            (directory / 'SHA256SUMS').read_text(encoding='utf-8-sig').splitlines())}
    archive, checksum = release_package(directory, f'RoutineKeel-workspace-{version}.zip', sums)
    receipt = json.loads(installation.read_text(encoding='utf-8-sig'))
    if receipt.get('archive_sha256') != checksum or receipt.get('version') != version:
        raise ValueError(f'The installation receipt does not identify {archive.name}')
    root = (installation.parent / 'RoutineKeel').resolve(strict=True)
    runtime_python, studio_python = (Path(receipt[key]) for key in ('runtime_python', 'studio_python'))
    for entry in (runtime_python, studio_python):
        if not entry.is_absolute() or not entry.parent.resolve().is_relative_to(root) or not entry.is_file():
            raise ValueError('The receipt does not point to an interpreter inside the isolated installation')
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        integrated = bool({'RoutineKeel/product/routinekeel-product.json', 'RoutineKeel/routinekeel-product.json'} & names)
        locks = [name for name in names if name.endswith(('product/locks/runtime.txt', 'product/locks/documa.txt', 'product-requirements.txt', 'studio-requirements.txt'))]
        if not integrated:
            base, = [name for name in names if name.startswith(f'RoutineKeel/flow_base/flow_base-{version}-') and name.endswith('.whl')]
            locks.append(base)
        fingerprints = {name: hashlib.sha256(bundle.read(name)).hexdigest() for name in locks}
        if not fingerprints:
            raise ValueError(f'No locked installation material for {archive.name}')
    # Keep the venv entry path on POSIX, where bin/python is normally a symlink.
    return Release(archive, version, checksum, digest(fingerprints), runtime_python.absolute(),
                   studio_python.absolute(), integrated)


def base_environment():
    result = {key: value for key, value in os.environ.items() if key.upper() not in ISOLATED_ENV_VARS}
    result.update({'UV_OFFLINE': '1', 'UV_PYTHON_DOWNLOADS': 'never', 'PYTHONIOENCODING': 'utf-8',
                   'PYTHONDONTWRITEBYTECODE': '1'})
    return result


def installed_versions(release, env):
    runtime = subprocess.run([str(release.runtime_python), '-I', '-B', '-c', METADATA], env=env,
                             capture_output=True, text=True, encoding='utf-8', timeout=15, check=True)
    studio = subprocess.run([str(release.studio_python), '-I', '-B', '-c',
                             'from importlib.metadata import version; print(version("workflow-studio"))'],
                            env=env, capture_output=True, text=True, encoding='utf-8', timeout=15, check=True)
    values = json.loads(runtime.stdout)
    if values['runtime'] != release.version or studio.stdout.strip() != release.version:
        raise ValueError(f'The supplied installed interpreters do not match {release.archive.name}')
    return values


def launch_command(workspace, *, integrated):
    if os.name == 'nt':
        script = workspace / ('start.ps1' if integrated else 'workflow_studio/start_studio.ps1')
        return ['pwsh', '-NoProfile', '-File', str(script), '--prepare-only']
    script = workspace / ('start.sh' if integrated else 'workflow_studio/studio.sh')
    return ['sh', str(script), '--prepare-only']


def empty_offline_install(release, directory, env, timeout, raw_log):
    extract(release.archive, directory)
    workspace = directory / 'RoutineKeel'
    phase = 'install_offline_empty'
    with raw_log.open('wb') as log:
        started = perf_counter_ns()
        try:
            result = subprocess.run(launch_command(workspace, integrated=release.integrated), cwd=workspace, env=env,
                                    stdout=log, stderr=subprocess.STDOUT, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            return {'scenario': phase, 'status': 'timeout'}
        timing = elapsed_ms(started)
    text = raw_log.read_text(encoding='utf-8-sig', errors='replace')
    if result.returncode == 0:
        return observation(phase, timing, {'outcome': 'prepared_offline'}, exit_code=0)
    lower = text.lower()
    # Empty caches intentionally exercise the public fail-closed installation path.
    missing = 'product_offline_dependencies_unavailable' in lower or (
        'cache' in lower and ('network is disabled' in lower or 'not found in the cache' in lower)
    )
    if missing and not (workspace / 'flow_base/share_states/product/active.json').exists():
        return observation(phase, timing, {'outcome': 'missing_cached_dependencies'}, exit_code=result.returncode)
    return {'scenario': phase, 'status': 'failed', 'exit_code': result.returncode,
            'diagnostic': 'Empty cache produced an unrecognized installation outcome'}


def host_and_queue(release, directory, example, workflow_id, env, timeout, log):
    directory.mkdir()
    extract(example, directory)
    host_env = {**env, 'ROUTINEKEEL_STUDIO_PYTHON': str(release.studio_python)}
    command = [str(release.runtime_python), '-I', '-B', str(PROBE), str(directory), '--timeout', str(timeout),
               '--workflow-id', workflow_id]
    try:
        with log.open('w', encoding='utf-8') as error:
            result = subprocess.run(command, cwd=directory, env=host_env, stdout=subprocess.PIPE, stderr=error,
                                    text=True, encoding='utf-8', errors='replace', timeout=timeout + 10, check=False)
    except subprocess.TimeoutExpired:
        return {key: {'status': 'timeout'} for key in SCENARIOS if key != 'install_offline_empty'}
    if result.returncode != 0:
        return {key: {'status': 'failed', 'exit_code': result.returncode}
                for key in SCENARIOS if key != 'install_offline_empty'}
    data = json.loads(result.stdout.splitlines()[-1])
    rows = {row['scenario']: row for row in data['observations']}
    return {key: rows.get(key, {'status': 'missing'}) for key in SCENARIOS if key != 'install_offline_empty'}


def run_sample(release, example, workflow_id, env, work_root, logs, name, timeout):
    with tempfile.TemporaryDirectory(prefix='rk3-', dir=work_root) as scratch:
        root = Path(scratch)
        offline = empty_offline_install(release, root / 'cold', env, timeout, logs / (name + '-offline.log'))
        result = host_and_queue(release, root / 'work', example, workflow_id, env, timeout, logs / (name + '-host.log'))
    result['install_offline_empty'] = offline
    return result


def collect(args):
    baseline = read_release(args.baseline_release, args.baseline_version, args.baseline_installation)
    candidate = (baseline if args.comparison == 'aa' else read_release(
        args.candidate_release, args.candidate_version, args.candidate_installation))
    if not shutil.which('uv') or (os.name == 'nt' and not shutil.which('pwsh')):
        raise ValueError('Prepare the pinned uv and native launcher on PATH before measuring offline startup')
    example = args.workflow_archive.resolve(strict=True)
    example_sha = file_hash(example)
    if example_sha != args.workflow_sha256:
        raise ValueError("Benchmark workflow archive checksum mismatch")
    env = base_environment()
    before, after = (installed_versions(release, env) for release in (baseline, candidate))
    common = {key: before[key] for key in ('python', 'sqlite', 'mcp')}
    if any(after[key] != value for key, value in common.items()):
        raise ValueError(f'CPython, SQLite and MCP client versions must match: {before} versus {after}')

    label = 'windows' if os.name == 'nt' else 'wsl' if 'microsoft' in platform.release().lower() else 'linux'
    if label not in ('windows', 'wsl'):
        raise ValueError('RK03 separates Windows and WSL; use one of the two target hosts')
    work_root = args.work_root.resolve(strict=True)
    fixture_sha = digest({'collector': file_hash(Path(__file__)), 'probe': file_hash(PROBE), 'workflow_archive': example_sha, 'workflow_id': args.workflow_id})
    report = {'schema_version': 1, 'comparison': args.comparison, 'platform': label,
              'environment': {'host': platform.node(), 'hardware': {'machine': platform.machine(),
                              'processor': platform.processor(), 'logical_cpus': os.cpu_count(), 'system': platform.release()},
                              'disk': {'device': work_root.stat().st_dev, 'anchor': work_root.anchor},
                              'python': before['python'], 'sqlite': before['sqlite'], 'fixture_sha256': fixture_sha,
                              'host_protocol': f'mcp-stdio SDK {before["mcp"]}',
                              'cache': 'fresh offline installation and fresh isolated workspace per arm'},
              'releases': {arm: {'version': item.version, 'package_sha256': item.sha256, 'lock_sha256': item.lock_sha256}
                           for arm, item in (('A', baseline), ('B', candidate))}, 'pairs': []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    logs = args.output.with_suffix('.logs')
    logs.mkdir(exist_ok=False)
    for index in range(args.samples):
        order = ('A', 'B') if index % 2 == 0 else ('B', 'A')
        samples = {}
        for arm in order:
            try:
                samples[arm] = run_sample(baseline if arm == 'A' else candidate, example, args.workflow_id, env, work_root, logs,
                                          f'{index:03d}-{arm}', args.timeout)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                samples[arm] = {case: {'status': 'failed', 'diagnostic': str(error)} for case in SCENARIOS}
        report['pairs'].append({'index': index, 'order': list(order), 'samples': samples})
        temporary = args.output.with_suffix('.writing')
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        temporary.replace(args.output)
        print(f'{label}/{args.comparison} {index + 1}/{args.samples}', flush=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for prefix in ('baseline', 'candidate'):
        parser.add_argument(f'--{prefix}-release', type=Path, required=prefix == 'baseline')
        parser.add_argument(f'--{prefix}-version', required=prefix == 'baseline')
        parser.add_argument(f'--{prefix}-installation', type=Path, required=prefix == 'baseline')
    parser.add_argument('--comparison', choices=('ab', 'aa'), required=True)
    parser.add_argument('--workflow-archive', type=Path, required=True,
                        help='Separately supplied test archive that preserves the contents of a text file')
    parser.add_argument('--workflow-sha256', required=True)
    parser.add_argument('--workflow-id', required=True)
    parser.add_argument('--work-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--samples', type=int, default=MIN_PAIRS)
    parser.add_argument('--timeout', type=float, default=120)
    args = parser.parse_args(argv)
    if args.samples < 1 or args.timeout <= 0 or args.output.exists():
        parser.error('Provide a new output, positive sample count and positive timeout')
    if args.comparison == 'ab' and not all(getattr(args, 'candidate_' + key) for key in (
        'release', 'version', 'installation',
    )):
        parser.error('An A/B run requires the candidate release and installation receipt')
    collect(args)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
