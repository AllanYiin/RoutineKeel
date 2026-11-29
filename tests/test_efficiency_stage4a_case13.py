"""Case 13 with a bounded local allocation and intentionally slow input."""

import hashlib
import sys
from pathlib import Path

from flow_base.core.run_context import activate
from flow_base.efficiency.batch_capacity import plan_padded_batches
from test_efficiency_evidence import assessment as assessment  # noqa: PLC0414 - Re-export the pytest fixture.

_WORKER = """
import hashlib
import json
import os
import sys
import time
from pathlib import Path

req = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
size = req["sizes"]
capacity = req["available"]
resident = req["resident"]
digests, samples = {}, []
oom = 0
peak = resident
for batch in req["batches"]:
    width = max(size[i] for i in batch)
    need = resident + width * len(batch)
    if need > capacity:
        oom += 1
        continue
    arena = bytearray(need)
    peak = max(peak, len(arena))
    for position in batch:
        start = time.perf_counter_ns()
        if position == req["slow_position"]:
            time.sleep(.03)
        source = Path(req["paths"][position]).read_bytes()
        assert len(source) == size[position]
        prepared = time.perf_counter_ns()
        digests[position] = hashlib.sha256(source).hexdigest()
        done = time.perf_counter_ns()
        samples.append({"size": len(source), "prepare_ms": (prepared - start) / 1e6,
                        "inference_ms": (done - prepared) / 1e6})
    del arena
Path(req["response_path"]).write_text(json.dumps({
    "worker_process": {"pid": os.getpid(), "parent_pid": os.getppid()},
    "execution_device": {"observed": "cpu" if samples else None, "executed": len(samples), "cached": 0},
    "execution_performance": {
        "schema_version": 1, "unit": "bytes", "timing_basis": "blocking_completion",
        "completed_items": len(samples), "item_samples": samples,
    },
    "execution_profiling": {
        "inference": {"oom_events": oom},
        "device": {"allocation_enforced": True, "available_memory_bytes": capacity,
                   "resident_memory_bytes": resident, "bytes_per_unit_upper_bound": 1, "max_items_per_batch": 4},
        "scheduling": {"bounded_producer": True, "inflight_bytes": peak,
                       "inflight_byte_limit": capacity, "inflight_items": len(size), "inflight_limit": len(size)},
    },
    "digests": digests, "peak": peak, "oom": oom,
}), encoding="utf-8")
"""


def test_case_13_bounded_mixed_batches_slow_input_and_scope(assessment, monkeypatch, tmp_path):
    service, context = assessment
    runtime = context.runtime
    context.event_sink = context.reporter.event_recorder
    worker = tmp_path / "bounded_memory_worker.py"
    worker.write_text(_WORKER, encoding="utf-8")
    monkeypatch.setattr(runtime, "environment", lambda _: (tmp_path / ("a" * 24), Path(sys.executable)))
    runtime.workers["case13"] = worker
    sizes = [8, 9, 100, 9, 150, 16, 160]
    sources = [tmp_path / f"item-{pos}.bin" for pos in range(len(sizes))]
    expected = {}
    for pos, (size, path) in enumerate(zip(sizes, sources, strict=True)):
        body = bytes([pos]) * size
        path.write_bytes(body)
        expected[str(pos)] = hashlib.sha256(body).hexdigest()
    request = {"action": "capacity_fixture", "device": "cpu", "paths": [str(p) for p in sources],
               "sizes": sizes, "available": 256, "resident": 32, "slow_position": 4}
    plan = plan_padded_batches(sizes, available_bytes=256, resident_bytes=32, bytes_per_unit=1, max_items=4)
    with activate(context):
        failed = runtime.worker("case13", {**request, "batches": [list(range(len(sizes)))]})
        accepted = runtime.worker("case13", {**request, "batches": [row["positions"] for row in plan["batches"]]})
    assert failed["oom"] == 1 and failed["digests"] == {}
    assert accepted["oom"] == 0 and accepted["digests"] == expected
    assert accepted["peak"] == max(batch["projected_bytes"] for batch in plan["batches"]) <= 256
    stats = service.inspect_efficiency(context.run_id, attempt_id=context.attempt_id)
    assert [item["size"] for item in stats["worker_performance"]["workers"][1]["execution"]["item_samples"]] == sizes
    slow = stats["worker_performance"]["workers"][1]["execution"]["item_samples"][4]
    assert slow["prepare_ms"] >= 20
    findings = {row["rule_id"]: row for row in stats["assessment"]["findings"]}
    required = {
        *(f"DEV-{i:02}" for i in (1, 5, 6, 7, 8, 9, 10)),
        *(f"INF-{i:02}" for i in range(1, 12)),
        *(f"SCHED-{i:02}" for i in range(1, 9)), "QA-03",
    }
    assert len(required) == 27 and not required - findings.keys()
    assert findings["INF-05"]["verdict"] == "warning"
    assert findings["SCHED-03"]["verdict"] == "pass"
    assert findings["DEV-08"]["evidence"]["observations"][1]["verdict"] == "pass"
    assert findings["DEV-09"]["verdict"] == "needs_evidence"


def test_capacity_projection_preserves_order_and_retains_out_of_budget_item():
    sizes = [8, 9, 100, 240, 17]
    result = plan_padded_batches(sizes, available_bytes=256, resident_bytes=32, bytes_per_unit=1, max_items=4)
    assert [pos for row in result["batches"] for pos in row["positions"]] == [0, 1, 2, 4]
    assert result["unadmitted"] == [{"position": 3, "size": 240}]
