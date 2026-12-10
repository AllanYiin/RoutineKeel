"""Build the product and workflow releases in dist, with a separate test workspace."""
import argparse
import ast
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

import documa_runtime
from agent_guidance import (
    BUILTIN_SKILLS,
    write_embedded_skills,
    write_package_guide,
    write_workspace_guide,
)
from product_upgrade import COMPATIBILITY_READER_VERSION

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'dist'
PRODUCT = ROOT
BASE = PRODUCT / 'flow_base'
STUDIO = PRODUCT / 'workflow_studio'
RELEASE_CHANNELS = {'candidate': '開發候選', 'release': '正式發行資產'}
PROVENANCE_FILES = {'provenance.json', 'provenance-trusted-root.jsonl'}


def source_assignment(path, name):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    value, = (node.value for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == name for target in node.targets))
    return value


def product_compatibility():
    runtime = BASE / "src/flow_base/storage/migrations"
    final_migration = source_assignment(runtime / "__init__.py", "MIGRATIONS").elts[-1].id
    studio = STUDIO / "src/workflow_studio/storage/migrations/__init__.py"
    contracts = BASE / "components/workflow_contracts"
    package = contracts / "src/routinekeel_contracts/runtime_environment.py"
    return {
        "runtime_schema": ast.literal_eval(source_assignment(runtime / f"{final_migration}.py", "VERSION")),
        "studio_schema": ast.literal_eval(source_assignment(studio, "SCHEMA_VERSION")),
        "contract_version": project_info(contracts)[1],
        "workflow_package_format": ast.literal_eval(source_assignment(package, "WORKFLOW_PACKAGE_FORMAT")),
        "min_reader_version": COMPATIBILITY_READER_VERSION,
    }


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_archive(destination, paths):
    skip_dirs = {'.git', '.venv', '__pycache__', '.pytest_cache', 'dist', 'outputs',
                 'share_states', 'share_logs', 'pytest-of-agent', 'build'}
    skip_names = {'settings.json', 'router.json', 'split_legacy.py', 'create_launchers.py'}
    skip_exts = {'.pyc', '.zip', '.whl', '.log', '.db', '.sqlite3', '.mp4', '.wav',
                 '.safetensors', '.onnx', '.pt', '.pth', '.pem', '.key', '.jsonl'}
    with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as archive:
        for directory, prefix in paths:
            for file in sorted(directory.rglob('*')):
                rel = file.relative_to(directory)
                if (not file.is_file() or file.is_symlink() or skip_dirs.intersection(rel.parts)
                        or file.name in skip_names or file.name.startswith('.env')
                        or file.suffix.lower() in skip_exts):
                    continue
                archive.write(file, prefix + rel.as_posix())


def run(command, **kwargs):
    subprocess.run(command, check=True, **kwargs)


def project_info(path):
    data = tomllib.loads((path / 'pyproject.toml').read_text(encoding='utf-8'))
    name = data['project']['name']
    version = data['project']['version']
    archive = data.get('tool', {}).get('routinekeel', {}).get('archive-name', name)
    for value in (name, archive):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', value):
            raise ValueError(f'Invalid package or archive name in {path}')
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError(f'Expected major.minor.patch in {path}')
    if path in {BASE, STUDIO}:
        module = name.replace('-', '_')
        tree = ast.parse((path / 'src' / module / '__init__.py').read_text(encoding='utf-8'))
        declared = [node.value.value for node in tree.body
                    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                    and any(isinstance(target, ast.Name) and target.id == '__version__'
                            for target in node.targets)]
        if declared != [version]:
            raise ValueError(f'{module}.__version__ must match pyproject.toml before packaging')
    return name, version, archive


