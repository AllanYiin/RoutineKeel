"""Run one reproducible random sample across the Windows Runtime and Studio suites."""

import argparse
import json
import os
import random
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_SIZE = 50
WORKFLOW_TEST_PROFILE = (
    ROOT
    / "workflows"
    / "FLOW_課程影片產生字幕"
    / "src"
    / "ai_flow01"
    / "profiles"
    / "asr-cpu"
)
WORKFLOW_REQUIREMENTS = "workflow-test-requirements.txt"
SUITES = {
    "flow_base": (["--extra", "mcp"], ["tests", "--ignore=tests/studio"]),
    "workflow_studio": ([], ["tests/studio"]),
}


def write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def worker(action, suite, output):
    import pytest

    sys.path.insert(0, str(ROOT))
    if action == "_collect":
        paths = SUITES[suite][1]
        partial = output / "collection-paths.json"
        if partial.is_file():
            paths = json.loads(partial.read_text(encoding="utf-8"))[suite]
            if not paths or any(
                not path.startswith("tests/")
                or not path.endswith(".py")
                or not (ROOT / path).resolve().is_relative_to(ROOT / "tests")
                for path in paths
            ):
                raise ValueError(
                    "Partial collection requires existing test modules in the repository."
                )
        elif suite == "flow_base" and (output / WORKFLOW_REQUIREMENTS).is_file():
            paths = [*paths, "workflows"]

        class Collection:
            def pytest_collection_finish(self, session):
                write_json(
                    output / f"{suite}-collection.json",
                    [item.nodeid for item in session.items],
                )

        return pytest.main(
            ["--collect-only", "-o", "addopts=", *paths],
            plugins=[Collection()],
        )

    sample = json.loads((output / "sample.json").read_text(encoding="utf-8"))[
        "selected"
    ]
    node_ids = [item["node_id"] for item in sample if item["suite"] == suite]
    if not node_ids or len(sample) > SAMPLE_SIZE:
        raise ValueError(
            "The worker requires a nonempty subset of a sample of at most 50 cases."
        )

    class MatchSample:
        def pytest_collection_finish(self, session):
            if sorted(item.nodeid for item in session.items) != sorted(node_ids):
                pytest.exit(
                    "Collected tests do not match the recorded sample.", returncode=4
                )

    if action == "_collect_selected":
        return pytest.main(
            ["--collect-only", "-q", "-o", "addopts=", "--", *node_ids],
            plugins=[MatchSample()],
        )

    return pytest.main(
        [
            "-q",
            "-o",
            "addopts=",
            "-o",
            "junit_family=xunit1",
            f"--junitxml={output / f'{suite}.xml'}",
            "--",
            *node_ids,
        ],
        plugins=[MatchSample()],
    )


def run_worker(action, suite, output, *, no_sync):
    environment = os.environ.copy()
    environment.pop("PYTEST_ADDOPTS", None)
    environment.setdefault("PYTHONUTF8", "1")
    environment.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    if suite == "flow_base":
        source_paths = [str(ROOT / "workflow_studio" / "src")]
        if environment.get("PYTHONPATH"):
            source_paths.append(environment["PYTHONPATH"])
        environment["PYTHONPATH"] = os.pathsep.join(source_paths)
    options = ["--no-sync"] if no_sync else []
    requirements = output / WORKFLOW_REQUIREMENTS
    if suite == "flow_base" and requirements.is_file():
        options.extend(["--with-requirements", str(requirements)])
    with (output / f"{suite}-{action[1:]}.log").open("wb") as log:
        return subprocess.run(
            [
                "uv",
                "run",
                "--locked",
                "--python",
                "3.12",
                "--project",
                suite,
                "--group",
                "dev",
                *SUITES[suite][0],
                *options,
                "python",
                "-B",
                str(Path(__file__).resolve()),
                action,
                suite,
                str(output),
            ],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        ).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New directory for the sample and reports",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--seed", type=int, help="Use a recorded seed to repeat the sample"
    )
    selection.add_argument(
        "--replay-file",
        type=Path,
        help="Verify and repeat the 50 cases recorded in sample.json",
    )
    parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Use the existing locked development environments",
    )
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Random regression sampling runs only on native Windows.")
    output = args.output.resolve()
    output.mkdir(parents=True)
    if (WORKFLOW_TEST_PROFILE / "uv.lock").is_file():
        subprocess.run(
            [
                "uv",
                "export",
                "--frozen",
                "--project",
                str(WORKFLOW_TEST_PROFILE),
                "--no-dev",
                "--no-emit-project",
                "--output-file",
                str(output / WORKFLOW_REQUIREMENTS),
                "--quiet",
            ],
            cwd=ROOT,
            check=True,
        )
    previous = (
        json.loads(args.replay_file.read_text(encoding="utf-8"))
        if args.replay_file is not None
        else None
    )
    seed = previous["seed"] if previous is not None else args.seed
    if seed is None:
        seed = secrets.randbits(64)
    pools = {}
    for suite in SUITES:
        code = run_worker("_collect", suite, output, no_sync=args.no_sync)
        if code:
            print(
                f"Collection failed. See {output / f'{suite}-collect.log'}.",
                file=sys.stderr,
            )
            return code
        pools[suite] = set(
            json.loads(
                (output / f"{suite}-collection.json").read_text(encoding="utf-8")
            )
        )
    if pools["flow_base"] & pools["workflow_studio"]:
        raise RuntimeError("Runtime and Studio collections overlap.")
    pool = [(suite, case) for suite, cases in pools.items() for case in sorted(cases)]
    if len(pool) <= SAMPLE_SIZE:
        parser.error(
            f"The {len(pool)} collected cases cannot yield a 50-case sample without running the full suite."
        )
    selected = random.Random(seed).sample(pool, SAMPLE_SIZE)
    report = {
        "seed": seed,
        "collected": {suite: len(cases) for suite, cases in pools.items()},
        "selected": [{"suite": suite, "node_id": case} for suite, case in selected],
        "exit_codes": {},
    }
    if previous is not None and report["selected"] != previous["selected"]:
        parser.error(
            "The recorded sample no longer matches this collection. No tests ran."
        )
    receipt = output / "sample.json"
    write_json(receipt, report)
    print(
        f"Selected {len(selected)} of {len(pool)} cases with seed {seed}. Sample: {receipt}",
        flush=True,
    )
    for suite in SUITES:
        if any(selected_suite == suite for selected_suite, _ in selected):
            code = run_worker("_run", suite, output, no_sync=args.no_sync)
            report["exit_codes"][suite] = code
            write_json(receipt, report)
            print(
                f"{suite}: pytest exit {code}. See {output / f'{suite}-run.log'}.",
                flush=True,
            )
    return next((code for code in report["exit_codes"].values() if code), 0)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] in {"_collect", "_collect_selected", "_run"}:
        raise SystemExit(worker(sys.argv[1], sys.argv[2], Path(sys.argv[3])))
    raise SystemExit(main())
