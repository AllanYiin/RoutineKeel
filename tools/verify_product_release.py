"""Verify a sealed RoutineKeel ZIP through its native product entry points."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import zipfile
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from time import perf_counter

from product_bootstrap import owned, python_in
from release import RELEASE_CHANNELS, verify_release_manifest
from verify_product_baseline import extract, file_hash, release_package, seed_cache
from verify_release_provenance import verify_provenance

STATE = Path("flow_base/share_states")
ACTIVE = STATE / "product/active.json"
RETIRED_CLI = {
    "blueprint-completion": "workflow-design host_contract",
    "blueprint-task": "workflow-task",
    "resolve-blueprint": "workflow-design plan_tools",
    "qualify-blueprint": "workflow-design resolve",
}
RETIRED_MCP = {
    "blueprint_completion", "blueprint_task", "resolve_blueprint_capabilities",
    "qualify_blueprint", "studio_preview_blueprint", "studio_export_blueprint",
}
MCP_TOOLS = """
import asyncio
import json
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters
from flow_base.product_probe import command

async def main():
    entry, *args = command(Path(sys.argv[1]))
    async with Client(StdioServerParameters(command=entry, args=[*args, "mcp-stdio"])) as client:
        names = sorted(tool.name for tool in (await client.list_tools()).tools)
    print(json.dumps({"ok": True, "result": {"tools": names}}))

asyncio.run(main())
"""
HISTORY_ARTIFACT = Path("artifacts/acceptance-history/result.txt")
HISTORY_PROBE = r"""
import json
from pathlib import Path
import sys

from flow_base.core.lifecycle import RunStore
from flow_base.core.service import WorkflowService
from flow_base.runtime import sha256

root, relative, *run_ids = sys.argv[1:]
service = WorkflowService(Path(root))
runtime = service.workspace.runtime
if run_ids:
    run_id, = run_ids
else:
    artifact = runtime.home / relative
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"RoutineKeel upgrade history fixture\n")
    manifest = artifact.with_name("deliverables.json")
    manifest.write_text(json.dumps({"files": [{
        "path": artifact.name, "sha256": sha256(artifact), "size_bytes": artifact.stat().st_size,
    }]}), encoding="utf-8")

    flow = runtime.register_flow("acceptance_history", "1.0.0", "fixture", "Product history acceptance")
    run_id = runtime.start_run(flow, "fixture.txt", artifact.parent)
    store = RunStore(runtime)
    states = ("created", "queued", "preparing", "running", "publishing")
    for before, after in zip(states, states[1:]):
        store.transition(run_id, before, after)
    store.record_delivery(run_id, manifest)
    store.transition(run_id, "publishing", "succeeded", result_status="demonstration", delivery_status="published")

