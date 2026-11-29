"""Reproduce the Stage 0 local controls in a disposable workspace."""

import argparse
import contextlib
import gc
import hashlib
import io
import json
import os
import platform
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import wave
import zipfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SPEC = Path(__file__).resolve().parent
ROOT = SPEC.parents[2]
SUBTITLE_SOURCE = ROOT / "workflows/FLOW_課程影片產生字幕/src"
REGIONS = (20, 40)
STAGE_COUNTS = {"1": 9, "2": 9, "3": 9, "4A": 27, "4B": 21, "4C": 26, "4D": 16}


class FixtureAudio:
    def astype(self, _dtype):
        return self

    def __truediv__(self, _divisor):
        return self


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_scope(attachment):
    source = attachment.read_text(encoding="utf-8-sig")
    matrix = (SPEC / "rule-matrix.md").read_text(encoding="utf-8")
    technical = (SPEC / "technical.md").read_text(encoding="utf-8")
    source_rows = re.findall(r"^\| [A-Z]+-\d{2} \|.*\|$", source, re.MULTILINE)
    mapped = re.findall(r"^(\| ([A-Z]+-\d{2}) \|.*\|) (1|2|3|4[ABCD]) \|$", matrix, re.MULTILINE)
    ids = {rule for _, rule, _ in mapped}
    families = {rule.split("-")[0] for rule in ids}
    stages = Counter(stage for _, _, stage in mapped)
    assert [row for row, _, _ in mapped] == source_rows
    assert len(source_rows) == len(ids) == 117 and len(families) == 13
    assert stages == STAGE_COUNTS
    cases = re.findall(r"^\| (\d{2}) \|.* \| (1|2|3|4[ABCD]|5) \|$", technical, re.MULTILINE)
    assert [case for case, _ in cases] == re.findall(r"^\| (\d{2}) \|", source, re.MULTILINE)
    assert len({case for case, _ in cases}) == 16
    return {"rule_count": len(ids), "families": sorted(families), "stages": stages, "cases": dict(cases)}


def elapsed(operation, *args):
    started = time.perf_counter_ns()
    result = operation(*args)
    return result, (time.perf_counter_ns() - started) / 1_000_000


def copy_controls(package, folder, samples):
    from flow_base.core.service import WorkflowService

    shutil.copytree(package, folder / "copy_flow")
    source = folder / "fixture.txt"
    fixture = b"RoutineKeel efficiency control\n" * 2048
    rows = []
    for sample in range(samples):
        # Same input and per-pair output give one fresh step and one cache lookup.
        source.write_bytes(fixture + bytes([65 + sample]))
        service = WorkflowService(folder)
        output = folder / f"output-{sample}"
        for expected in ("executed", "cached"):
            report, ms = elapsed(service.run_workflow_sync, {
                "task": "ai_flow02", "source": str(source), "output": str(output), "offline": True,
            })
            events = service.list_run_events(report["run_id"], limit=100)["events"]
            outcome = "cached" if any(event["name"] == "step.cache_hit" for event in events) else "executed"
            assert outcome == expected
            index = json.loads((output / "deliverables.json").read_text(encoding="utf-8"))
            published, = (item for item in index["files"] if item["category"] == "artifacts")
            assert (output / published["path"]).read_bytes() == source.read_bytes()
            assert report["token_usage"]["registered_requests"] == 0
            rows.append({"sample": sample, "cache": outcome, "elapsed_ms": ms,
                         "input_sha256": digest(source.read_bytes()), "bytes": source.stat().st_size,
                         "run_id": report["run_id"], "device": "not_applicable", "registered_requests": 0})
    return rows, service.workspace.runtime.home / "state.sqlite3"


def serial_control(folder, observation):
    from flow_base.graph.tool_calls import ToolRoundJournal

    port = {"type": "string"}
    node = {"inputs": {"source": {"port": port}}, "outputs": {"result": port}}
    registry = {"echo": {"node": node, "binding": {"provider": "builtin", "tool": "text.copy"}}}
    items = [f"item-{index:03}" for index in range(100)]
    results, tool_calls = [], 0
    for item in items:
        key = digest(f"{observation}/{item}".encode())
        task = {"idempotency_key": key, "scope_hash": key, "inputs": {},
                "scope": {"tool_registry": registry, "resources": {"model_calls": 2}}}
        journal = ToolRoundJournal(folder, task, {"max_rounds": 2, "max_tool_calls": 1})
        journal.begin_model_call()
        journal.end_model_call({})  # Scripted host proposal with no model invocation.
        reply, = journal.dispatch_tools([{
            "id": item, "function": {"name": "echo", "arguments": {"source": item}},
        }])
        results.append((reply["tool_call_id"], json.loads(reply["content"])["result"]))
        tool_calls += journal.usage["tool_calls"]
    assert results == [(item, item) for item in items] and tool_calls == len(items)
    return {"scripted_dispatch_turns": len(items), "submissions": tool_calls, "completed": len(results),
            "input_sha256": digest(json.dumps(items).encode()), "provider_requests": 0,
            "host_tokens": None, "cache": "not_applicable"}


