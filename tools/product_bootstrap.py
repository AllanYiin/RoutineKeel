"""Prepare and activate one RoutineKeel environment from verified bundle assets."""

import argparse
import hashlib
import json
import os
import platform
import re
import runpy
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

MANIFEST = "routinekeel-product.json"
MARKER = ".routinekeel-product"
STATE = Path("flow_base/share_states/product")


class OfflineDependenciesUnavailable(RuntimeError):
    def __init__(self, missing):
        self.missing = missing
        super().__init__("The uv cache cannot supply the locked product dependencies.")


def owned(root, path):
    for parent in (path, *path.relative_to(root).parents):
        target = parent if parent.is_absolute() else root / parent
        if target.is_symlink() or getattr(target, "is_junction", lambda: False)():
            raise ValueError(f"Linked product path: {target}")
    return path


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def bundle(root):
    manifest = owned(root, root / MANIFEST)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data["schema_version"] != 1:
        raise ValueError("Unsupported product manifest")
    for name, expected in data["files"].items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", name):
            raise ValueError(f"Invalid product file name: {name}")
        if {".", ".."}.intersection(name.split("/")) or sha(owned(root, root / name)) != expected:
            raise ValueError(f"Product asset integrity check failed: {name}")
    assets = [data["requirements"], *data["wheels"], data["media"]]
    if data.get("documa_prepare"):
        assets.append(data["documa_prepare"])
    if not set(assets) <= data["files"].keys():
        raise ValueError("Product manifest contains unverified installation assets")
    return data, sha(manifest)


def python_in(environment):
    return environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def write_receipt(path, data):
    temporary = path.with_name(path.name + "." + uuid4().hex)
    temporary.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


@contextmanager
def preparation_lock(root, state, name="prepare.lock"):
    with owned(root, state / name).open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Both platforms release the advisory lock when the handle closes.
        yield


