"""Stage Documa 0.9.0 wheels for the shared CPython 3.12 product environment."""

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import sysconfig
import time
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.9.0"
RELEASE = f"https://github.com/AllanYiin/Documa/releases/download/v{VERSION}"
WHEELS = {
    "windows-amd64": ("win_amd64", None),
    "windows-arm64": ("win_arm64", None),
    "linux-x86_64": ("manylinux_2_28_x86_64", "bb1a947fef025d0d1996c2a04121ee19b86ac22e943e6dc7b7459785733181e2"),
    "linux-aarch64": ("manylinux_2_28_aarch64", "6b4900680a61530010fc42d804129301233cfbaffcb317268a77723ff8786f8d"),
}
WINDOWS_SOURCE_SHA256 = "b7213049cca3ae6b5e706b3d520489456b62e18922b94549e4caad49e20c1e67"
TIKTOKEN_VERSION = "0.14.0"
TIKTOKEN_ARM64_WHEEL = f"tiktoken-{TIKTOKEN_VERSION}-cp312-cp312-win_arm64.whl"
TIKTOKEN_SOURCE_URL = (
    "https://files.pythonhosted.org/packages/66/62/167a842aa0429d45f5e797354fd4343a96f6043c675c7b8d36e6/"
    f"tiktoken-{TIKTOKEN_VERSION}.tar.gz"
)
TIKTOKEN_SOURCE_SHA256 = "231dec90efcdccf1b565a1416107736f1e09b1a08fe736ef9d6363e626d03874"
WINDOWS_MACHINES = {"win_amd64": 0x8664, "win_arm64": 0xAA64}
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
    if any((cache / name).exists() for name in (wheel_name("win_arm64"), TIKTOKEN_ARM64_WHEEL)):
        for wheel in windows_arm64_wheels(cache):
            shutil.copyfile(wheel, destination / wheel.name)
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


def build_windows_wheel(cache, filename, source_url, source_digest, platform_tag):
    wheel = cache / filename
    if not wheel.is_file():
        if sys.version_info[:2] != (3, 12) or sysconfig.get_platform().replace("-", "_") != platform_tag:
            raise RuntimeError(f"Build {filename} with native CPython 3.12 for {platform_tag} first.")
        cache.mkdir(parents=True, exist_ok=True)
        source = cached_asset(source_url, source_digest, cache / source_url.rsplit("/", 1)[-1])
        subprocess.run(["uv", "build", "--no-config", "--wheel", "--python", sys.executable,
                        "--out-dir", str(cache), str(source)], check=True, timeout=900)
    return wheel


def windows_wheel(cache, platform_tag="win_amd64"):
    wheel = build_windows_wheel(cache, wheel_name(platform_tag), f"{RELEASE}/documa-{VERSION}.tar.gz",
                                WINDOWS_SOURCE_SHA256, platform_tag)
    with zipfile.ZipFile(wheel) as archive:
        verify_windows_wheel(archive, platform_tag)
    return wheel


def windows_arm64_wheels(cache):
    documa = windows_wheel(cache, "win_arm64")
    tiktoken = build_windows_wheel(cache, TIKTOKEN_ARM64_WHEEL, TIKTOKEN_SOURCE_URL,
                                   TIKTOKEN_SOURCE_SHA256, "win_arm64")
    with zipfile.ZipFile(tiktoken) as archive:
        verify_tiktoken_arm64(archive)
    return documa, tiktoken


def verify_windows_wheel(archive, platform_tag="win_amd64"):
    extensions = tuple(f"{name}.cp312-{platform_tag}.pyd" for name in (
        "rust_office/_core", "rust_pdf/_native", "documa/_vendor/lingxi/_core",
    ))
    verify_windows_extensions(archive, f"documa-{VERSION}", extensions, platform_tag)


def verify_tiktoken_arm64(archive):
    verify_windows_extensions(archive, f"tiktoken-{TIKTOKEN_VERSION}",
                              ("tiktoken/_tiktoken.cp312-win_arm64.pyd",), "win_arm64")


def verify_windows_extensions(archive, distribution, expected, platform_tag):
    wheel_metadata = f"{distribution}.dist-info/WHEEL"
    names = set(archive.namelist())
    if not {wheel_metadata, *expected} <= names:
        raise ValueError(f"{distribution} wheel is missing metadata or native CPython 3.12 modules")
    if f"Tag: cp312-cp312-{platform_tag}" not in archive.read(wheel_metadata).decode("utf-8").splitlines():
        raise ValueError(f"{distribution} wheel has an unexpected platform tag")
    for name in expected:
        binary = archive.read(name)
        offset = int.from_bytes(binary[60:64], "little")
        if (len(binary) < 64 or binary[:2] != b"MZ" or binary[offset:offset + 4] != b"PE\0\0"
                or binary[offset + 4:offset + 6] != struct.pack("<H", WINDOWS_MACHINES[platform_tag])):
            raise ValueError(f"{name} does not contain a native {platform_tag} PE binary")