def write_bootstrap(dest, wheel, version, media_wheel=None, *, contracts_wheel):
    documa_assets = dest / 'documa'
    documa_runtime.stage(documa_assets, DIST / 'documa-assets')
    assets = json.loads((ROOT / 'tools/uv-assets.json').read_text(encoding='utf-8'))

    def asset(suffix):
        return next(a for a in assets if a['filename'].endswith(suffix))

    sh_cases, ps_cases = [], []
    for platform, suffix in {
        'Linux:x86_64': 'manylinux_2_17_x86_64.manylinux2014_x86_64.whl',
        'Linux:aarch64': 'manylinux_2_17_aarch64.manylinux2014_aarch64.musllinux_1_1_aarch64.whl',
        'Darwin:arm64': 'macosx_11_0_arm64.whl',
        'Darwin:x86_64': 'macosx_10_12_x86_64.whl',
    }.items():
        a = asset(suffix)
        sh_cases.append(f'    {platform}) uv_url="{a["url"]}"; uv_hash="{a["sha256"]}" ;;')
    for arch, suffix in {'AMD64': 'win_amd64.whl', 'ARM64': 'win_arm64.whl'}.items():
        a = asset(suffix)
        ps_cases.append(f"""        "{arch}" {{ $UvUrl = '{a["url"]}'; $UvHash = '{a["sha256"]}' }}""")
    for name in ('start.sh', 'start.ps1'):
        template = (ROOT / 'tools' / f'{name}.in').read_text(encoding='utf-8')
        body = template.replace('@WHEEL@', wheel.name).replace('@WHEEL_HASH@', sha(wheel))
        body = body.replace('@VERSION@', version)
        body = body.replace('@CONTRACTS_WHEEL@', contracts_wheel.name).replace('@CONTRACTS_SHA256@', sha(contracts_wheel))
        body = body.replace('@MEDIA_WHEEL@', media_wheel.name if media_wheel else '')
        body = body.replace('@MEDIA_SHA256@', sha(media_wheel) if media_wheel else '')
        body = body.replace('@UV_SH_CASES@', '\n'.join(sh_cases)).replace('@UV_PS_CASES@', '\n'.join(ps_cases))
        (dest / name).write_text(body, encoding='utf-8-sig' if name.endswith('.ps1') else 'utf-8', newline='\n')
    (dest / 'start.sh').chmod(0o755)


def write_ui_launchers(dest):
    """Expose optional local tools through the existing bootstrap scripts."""
    wrappers = {
        'open_ui.bat': '@echo off\r\ncall "%~dp0run_app.bat" ui %*\r\n',
        'open_ui.sh': '#!/bin/sh\nHERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec sh "$HERE/run_app.sh" ui "$@"\n',
        'open_ui.command': '#!/bin/sh\nHERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec sh "$HERE/run_app.command" ui "$@"\n',
        'queue_worker.bat': '@echo off\r\ncall "%~dp0run_app.bat" queue-worker %*\r\n',
        'queue_worker.sh': '#!/bin/sh\nHERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec sh "$HERE/run_app.sh" queue-worker "$@"\n',
        'queue_worker.command': '#!/bin/sh\nHERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec sh "$HERE/run_app.command" queue-worker "$@"\n',
    }
    for name, body in wrappers.items():
        target = dest / name
        target.write_text(body, encoding='ascii', newline='')
        if name.endswith(('.sh', '.command')):
            target.chmod(0o755)


