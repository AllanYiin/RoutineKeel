"""Stage and prepare the pinned Documa companion in its own Python environment."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

VERSION = "0.9.0"
RELEASE = f"https://github.com/AllanYiin/Documa/releases/download/v{VERSION}"
WHEELS = {
    ("Windows", "x86_64"): (
        "win_amd64",
        "172f20a68b806aeafc4c2ce89f3e03c1c0f55e8c7ccf79e93c92ff1cc51c43de",
    ),
    ("Linux", "x86_64"): (
        "manylinux_2_28_x86_64",
        "113a64f7712fe4396bcecacd443f55ebeb29f0ae2cdcf2458ed29c969a3e3742",
    ),
    ("Linux", "aarch64"): (
        "manylinux_2_28_aarch64",
        "b8550fc69d62480112a9b7efd50527623776179baadc36a419bcdc6d6c57f90e",
    ),
}
TOKENIZER = "fb374d419588a4632f3f557e76b4b70aebbca790"
TOKENIZER_URL = (
    "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
)
TOKENIZER_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
REQUIREMENTS = "documa-requirements.txt"
PURE_WHEELS = {
    "red_black_tree_mod-1.22-py3-none-any.whl": (
        "red-black-tree-mod-1.22.tar.gz",
        "48/75/bfa342a2ebfc9623b701f1c6995b9906fd6dd2cedf6bce777d09e23303ac",
        "38e3652903a2bf96379c27c2082ca0b7b905158662dd7ef0c97f4fd93a9aa908",
    ),
    "win_unicode_console-0.5-py3-none-any.whl": (
        "win_unicode_console-0.5.zip",
        "89/8d/7aad74930380c8972ab282304a2ff45f3d4927108bb6693cabcc9fc6a099",
        "d4142d4d56d46f449d6f00536a73625a871cba040f0bc1a2e305a04578f07d1e",
    ),
}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def wheel_name(platform_tag):
    return f"documa-{VERSION}-cp310-cp310-{platform_tag}.whl"


def verify(path, expected):
    if not path.is_file() or path.is_symlink() or sha256(path) != expected:
        raise ValueError(f"Documa asset failed integrity check: {path.name}")


def cached_asset(url, digest, cached, local=None):
    if not cached.exists():
        candidate = Path(local) / cached.name if local else None
        if candidate is not None and candidate.is_file():
            verify(candidate, digest)
            shutil.copyfile(candidate, cached)
        else:
            pending = cached.with_suffix(cached.suffix + ".download")
            for attempt in range(3):
                try:
                    with (
                        urllib.request.urlopen(url, timeout=120) as response,
                        pending.open("wb") as stream,
                    ):
                        shutil.copyfileobj(response, stream)
                    verify(pending, digest)
                    pending.replace(cached)
                    break
                except (OSError, ValueError):
                    pending.unlink(missing_ok=True)
                    if attempt == 2:
                        raise
                    time.sleep(2**attempt)
    verify(cached, digest)
    return cached


def stage(destination, cache):
    cache.mkdir(parents=True, exist_ok=True)
    destination.mkdir()
    shutil.copyfile(__file__, destination / "prepare.py")
    shutil.copyfile(Path(__file__).with_name(REQUIREMENTS), destination / REQUIREMENTS)
    local = os.environ.get("ROUTINEKEEL_DOCUMA_ASSETS")
    assets = {
        wheel_name(tag): (f"{RELEASE}/{wheel_name(tag)}", digest)
        for tag, digest in WHEELS.values()
    }
    assets[TOKENIZER] = TOKENIZER_URL, TOKENIZER_SHA256
    for name, (url, digest) in assets.items():
        shutil.copyfile(
            cached_asset(url, digest, cache / name, local), destination / name
        )
    # These pure-Python dependencies are only published as sdists. Build once
    # during release assembly so installations need no build tools.
    for filename, (source, location, digest) in PURE_WHEELS.items():
        sdist = cached_asset(
            f"https://files.pythonhosted.org/packages/{location}/{source}",
            digest,
            cache / source,
        )
        dependency = cache / filename
        if not dependency.is_file():
            subprocess.run(
                [
                    "uv",
                    "run",
                    "--no-config",
                    "--no-project",
                    "--isolated",
                    "--python",
                    sys.executable,
                    "--with",
                    "pip==25.2",
                    "--with",
                    "setuptools==80.9.0",
                    "--with",
                    "wheel==0.45.1",
                    "python",
                    "-m",
                    "pip",
                    "--isolated",
                    "wheel",
                    "--no-deps",
                    "--no-build-isolation",
                    "--wheel-dir",
                    str(cache),
                    str(sdist),
                ],
                env={**os.environ, "SOURCE_DATE_EPOCH": "1700000000"},
                check=True,
                timeout=600,
            )
        shutil.copyfile(dependency, destination / filename)
        (destination / (filename + ".sha256")).write_text(
            sha256(dependency), encoding="ascii"
        )


def prepare(assets, uv, *, offline):
    system = platform.system()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(
        platform.machine().lower(), platform.machine().lower()
    )
    target = WHEELS.get((system, machine))
    libc, version = platform.libc_ver() if system == "Linux" else ("glibc", "2.28")
    if (
        target is None
        or libc != "glibc"
        or tuple(map(int, version.split("."))) < (2, 28)
    ):
        return {"status": "unsupported_platform", "version": VERSION}
    environment = Path(sys.prefix) / ".routinekeel-documa"
    interpreter = environment / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"
    )
    command = [str(interpreter), "-I", "-B", "-X", "utf8", "-m", "documa.cli"]
    tokenizer = environment / "tokenizer" / TOKENIZER
    marker = environment / "ready.json"
    if environment.is_symlink() or getattr(environment, "is_junction", lambda: False)():
        raise ValueError("Refusing a linked Documa environment")
    tag, digest = target
    requirements = assets / REQUIREMENTS
    wheel = assets / wheel_name(tag)
    verify(wheel, digest)
    verify(assets / TOKENIZER, TOKENIZER_SHA256)
    local_wheels = [str(wheel)]
    dependency_hashes = {}
    for filename in PURE_WHEELS:
        if os.name == "nt" or not filename.startswith("win_"):
            checksum = (assets / (filename + ".sha256")).read_text(encoding="ascii")
            verify(assets / filename, checksum)
            dependency_hashes[filename] = checksum
            local_wheels.append(str(assets / filename))
    fingerprint = {
        "version": VERSION,
        "wheel_sha256": digest,
        "tokenizer_sha256": TOKENIZER_SHA256,
        "requirements_sha256": sha256(requirements),
        "local_wheels": dependency_hashes,
    }
    ready = {
        "status": "ready",
        "version": VERSION,
        "command": command,
        "tokenizer_cache": str(tokenizer.parent),
    }
    if (
        marker.is_file()
        and interpreter.is_file()
        and tokenizer.is_file()
        and json.loads(marker.read_text(encoding="utf-8")) == fingerprint
    ):
        return ready
    flags = [str(uv), "--no-config", *(["--offline"] if offline else [])]
    install = [
        *flags,
        "pip",
        "install",
        "--no-deps",
        "--no-build",
        "--python",
        str(interpreter),
    ]
    commands = [
        [
            *flags,
            "venv",
            "--no-project",
            "--allow-existing",
            "--python",
            "3.10",
            str(environment),
        ],
        [*install, "--require-hashes", "-r", str(requirements)],
        [*install, "--offline", *local_wheels],
        [*flags, "pip", "check", "--python", str(interpreter)],
    ]
    for step in commands:
        subprocess.run(step, check=True, timeout=600, stdout=sys.stderr)
    tokenizer.parent.mkdir(exist_ok=True)
    shutil.copyfile(assets / TOKENIZER, tokenizer)
    probe = subprocess.run(
        [*command, "--version"],
        check=True,
        timeout=30,
        capture_output=True,
        encoding="utf-8",
    )
    if json.loads(probe.stdout).get("documa_version") != VERSION:
        raise ValueError("Documa returned an unexpected version")
    temporary = marker.with_suffix(".tmp")
    temporary.write_text(json.dumps(fingerprint), encoding="utf-8")
    temporary.replace(marker)
    return ready


def main():
    from filelock import FileLock, Timeout

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uv", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    try:
        with FileLock(str(Path(sys.prefix) / ".routinekeel-documa.lock"), timeout=900):
            result = prepare(
                Path(__file__).resolve().parent, args.uv, offline=args.offline
            )
    except (OSError, ValueError, Timeout, subprocess.SubprocessError) as error:
        print(f"Documa preparation failed: {error}", file=sys.stderr)
        result = {"status": "unavailable", "version": VERSION}
    print(json.dumps(result))
    return 0 if result["status"] == "ready" else 2


if __name__ == "__main__":
    sys.exit(main())