def speech_bytes():
    content = io.BytesIO()
    with wave.open(content, "wb") as wav:
        wav.setparams((1, 2, 16_000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(3200))
    return content.getvalue()


def subtitle_request(folder, mode, regions, audio, **settings):
    folder.mkdir(parents=True)
    wav, archive = folder / "region.wav", folder / "speech.zip"
    entry = {"audio_file": wav.name, "sha256": digest(audio)}
    if mode == "graph_zip":
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr(wav.name, audio)
        entry = {"archive_member": wav.name, "size": len(audio)}
    else:
        wav.write_bytes(audio)
    with wave.open(io.BytesIO(audio)) as wav_file:
        duration = wav_file.getnframes() / wav_file.getframerate()
    manifest = folder / "vad.json"
    manifest.write_text(json.dumps({
        "duration": regions * duration,
        "regions": [{"id": index, "start": index * duration, "end": (index + 1) * duration, **entry}
                    for index in range(regions)],
    }), encoding="utf-8")
    request = {"vad_path": str(manifest), "output": str(folder / "transcript.json"),
               "device": "cpu", "traditional_chinese": False, "language": "en",
               "model": "whisper-large-v3", **settings}
    if mode == "graph_zip":
        request.update(speech_archive=str(archive), checkpoints=str(folder / "region_checkpoints"))
    return request


def subtitle_pair(request, regions, *, synthetic):
    sys.path.insert(0, str(SUBTITLE_SOURCE))
    from ai_flow01 import worker

    output = Path(request["output"])
    progress = (Path(request["checkpoints"]) / "progress.json" if "checkpoints" in request
                else output.with_suffix(".progress.json"))
    original_save = worker.save
    writes = []

    def save(path, data):
        original_save(path, data)
        if path == progress:
            writes.append(path.stat().st_size)

    def load_stub(_request):
        word = SimpleNamespace(start=0.01, end=0.09, word=" control")
        segment = SimpleNamespace(start=0.01, end=0.09, text=" control", words=[word])
        model = SimpleNamespace(transcribe=lambda *_args, **_options: (
            iter([segment]), SimpleNamespace(language="en"),
        ))
        return model, "cpu", None

    rows = []
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(worker, "save", save))
        if synthetic:
            stack.enter_context(patch.dict(sys.modules, {
                "numpy": SimpleNamespace(float32=None), "opencc": SimpleNamespace(OpenCC=None),
            }))
            stack.enter_context(patch.object(worker, "read_pcm", lambda _: FixtureAudio()))
            stack.enter_context(patch.object(worker, "load_model", load_stub))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        for status in ("executed", "cached"):
            writes.clear()
            result, ms = elapsed(worker.transcribe, request)
            report = json.loads(output.read_text(encoding="utf-8"))
            assert len(report["region_progress"]) == regions
            assert {item["status"] for item in report["region_progress"]} == {status}
            assert len(report["segments"]) == regions and result["device"] == "cpu"
            if synthetic:
                assert {row["text"] for row in report["segments"]} == {"control"}
            else:
                assert all(re.search(r"\bdo not exceed (three|3) milliseconds\b", row["text"], re.IGNORECASE)
                           for row in report["segments"])
            rows.append({"cache": status, "elapsed_ms": ms, "progress_write_bytes": sum(writes),
                         "progress_writes": len(writes), "regions": regions,
                         "output_sha256": worker.value_hash(report["segments"]),
                         "observed_device": None if synthetic or status == "cached" else result["device"],
                         "historical_device": None if synthetic else result["device"],
                         "inference": "stub" if synthetic else "target_cpu",
                         "inference_items": regions if status == "executed" else 0})
    assert rows[0]["output_sha256"] == rows[1]["output_sha256"]
    return rows


def target_cpu_controls(receipt_path, archive_path, folder):
    receipt = json.loads(receipt_path.read_text(encoding="utf-8-sig"))
    assert receipt["status"] == "PASS" and receipt["profile_status"]["status"] == "PASS"
    source_hash = digest(archive_path.read_bytes())
    assert source_hash == receipt["fixture_sha256"]
    with zipfile.ZipFile(archive_path) as archive:
        audio = archive.read("clip-00001.wav")
    model = receipt["model"]
    assert model["ready"]
    command = """
import json, runpy, sys
request = json.load(sys.stdin)
case = runpy.run_path(sys.argv[1])["subtitle_pair"]
print(json.dumps(case(request, 2, synthetic=False)))
"""
    rows = {}
    for mode in ("legacy", "graph_zip"):
        request = subtitle_request(folder / mode, mode, 2, audio, beam_size=1,
                                   model_path=model["path"], model_revision=receipt["expected_model_revision"])
        run = subprocess.run([receipt["profile_python"], "-I", "-B", "-c", command, __file__],
                             input=json.dumps(request), capture_output=True, text=True, encoding="utf-8",
                             env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"},
                             timeout=240, check=False)
        if run.returncode:
            raise RuntimeError(f"{mode} target CPU worker failed: {run.stderr.strip()}")
        rows[mode] = json.loads(run.stdout)
    assert rows["legacy"][0]["output_sha256"] == rows["graph_zip"][0]["output_sha256"]
    return {"scope": "target CPU subtitle worker with synthetic speech input",
            "fixture_sha256": source_hash, "model_revision": receipt["expected_model_revision"], "samples": rows}