def build_project(path, staging):
    name, version, archive_name = project_info(path)
    if path == STUDIO:
        from studio_release import build_studio
        return build_studio(path, staging, root=ROOT, base=BASE,
                            run=run, write_bootstrap=write_bootstrap)
    wheels = staging / 'wheels'
    launcher = BASE / 'scripts/project_launcher.py'
    # The validator expects a generated development launcher. Use an isolated copy.
    validation = staging / 'validate-base'
    shutil.copytree(path, validation, ignore=shutil.ignore_patterns(
        '.venv', 'dist', '__pycache__', '.pytest_cache', '.env', 'outputs', 'share_*'))
    run([sys.executable, str(validation / 'scripts/project_launcher.py'), '--root', str(validation)])
    run([sys.executable, str(validation / 'scripts/apsm_validate.py'),
         '--project', str(validation), '--strict'])
    run(['uv', 'build', '--wheel', '--out-dir', str(wheels)], cwd=path)
    wheel = wheels / f'{name.replace("-", "_")}-{version}-py3-none-any.whl'
    relative = path.relative_to(ROOT)
    dest = staging / 'workspace' / relative
    dest.mkdir(parents=True)
    shutil.copyfile(wheel, dest / wheel.name)
    shutil.copyfile(path / 'README.md', dest / 'README.md')
    shutil.copyfile(path / 'LICENSE' if (path / 'LICENSE').is_file() else ROOT / 'LICENSE', dest / 'LICENSE')
    write_package_guide(dest, path)
    write_embedded_skills(dest, wheel)
    # Optional local media operations are a separate, offline-installable distribution.
    from studio_release import build_contract_wheel
    contracts_wheel = build_contract_wheel(BASE, wheels, run)
    shutil.copyfile(contracts_wheel, dest / contracts_wheel.name)
    media = BASE / 'components/blueprint_media'
    run(['uv', 'build', '--wheel', '--out-dir', str(wheels)], cwd=media)
    media_wheel = wheels / f'routinekeel_blueprint_media-{project_info(media)[1]}-py3-none-any.whl'
    shutil.copyfile(media_wheel, dest / media_wheel.name)
    write_bootstrap(dest, wheel, version, media_wheel, contracts_wheel=contracts_wheel)
    (dest / 'workflow-tools.json').write_text(json.dumps({
        'media': {'wheel':media_wheel.name, 'sha256':sha(media_wheel),
                 'operations':['audio.timeline','subtitle.srt','video.compose']}
    }, indent=2), encoding='utf-8')
    run([sys.executable, str(launcher), '--root', str(dest), '--flow-base-package'])
    write_ui_launchers(dest)
    for document in ('user-guide.md', 'mcp-local.md', 'blueprint-install.md', 'graph-quality.md',
                     'workflow-evolution.md', 'workflow-updates.md', 'known-issues.md'):
        contents = (path / 'docs' / document).read_text(encoding='utf-8')
        contents = contents.replace('../../workflow_studio/', '../workflow_studio/')
        (dest / document).write_text(contents, encoding='utf-8')
    shutil.copyfile(path / 'specs/agent-operation.md', dest / 'agent-operation.md')
    sources = [(BASE, 'flow_base/'), (ROOT / 'tools', 'tools/'), (ROOT / 'product', 'product/'),
               *((ROOT / skill, skill + '/') for skill in BUILTIN_SKILLS),
               (ROOT / 'examples/blueprint-install', 'examples/blueprint-install/')]
    source_archive(dest / 'source.zip', sources)

    output = staging / 'release' / f'{archive_name}-{version}.zip'
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for directory in ('workflows/', 'flow_base/share_logs/', 'flow_base/share_states/'):
            archive.writestr(directory, b'')
        for file in sorted(dest.rglob('*')):
            if file.is_file():
                member = file.relative_to(staging / 'workspace').as_posix()
                if file.suffix in {'.sh', '.command'}:
                    info = zipfile.ZipInfo(member)
                    info.create_system = 3
                    info.external_attr = 0o100755 << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, file.read_bytes())
                else:
                    archive.write(file, member)
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError(f'Corrupted release file: {output}')
    return {'file': output.name, 'folder': relative.as_posix(), 'version': version,
            'bytes': output.stat().st_size, 'sha256': sha(output)}


def workspace_directories(workspace):
    """Create empty layout scaffolding, never copy an installed environment."""
    for name in ('workflows', 'workflow_studio',
                 'flow_base/share_logs', 'flow_base/share_states'):
        (workspace / name).mkdir(parents=True, exist_ok=True)


