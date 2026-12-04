"""Stage Documa 0.9.0 wheels for the shared CPython 3.12 product environment."""

import hashlib
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.9.0"
RELEASE = f"https://github.com/AllanYiin/Documa/releases/download/v{VERSION}"
WHEELS = {
    "windows-amd64": ("win_amd64", None),
    "linux-x86_64": ("manylinux_2_28_x86_64", "bb1a947fef025d0d1996c2a04121ee19b86ac22e943e6dc7b7459785733181e2"),
    "linux-aarch64": ("manylinux_2_28_aarch64", "6b4900680a61530010fc42d804129301233cfbaffcb317268a77723ff8786f8d"),
}
WINDOWS_SOURCE_SHA256 = "b7213049cca3ae6b5e706b3d520489456b62e18922b94549e4caad49e20c1e67"
TOKENIZER = "fb374d419588a4632f3f557e76b4b70aebbca790"
TOKENIZER_URL = (
    "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
)
TOKENIZER_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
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
    return f"documa-{VERSION}-cp312-cp312-{platform_tag}.whl"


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
    local = os.environ.get("ROUTINEKEEL_DOCUMA_ASSETS")
    assets = {
        wheel_name(tag): (f"{RELEASE}/{wheel_name(tag)}", digest)
        for tag, digest in WHEELS.values() if digest
    }
    assets[TOKENIZER] = TOKENIZER_URL, TOKENIZER_SHA256
    for name, (url, digest) in assets.items():
        shutil.copyfile(
            cached_asset(url, digest, cache / name, local), destination / name
        )
    windows = windows_wheel(cache)
    shutil.copyfile(windows, destination / windows.name)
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


def windows_wheel(cache):
    wheel = cache / wheel_name("win_amd64")
    if not wheel.is_file():
        if os.name != "nt" or sys.version_info[:2] != (3, 12):
            raise RuntimeError("Build the Windows Documa wheel with CPython 3.12 on Windows x64 first.")
        name = f"documa-{VERSION}.tar.gz"
        source = cached_asset(f"{RELEASE}/{name}", WINDOWS_SOURCE_SHA256, cache / name)
        subprocess.run(["uv", "build", "--no-config", "--wheel", "--python", sys.executable,
                        "--out-dir", str(cache), str(source)], check=True, timeout=900)
    with zipfile.ZipFile(wheel) as archive:
        verify_windows_wheel(archive)
    return wheel


def verify_windows_wheel(archive):
    names = set(archive.namelist())
    expected = {f"{name}.cp312-win_amd64.pyd" for name in (
        "rust_office/_core", "rust_pdf/_native", "documa/_vendor/lingxi/_core",
    )}
    if not expected <= names:
        raise ValueError("Documa Windows wheel is missing native CPython 3.12 modules")