def package_hashes(release):
    packages = {}
    for row in (release / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, filename = row.split()
        with (release / filename).open("rb") as archive:
            packages[filename] = hashlib.file_digest(archive, "sha256").hexdigest()
        assert packages[filename] == expected
    assert any(name.startswith("flow_base-") for name in packages)
    return packages


def backup_and_restore(source, backup, restored):
    with (
        contextlib.closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as live,
        contextlib.closing(sqlite3.connect(backup)) as saved,
        contextlib.closing(sqlite3.connect(restored)) as replay,
    ):
        live.backup(saved)
        saved.backup(replay)
        assert replay.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert list(live.iterdump()) == list(replay.iterdump())
        return {"sha256": digest(backup.read_bytes()),
                "schema_version": replay.execute("PRAGMA user_version").fetchone()[0],
                "restored_runs": replay.execute("SELECT COUNT(*) FROM runs").fetchone()[0]}


def summaries(rows, *keys):
    groups = {}
    for row in rows:
        key = "/".join(str(row[k]) for k in keys)
        groups.setdefault(key, []).append(row["elapsed_ms"])
    result = {}
    for key, times in groups.items():
        center = statistics.median(times)
        mad = statistics.median(abs(value - center) for value in times)
        result[key] = {"samples": len(times), "median_ms": center, "mad_ms": mad}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attachment", type=Path, required=True)
    parser.add_argument("--package-set", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=5, choices=range(5, 21))
    parser.add_argument("--asr-receipt", type=Path)
    parser.add_argument("--speech-zip", type=Path)
    args = parser.parse_args()
    if bool(args.asr_receipt) != bool(args.speech_zip):
        parser.error("--asr-receipt and --speech-zip must be supplied together")
    copied_package = args.package_set / "workspace/workflows/FLOW_檔案複製範例"
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    backup = output.with_suffix(".sqlite3")
    if output.exists() or backup.exists():
        parser.error("choose a new output path to preserve baseline evidence")

    report = {"revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "platform": platform.platform(), "python": platform.python_version(),
              "sqlite": sqlite3.sqlite_version, "scope": check_scope(args.attachment),
              "package_hashes": package_hashes(args.package_set / "release"),
              "missing": ["real_host_usage", "real_provider_usage", "production_gpu",
                          "production_media", "os_cold_page_cache"]}
    with tempfile.TemporaryDirectory(prefix="rk-efficiency-") as directory, patch.dict(os.environ):
        scratch = Path(directory).resolve()
        for key in ("CODEX_THREAD_ID", "FLOW_BASE_CODEX_THREAD_ID", "FLOW_BASE_CODEX_SESSION_FILE"):
            os.environ.pop(key, None)
        catalog = scratch / "host" / "catalog.json"
        catalog.parent.mkdir()
        catalog.write_text("{}", encoding="utf-8")
        os.environ.update(FLOW_BASE_OUTPUT="quiet", ROUTINEKEEL_HOST_CATALOG=str(catalog))
        copy, database = copy_controls(copied_package, scratch / "copy", args.samples)
        serial, subtitle = [], []
        for sample in range(args.samples):
            for state in ("first", "repeat"):
                result, ms = elapsed(serial_control, scratch / "serial", f"{sample}/{state}")
                serial.append({**result, "sample": sample, "sequence": state, "elapsed_ms": ms})
            for count in REGIONS:
                results = {}
                modes = ("graph_zip", "legacy") if sample % 2 == 0 else ("legacy", "graph_zip")
                for mode in modes:
                    request = subtitle_request(scratch / mode / f"{count}-{sample}", mode, count, speech_bytes())
                    pair = subtitle_pair(request, count, synthetic=True)
                    results[mode] = pair[0]["output_sha256"]
                    subtitle.extend({**row, "sample": sample, "mode": mode} for row in pair)
                assert len(set(results.values())) == 1
        report.update(copy=copy, serial=serial, subtitle=subtitle, summary={
            "copy": summaries(copy, "cache"), "serial": summaries(serial, "sequence"),
            "subtitle": summaries(subtitle, "mode", "regions", "cache"),
        })
        if args.asr_receipt:
            report["target_cpu"] = target_cpu_controls(args.asr_receipt, args.speech_zip, scratch / "target-cpu")
        gc.collect()  # RunStore's context-managed SQLite transactions can outlive the call.
        report["restore"] = backup_and_restore(database, backup, scratch / "restored.sqlite3")
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