def write_product_assets(workspace, version, channel):
    product = workspace / "product"
    product.mkdir()
    shutil.copytree(ROOT / "product/locks", product / "locks")
    source_requirements = product / "requirements.in"
    shutil.copyfile(ROOT / "product/requirements.in", source_requirements)
    lock_checker = product / "check-lock.py"
    shutil.copyfile(ROOT / "product/check-lock.py", lock_checker)
    requirements = product / "locks/runtime.txt"
    documa_requirements = product / "locks/documa.txt"
    product_bootstrap = product / "bootstrap.py"
    shutil.copyfile(ROOT / "tools/product_bootstrap.py", product_bootstrap)
    product_upgrade = product / "upgrade.py"
    shutil.copyfile(ROOT / "tools/product_upgrade.py", product_upgrade)
    studio_version = project_info(STUDIO)[1]
    if studio_version != version:
        raise ValueError("The runtime and Studio must be built for the same product release")
    versions = {"flow-base": version, "workflow-studio": studio_version}
    base_wheel, = (workspace / "flow_base").glob(f"flow_base-{version}-*.whl")
    studio_wheel, = (workspace / "workflow_studio").glob(f"workflow_studio-{studio_version}-*.whl")
    contracts, = (workspace / "flow_base").glob("routinekeel_contracts-*.whl")
    media, = (workspace / "flow_base").glob("routinekeel_blueprint_media-*.whl")
    wheels = [base_wheel, studio_wheel, contracts]
    documa_root = workspace / 'flow_base/documa'
    documa = sorted(documa_root.iterdir())
    tiktoken_arm64 = documa_root / documa_runtime.TIKTOKEN_ARM64_WHEEL
    arm64 = (documa_root / documa_runtime.wheel_name('win_arm64')).is_file()
    if arm64 != tiktoken_arm64.is_file() or (channel == 'release' and not arm64):
        raise ValueError('A Windows ARM64 release requires both native Documa and tiktoken wheels')
    if arm64:
        lines = documa_requirements.read_text(encoding='utf-8').splitlines(keepends=True)
        prefix = f'tiktoken=={documa_runtime.TIKTOKEN_VERSION} '
        pin, = (index for index, line in enumerate(lines) if line.startswith(prefix) and line.endswith('\\\n'))
        lines.insert(pin + 1, f'    --hash=sha256:{sha(tiktoken_arm64)} \\\n')
        documa_requirements.write_text(''.join(lines), encoding='utf-8', newline='\n')

    def relative(path):
        return path.relative_to(workspace).as_posix()

    manifest = {
        "schema_version": 1,
        "version": version,
        "channel": channel,
        "components": versions,
        "compatibility": product_compatibility(),
        "requirements": relative(requirements),
        "wheels": [relative(wheel) for wheel in wheels],
        "media": relative(media),
        "runtime_targets": ["windows-amd64", "windows-arm64", "linux-x86_64", "linux-aarch64", "darwin-arm64"],
        "documa": {
            "version": documa_runtime.VERSION,
            "requirements": relative(documa_requirements),
            "tokenizer": f"flow_base/documa/{documa_runtime.TOKENIZER}",
            "supporting_wheels": [f"flow_base/documa/{wheel}" for wheel in documa_runtime.PURE_WHEELS
                                  if not wheel.startswith("win_unicode_console")],
            "windows_wheels": [f"flow_base/documa/{wheel}" for wheel in documa_runtime.PURE_WHEELS
                               if wheel.startswith("win_unicode_console")],
            "platform_wheels": {target: f"flow_base/documa/{documa_runtime.wheel_name(tag)}"
                                for target, (tag, _) in documa_runtime.WHEELS.items()
                                if target != 'windows-arm64' or arm64},
            "bundled_dependencies": [relative(tiktoken_arm64)] if arm64 else [],
            "source_sha256": documa_runtime.WINDOWS_SOURCE_SHA256,
        },
        "files": {relative(path): sha(path) for path in [
            requirements, documa_requirements, source_requirements, lock_checker, product_bootstrap,
            product_upgrade, media, *wheels, *documa,
        ]},
    }
    (product / "routinekeel-product.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8",
    )
    shell = '#!/bin/sh\nHERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec sh "$HERE/flow_base/start.sh" "$@"\n'
    for name in ("start.sh", "run_app.command"):
        (workspace / name).write_text(shell, encoding="utf-8", newline="\n")
    (workspace / "start.ps1").write_text(
        '& (Join-Path $PSScriptRoot "flow_base/start.ps1") @args\nexit $LASTEXITCODE\n', encoding="utf-8",
    )
    (workspace / "run_app.bat").write_text(
        '@echo off\nsetlocal\npowershell.exe -NoLogo -NoProfile -File "%~dp0start.ps1" %*\n'
        'set "ROUTINEKEEL_EXIT=%ERRORLEVEL%"\n'
        'if not "%ROUTINEKEEL_EXIT%"=="0" if "%~1"=="" pause\nexit /b %ROUTINEKEEL_EXIT%\n',
        encoding="ascii",
    )


def version_note(version, channel):
    return f'產品版本：`{version}`｜發行通道：{RELEASE_CHANNELS[channel]}。'


