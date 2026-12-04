"""Verify that the product's declared platforms have hash-matched wheels."""

import functools
import json
import re
import runpy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.tags import compatible_tags, cpython_tags, mac_platforms
from packaging.utils import canonicalize_name, parse_wheel_filename

ROOT = Path(__file__).resolve().parent.parent
TARGETS = {
    "windows-amd64": ("Windows", "win32", "AMD64", ["win_amd64"]),
    "windows-arm64": ("Windows", "win32", "ARM64", ["win_arm64"]),
    "darwin-arm64": ("Darwin", "darwin", "arm64", list(mac_platforms((11, 0), "arm64"))),
    **{
        f"linux-{arch}": ("Linux", "linux", arch,
                          [f"manylinux_2_{minor}_{arch}" for minor in range(28, 16, -1)]
                          + [f"manylinux2014_{arch}"])
        for arch in ("x86_64", "aarch64")
    },
}


def read_lock(path):
    text = re.sub(r"\\\n\s*", " ", path.read_text(encoding="utf-8"))
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        specifier, hashes = line.split(" --hash=", 1)
        requirement = Requirement(specifier)
        pin, = requirement.specifier
        if pin.operator != "==" or "*" in pin.version:
            raise ValueError(f"Expected an exact release lock for {requirement.name}")
        yield requirement, pin.version, set(re.findall(r"sha256:([0-9a-f]{64})", hashes))


@functools.cache
def release_files(name, version):
    with urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=20) as response:
        return json.load(response)["urls"]


def audit(target, locks, wheels, minimums, bundled_hashes):
    system, sys_platform, machine, platforms = TARGETS[target]
    environment = default_environment()
    environment.update(platform_system=system, sys_platform=sys_platform, platform_machine=machine,
                       os_name="nt" if sys_platform == "win32" else "posix", implementation_name="cpython",
                       platform_python_implementation="CPython", python_version="3.12",
                       python_full_version="3.12.0", implementation_version="3.12.0")
    tags = set(cpython_tags(python_version=(3, 12), platforms=platforms))
    tags.update(compatible_tags(python_version=(3, 12), interpreter="cp312", platforms=platforms))
    local = {}
    for wheel, digest in bundled_hashes.items():
        name, version, _, wheel_tags = parse_wheel_filename(Path(wheel).name)
        if tags & wheel_tags:
            local.setdefault((name, str(version)), set()).add(digest)
    selected = {}
    for requirement, pin, hashes in locks:
        if requirement.marker and not requirement.marker.evaluate(environment):
            continue
        name = canonicalize_name(requirement.name)
        if name in selected:
            raise ValueError(f"{target}: duplicate active lock for {name}")
        selected[name] = pin
        if hashes & local.get((name, pin), set()):
            continue
        if not any(
            not item["yanked"] and item["packagetype"] == "bdist_wheel"
            and item["digests"]["sha256"] in hashes
            and SpecifierSet(item["requires_python"] or "").contains(environment["python_full_version"])
            and bool(tags & parse_wheel_filename(item["filename"])[3])
            for item in release_files(name, pin)
        ):
            raise ValueError(f"{target}: {name}=={pin} has no compatible wheel with a locked hash")
    for requirement in minimums:
        if requirement.marker and not requirement.marker.evaluate(environment):
            continue
        name = canonicalize_name(requirement.name)
        if name not in selected or selected[name] not in requirement.specifier:
            raise ValueError(f"{target}: the lock does not satisfy {requirement}")
    for wheel in wheels:
        if not tags & parse_wheel_filename(Path(wheel).name)[3]:
            raise ValueError(f"{target}: incompatible bundled wheel {wheel}")
    return len(selected)


def main():
    manifest, _ = runpy.run_path(str(ROOT / "product/bootstrap.py"))["bundle"](ROOT)
    documa = manifest["documa"]
    runtime_lock = list(read_lock(ROOT / manifest["requirements"]))
    documa_lock = list(read_lock(ROOT / documa["requirements"]))
    lines = (ROOT / "product/requirements.in").read_text(encoding="utf-8").splitlines()
    minimums = [Requirement(line) for line in lines if line.strip() and not line.lstrip().startswith("#")]
    packages = {(canonicalize_name(req.name), pin) for req, pin, _ in runtime_lock + documa_lock}
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda package: release_files(*package), packages))
    for target in manifest["runtime_targets"]:
        locks, wheels = runtime_lock, manifest["wheels"]
        if wheel := documa["platform_wheels"].get(target):
            locks = runtime_lock + documa_lock
            wheels = [*wheels, wheel, *documa["supporting_wheels"]]
            if target.startswith("windows-"):
                wheels.extend(documa["windows_wheels"])
        bundled = {name: manifest["files"][name] for name in documa.get("bundled_dependencies", [])} if wheel else {}
        count = audit(target, locks, wheels, minimums, bundled)
        print(f"{target}: {count} locked wheels, Documa {'included' if wheel else 'unavailable'}")


if __name__ == "__main__":
    main()
