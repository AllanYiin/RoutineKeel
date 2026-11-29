"""Exercise Stage 4B findings through retained Run receipts."""

import hashlib
import json
import sqlite3
import sys
import tracemalloc
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import perf_counter, time

import pytest
from flow_base.contracts import Resource
from flow_base.core.run_context import activate
from flow_base.efficiency.operation_metrics import record_operation
from flow_base.execution.deadline import operation_deadline
from flow_base.resources import ensure_resource, resource_path
from flow_base.runtime import FlowError, atomic_json, require_space, sha256
from test_efficiency_evidence import assessment as assessment  # noqa: PLC0414 - Re-export the pytest fixture.


@pytest.mark.parametrize(("rule", "kind", "healthy", "change", "verdict"), [
    ("IO-01", "memory", {"matched_workload": True, "small_input_bytes": 100, "large_input_bytes": 400,
                         "small_peak_bytes": 1000, "large_peak_bytes": 1020},
     {"large_peak_bytes": 1300}, "warning"),
    ("IO-02", "progress_pair", {"matched_workload": True, "small_regions": 16, "large_regions": 32,
                               "small_progress_bytes": 1000, "large_progress_bytes": 2000},
     {"large_progress_bytes": 3800}, "warning"),
    ("IO-03", "database", {"statements": 1, "items": 12, "scans": 0, "same_statement": True},
     {"statements": 12}, "warning"),
    ("IO-04", "progress", {"progress_writes": 4, "progress_ms": 80, "worker_ms": 1000},
     {"progress_ms": 880}, "warning"),
    ("IO-05", "resource", {"verified_bytes": 800, "downloaded_bytes": 0, "resource_fingerprint": "a" * 64},
     {}, "warning"),
    ("IO-06", "space", {"required_bytes": 500, "available_bytes": 800}, {"available_bytes": 499}, "blocked"),
    ("IO-07", "network", {"requests": 5, "connections": 1, "network_ms": 300, "setup_ms": 30,
                          "reused_connection": True, "integrity_checked": True},
     {"connections": 5, "setup_ms": 270, "reused_connection": False}, "warning"),
    ("IO-08", "handles", {"rounds": 5, "before": 11, "after": 12, "released_tolerance": 1},
     {"after": 17}, "warning"),
    ("CACHE-02", "keys", {"same_semantics": False, "same_key": False, "factor": "authorization"},
     {"same_key": True}, "warning"),
    ("CACHE-03", "keys", {"same_semantics": True, "same_key": True, "factor": "free_vram"},
     {"same_key": False}, "warning"),
    ("CACHE-07", "retention", {"retained_bytes": 200, "limit_bytes": 500}, {"retained_bytes": 700}, "warning"),
    ("RETRY-02", "retry", {"failure_class": "rate_limit", "retry_after_ms": 100, "elapsed_before_retry_ms": 101,
                           "retried": True}, {"elapsed_before_retry_ms": 99}, "warning"),
    ("RETRY-02", "retry", {"failure_class": "transient", "attempts": 2, "max_attempts": 3,
                           "backoff_ms": 100, "elapsed_before_retry_ms": 101, "retried": True},
     {"attempts": 4}, "warning"),
    ("RETRY-04", "resume", {"confirmed_items": 7, "repeated_items": 0, "complete": True},
     {"repeated_items": 7}, "warning"),
    ("RETRY-05", "resume", {"stale_items_used": 0, "checkpoint_validated": True, "complete": True},
     {"stale_items_used": 1}, "warning"),
    ("RETRY-07", "deadline", {"remaining_ms": 25, "operation_limit_ms": 25, "operation_started": True},
     {"remaining_ms": -1}, "warning"),
])
def test_operational_rules_require_scoped_evidence(assessment, rule, kind, healthy, change, verdict):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder

    def inspect(attempt=None):
        report = service.inspect_efficiency(context.run_id, attempt_id=attempt)
        return next(row for row in report["assessment"]["findings"] if row["rule_id"] == rule)

    assert inspect()["verdict"] == "needs_evidence"
    with activate(context):
        record_operation(context.runtime, kind, {**healthy, "transcript": "never persist"})
    accepted = inspect(context.attempt_id)
    assert accepted["verdict"] == "pass"
    with activate(context):
        record_operation(context.runtime, kind, {**healthy, **change})
    rejected = inspect(context.attempt_id)
    assert rejected["verdict"] == verdict
    assert "never persist" not in str(rejected)
    assert inspect("attempt_" + "0" * 32)["verdict"] == "needs_evidence"