def write_workspace_archive(staging, reports, channel):
    workspace = staging / 'workspace'
    workspace_directories(workspace)
    version = project_info(BASE)[1]
    facts = version_note(version, channel)
    for component, title, description, guide in (
        ('flow_base', 'RoutineKeel 底座', '底座負責工作流安裝、執行、紀錄與成果。', 'user-guide.md'),
        ('workflow_studio', 'RoutineKeel Studio', 'Studio 在宿主對話保存工作流草案、修訂及確認。', 'docs/host-conversation.md'),
    ):
        (workspace / component / 'README.md').write_text(
            f'# {title}\n\n{facts}\n\n{description}\n\n'
            '回到 RoutineKeel 根目錄，Windows 執行 `start.ps1 --prepare-only`，'
            'macOS 或 Linux 執行 `sh start.sh --prepare-only`。'
            '整包啟動器一次準備底座與 Studio 的共用 Python 環境。\n\n'
            f'[操作指南]({guide}) · [整包工作區](../README.md)\n', encoding='utf-8',
        )
    (workspace / 'README.md').write_text(
        f'# RoutineKeel 本機工作區\n\n{facts}\n\n'
        '在根目錄執行 `start.ps1 --prepare-only`（Windows）或 `sh start.sh --prepare-only`（macOS、Linux），'
        '準備底座、Studio 與內附 Documa 的共用 CPython 3.12 環境。看到就緒收據後，可以在桌面對話說'
        '「建立工作流」、「執行工作流」或「改善工作流」。\n\n'
        'Studio 保存工作流草案及各次修訂。送交定稿後先保存受理回執。首次安裝通過基礎檢查後可先提交安裝回執，'
        '待補強能力於背景準備與驗證。取得必要執行資格後，才開放正式使用。'
        '只有指定的業務判斷、關鍵校閱或對外授權需要回覆。\n\n'
        '[對話操作與真人走查](flow_base/user-guide.md) · [本機 MCP 設定](flow_base/mcp-local.md) · '
        '[支援範圍](flow_base/known-issues.md)\n\n'
        '要移入 n8n JSON，可從本機工作台點選「匯入 n8n」，或在宿主讀取遮蔽預覽。'
        '校閱並開啟原草案後，依正常規則定稿、試做及安裝。'
        '[n8n 匯入步驟](workflow_studio/docs/host-conversation.md#匯入-n8n-json)\n\n'
        '宿主指引位於 workflow_studio/AGENTS.md。全包首次解壓時，workflows/ 保持空白。\n\n'
        '可另外取得可攜式流程圖分享包，匯入後依接收端環境檢查及重新綁定工具。'
        '[分享包匯入指引](flow_base/blueprint-install.md#沿工作流接續)\n\n'
        '共享執行紀錄與狀態位於 flow_base/share_logs/ 和 flow_base/share_states/。\n\n'
        '內附 Documa 的平台由就緒收據的 `result.documa.status` 標明。'
        '完整發行含 Windows x64／ARM64 與 Linux x64／ARM64 的共用 Documa。'
        'Apple Silicon 本機提供主程式相依套件。'
        'Intel Mac 仍待符合版本下限的 cryptography wheel。\n', encoding='utf-8')
    write_product_assets(workspace, version, channel)
    output = staging / 'release' / f'RoutineKeel-workspace-{version}.zip'
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('RoutineKeel/', b'')
        standalone_studio = {
            'runtime', 'studio_bootstrap.py', 'bundle.json', 'bundle.sha256', 'studio-requirements.txt',
        }
        for file in sorted(workspace.rglob('*')):
            relative = file.relative_to(workspace)
            if relative.parts[0] == 'workflows' and len(relative.parts) > 1:
                continue
            if (len(relative.parts) > 1 and relative.parts[0] == 'workflow_studio'
                    and relative.parts[1] in standalone_studio):
                continue
            member = 'RoutineKeel/' + relative.as_posix()
            if file.is_dir():
                archive.writestr(member + '/', b'')
            else:
                info = zipfile.ZipInfo(member)
                info.create_system = 3
                info.external_attr = (0o100755 if file.suffix in {'.sh', '.command'} else 0o100644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, file.read_bytes())
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError('Corrupted workspace ZIP')
    return {'file': output.name, 'folder': 'RoutineKeel', 'version': version,
            'bytes': output.stat().st_size, 'sha256': sha(output), 'channel': channel,
            'components': [item['folder'] for item in reports]}


