"""Dispatch one persisted Studio finalization command in a short-lived process."""

import argparse
import os
import re
import subprocess
import sys

from ..execution.process import worker_environment
from ..execution.supervisor import process_started_at
from ..outputs import reject_links
from ..runtime import FlowError


def alive(job):
    pid = job.get("pid")
    birth = job.get("started_at")
    return type(pid) is int and birth is not None and process_started_at(pid) == birth


def launch(workspace, work_id, job_id):
    directory = workspace.runtime.logs / "workflow-finalization" / work_id
    log = directory / (job_id + ".log")
    reject_links(log)
    directory.mkdir(parents=True, exist_ok=True)
    env = worker_environment()
    for name in (
        "ROUTINEKEEL_HOST_CATALOG",
        "ROUTINEKEEL_HOST_SOURCES",
        "ROUTINEKEEL_STUDIO_PYTHON",
        "ROUTINEKEEL_BINDING_BATCH_DISABLED",
        "ROUTINEKEEL_BINDING_SLOTS",
    ):
        if value := os.environ.get(name):
            env[name] = value
    options = (
        {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_NO_WINDOW
        }
        if os.name == "nt"
        else {"start_new_session": True}
    )
    with log.open("ab") as output:
        process = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-X",
                "utf8",
                "-m",
                __name__,
                str(workspace.root),
                work_id,
                job_id,
            ],
            cwd=workspace.root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            close_fds=True,
            **options,
        )
    return {"pid": process.pid, "started_at": process_started_at(process.pid)}


def main():
    from ..core.service import WorkflowService
    from .workflow_design import run_finalization_job

    parser = argparse.ArgumentParser()
    parser.add_argument("workspace")
    parser.add_argument("work_id")
    parser.add_argument("job_id")
    args = parser.parse_args()
    if not re.fullmatch(r"design_[0-9a-f]{32}", args.work_id) or not re.fullmatch(
        r"[0-9a-f]{64}", args.job_id
    ):
        parser.error("invalid design or job identifier")
    try:
        run_finalization_job(WorkflowService(args.workspace), args.work_id, args.job_id)
    except FlowError as exc:
        if exc.code != "BUSY":
            raise


if __name__ == "__main__":
    main()