def test_runtime_worker_uses_the_enclosing_deadline_before_dispatch(assessment, monkeypatch, tmp_path):
    service, context = assessment
    runtime = context.runtime
    context.event_sink = context.reporter.event_recorder
    runtime.workers["candidate"] = tmp_path / "worker.py"
    monkeypatch.setattr(runtime, "environment", lambda _: (tmp_path / ("a" * 24), Path(sys.executable)))
    invoked = []

    def execute(args, **kwargs):
        invoked.append(kwargs["timeout"])
        request = json.loads(Path(args[-1]).read_text(encoding="utf-8"))
        atomic_json(Path(request["response_path"]), {"ok": True, "execution_device": {
            "observed": "cpu", "executed": 1, "cached": 0,
        }})

    monkeypatch.setattr("flow_base.runtime.run_process", execute)
    with activate(context):
        with operation_deadline(time() - 1), pytest.raises(FlowError) as stopped:
            runtime.worker("candidate", {"action": "probe"}, timeout=30)
        assert stopped.value.code == "TIME_LIMIT"
        with operation_deadline(time() + 4), operation_deadline(time() + 30):
            assert runtime.worker("candidate", {"action": "probe"}, timeout=30)["ok"]
    assert len(invoked) == 1 and 0 < invoked[0] <= 4
    report = service.inspect_efficiency(context.run_id, attempt_id=context.attempt_id)
    assert report["worker_performance"]["workers"] == []
    assert report["worker_devices"][0]["observed_device"] == "cpu"
    rule = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "RETRY-07")
    assert rule["verdict"] == "pass"


def test_cancelled_process_and_pending_external_are_distinct(assessment):
    from flow_base.efficiency.assessment import assess_run

    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    with activate(context):
        context.event_sink.record("process.exited", attributes={"status": "cancelled"})
        context.event_sink.record("run.cancelled")
    report = service.inspect_efficiency(context.run_id)
    rule = next(row for row in report["assessment"]["findings"] if row["rule_id"] == "RETRY-06")
    assert rule["verdict"] == "pass"
    report["dispatch_budget"]["scopes"] = [{
        "scope": "fixture", "limits": {}, "committed": {}, "remaining": {"requests": 0},
        "pending": [{"request_key": "unconfirmed", "state": "reconcile_required"}],
    }]
    changed = next(row for row in assess_run(report)["findings"] if row["rule_id"] == "RETRY-06")
    assert changed["verdict"] == "warning"


def test_sqlite_comparison_counts_actual_statements_and_index_plan(assessment):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE cache (key INTEGER PRIMARY KEY, body TEXT)")
        db.executemany("INSERT INTO cache VALUES (?, ?)", [(index, str(index)) for index in range(5)])
        plans = list(db.execute("EXPLAIN QUERY PLAN SELECT body FROM cache WHERE key IN (0,1,2,3,4)"))
        statements = []
        db.set_trace_callback(statements.append)
        bodies = [result[0] for result in db.execute("SELECT body FROM cache WHERE key IN (0,1,2,3,4)")]
        assert bodies == list(map(str, range(5)))
        assert len(statements) == 1
    with activate(context):
        record_operation(context.runtime, "database", {"statements": len(statements), "items": len(bodies),
                                                        "scans": sum("SCAN" in row[3] for row in plans)})
    report = service.inspect_efficiency(context.run_id)
    assert next(row["verdict"] for row in report["assessment"]["findings"] if row["rule_id"] == "IO-03") == "pass"


def test_loopback_connection_reuse_preserves_responses(assessment):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder

    class Loopback(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "5")
            self.end_headers()
            self.wfile.write(b"scope")

        def log_message(self, *_):
            pass

    class CountingServer(ThreadingHTTPServer):
        connections = 0

        def get_request(self):
            self.connections += 1
            return super().get_request()

    with CountingServer(("127.0.0.1", 0), Loopback) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        try:
            start = perf_counter()
            connection.connect()
            connected = perf_counter()
            for _ in range(3):
                connection.request("GET", "/window")
                assert connection.getresponse().read() == b"scope"
            elapsed = perf_counter() - start
        finally:
            connection.close()
            server.shutdown()
            worker.join(timeout=3)
        assert server.connections == 1
        with activate(context):
            record_operation(context.runtime, "network", {"requests": 3, "connections": server.connections,
                                                            "network_ms": elapsed * 1000,
                                                            "setup_ms": (connected - start) * 1000,
                                                            "reused_connection": True, "integrity_checked": True})
    report = service.inspect_efficiency(context.run_id)
    assert next(row["verdict"] for row in report["assessment"]["findings"] if row["rule_id"] == "IO-07") == "pass"


