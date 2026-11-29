"""Measure actual persisted ASR progress bytes with deterministic speech fixtures."""

import argparse
import contextlib
import hashlib
import importlib
import io
import json
import sys
import time
import wave
import zipfile
from collections import defaultdict
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workflows/FLOW_課程影片產生字幕/src"))

worker = importlib.import_module("ai_flow01.worker")


class Audio:
    def astype(self, _):
        return self

    def __truediv__(self, _):
        return self


class Model:
    def __init__(self, fail_at=None):
        self.calls = 0
        self.fail_at = fail_at

    def transcribe(self, _audio, **_parameters):
        self.calls += 1
        if self.calls == self.fail_at:
            raise RuntimeError("controlled failure before saving one region")
        word = SimpleNamespace(start=0.01, end=0.05, word="sample")
        segment = SimpleNamespace(start=0.01, end=0.05, text="sample", words=[word])
        return iter([segment]), SimpleNamespace(language="en")


def audio_bytes():
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setparams((1, 2, 16_000, 0, "NONE", "not compressed"))
        stream.writeframes(bytes(3200))
    return output.getvalue()


def setup(folder, count, archive_mode):
    folder.mkdir()
    data = audio_bytes()
    data_hash = hashlib.sha256(data).hexdigest()
    regions = []
    archive = folder / "clips.zip"
    with zipfile.ZipFile(archive, "w") if archive_mode else contextlib.nullcontext() as clipped:
        for pos in range(count):
            name = f"{pos:04}.wav"
            sample = {"id": pos, "start": pos * 2.0, "end": pos * 2.0 + 0.1}
            if archive_mode:
                clipped.writestr(name, data)
                sample.update(archive_member=name, size=len(data))
            else:
                (folder / name).write_bytes(data)
                sample.update(audio_file=name, sha256=data_hash)
            regions.append(sample)
    manifest = folder / "vad.json"
    worker.save(manifest, {"duration": count * 2.0, "regions": regions})
    request = {"vad_path": str(manifest), "device": "cpu", "language": "en", "model": "speech-fixture",
               "model_revision": "fixture-v1", "checkpoints": str(folder / "checkpoints")}
    if archive_mode:
        request["speech_archive"] = str(archive)
    return request


def drive(request, output, *, fail_at=None, implementation=worker):
    model = Model(fail_at)
    original_save = implementation.save
    writes = defaultdict(lambda: {"bytes": 0, "writes": 0, "write_ms": 0.0})

    def observed_save(path, payload):
        started = time.monotonic_ns()
        original_save(path, payload)
        elapsed_ms = (time.monotonic_ns() - started) / 1e6
        target = Path(path)
        category = ("progress" if target.name.endswith("progress.json") else
                    "checkpoint" if target.stem.startswith("region_") else "result")
        writes[category]["bytes"] += target.stat().st_size
        writes[category]["writes"] += 1
        writes[category]["write_ms"] += elapsed_ms

    modules = {"numpy": SimpleNamespace(float32=None),
               "opencc": SimpleNamespace(OpenCC=lambda _: SimpleNamespace(convert=lambda text: text))}
    started = time.monotonic_ns()
    with (patch.dict(sys.modules, modules), patch.object(implementation, "save", observed_save),
          patch.object(implementation, "read_pcm", return_value=Audio()),
          patch.object(implementation, "load_model", return_value=(model, "cpu", None)),
          contextlib.redirect_stdout(io.StringIO())):
        try:
            implementation.transcribe({**request, "output": str(output)})
        except RuntimeError as error:
            if fail_at is None or str(error) != "controlled failure before saving one region":
                raise
    return {"transcribe_calls": model.calls, "writes": dict(writes),
            "elapsed_ms": (time.monotonic_ns() - started) / 1e6}


def business_hash(path):
    body = json.loads(path.read_text(encoding="utf-8"))
    progress = body.pop("region_progress")
    assert len(body["segments"]) == len(progress)
    body["vad_regions"] = [{key: region[key] for key in ("id", "start", "end")}
                           for region in body["vad_regions"]]
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def control(root, count, samples):
    results = {}
    for name, archived in (("legacy", False), ("graph", True)):
        runs = []
        for index in range(samples):
            for size in ([count, count * 2] if index % 2 == 0 else [count * 2, count]):
                folder = root / f"{name}-{size}-{index}"
                request = setup(folder, size, archived)
                cold_out, warm_out = folder / "cold.json", folder / "warm.json"
                cold, warm = drive(request, cold_out), drive(request, warm_out)
                hashes = business_hash(cold_out), business_hash(warm_out)
                assert hashes[0] == hashes[1]
                assert cold["transcribe_calls"] == size and warm["transcribe_calls"] == 0
                measure = {"regions": size, "replicate": index, "cold": cold, "warm": warm,
                           "business_sha256": hashes[0]}
                with (folder / "measurement.json").open("x", encoding="utf-8") as evidence:
                    json.dump(measure, evidence, ensure_ascii=False, indent=2)
                runs.append(measure)
        folder = root / f"{name}-fault"
        request = setup(folder, count, archived)
        failed_at = count // 2
        partial = drive(request, folder / "partial.json", fail_at=failed_at)
        assert not (folder / "partial.json").exists()
        assert partial["writes"]["checkpoint"]["writes"] == failed_at - 1
        resumed = drive(request, folder / "resumed.json")
        assert resumed["transcribe_calls"] == count - failed_at + 1
        resumed_hash = business_hash(folder / "resumed.json")
        assert resumed_hash == next(run["business_sha256"] for run in runs if run["regions"] == count)
        medians = {
            size: {mode: median(run[mode]["writes"]["progress"]["bytes"] for run in runs if run["regions"] == size)
                   for mode in ("cold", "warm")}
            for size in (count, count * 2)
        }
        results[name] = {"runs": runs, "progress_bytes_median": medians,
                         "ratio_2n_over_n": {mode: medians[count * 2][mode] / medians[count][mode]
                                            for mode in ("cold", "warm")},
                         "fault": {"failed_at": failed_at, "partial": partial, "resumed": resumed,
                                   "business_sha256": resumed_hash}}
        print(f"{name}: {samples} complete N/2N pairs and one successful resume", flush=True)
    assert {run["business_sha256"] for run in results["legacy"]["runs"]} == {
        run["business_sha256"] for run in results["graph"]["runs"]
    }
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--regions", type=int, default=32)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if args.regions < 4 or args.samples < 1:
        parser.error("at least four regions and one sample are required")
    args.output.mkdir(parents=True, exist_ok=False)
    proof = control(args.output, args.regions, args.samples)
    record = {"scope": "controlled speech and actual filesystem writes",
              "worker_sha256": hashlib.sha256(Path(worker.__file__).read_bytes()).hexdigest(),
              "samples": args.samples, "regions": [args.regions, args.regions * 2], "results": proof}
    with (args.output / "baseline.json").open("x", encoding="utf-8") as output:
        json.dump(record, output, indent=2)
    print(json.dumps({path: data["ratio_2n_over_n"] for path, data in proof.items()}))


if __name__ == "__main__":
    main()
