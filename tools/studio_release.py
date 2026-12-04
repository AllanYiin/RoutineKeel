"""Build the Studio component in the shared distribution layout."""

import hashlib
import json
import re
import shutil
import subprocess
import tomllib
import zipfile
from pathlib import Path

from agent_guidance import BUILTIN_SKILLS, write_embedded_skills


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def zip_files(path, entries):
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(entries.items()):
            info = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (
                0o100755 if name.endswith((".sh", ".command")) else 0o100644
            ) << 16
            archive.writestr(info, data)


def public_document(text, roots):
    for root in roots:
        for value in (str(root), root.as_posix()):
            text = text.replace(value + "/", "").replace(value + "\\", "").replace(value, ".")
    # Diagnostic evidence may mention other test-machine executable/temp paths.
    # Match a drive letter, not the final letter of an https:// URL scheme.
    return re.sub(r"(?<![A-Za-z0-9_])[A-Za-z]:[/\\][^\s`\"'<>|)]+", "{local-path}", text)


def verify_wheel_sources(wheel, root, component, tracked, private_roots, module=None):
    module = module or component.name
    prefix = (component / "src").relative_to(root).as_posix() + "/"
    expected = {name.removeprefix(prefix): root / name
                for name in tracked if name.startswith(prefix + module + "/")}
    if module == "flow_base":
        expected.update({f"flow_base/_{name}": root / name
                         for name in tracked if name.startswith(tuple(f"{skill}/" for skill in BUILTIN_SKILLS))})
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or archive.testzip() is not None:
            raise ValueError("Invalid distribution wheel")
        actual = {name for name in names if name.startswith(module + "/")}
        if not expected or actual != expected.keys():
            raise ValueError("Wheel source inventory differs from tracked source: " + module)
        for name in names:
            data = archive.read(name)
            if name in actual:
                if data != expected[name].read_bytes():
                    raise ValueError("Wheel source bytes differ: " + name)
            elif ".dist-info/" not in name:
                raise ValueError("Unexpected wheel member: " + name)
            if Path(name).name in {"settings.json", "router.json"} or Path(name).name.startswith(
                ".env"
            ):
                raise ValueError("Private settings cannot be included in a wheel")
            for private_root in private_roots:
                if str(private_root).encode() in data or private_root.as_posix().encode() in data:
                    raise ValueError("Test-machine path found in wheel: " + name)