def test_resource_verification_and_capacity_refusal_emit_actual_run_evidence(assessment, monkeypatch, tmp_path):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    payload = b"immutable fixture bytes"
    resource = Resource.model_validate({
        "id": "fixture", "revision": "1", "license": "controlled",
        "files": [{"path": "item.bin", "url": "https://example.invalid/item", "size": len(payload),
                   "sha256": hashlib.sha256(payload).hexdigest()}],
    })
    path = resource_path(context.runtime, resource)
    path.mkdir(parents=True)
    (path / "item.bin").write_bytes(payload)
    monkeypatch.setattr("flow_base.runtime.free_bytes", lambda _: 60)
    with activate(context):
        for _ in range(2):
            assert ensure_resource(context.runtime, resource, offline=True) == path
        with pytest.raises(FlowError) as refused:
            require_space(tmp_path, 61)
        assert refused.value.code == "DISK_SPACE"
    report = service.inspect_efficiency(context.run_id)
    findings = {row["rule_id"]: row for row in report["assessment"]["findings"]}
    assert findings["IO-05"]["verdict"] == "warning"
    resource_events = findings["IO-05"]["evidence"]["observations"]
    assert len(resource_events) == 2 and all(row["metrics"]["verified_bytes"] == len(payload) for row in resource_events)
    assert findings["IO-06"]["verdict"] == "blocked"


def test_streaming_fingerprint_uses_bounded_python_memory_on_larger_input(assessment, tmp_path):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    chunk = bytes(1024 * 1024)
    peaks = []
    totals = [4, 16]
    for count in totals:
        path = tmp_path / f"stream-{count}.bin"
        expected = hashlib.sha256()
        with path.open("wb") as output:
            for _ in range(count):
                output.write(chunk)
                expected.update(chunk)
        tracemalloc.start()
        try:
            assert sha256(path) == expected.hexdigest()
            peaks.append(tracemalloc.get_traced_memory()[1])
        finally:
            tracemalloc.stop()
    with activate(context):
        record_operation(context.runtime, "memory", {"small_input_bytes": totals[0] * len(chunk),
            "large_input_bytes": totals[1] * len(chunk), "small_peak_bytes": peaks[0], "large_peak_bytes": peaks[1],
            "matched_workload": True, "memory_scope": "python_heap"})
    report = service.inspect_efficiency(context.run_id)
    assert next(row["verdict"] for row in report["assessment"]["findings"] if row["rule_id"] == "IO-01") == "pass"


def test_repeated_hashing_releases_input_streams(assessment, monkeypatch, tmp_path):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    path = tmp_path / "readable.bin"
    path.write_bytes(b"input")
    tracked = []
    original = Path.open

    def remember(file, *args, **kwargs):
        source = original(file, *args, **kwargs)
        if file == path:
            tracked.append(source)
        return source

    monkeypatch.setattr(Path, "open", remember)
    expected = hashlib.sha256(b"input").hexdigest()
    for _ in range(5):
        assert sha256(path) == expected
    assert len(tracked) == 5 and all(stream.closed for stream in tracked)
    with activate(context):
        record_operation(context.runtime, "handles", {
            "rounds": len(tracked), "before": 0, "after": sum(not stream.closed for stream in tracked),
            "released_tolerance": 0, "handle_scope": "tracked_streams",
        })
    report = service.inspect_efficiency(context.run_id)
    assert next(row["verdict"] for row in report["assessment"]["findings"] if row["rule_id"] == "IO-08") == "pass"


@pytest.mark.parametrize(("rule", "receipts", "expected"), [
    ("CACHE-01", [{"cache_decision": "miss"}, {"cache_decision": "miss"}], "warning"),
    ("CACHE-04", [{"cache_decision": "invalid_scope"}], "warning"),
    ("CACHE-05", [{"cache_decision": "bypass", "cache_policy": "external"}], "pass"),
    ("CACHE-05", [{"cache_decision": "hit", "cache_policy": "external"}], "warning"),
    ("CACHE-06", [{"cache_decision": "miss"}, {"cache_decision": "hit"}], "pass"),
    ("CACHE-07", [{"cache_decision": "miss", "cache_compute_ms": 2}, {"cache_decision": "hit", "cache_read_ms": 5}],
     "warning"),
    ("CACHE-07", [{"cache_decision": "miss", "cache_compute_ms": 5}, {"cache_decision": "hit", "cache_read_ms": 2}],
     "pass"),
    ("CACHE-08", [{"cache_decision": "hit"}], "pass"),
])
def test_stage4b_cache_decisions_are_independent(assessment, rule, receipts, expected):
    service, context = assessment
    context.event_sink = context.reporter.event_recorder
    with activate(context):
        for receipt in receipts:
            context.event_sink.record("step.finished", attributes={"cache_key": "e" * 64, "cache_key_version": 2,
                                                                   **receipt})
    report = service.inspect_efficiency(context.run_id)
    codes = [row["rule_id"] for row in report["assessment"]["findings"]]
    phase_codes = (
        {f"IO-{i:02}" for i in range(1, 9)}
        | {f"CACHE-{i:02}" for i in range(1, 9)}
        | {f"RETRY-{i:02}" for i in (2, 4, 5, 6, 7)}
    )
    assert len(phase_codes) == 21 and all(codes.count(code) == 1 for code in phase_codes)
    assert next(row["verdict"] for row in report["assessment"]["findings"] if row["rule_id"] == rule) == expected