def matches_environment(python, versions):
    code = (
        "import importlib.metadata as metadata, importlib.util as util, json, sys;"
        "versions = json.loads(sys.argv[1]);"
        "valid = sys.version_info[:2] == (3, 12) and util.find_spec('mcp') is not None;"
        "sys.exit(0 if valid and all(metadata.version(name) == version "
        "for name, version in versions.items()) else 1)"
    )
    return subprocess.run(
        [str(python), "-I", "-c", code, json.dumps(versions)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    ).returncode == 0


def current_environment(root, state, fingerprint, versions):
    receipt = owned(root, state / "active.json")
    try:
        active = json.loads(receipt.read_text(encoding="utf-8"))
        generation = active["generation"]
    except (OSError, ValueError, TypeError, KeyError):
        return None
    if not isinstance(generation, str) or not re.fullmatch(r"[0-9a-f]{16}", generation):
        return None
    if active.get("fingerprint") == fingerprint:
        environment = owned(root, state / "venvs" / generation / ".venv")
        python = python_in(environment)
        marker = owned(root, environment / MARKER)
        if (marker.is_file() and marker.read_text(encoding="ascii") == fingerprint["manifest_sha256"]
                and python.is_file() and matches_environment(python, versions)):
            return python, active
    return None


def prepare(root, uv, data, digest, *, offline, activate=True):
    state = owned(root, root / STATE)
    state.mkdir(parents=True, exist_ok=True)
    fingerprint = {
        "manifest_sha256": digest, "platform": platform.system(),
        "architecture": platform.machine(), "python": platform.python_version(),
    }
    uv_flags = [str(uv), "--no-config", *(["--offline"] if offline else [])]
    with preparation_lock(root, state):
        active = current_environment(root, state, fingerprint, data["components"])
        if active is not None:
            return active
        generation = uuid4().hex[:16]
        directory = owned(root, state / "venvs" / generation)
        directory.mkdir(parents=True, exist_ok=False)
        environment = directory / ".venv"
        python = python_in(environment)
        subprocess.run(
            [*uv_flags, "venv", "--no-project", "--no-python-downloads",
             "--python", sys.executable, str(environment)], stdout=sys.stderr, check=True,
        )
        install = [*uv_flags, "pip", "install", "--python", str(python), "--no-build", "--no-deps"]
        requirements = [*install, "--require-hashes", "-r", str(root / data["requirements"])]
        if offline:
            result = subprocess.run(
                requirements, stdout=sys.stderr, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                check=False,
            )
            if result.stderr:
                sys.stderr.write(result.stderr)
            if result.returncode:
                missing = sorted(set(re.findall(
                    r"\b([A-Za-z0-9][A-Za-z0-9_.-]*) was not found in the cache\b", result.stderr or "",
                )))
                if missing:
                    raise OfflineDependenciesUnavailable(missing)
                result.check_returncode()
        else:
            subprocess.run(requirements, stdout=sys.stderr, check=True)
        subprocess.run(
            [*install, "--offline", *(str(root / name) for name in data["wheels"])],
            stdout=sys.stderr, check=True,
        )
        subprocess.run(
            [*uv_flags, "pip", "check", "--python", str(python)], stdout=sys.stderr, check=True,
        )
        if not matches_environment(python, data["components"]):
            raise RuntimeError("The product environment has incorrect component versions")
        (environment / MARKER).write_text(digest, encoding="ascii")
        with tempfile.TemporaryDirectory(prefix="check-", dir=directory) as scratch:
            subprocess.run(
                [str(python), "-I", "-X", "utf8", "-m", "flow_base.product_probe", scratch],
                stdout=sys.stderr, timeout=180, check=True,
            )
        receipt = {
            "schema_version": 1, "generation": generation, "fingerprint": fingerprint,
            "version": data["version"], "components": data["components"], "ready": True,
        }
        if activate:
            write_receipt(state / "active.json", receipt)
        return python, receipt


def prepare_documa(root, uv, data, python, *, offline):
    helper = data.get("documa_prepare")
    if not helper:
        return {"status": "unavailable"}
    result = subprocess.run(
        [str(python), "-I", "-X", "utf8", str(owned(root, root / helper)), "--uv", str(uv),
         *(["--offline"] if offline else [])],
        stdout=subprocess.PIPE, encoding="utf-8", timeout=900, check=False,
    )
    return json.loads(result.stdout)


def launch(root, uv, arguments):
    data, digest = bundle(root)
    if arguments and arguments[0] == "--":
        arguments = arguments[1:]
    if arguments[:1] == ["--offline"]:
        arguments = arguments[1:]
        offline = True
    else:
        offline = bool(os.environ.get("UV_OFFLINE")) or arguments == ["--prepare-only", "--offline"]
    if arguments[:1] == ["upgrade"]:
        helper_name = "product-upgrade.py"
        if helper_name not in data["files"]:
            raise ValueError("Product upgrade helper is not covered by the manifest")
        helper = runpy.run_path(str(owned(root, root / helper_name)))
        def mutation_lock():
            state = owned(root, root / STATE)
            state.mkdir(parents=True, exist_ok=True)
            return preparation_lock(root, state, "upgrade.lock")

        try:
            result = helper["dispatch"](
                root, digest, arguments[1:], mutation_lock=mutation_lock,
                prepare_product=lambda: prepare(root, uv, data, digest, offline=offline, activate=False),
                compatibility=data.get("compatibility"),
            )
        except helper["UpgradeScopeMismatch"] as error:
            print(json.dumps({"ok": False, "error": {
                "code": "PRODUCT_UPGRADE_SCOPE_MISMATCH",
                "message": "確認的升級或回復範圍與目前狀態不符。",
                "next_action": error.next_action,
            }}, ensure_ascii=False))
            return 1
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
        return 0
    state = owned(root, root / STATE)
    if owned(root, state / "pending-upgrade.json").is_file():
        raise ValueError("An upgrade is pending. Resume it with the original upgrade scope.")
    legacy = ("blueprints", "share_states/state.sqlite3", "workflow_studio/share_states/state.sqlite3",
              "flow_base/share_states/blueprint_drafts")
    if any(owned(root, root / name).exists() for name in legacy):
        raise ValueError("Legacy workspace data found. Start with upgrade preview.")
    if not (state / "active.json").exists() and (state.parent / "base-environment").is_file():
        raise ValueError("Legacy workspace data found. Start with upgrade preview.")
    python, receipt = prepare(root, uv, data, digest, offline=offline)
    if arguments in (["--prepare-only"], ["--prepare-only", "--offline"], ["--bootstrap-only"], ["--install-mcp"]):
        with preparation_lock(root, owned(root, root / STATE), "documa.lock"):
            documa = prepare_documa(root, uv, data, python, offline=offline)
        print(json.dumps({"ok": True, "result": {**receipt, "python": str(python), "documa": documa}}, ensure_ascii=False))
        return 0
    if arguments in (["--install-media"], ["--install-blueprint-media"]):
        return subprocess.call([
            str(uv), "--offline", "--no-config", "pip", "install", "--python", str(python),
            "--no-deps", str(root / data["media"]),
        ])
    command = [str(python), "-I", "-X", "utf8", "-m"]
    if arguments[:1] == ["--studio"]:
        return subprocess.call([
            *command, "workflow_studio", "--workspace", str(root),
            "--runtime-python", str(python), *arguments[1:],
        ])
    return subprocess.call([*command, "flow_base", "--workspace", str(root), *(arguments or ["chat"])])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uv", type=Path, required=True)
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    try:
        return launch(root, args.uv, args.arguments)
    except OfflineDependenciesUnavailable as exc:
        print(json.dumps({
            "ok": False,
            "error": {
                "code": "PRODUCT_OFFLINE_DEPENDENCIES_UNAVAILABLE",
                "message": "目前的 uv 快取缺少鎖定的產品相依套件。",
                "missing_dependencies": exc.missing,
                "next_action": "補齊快取後重跑同一個離線準備命令，或在可連線時執行整包準備。",
            },
        }, ensure_ascii=False))
        return 1
    except (KeyError, OSError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"RoutineKeel product preparation failed for {root}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