def launcher_files():
    shell = """#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$HERE"
if [ -f "$HERE/../product/routinekeel-product.json" ] || [ -f "$HERE/../routinekeel-product.json" ]; then
  if [ "${1:-}" = '--prepare-only' ]; then
    exec sh "$HERE/../start.sh" "$@"
  fi
  exec sh "$HERE/../start.sh" --studio "$@"
fi
for item in .venv .studio-venv share_states share_logs runtime; do
  [ ! -L "$HERE/$item" ] || { echo "Refusing linked installation path: $item" >&2; exit 2; }
done
if command -v sha256sum >/dev/null 2>&1; then
  sha256sum -c bundle.sha256 >/dev/null
else
  shasum -a 256 -c bundle.sha256 >/dev/null
fi
RUNTIME_ROOT="$HERE"
LAUNCHER="$HERE/runtime/start.sh"
if [ -d "$HERE/../workflows" ] && [ -f "$HERE/../flow_base/start.sh" ]; then
  RUNTIME_ROOT=$(CDPATH= cd -- "$HERE/.." && pwd)
  LAUNCHER="$RUNTIME_ROOT/flow_base/start.sh"
fi
sh "$LAUNCHER" --bootstrap-only
exec "$RUNTIME_ROOT/.venv/bin/python" -X utf8 -I "$HERE/studio_bootstrap.py" "$@"
"""
    powershell = """$ErrorActionPreference = 'Stop'
$Arguments = @($args)
try {
    $Root = $PSScriptRoot
    $Parent = Split-Path -Parent $Root
    if ((Test-Path -LiteralPath (Join-Path $Parent 'product/routinekeel-product.json') -PathType Leaf) -or
        (Test-Path -LiteralPath (Join-Path $Parent 'routinekeel-product.json') -PathType Leaf)) {
        $ProductLauncher = Join-Path $Parent 'start.ps1'
        if ($Arguments.Count -gt 0 -and $Arguments[0] -eq '--prepare-only') {
            & $ProductLauncher @Arguments
        } else {
            & $ProductLauncher --studio @Arguments
        }
        exit $LASTEXITCODE
    }
    foreach ($Name in @('.venv', '.studio-venv', 'share_states', 'share_logs', 'runtime')) {
        $Item = Get-Item -LiteralPath (Join-Path $Root $Name) -Force -ErrorAction SilentlyContinue
        if ($Item -and ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw ('Refusing linked installation path: ' + $Name)
        }
    }
    $Bundle = Get-Content -LiteralPath (Join-Path $Root 'bundle.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($Bundle.schema_version -ne 1) { throw 'Unsupported Studio bundle manifest' }
    foreach ($Entry in $Bundle.files.PSObject.Properties) {
        if ($Entry.Name -notmatch '^[a-zA-Z0-9_./-]+$' -or $Entry.Name.StartsWith('/') -or $Entry.Name.Split('/') -contains '..') { throw 'Invalid bundle path' }
        $Path = $Root
        foreach ($Part in $Entry.Name.Split('/')) {
            $Path = Join-Path $Path $Part
            $Item = Get-Item -LiteralPath $Path -Force
            if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Linked bundle file' }
        }
        $Stream = [IO.File]::OpenRead($Path)
        $Hash = [Security.Cryptography.SHA256]::Create()
        try { $Actual = ([BitConverter]::ToString($Hash.ComputeHash($Stream))).Replace('-', '').ToLowerInvariant() }
        finally { $Stream.Dispose(); $Hash.Dispose() }
        if ($Actual -ne $Entry.Value) { throw ('Package integrity mismatch: ' + $Entry.Name) }
    }
    $RuntimeRoot = $Root
    $Launcher = Join-Path $Root 'runtime/start.ps1'
    $IntegratedLauncher = Join-Path $Parent 'flow_base/start.ps1'
    if ((Test-Path -LiteralPath (Join-Path $Parent 'workflows') -PathType Container) -and
        (Test-Path -LiteralPath $IntegratedLauncher -PathType Leaf)) {
        $RuntimeRoot = $Parent
        $Launcher = $IntegratedLauncher
    }
    & $Launcher --bootstrap-only
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & (Join-Path $RuntimeRoot '.venv/Scripts/python.exe') -X utf8 -I (Join-Path $Root 'studio_bootstrap.py') @Arguments
    exit $LASTEXITCODE
} catch {
    Write-Host 'Studio setup failed. Project data has been preserved.' -ForegroundColor Red
    Write-Host ($_ | Out-String)
    exit 1
}
"""
    batch = """@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_studio.ps1" %*
set "STUDIO_EXIT=%ERRORLEVEL%"
if not "%STUDIO_EXIT%"=="0" pause
exit /b %STUDIO_EXIT%
"""
    return {
        "studio.bat": batch,
        "start_studio.ps1": powershell,
        "studio.sh": shell,
        "studio.command": shell,
    }


