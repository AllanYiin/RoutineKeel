"""Pair the production evidence capture paths against their collection-off control."""

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from flow_base.core.run_context import RunContext, activate
from flow_base.core.service import WorkflowService
from flow_base.presentation import Reporter
from flow_base.runtime import FlowError, digest

WORKER = """
import json
import sys
from pathlib import Path

request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
samples = request["items"]
energy = request["cached_energy"] if request["cached"] else sum(value * value for value in samples)
cached = len(samples) if request["cached"] else 0
data = {"energy": energy, "execution_device": {
    "observed": None if cached else "cpu", "executed": len(samples) - cached, "cached": cached,
    "backend": "python"
}}
Path(request["response_path"]).write_text(json.dumps(data), encoding="utf-8")
"""


def sample(workspace, worker, enabled, cached):
    service = WorkflowService(workspace)
    runtime = service.workspace.runtime
    flow_id = runtime.register_flow("efficiency-control", "1", "fixture", "Efficiency control")
    run_id = runtime.start_run(flow_id, workspace / "input", workspace / "output")
    logs = runtime.logs / flow_id / run_id
    runtime.workers["fixture"] = worker
    scope = {"FLOW_BASE_OUTPUT": "quiet", "FLOW_BASE_CODEX_SESSION_FILE": str(workspace / "no-session.jsonl"),
             "ROUTINEKEEL_EFFICIENCY_COLLECTION": "1" if enabled else "0"}
    items = list(range(97))
    cached_energy = sum(value * value for value in items)
    with patch.dict(os.environ, scope), patch.object(runtime, "environment",
                                                     return_value=(worker.parent, Path(sys.executable))):
        reporter = Reporter("Efficiency control", flow_id, run_id, logs, 1, runtime)
        context = RunContext(runtime, run_id, logs, reporter, event_sink=reporter.event_recorder,
                             attempt_id="attempt_" + "e" * 32)
        started = time.perf_counter_ns()
        with activate(context):
            phases = []
            for action in ("separate", "asr"):
                log = logs / f"{action}.log"
                try:
                    phases.append(runtime.worker("fixture", {
                        "action": action, "device": "cpu", "items": items, "cached_energy": cached_energy,
                        "cached": cached and action == "asr",
                    }, timeout=20, log=log))
                except FlowError as error:
                    detail = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
                    raise RuntimeError(f"Controlled worker {action} failed: {detail[-2000:]}") from error
            reporter.token_receipt("fixture-request", pending=True)
            reporter.token_receipt("fixture-request", {"input_tokens": 10, "output_tokens": 2})
        elapsed = (time.perf_counter_ns() - started) / 1_000_000
    result = service.inspect_efficiency(run_id)
    assert len(result["worker_devices"]) == (2 if enabled else 0)
    assert result["registered_workflow_api"]["registered_requests"] == (1 if enabled else 0)
    return {"ms": elapsed, "output_sha256": digest(phases), "trace_bytes": sum(
        (logs / name).stat().st_size for name in ("flight.jsonl", "events.jsonl")
    )}


def measure(samples):
    pairs = {}
    with tempfile.TemporaryDirectory(prefix="rk-efficiency-qa-") as directory:
        area = Path(directory).resolve()
        worker = area / "fixture_worker.py"
        worker.write_text(WORKER, encoding="utf-8")
        for cached in (False, True):
            label = "warm" if cached else "cold"
            if cached:
                sample(area / "warmup-off", worker, False, True)
                sample(area / "warmup-on", worker, True, True)
            results = []
            for index in range(samples):
                order = (False, True) if index % 2 == 0 else (True, False)
                runs = {enabled: sample(area / f"{label}-{index}-{int(enabled)}", worker, enabled, cached)
                        for enabled in order}
                assert runs[False]["output_sha256"] == runs[True]["output_sha256"]
                results.append({"collection_off": runs[False], "collection_on": runs[True]})
            baseline = statistics.median(row["collection_off"]["ms"] for row in results)
            overhead = statistics.median(row["collection_on"]["ms"] - row["collection_off"]["ms"]
                                         for row in results)
            limit = max(baseline * 0.05, 50)
            pairs[label] = {"pairs": results, "baseline_median_ms": baseline,
                            "paired_overhead_median_ms": overhead, "upper_bound_ms": limit,
                            "within_bound": overhead <= limit}
    return {"platform": platform.platform(), "python": platform.python_version(),
            "workload": "controlled CPU subprocesses and direct API receipt fixture", "modes": pairs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=7, choices=range(5, 21))
    args = parser.parse_args()
    result = measure(args.samples)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    for label, mode in result["modes"].items():
        print(f"{label}: overhead {mode['paired_overhead_median_ms']:.3f} ms, "
              f"upper bound {mode['upper_bound_ms']:.3f} ms, pass={mode['within_bound']}")
    return 0 if all(mode["within_bound"] for mode in result["modes"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
