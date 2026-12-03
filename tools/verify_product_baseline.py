"""Exercise published Windows installations before changing product packaging."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    "base": "flow_base-{version}.zip",
    "studio": "workflow-studio-{version}.zip",
    "full": "RoutineKeel-workspace-{version}.zip",
}


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def release_package(release, filename, sums):
    path = release / filename
    actual = file_hash(path)
    if sums.get(filename) != actual:
        raise ValueError(f"Release checksum mismatch: {filename}")
    return path, actual


def extract(path, destination):
    destination = destination.resolve()
    with zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            name = PurePosixPath(item.filename)
            if (name.is_absolute() or ".." in name.parts or "\\" in item.filename
                    or ":" in item.filename or stat.S_ISLNK(item.external_attr >> 16)
                    or not (destination / name).resolve().is_relative_to(destination)):
                raise ValueError(f"Unsafe entry in {path.name}: {item.filename}")
        archive.extractall(destination)


def seed_cache(source, target):
    if source is None:
        return
    if not source.is_dir():
        raise FileNotFoundError(source)
    for bucket in source.iterdir():
        if bucket.is_dir() and not bucket.is_symlink():
            shutil.copytree(bucket, target / bucket.name, dirs_exist_ok=True)


def run(command, *, env, label, reports, cwd, timeout, expect_json=False):
    started = perf_counter()
    filename = reports / (label + ".log")
    diagnostics = reports / (label + ".stderr.log")
    with filename.open("wb") as log, diagnostics.open("wb") as stderr:
        result = subprocess.run(
            command, cwd=cwd, env=env, stdout=log, stderr=stderr,
            timeout=timeout, check=False,
        )
    seconds = round(perf_counter() - started, 3)
    if result.returncode:
        raise RuntimeError(f"{label} exited {result.returncode}. See {filename} and {diagnostics}")
    if not expect_json:
        return seconds, None
    payload = json.loads(filename.read_text(encoding="utf-8-sig"))
    if payload.get("ok") is not True:
        raise ValueError(f"{label} failed its JSON contract. See {filename}")
    return seconds, payload["result"]


def database_snapshot(source, destination):
    uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as original, closing(sqlite3.connect(destination)) as snapshot:
        version, = original.execute("PRAGMA user_version").fetchone()
        original.backup(snapshot)
        integrity, = snapshot.execute("PRAGMA integrity_check").fetchone()
        if integrity != "ok" or list(original.iterdump()) != list(snapshot.iterdump()):
            raise ValueError(f"Database did not round-trip: {source}")
    with closing(sqlite3.connect(destination.resolve().as_uri() + "?mode=ro", uri=True)) as restored:
        assert restored.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    return {"name": source.name, "schema": version, "sha256": file_hash(destination)}


def exercise(profile, args, output, sums, env):
    reports = output / profile
    reports.mkdir()
    bundle_name = PROFILES[profile].format(version=args.version)
    bundle, bundle_hash = release_package(args.release, bundle_name, sums)
    workspace = reports / "workspace"
    extract(bundle, workspace)
    if profile == "full":
        workspace /= "RoutineKeel"
    elif profile == "studio":
        workspace /= "workflow_studio"
    base_dir = workspace if profile == "studio" else workspace / "flow_base"
    studio_dir = workspace if profile == "studio" else workspace / "workflow_studio"
    seed_cache(args.runtime_cache, base_dir / "share_states/packages")
    if profile != "base":
        seed_cache(args.studio_cache, studio_dir / "share_states/packages")
    launcher = base_dir / "start.ps1" if profile == "base" else studio_dir / "start_studio.ps1"
    prepare = "--bootstrap-only" if profile == "base" else "--prepare-only"
    start_command = [args.powershell, "-NoProfile", "-File", str(launcher), prepare]
    cold, _ = run(
        start_command, env=env, label="prepare-cold", reports=reports, cwd=workspace, timeout=args.prepare_timeout,
    )
    warm, _ = run(
        start_command, env=env, label="prepare-warm", reports=reports, cwd=workspace, timeout=args.prepare_timeout,
    )
    runtime = workspace / ".venv/Scripts/python.exe"

    def cli(label, *arguments):
        return run(
            [str(runtime), "-B", "-I", "-X", "utf8", "-m", "flow_base",
             "--workspace", str(workspace), *map(str, arguments)],
            env=env, label=label, reports=reports, cwd=workspace, timeout=120, expect_json=True,
        )

    receipt = {"archive": bundle_name, "sha256": bundle_hash, "cold_seconds": cold, "warm_seconds": warm}
    if args.offline:
        receipt["offline"] = True
    if profile != "base":
        payload = reports / "start.json"
        payload.write_text(json.dumps({
            "name": "Product baseline", "task": "Preserve a local draft across product changes",
            "intent": "build", "presentation": "conversation", "request_id": f"baseline-{profile}",
        }), encoding="utf-8")
        contract, _ = cli("host-contract", "workflow-design", "host_contract")
        start, draft = cli("design-start", "workflow-design", "start", "--payload", payload)
        _, reopened = cli("design-status", "workflow-design", "status", "--work-id", draft["work_id"])
        if draft["work_id"] != reopened["work_id"] or draft["revision"] != reopened["revision"]:
            raise ValueError("Design could not be reopened at its original revision")
        receipt["draft"] = {
            "contract_seconds": contract, "start_seconds": start, "work_id": draft["work_id"],
            "project_id": draft["project_id"], "revision": draft["revision"],
        }
    if profile != "studio" and args.workflow_archive:
        example = args.workflow_archive
        if file_hash(example) != args.workflow_sha256:
            raise ValueError("Baseline workflow archive checksum mismatch")
        extract(example, workspace)
        source = reports / "input.txt"
        source.write_text("RoutineKeel product migration baseline\n", encoding="utf-8")
        replay, completed = cli("run-copy", "run", "--task", args.workflow_id, "--input", source)
        artifact = Path(completed["output"]).resolve() / "artifacts/result.bin"
        if artifact.read_bytes() != source.read_bytes():
            raise ValueError("The copy workflow output does not match its input")
        receipt["run"] = {
            "seconds": replay, "flow_id": completed["flow_id"], "run_id": completed["run_id"],
            "artifact": str(artifact.relative_to(reports)), "sha256": file_hash(artifact),
        }
    elif profile != "studio":
        run(
            [str(runtime), "-I", "-B", "-c",
             "import sys; from flow_base.workspace import Workspace; Workspace(sys.argv[1]).runtime.initialize()",
             str(workspace)],
            env=env, label="initialize-base-state", reports=reports, cwd=workspace, timeout=120,
        )
    states = base_dir / "share_states"
    databases = [states / "state.sqlite3"]
    if profile != "base":
        databases.append(states / "workflow_studio/studio.sqlite3")
    receipt["databases"] = [
        database_snapshot(path, reports / path.name) for path in databases
    ]
    (reports / "receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=lambda path: Path(path).resolve(), required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=lambda path: Path(path).resolve(), required=True)
    parser.add_argument("--powershell", default="powershell.exe")
    parser.add_argument("--prepare-timeout", type=int, default=600)
    parser.add_argument("--profile", action="append", choices=PROFILES)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--runtime-cache", type=lambda path: Path(path).resolve())
    parser.add_argument("--studio-cache", type=lambda path: Path(path).resolve())
    parser.add_argument("--workflow-archive", type=lambda path: Path(path).resolve(),
                        help="Separately supplied test archive for exercising Run migration")
    parser.add_argument("--workflow-sha256")
    parser.add_argument("--workflow-id")
    args = parser.parse_args()
    if any((args.workflow_archive, args.workflow_sha256, args.workflow_id)) and not all(
        (args.workflow_archive, args.workflow_sha256, args.workflow_id)
    ):
        parser.error("--workflow-archive, --workflow-sha256 and --workflow-id must be supplied together")
    if not args.output.is_relative_to(ROOT / "dist") or args.output == ROOT / "dist":
        parser.error("--output must be a new directory inside the repository dist")
    args.output.mkdir(parents=True)
    sums = {
        name: digest for digest, name in
        (line.split(maxsplit=1) for line in (args.release / "SHA256SUMS").read_text(encoding="utf-8-sig").splitlines())
    }
    env = {key: value for key, value in os.environ.items()
           if key not in {"FLOW_BASE_WORKSPACE", "FLOW_BASE_HOME", "ROUTINEKEEL_STUDIO_PYTHON", "VIRTUAL_ENV"}}
    env["PATH"] = str(Path(sys._base_executable).parent) + os.pathsep + env["PATH"]
    if args.offline:
        env["UV_OFFLINE"] = "1"
    outcomes = {}
    for profile in dict.fromkeys(args.profile or PROFILES):
        try:
            outcomes[profile] = exercise(profile, args, args.output, sums, env)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            outcomes[profile] = {"error": str(error)}
        print(profile, json.dumps(outcomes[profile], ensure_ascii=False), flush=True)
    (args.output / "receipt.json").write_text(
        json.dumps(outcomes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    return 1 if any("error" in result for result in outcomes.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