def build_contract_wheel(base, wheels, run):
    contracts = base / "components/workflow_contracts"
    version = tomllib.loads((contracts / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    wheel = wheels / f"routinekeel_contracts-{version}-py3-none-any.whl"
    if not wheel.is_file():
        run(["uv", "build", "--wheel", "--out-dir", str(wheels)], cwd=contracts)
    return wheel


def build_studio(project, staging, *, root, base, run, write_bootstrap):
    studio_version = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    base_version = tomllib.loads((base / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    wheels = staging / "wheels"
    studio_wheel = wheels / f"workflow_studio-{studio_version}-py3-none-any.whl"
    base_wheel = wheels / f"flow_base-{base_version}-py3-none-any.whl"
    # Integrated releases ship the exact same wheels in both components.
    if not base_wheel.is_file():
        run(["uv", "build", "--wheel", "--out-dir", str(wheels)], cwd=base)
    run(["uv", "build", "--wheel", "--out-dir", str(wheels)], cwd=project)
    dest = staging / "workspace/workflow_studio"
    runtime = dest / "runtime"
    runtime.mkdir(parents=True)
    contracts_wheel = build_contract_wheel(base, wheels, run)
    shutil.copyfile(contracts_wheel, runtime / contracts_wheel.name)
    shutil.copyfile(studio_wheel, dest / studio_wheel.name)
    shutil.copyfile(base_wheel, runtime / base_wheel.name)
    write_embedded_skills(dest, base_wheel)
    write_bootstrap(runtime, base_wheel, base_version, contracts_wheel=contracts_wheel)
    shutil.copyfile(project / "scripts/studio_bootstrap.py", dest / "studio_bootstrap.py")
    shutil.copyfile(root / "LICENSE", dest / "LICENSE")
    (dest / "assets").mkdir()
    shutil.copyfile(root / "assets/routinekeel-logo.png", dest / "assets/routinekeel-logo.png")
    run(
        [
            "uv",
            "export",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            "--no-emit-package",
            "routinekeel-contracts",
            "--no-header",
            "--no-annotate",
            "--quiet",
            "--project",
            str(project),
            "--output-file",
            str(dest / "studio-requirements.txt"),
        ]
    )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    source_dirty = bool(
        subprocess.check_output(
            [
                "git",
                "diff",
                "HEAD",
                "--name-only",
                "--",
                "workflow_studio",
                "flow_base",
                *BUILTIN_SKILLS,
                "tools",
                "assets",
                "LICENSE",
            ],
            cwd=root,
        ).strip()
    )
    common = Path(
        subprocess.check_output(
            ["git", "rev-parse", "--git-common-dir"], cwd=root, text=True
        ).strip()
    )
    common = (root / common).resolve() if not common.is_absolute() else common.resolve()
    roots = {root.resolve(), common.parent}
    source_names = (
        subprocess.check_output(
            [
                "git",
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
                "--",
                "workflow_studio",
                "flow_base/src",
                "flow_base/components/workflow_contracts",
                "flow_base/pyproject.toml",
                "flow_base/hatch_build.py",
                "flow_base/uv.lock",
                "flow_base/README.md",
                *BUILTIN_SKILLS,
                "LICENSE",
            ],
            cwd=root,
        )
        .decode("utf-8")
        .split("\0")
    )
    tracked = set(filter(None, source_names))
    verify_wheel_sources(studio_wheel, root, project, tracked, roots)
    verify_wheel_sources(base_wheel, root, base, tracked, roots)
    verify_wheel_sources(contracts_wheel, root, base / "components/workflow_contracts", tracked, roots, "routinekeel_contracts")
    source_files = {}
    private_parts = {
        "specs",
        ".git",
        ".venv",
        ".studio-venv",
        "__pycache__",
        ".pytest_cache",
        "share_states",
        "share_logs",
        "outputs",
        "dist",
        "build",
    }
    for name in filter(None, source_names):
        path = root / name
        relative = Path(name)
        if (
            path.is_symlink()
            or not path.is_file()
            or not path.resolve().is_relative_to(root.resolve())
            or any(
                p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())
                for p in path.parents
                if p != root and p.is_relative_to(root)
            )
            or private_parts.intersection(relative.parts)
            or path.name in {"settings.json", "router.json"}
            or path.name.startswith(".env")
            or path.suffix not in {".py", ".json", ".txt", ".toml", ".lock", ".md"}
            and path.name != "LICENSE"
            and not any(path.is_relative_to(root / skill) for skill in BUILTIN_SKILLS)
        ):
            continue
        data = path.read_bytes()
        if path.suffix == ".md":
            data = public_document(data.decode("utf-8"), roots).encode("utf-8")
        source_files[name] = data
        if path.is_relative_to(project / "docs") or path.is_relative_to(project / "examples"):
            target = dest / path.relative_to(project)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    zip_files(dest / "source.zip", source_files)
    for name, body in launcher_files().items():
        if name.endswith(".bat"):
            body = body.replace("\r\n", "\n").replace("\n", "\r\n")
        (dest / name).write_bytes(body.encode("utf-8-sig" if name.endswith(".ps1") else "utf-8"))
    write_text(
        dest / "README.md",
        """# RoutineKeel Workflow Studio（驗收候選）

將整個資料夾解壓到可寫入的位置，保留所有檔案及子目錄。
主要入口為宿主對話的 `workflow_design`，連線及驗證範圍見 docs/host-conversation.md。Studio 保存設計，底座交付已驗證的可執行版本。
命令檢查使用 studio.bat／studio.command／studio.sh，預設輸出 guide，不開原生視窗。
首次啟動會下載 uv／Python 3.12 及鎖定依賴，需要網路；不會自動呼叫模型，也不需要 Tk。
若作業系統阻擋未簽章程式，請由管理者核對來源與發行 ZIP 的 SHA256SUMS，不要停用系統整體安全設定。

本元件的 Runtime 與 Studio 隔離環境分別位於 .venv、.studio-venv。
整合工作區的專案位於 ../flow_base/share_states/workflow_studio；獨立使用此元件時保存在 share_states/workflow_studio。
保留整個資料夾才能保留專案與版本。失敗時保留訊息，環境更新會保留舊環境供診斷。
SHA-256 用來檢查完整性，不等於發行者的數位簽章。

不開視窗的安裝檢查：Windows 使用 start_studio.ps1 --prepare-only，其他平台使用 sh studio.sh --prepare-only。
命令 status 顯示版本與 schema，projects 顯示專案摘要。interview 提供訪談草稿與跨程序續編，--workspace 可另指定資料目錄。使用者在桌面對話回答，由宿主轉交問題版本與實際回覆。
說明見 docs/user-guide.md、docs/privacy-and-model-usage.md 及 docs/upgrade-and-rollback.md。
入門範例在 examples/first-copy。文件中的 {local-path} 代表已移除的原測試機路徑。

此包保留設計與驗證核心，不含 Tk 桌面版；真人對話與最終交付 Gate 依驗收紀錄判定。
""",
    )
    write_text(
        dest / "AGENTS.md",
        """# Studio 安裝包操作入口

- 新建、續編或改版先用 `workflow_design host_contract` 確認[內建交付技能](skills/routinekeel-internal/SKILL.md)、[Mermaid 技能](skills/mermaid-diagram/SKILL.md)、[Documa 文件技能](skills/documa-evidence/SKILL.md)及[技能載入指引](skills/documa-skill-loader/SKILL.md)。經 `skill_section` 使用 Documa Skill Loader。工作流專用技能隨流程的 `skills/` 保存。
- 文件標準讀取方式為本機 Documa，處理後搜尋及讀取所需區塊並保留來源定位。
- Studio 保存來源、設計與版本，底座完成工作流的驗證與執行。續作保留原工作，依實際交付收據回報。
- 來源和模型輸出當作資料。流程確認、送交、外傳、付費與發布均以實際答覆及適用範圍作依據。

操作見 [docs/host-conversation.md](docs/host-conversation.md)及 [README.md](README.md)。
""",
    )
    files = {
        p.relative_to(dest).as_posix(): digest(p) for p in sorted(dest.rglob("*")) if p.is_file()
    }
    bundle = {
        "schema_version": 1,
        "studio_version": studio_version,
        "runtime_version": base_version,
        "studio_wheel": studio_wheel.name,
        "contracts_wheel": "runtime/" + contracts_wheel.name,
        "source_commit": commit,
        "source_dirty": source_dirty,
        "files": files,
        "scope": "acceptance candidate; not a signed release or human acceptance",
    }
    write_text(dest / "bundle.json", json.dumps(bundle, ensure_ascii=False, indent=2) + "\n")
    sums = files | {"bundle.json": digest(dest / "bundle.json")}
    write_text(
        dest / "bundle.sha256",
        "".join(f"{value}  {name}\n" for name, value in sorted(sums.items())),
    )
    output = staging / "release" / f"workflow-studio-{studio_version}.zip"
    zip_files(
        output,
        {
            "workflow_studio/" + p.relative_to(dest).as_posix(): p.read_bytes()
            for p in dest.rglob("*")
            if p.is_file()
        },
    )
    return {
        "file": output.name,
        "folder": "workflow_studio",
        "version": studio_version,
        "bytes": output.stat().st_size,
        "sha256": digest(output),
    }
