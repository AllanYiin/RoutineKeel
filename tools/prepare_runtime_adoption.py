"""Install a checksummed RK03 release in a new directory before timed observations."""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from benchmark_runtime_adoption import base_environment, launch_command
from verify_product_baseline import extract, release_package, run, seed_cache
from verify_product_release import read_receipt, verify_shared_environment


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--runtime-cache', type=Path)
    parser.add_argument('--studio-cache', type=Path)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args(argv)
    if not shutil.which('uv') or (os.name == 'nt' and not shutil.which('pwsh')):
        parser.error('Provide pinned uv and the native launcher on PATH')
    sums = {name: checksum for checksum, name in (line.split(maxsplit=1) for line in
            (args.release / 'SHA256SUMS').read_text(encoding='utf-8-sig').splitlines())}
    archive, checksum = release_package(args.release, f'RoutineKeel-workspace-{args.version}.zip', sums)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    extract(archive, output)
    workspace = output / 'RoutineKeel'
    integrated = any((workspace / path).is_file() for path in ('product/routinekeel-product.json', 'routinekeel-product.json'))
    seed_cache(args.runtime_cache, workspace / 'flow_base/share_states/packages')
    seed_cache(args.studio_cache, workspace / 'workflow_studio/share_states/packages')
    environment = base_environment()
    if not args.offline:
        del environment['UV_OFFLINE']
    environment['PATH'] = str(Path(sys._base_executable).parent) + os.pathsep + environment['PATH']

    def invoke(label, command):
        return run(command, env=environment, label=label, reports=output, cwd=workspace, timeout=600)

    starter = launch_command(workspace, integrated=integrated)
    invoke('prepare', starter)
    if integrated:
        ready = read_receipt(output / 'prepare.log')['result']
        invoke('restart', [*starter, '--offline'])
        warm = read_receipt(output / 'restart.log')['result']
        runtime_python = studio_python = verify_shared_environment(workspace, ready, warm)
    else:
        install = (['pwsh', '-NoProfile', '-File', str(workspace / 'flow_base/start.ps1')] if os.name == 'nt'
                   else ['sh', str(workspace / 'flow_base/start.sh')])
        invoke('install-mcp', [*install, '--install-mcp'])
        python = Path('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        runtime_python = workspace / '.venv' / python
        studio_python = workspace / 'workflow_studio/.studio-venv' / python
    for entry in (runtime_python, studio_python):
        if not entry.is_file():
            raise RuntimeError(f'Installation did not produce {entry.relative_to(workspace)}')
    receipt = {'version': args.version, 'archive_sha256': checksum,
               'runtime_python': str(runtime_python), 'studio_python': str(studio_python)}
    (output / 'installation.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