def check_wheel_metadata(data, filename, name, version):
    module = name.replace('-', '_')
    if not re.fullmatch(rf'{re.escape(module)}-{re.escape(version)}-[^/]+\.whl', Path(filename).name):
        raise ValueError(f'Wheel filename does not match package metadata: {filename}')
    with zipfile.ZipFile(io.BytesIO(data)) as wheel:
        metadata, = [n for n in wheel.namelist() if n.endswith('.dist-info/METADATA')]
        fields = BytesParser().parsebytes(wheel.read(metadata), headersonly=True)
        if fields.get('Name', '').replace('_', '-').lower() != name.replace('_', '-').lower() or fields.get('Version') != version:
            raise ValueError(f'Wheel name or version does not match pyproject.toml: {filename}')


def verify_documa_assets(archive, manifest):
    root = 'flow_base/documa/'
    documa = manifest['documa']
    files = manifest['files']
    arm64 = (root + documa_runtime.wheel_name('win_arm64')) in files
    tiktoken = root + documa_runtime.TIKTOKEN_ARM64_WHEEL
    if arm64 != (tiktoken in files) or (manifest['channel'] == 'release' and not arm64):
        raise ValueError('Missing native Windows ARM64 Documa or tiktoken')
    if documa.get('bundled_dependencies', []) != ([tiktoken] if arm64 else []):
        raise ValueError('Unexpected bundled Documa dependencies')
    expected_wheels = {target: root + documa_runtime.wheel_name(tag)
                       for target, (tag, _) in documa_runtime.WHEELS.items()
                       if target != 'windows-arm64' or arm64}
    if documa['platform_wheels'] != expected_wheels or documa['version'] != documa_runtime.VERSION:
        raise ValueError('Unexpected Documa runtime wheel matrix')
    pinned = {root + documa_runtime.wheel_name(tag): digest
              for tag, digest in documa_runtime.WHEELS.values() if digest}
    pinned[root + documa_runtime.TOKENIZER] = documa_runtime.TOKENIZER_SHA256
    if any(files.get(name) != digest for name, digest in pinned.items()):
        raise ValueError('Embedded Documa asset does not match its pinned digest')
    for wheel in documa_runtime.PURE_WHEELS:
        digest = archive.read('RoutineKeel/' + root + wheel + '.sha256').decode('ascii')
        if digest != files.get(root + wheel):
            raise ValueError(f'Embedded Documa dependency checksum mismatch: {wheel}')
    windows = archive.read('RoutineKeel/' + expected_wheels['windows-amd64'])
    with zipfile.ZipFile(io.BytesIO(windows)) as wheel:
        documa_runtime.verify_windows_wheel(wheel)
    if arm64:
        with zipfile.ZipFile(io.BytesIO(archive.read('RoutineKeel/' + expected_wheels['windows-arm64']))) as wheel:
            documa_runtime.verify_windows_wheel(wheel, 'win_arm64')
        with zipfile.ZipFile(io.BytesIO(archive.read('RoutineKeel/' + tiktoken))) as wheel:
            documa_runtime.verify_tiktoken_arm64(wheel)


def verify_embedded_skills(archive, base_wheel):
    members = set(archive.namelist())
    with zipfile.ZipFile(io.BytesIO(base_wheel)) as wheel:
        for skill in BUILTIN_SKILLS:
            prefix = f'flow_base/_{skill}/'
            files = [name for name in wheel.namelist() if name.startswith(prefix)]
            if prefix + 'SKILL.md' not in files:
                raise ValueError(f'Missing built-in RoutineKeel skill in runtime wheel: {skill}')
            for member in files:
                relative = member.removeprefix(prefix)
                content = wheel.read(member)
                for component in ('flow_base', 'workflow_studio'):
                    target = f'RoutineKeel/{component}/{skill}/{relative}'
                    if target not in members or archive.read(target) != content:
                        raise ValueError(f'Embedded RoutineKeel skill file mismatch: {target}')