print(json.dumps({"ok": True, "result": {
    "run": service.get_run_status(run_id),
    "artifacts": service.list_run_artifacts(run_id),
    "events": service.list_run_events(run_id),
}}))
"""


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def durable_history(result):
    history = deepcopy(result)
    for section in ("run", "events"):
        source = history[section]["run_id_source"]
        if source["freshness"] != "live" or datetime.fromisoformat(source.pop("observed_at")).tzinfo is None:
            raise RuntimeError(f"Run history source was not observed live: {section}")
    return history


def read_receipt(log):
    lines = log.read_text(encoding="utf-8-sig").splitlines()
    for index, line in enumerate(lines):
        if line.startswith("{"):
            return json.loads("\n".join(lines[index:]))
    raise ValueError(f"No JSON receipt in {log}")


def invoke(output, workspace, label, command, env, *, succeeds=True, timeout=180):
    log = output / f"{label}.out"
    diagnostics = output / f"{label}.err"
    start = perf_counter()
    with log.open("wb") as stdout, diagnostics.open("wb") as stderr:
        process = subprocess.run(
            command, cwd=workspace, env=env, stdout=stdout, stderr=stderr, timeout=timeout, check=False,
        )
    if (process.returncode == 0) != succeeds:
        raise RuntimeError(f"{label}: unexpected exit or receipt. See {log} and {diagnostics}")
    receipt = read_receipt(log)
    if receipt["ok"] != succeeds:
        raise RuntimeError(f"{label}: unexpected receipt. See {log}")
    seconds = round(perf_counter() - start, 3)
    print(f"{label}: {seconds:.3f}s", flush=True)
    return receipt["result" if succeeds else "error"], seconds


def verify_shared_environment(workspace, ready, warm):
    generation = ready["generation"]
    if (not ready["ready"] or not warm["ready"]
            or not isinstance(generation, str) or not re.fullmatch(r"[0-9a-f]{16}", generation)
            or any(ready[key] != warm[key] for key in ("python", "generation", "fingerprint"))):
        raise RuntimeError("Restart did not reuse the ready shared interpreter")
    environment = owned(workspace, workspace / ACTIVE.parent / "venvs" / generation / ".venv")
    python = python_in(environment)
    # POSIX venvs normally link the interpreter to the base Python executable.
    if Path(ready["python"]) != python or not python.is_file():
        raise RuntimeError("Startup did not use the interpreter in the managed product environment")
    documa = ready.get("documa")
    if sysconfig.get_platform() == "win-arm64" and (
        ready["fingerprint"].get("target") != "windows-arm64" or not documa or documa["status"] != "ready"
    ):
        raise RuntimeError("Windows ARM64 did not prepare its native shared Documa environment")
    if documa and documa["status"] == "ready":
        marker = environment / ".routinekeel-documa"
        if (Path(documa["command"][0]) != python or warm.get("documa") != documa
                or (marker / "pyvenv.cfg").exists() or not (marker / "ready.json").is_file()):
            raise RuntimeError("Documa did not reuse the shared product interpreter")
    return python


def verify_public_routes(output, workspace, python, env):
    cli = [str(python), "-I", "-X", "utf8", "-m", "flow_base", "--workspace", str(workspace)]
    result = subprocess.run([*cli, "--help"], cwd=workspace, env=env, capture_output=True,
                            encoding="utf-8", timeout=30, check=False)
    help_log = output / "cli-help.out"
    help_log.write_text(result.stdout, encoding="utf-8")
    (output / "cli-help.err").write_text(result.stderr, encoding="utf-8")
    if (result.returncode or any(name in result.stdout for name in RETIRED_CLI)
            or not all(name in result.stdout for name in ("workflow-design", "workflow-task"))):
        raise RuntimeError(f"Unexpected public CLI commands. See {help_log}")

    for name, replacement in RETIRED_CLI.items():
        error, _ = invoke(output, workspace, f"retired-{name}", [*cli, name], env, succeeds=False)
        if error["code"] != "WORKFLOW_COMMAND_RETIRED" or error.get("next_action") != replacement:
            raise RuntimeError(f"Retired command {name} did not give the expected continuation")

    listing, _ = invoke(
        output, workspace, "mcp-tools",
        [str(python), "-I", "-X", "utf8", "-c", MCP_TOOLS, str(workspace)], env,
    )
    names = set(listing["tools"])
    if RETIRED_MCP & names or not {"workflow_design", "workflow_task", "get_workflow_result"} <= names:
        raise RuntimeError("Unexpected public MCP tools. See mcp-tools.out")
    return {"retired_cli": RETIRED_CLI, "mcp_tool_count": len(names)}


def verify_draft_approval(output, python, env):
    workspace = output / "design-review"
    (workspace / "workflows").mkdir(parents=True)
    (workspace / "flow_base").mkdir()
    cli = [str(python), "-I", "-X", "utf8", "-m", "flow_base", "--workspace", str(workspace), "workflow-design"]

    def design(label, operation, payload=None, work_id=None, *, succeeds=True):
        arguments = [*cli, operation]
        if work_id is not None:
            arguments.extend(["--work-id", work_id])
        if payload is not None:
            path = output / f"{label}.json"
            write_json(path, payload)
            arguments.extend(["--payload", str(path)])
        return invoke(output, workspace, label, arguments, env, succeeds=succeeds)[0]

    def change(label, operation, state, payload, *, succeeds=True):
        return design(label, operation, {
            **payload, "expected_revision": state["revision"], "request_id": label,
        }, state["work_id"], succeeds=succeeds)

    def approval(proposal):
        return {
            "proposal_id": proposal["proposal_id"], "shown_diagram_sha256": proposal["draft_diagram_sha256"],
            "shown_sections": {name: section["sha256"] for name, section in proposal["review_sections"].items()},
            "user_text": "確認這一版流程",
        }

    contract = design("review-host-contract", "host_contract")
    started = design("review-start", "start", {
        "name": "Product approval acceptance", "task": "Check the draft review gate",
        "intent": "build", "presentation": "conversation", "request_id": "platform-review-draft",
    })
    example = contract["prepare_example"]
    first = change("review-first-draft", "prepare", started, example)
    early = design("review-without-confirmation", "plan_tools", work_id=first["work_id"], succeeds=False)
    if early["code"] != "INVALID_CONFIGURATION" or first["design_stage"] != "draft_review_required":
        raise RuntimeError("The first draft allowed tool planning before review")
    first_approval = approval(first["proposal"])
    approved = change("review-confirm-first", "confirm_draft", first, first_approval)
    if not approved["draft_confirmation"]:
        raise RuntimeError("The draft did not retain its review")

    revised_example = deepcopy(example)
    graph = revised_example["graph"]
    first_step = {**deepcopy(graph["nodes"][0]), "id": "prepare_text"}
    graph["nodes"][0]["inputs"]["source"]["source"] = "artifact://prepare_text/result"
    graph["nodes"].insert(0, first_step)
    graph["workflow"]["revision"] += 1
    revised = change("review-revised-draft", "prepare", approved, revised_example)
    stale = change("review-stale-confirmation", "confirm_draft", revised, first_approval, succeeds=False)
    if stale["code"] != "REVISION_CONFLICT" or revised["draft_confirmation"] is not None:
        raise RuntimeError("The revised draft kept or accepted the older review")
    confirmed = change("review-confirm-current", "confirm_draft", revised, approval(revised["proposal"]))
    if not confirmed["draft_confirmation"] or confirmed["work_id"] != started["work_id"]:
        raise RuntimeError("The current draft could not be confirmed on its original work")
    return {"work_id": confirmed["work_id"], "revision": confirmed["revision"], "stale_confirmation": stale["code"]}


def verify_studio_stream(output, workspace, python, env):
    command = [str(python), "-I", "-X", "utf8", "-m", "workflow_studio",
               "--workspace", str(workspace), "interview", "stream"]
    events = []
    with (
        (output / "studio-stream.err").open("wb") as diagnostics,
        (output / "studio-stream.out").open("w", encoding="utf-8") as log,
        subprocess.Popen(command, cwd=workspace, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=diagnostics, text=True, encoding="utf-8") as process,
        ThreadPoolExecutor(max_workers=1) as reader,
    ):
        try:
            for sequence, part in enumerate(("文字", "片段")):
                process.stdin.write(json.dumps({"text": part}) + "\n")
                process.stdin.flush()
                line = reader.submit(process.stdout.readline).result(timeout=30)
                log.write(line)
                event = json.loads(line)
                if event != {"event": "delta", "sequence": sequence, "text": part}:
                    raise RuntimeError("Studio did not emit the expected delta before the input ended")
                events.append(event)
            process.stdin.close()
            code = process.wait(timeout=30)
            ending = process.stdout.read()
            log.write(ending)
            if code != 0 or json.loads(ending) != {"event": "completed"}:
                raise RuntimeError("Studio did not complete the stream after the last delta")
        finally:
            if process.poll() is None:
                process.kill()

    interrupted = subprocess.run(
        command, cwd=workspace, env=env, input='{"text":"片段"}\n{',
        capture_output=True, text=True, encoding="utf-8", timeout=30, check=False,
    )
    (output / "studio-stream-interrupted.out").write_text(interrupted.stdout, encoding="utf-8")
    (output / "studio-stream-interrupted.err").write_text(interrupted.stderr, encoding="utf-8")
    partial, error = map(json.loads, interrupted.stdout.splitlines())
    if (interrupted.returncode != 2 or partial != {"event": "delta", "sequence": 0, "text": "片段"}
            or error["ok"] is not False or error["error"]["code"] != "INPUT_INVALID"):
        raise RuntimeError("Studio accepted a truncated stream or lost its last valid delta")
    return {"deltas": events, "completed": True, "interrupted_error": error["error"]["code"]}


def verify_recovery(output, workspace, launcher, python, env):
    pending = workspace / ACTIVE.parent / "pending-upgrade.json"
    with pending.open("x", encoding="utf-8") as marker:
        json.dump({"upgrade_id": "upgrade_acceptance_fixture"}, marker)
    try:
        for module, command in (("flow_base", "catalog"), ("workflow_studio", "status")):
            request = [str(python), "-I", "-X", "utf8", "-m", module, "--workspace", str(workspace), command]
            error, _ = invoke(output, workspace, f"pending-{module}", request, env, succeeds=False)
            if error["code"] != "PRODUCT_UPGRADE_PENDING":
                raise RuntimeError(f"{module} did not recognize the pending upgrade")
    finally:
        pending.unlink()

    # Generate test records through Runtime and Studio before moving them to the legacy layout.
    fixture = output / "fixture"
    (fixture / "workflows").mkdir(parents=True)
    (fixture / "flow_base").mkdir()
    payload = output / "draft.json"
    write_json(payload, {
        "name": "Product acceptance", "task": "Preserve the original draft across an upgrade",
        "intent": "build", "presentation": "conversation", "request_id": "platform-upgrade-draft",
    })
    cli = [str(python), "-I", "-X", "utf8", "-m", "flow_base", "--workspace", str(fixture), "workflow-design"]
    draft, _ = invoke(output, fixture, "fixture-start", [*cli, "start", "--payload", str(payload)], env)
    history_command = [str(python), "-I", "-X", "utf8", "-c", HISTORY_PROBE]
    history, _ = invoke(
        output, fixture, "fixture-history", [*history_command, str(fixture), HISTORY_ARTIFACT.as_posix()], env,
    )
    run_id = history["run"]["run_id"]
    artifact, = history["artifacts"]
    legacy = output / "legacy"
    legacy.mkdir()
    state = legacy / "share_states"
    shutil.copytree(fixture / STATE, state, ignore=shutil.ignore_patterns("*.lock", "locks", "packages"))
    shutil.copytree(fixture / "flow_base/share_logs", legacy / "share_logs", ignore=shutil.ignore_patterns("*.lock"))
    original = state / "state.sqlite3"
    original_hash = file_hash(original)

    def launch(label, *arguments, succeeds=True):
        return invoke(
            output, workspace, label, [*launcher, "--offline", *map(str, arguments)], env, succeeds=succeeds,
        )[0]

    previous_scope = launch("upgrade-first-preview", "upgrade", "preview", "--source", legacy)["scope_hash"]
    scope_note = legacy / "fixtures/scope-note.txt"
    scope_note.parent.mkdir()
    scope_note.write_text("Added after the first preview", encoding="utf-8")
    plan = launch("upgrade-preview", "upgrade", "preview", "--source", legacy)
    scope = plan["scope_hash"]
    upgrade_id = plan["upgrade_id"]
    active = workspace / ACTIVE
    target_db = workspace / STATE / "state.sqlite3"
    original_active = file_hash(active)
    rejected_apply = launch("upgrade-stale-scope", "upgrade", "apply", "--source", legacy,
                            "--scope-hash", previous_scope, succeeds=False)
    if (previous_scope == scope or rejected_apply["code"] != "PRODUCT_UPGRADE_SCOPE_MISMATCH"
            or rejected_apply["next_action"] != "upgrade preview"
            or pending.exists() or target_db.exists()
            or file_hash(active) != original_active or file_hash(original) != original_hash):
        raise RuntimeError("A stale upgrade scope did not leave the product and source intact")
    applied = launch("upgrade-apply", "upgrade", "apply", "--source", legacy, "--scope-hash", scope)
    reopened = launch("upgraded-draft", "workflow-design", "status", "--work-id", draft["work_id"])
    if applied["status"] != "applied" or any(reopened[key] != draft[key] for key in ("work_id", "revision")):
        raise RuntimeError("Upgrade did not retain the draft and its original revision")
    migrated, _ = invoke(
        output, workspace, "upgraded-history",
        [*history_command, str(workspace), HISTORY_ARTIFACT.as_posix(), run_id], env,
    )
    if durable_history(migrated) != durable_history(history):
        raise RuntimeError("Upgrade changed the original Run, event, or artifact evidence")
    if launch("upgrade-resend", "upgrade", "apply", "--source", legacy, "--scope-hash", scope) != applied:
        raise RuntimeError("Resending the upgrade changed its receipt")

    status = launch("upgrade-status", "upgrade", "status", "--upgrade-id", upgrade_id)
    applied_db = file_hash(target_db)
    applied_active = file_hash(active)
    rejected_rollback = launch("rollback-wrong-scope", "upgrade", "rollback", "--upgrade-id", upgrade_id,
                               "--scope-hash", scope, succeeds=False)
    if (rejected_rollback["code"] != "PRODUCT_UPGRADE_SCOPE_MISMATCH"
            or rejected_rollback["next_action"] != "upgrade status"
            or pending.exists() or file_hash(active) != applied_active or file_hash(target_db) != applied_db
            or file_hash(workspace / STATE / HISTORY_ARTIFACT) != artifact["sha256"]):
        raise RuntimeError("A mismatched rollback scope changed the applied product")
    rolled_back = launch("upgrade-rollback", "upgrade", "rollback", "--upgrade-id", upgrade_id,
                         "--scope-hash", status["rollback_scope_hash"])
    if (rolled_back["status"] != "rolled_back" or (workspace / STATE / "state.sqlite3").exists()
            or (workspace / STATE / HISTORY_ARTIFACT).exists() or file_hash(original) != original_hash
            or file_hash(state / HISTORY_ARTIFACT) != artifact["sha256"]):
        raise RuntimeError("Rollback did not restore the target and preserve the original source")
    return {"upgrade_id": upgrade_id, "work_id": draft["work_id"], "revision": draft["revision"],
            "run_id": run_id, "artifact_sha256": artifact["sha256"],
            "stale_upgrade_scope": rejected_apply, "wrong_rollback_scope": rejected_rollback,
            "original_database_sha256": original_hash, "rollback_status": rolled_back["status"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--output", type=Path, help="New directory for fixtures and receipts")
    parser.add_argument("--seed-cache", type=Path, help="Local cache populated with the product lock")
    parser.add_argument("--manifest-only", action="store_true", help="Verify release files without installing the product")
    parser.add_argument("--expect-channel", choices=RELEASE_CHANNELS)
    parser.add_argument("--provenance-commit", help="Require provenance for this independently obtained Git commit")
    parser.add_argument("--provenance-bundle", type=Path)
    parser.add_argument("--provenance-root", type=Path)
    parser.add_argument("--provenance-offline", action="store_true")
    args = parser.parse_args()
    release = args.release.resolve()
    provenance = None
    if args.provenance_commit:
        try:
            provenance = verify_provenance(release, commit=args.provenance_commit, bundle=args.provenance_bundle,
                                           trusted_root=args.provenance_root, offline=args.provenance_offline)
        except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as exc:
            parser.exit(1, f"Release provenance verification failed: {exc}\n")
        if not provenance["ok"]:
            print(json.dumps(provenance))
            parser.exit(1)
    elif args.provenance_bundle or args.provenance_root or args.provenance_offline:
        parser.error("Provenance options require --provenance-commit.")
    if args.manifest_only:
        try:
            result = verify_release_manifest(release, expected_channel=args.expect_channel,
                                             allow_provenance=provenance is not None)
        except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as exc:
            parser.exit(1, f"Release manifest verification failed: {exc}\n")
        print(json.dumps({**result, **({"provenance": provenance} if provenance else {})}))
        return
    if args.output is None or args.expect_channel:
        parser.error("Full verification requires --output. Use --expect-channel with --manifest-only.")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    sums = {}
    for line in (release / "SHA256SUMS").read_text(encoding="utf-8-sig").splitlines():
        digest, name = line.split(maxsplit=1)
        sums[name] = digest
    name, = (name for name in sums if name.startswith("RoutineKeel-workspace-") and name.endswith(".zip"))
    package, sha256 = release_package(release, name, sums)
    extract(package, output)
    workspace = output / "RoutineKeel"
    if (workspace / "blueprints").exists():
        raise RuntimeError("The complete product ZIP contains the retired workspace directory")
    launcher = (["pwsh", "-NoProfile", "-File", str(workspace / "start.ps1")] if os.name == "nt"
                else ["sh", str(workspace / "start.sh")])
    excluded = {
        "CODEX_THREAD_ID", "FLOW_BASE_CODEX_THREAD_ID", "FLOW_BASE_CODEX_SESSION_FILE",
        "FLOW_BASE_WORKSPACE", "FLOW_BASE_HOME", "ROUTINEKEEL_STUDIO_PYTHON",
        "UV_OFFLINE", "VIRTUAL_ENV", "PYTHONPATH",
    }
    env = {name: value for name, value in os.environ.items() if name.upper() not in excluded}
    env["PATH"] = str(Path(sys._base_executable).parent) + os.pathsep + env["PATH"]
    env["PYTHONIOENCODING"] = "utf-8"
    missing, _ = invoke(output, workspace, "empty-cache", [*launcher, "--prepare-only", "--offline"],
                        env, succeeds=False)
    if (missing["code"] != "PRODUCT_OFFLINE_DEPENDENCIES_UNAVAILABLE" or not missing["missing_dependencies"]
            or not missing["next_action"] or (workspace / ACTIVE).exists()):
        raise RuntimeError("An empty cache did not produce a recoverable inactive state")
    seed_cache(args.seed_cache, workspace / STATE / "packages")
    flags = ["--offline"] if args.seed_cache else []
    ready, cold = invoke(output, workspace, "prepare", [*launcher, "--prepare-only", *flags], env, timeout=600)
    warm, seconds = invoke(output, workspace, "restart", [*launcher, "--prepare-only", "--offline"], env)
    python = verify_shared_environment(workspace, ready, warm)
    version = name.removeprefix("RoutineKeel-workspace-").removesuffix(".zip")
    if ready["version"] != version or warm["version"] != version:
        raise RuntimeError("Product startup receipt version does not match the release archive")
    routes = verify_public_routes(output, workspace, python, env)
    if ready["fingerprint"].get("target") == "windows-arm64":
        invoke(output, workspace, "arm64-documa-skill", [str(python), "-I", "-X", "utf8", "-m", "flow_base",
               "--workspace", str(workspace), "workflow-design", "skill_section", "--section", "mermaid"], env)
    review = verify_draft_approval(output, python, env)
    stream = verify_studio_stream(output, workspace, python, env)
    recovery = verify_recovery(output, workspace, launcher, python, env)
    if (workspace / "blueprints").exists():
        raise RuntimeError("The product created the retired workspace directory")
    write_json(output / "receipt.json", {
        "archive": name, "sha256": sha256, "version": version, "platform": ready["fingerprint"]["platform"],
        "target": ready["fingerprint"].get("target"), "documa": ready.get("documa", {}).get("status"),
        "cold_seconds": cold, "restart_seconds": seconds, "generation": ready["generation"],
        "python": str(python), "missing": missing, "public_routes": routes, "draft_review": review,
        "studio_stream": stream, "recovery": recovery,
        **({"provenance": provenance} if provenance else {}),
    })


if __name__ == "__main__":
    main()