def verify_release_manifest(directory, *, expected_channel=None, allow_provenance=False):
    """Validate public assets against their source projects and their actual archive bytes."""
    version = project_info(BASE)[1]
    if project_info(STUDIO)[1] != version:
        raise ValueError('The runtime and Studio must be built for the same product release')
    product = f'RoutineKeel-workspace-{version}.zip'
    sources = {product: ('RoutineKeel', version)}
    rows = json.loads((directory / 'versions.json').read_text(encoding='utf-8'))
    by_name = {row['file']: row for row in rows}
    sums = [tuple(line.split(maxsplit=1)) for line in (directory / 'SHA256SUMS').read_text(encoding='utf-8').splitlines()]
    expected = {(row['sha256'], filename) for filename, row in by_name.items()}
    contents = {path.name for path in directory.iterdir()}
    if allow_provenance:
        for filename in PROVENANCE_FILES & contents:
            path = directory / filename
            if not path.is_file() or path.is_symlink():
                raise ValueError(f'Invalid provenance file: {filename}')
        contents -= PROVENANCE_FILES
    if (len(rows) != len(by_name) or set(by_name) != set(sources) or len(sums) != len(sources)
            or set(sums) != expected or contents != {*sources, 'versions.json', 'SHA256SUMS'}):
        raise ValueError('Public assets, versions.json and SHA256SUMS must list the same unique files')
    for filename, (folder, expected_version) in sources.items():
        row = by_name[filename]
        asset = directory / filename
        if ((row['folder'], row['version']) != (folder, expected_version) or not asset.is_file()
                or asset.is_symlink() or asset.stat().st_size != row['bytes'] or sha(asset) != row['sha256']):
            raise ValueError(f'Public asset metadata or checksum mismatch: {filename}')

    channel = by_name[product].get('channel')
    if channel not in RELEASE_CHANNELS or expected_channel is not None and channel != expected_channel:
        raise ValueError('Product release channel mismatch')
    components = {'flow-base': 'flow_base', 'workflow-studio': 'workflow_studio'}
    listed_components = by_name[product]['components']
    expected_components = set(components.values())
    if len(listed_components) != len(expected_components) or set(listed_components) != expected_components:
        raise ValueError('Release manifest product component list mismatch')
    with zipfile.ZipFile(directory / product) as archive:
        if len(archive.infolist()) != len(set(archive.namelist())):
            raise ValueError(f'Duplicate ZIP member: {product}')
        if any(
            member.startswith(("RoutineKeel/workflows/", "RoutineKeel/examples/workflows/"))
            and member != "RoutineKeel/workflows/"
            for member in archive.namelist()
        ):
            raise ValueError("Product archive contains a bundled workflow")
        manifest = json.loads(archive.read('RoutineKeel/product/routinekeel-product.json'))
        if (manifest['schema_version'], manifest['version'], manifest.get('channel'), manifest['components']) != (
            1, version, channel, dict.fromkeys(components, version),
        ):
            raise ValueError('Product manifest version, schema or channel mismatch')
        if 'compatibility' in manifest and manifest['compatibility'] != product_compatibility():
            raise ValueError('Product manifest compatibility does not match its source contracts')
        wheel_names = [*manifest['wheels'], manifest['media']]
        required_files = {manifest['requirements'], manifest['documa']['requirements'],
                          'product/bootstrap.py', 'product/upgrade.py', *wheel_names}
        if not required_files <= manifest['files'].keys():
            raise ValueError('Product manifest is missing a required asset digest')
        for filename, digest in manifest['files'].items():
            if hashlib.sha256(archive.read('RoutineKeel/' + filename)).hexdigest() != digest:
                raise ValueError(f'Product manifest checksum mismatch: {filename}')
        verify_documa_assets(archive, manifest)
        for filename in ('README.md', *(f'{folder}/README.md' for folder in components.values())):
            readme = archive.read('RoutineKeel/' + filename).decode('utf-8')
            if [line for line in readme.splitlines() if line.startswith('產品版本：')] != [version_note(version, channel)]:
                raise ValueError(f'Product README version or channel mismatch: {filename}')
        projects = [BASE, STUDIO, BASE / 'components/workflow_contracts', BASE / 'components/blueprint_media']
        for project in projects:
            name, expected_version, _ = project_info(project)
            module = name.replace('-', '_')
            filename, = [n for n in wheel_names if Path(n).name.startswith(module + '-')]
            data = archive.read('RoutineKeel/' + filename)
            check_wheel_metadata(data, filename, name, expected_version)
            if project == BASE:
                verify_embedded_skills(archive, data)
        if len(wheel_names) != len(projects):
            raise ValueError('Product manifest lists an unexpected wheel set')
    return {'version': version, 'channel': channel, 'assets': sorted(sources)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', help='Select a product component for a named development candidate')
    parser.add_argument('--candidate', help='Build in a new named directory below dist, preserving other package sets')
    parser.add_argument('--reference-packs', action='store_true', help='Build optional domain packs with a named candidate')
    parser.add_argument('--release-channel', choices=RELEASE_CHANNELS, default='candidate')
    args = parser.parse_args()
    if args.reference_packs and (not args.candidate or args.project):
        parser.error('--reference-packs requires a named complete candidate')
    if args.release_channel == 'release' and args.project:
        parser.error('The release channel requires a complete product build')
    component_only = args.project is not None
    projects = [BASE, STUDIO]
    if component_only:
        if not args.candidate:
            parser.error('Standalone component builds require --candidate and are stored in components/')
        selected = {'base': BASE, 'studio': STUDIO, 'workflow-studio': STUDIO}.get(args.project)
        if selected is None:
            selected = next((path for path in projects if path.name == args.project), None)
        if selected is None:
            parser.error(f'Unknown component: {args.project}')
        projects = [selected]

    if DIST.is_symlink() or (hasattr(DIST, 'is_junction') and DIST.is_junction()):
        raise ValueError('Build output cannot be a linked directory')
    DIST.mkdir(exist_ok=True)
    if not DIST.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError('Build output must remain inside the repository')
    candidate = None
    if args.candidate:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', args.candidate):
            parser.error('Candidate name must be a single portable path component')
        candidate = DIST / ('candidate-' + args.candidate)
        if candidate.exists() or candidate.is_symlink():
            parser.error(f'Candidate already exists: {candidate.name}')
    with tempfile.TemporaryDirectory(dir=DIST, prefix='build-') as temporary:
        staging = Path(temporary)
        (staging / 'release').mkdir()
        reports = [build_project(path, staging) for path in projects]
        if projects == [STUDIO]:
            (staging / 'workspace/AGENTS.md').write_text(
                '# Studio 測試工作區\n\n'
                '唯一套件在 workflow_studio/；先讀該目錄的 AGENTS.md 與 README.md。\n'
                '從其 Studio 啟動器操作，不把設計期套件當成 flow.json 領域流程。\n'
                '這是候選安裝驗證區；正式發布與外部資料傳送仍須原有授權。\n',
                encoding='utf-8')
        else:
            write_workspace_guide(staging / 'workspace')
        if not args.project:
            reports.append(write_workspace_archive(staging, reports, args.release_channel))
        component_reports = [report for report in reports if report["folder"] in {"flow_base", "workflow_studio"}]
        if component_reports:
            private_components = staging / "components"
            private_components.mkdir()
            for report in component_reports:
                (staging / "release" / report["file"]).rename(private_components / report["file"])
        if not component_only:
            reports = [report for report in reports if report not in component_reports]
        manifest_dir = staging / ('components' if component_only else 'release')
        (manifest_dir / 'SHA256SUMS').write_text(
            ''.join(f"{item['sha256']}  {item['file']}\n" for item in reports), encoding='utf-8')
        (manifest_dir / 'versions.json').write_text(
            json.dumps(reports, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        if not args.project:
            verify_release_manifest(manifest_dir, expected_channel=args.release_channel)
        if args.reference_packs:
            from reference_packs import build_reference_packs

            build_reference_packs(ROOT, staging / 'domain-packs', run)
        destination = DIST
        if candidate is not None:
            # Expose all three directories together only after verification succeeds.
            destination = staging / 'candidate'
            destination.mkdir()
        # Default builds replace old package sets; named candidates start empty.
        directory_names = ('workspace', 'wheels')
        if not component_only:
            directory_names = ('release',) + directory_names
        if component_reports:
            directory_names += ('components',)
        if args.reference_packs:
            directory_names += ('domain-packs',)
        for name in directory_names:
            target = destination / name
            if (target.is_symlink() or (hasattr(target, 'is_junction') and target.is_junction())
                    or target.resolve().parent != destination.resolve()):
                raise ValueError(f'Refusing linked build output: {target}')
            if target.exists():
                shutil.rmtree(target)
            (staging / name).rename(target)
        if candidate is not None:
            destination.rename(candidate)
    # GitHub Windows runners may use cp1252 stdout; keep the console report ASCII.
    # The published versions.json remains UTF-8 with the original folder names.
    print(json.dumps(reports, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
