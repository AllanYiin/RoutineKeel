"""Compare the frozen Stage 4A worker against incremental ASR progress."""

import argparse
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
from statistics import median
from zipfile import ZipFile

from stage4b_progress_baseline import business_hash, drive, setup, worker


def reference_worker(wheel, folder):
    folder.mkdir()
    with ZipFile(wheel) as package:
        for name in ("worker.py", "audio_preparation.py"):
            (folder / name).write_bytes(package.read("ai_flow01/" + name))
    source = folder / "worker.py"
    expected = json.loads(Path(worker.__file__).with_name("recovery_compat.json").read_text(encoding="utf-8"))
    fingerprint = hashlib.sha256(source.read_bytes()).hexdigest()
    if fingerprint != expected["resume"]["signature_worker"]:
        raise ValueError("reference wheel differs from the verified Stage 4A predecessor")
    spec = importlib.util.spec_from_file_location("stage4a_worker", source)
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    return reference


def timing(pairs, read, absolute_ms):
    before = [read(reference) for reference, _ in pairs]
    center = median(before)
    saved = median(a - read(candidate) for a, (_, candidate) in zip(before, pairs, strict=True))
    mad = median(abs(sample - center) for sample in before)
    threshold = max(absolute_ms, center * 0.05, mad * 2)
    return {"baseline_median_ms": center, "paired_saved_median_ms": saved, "threshold_ms": threshold,
            "reduction_verified": saved > threshold}


def compare(reference, root, count, samples):
    results = {}
    implementations = {"reference": reference, "candidate": worker}
    for mode, archive in (("legacy", False), ("graph", True)):
        results[mode] = {}
        for size in (count, count * 2):
            observations = []
            for repeat in range(samples):
                workspace = root / f"{mode}-{size}-{repeat}"
                workspace.mkdir()
                scopes = {key: setup(workspace / key, size, archive) for key in implementations}
                pairs = {}
                for index, phase in enumerate(("cold", "warm")):
                    order = ("reference", "candidate") if (index + repeat) % 2 == 0 else ("candidate", "reference")
                    values = {}
                    for key in order:
                        output = workspace / key / f"{phase}.json"
                        result = drive(scopes[key], output, implementation=implementations[key])
                        result["business_sha256"] = business_hash(output)
                        assert result["transcribe_calls"] == (size if phase == "cold" else 0)
                        values[key] = result
                    assert values["reference"]["business_sha256"] == values["candidate"]["business_sha256"]
                    pairs[phase] = values
                with (workspace / "pairs.json").open("x", encoding="utf-8") as handle:
                    json.dump(pairs, handle, indent=2)
                observations.append(pairs)
            summary = {}
            for phase in ("cold", "warm"):
                pairs = [(row[phase]["reference"], row[phase]["candidate"]) for row in observations]
                summary[phase] = {
                    "progress_write": timing(pairs, lambda entry: entry["writes"]["progress"]["write_ms"], 1),
                    "end_to_end": timing(pairs, lambda entry: entry["elapsed_ms"], 20),
                    "progress_bytes_median": {
                        key: median(row[phase][key]["writes"]["progress"]["bytes"] for row in observations)
                        for key in implementations
                    },
                }
            results[mode][size] = {"pairs": observations, "summary": summary}
            print(f"{mode}, {size} regions: {samples} equally scoped cold and warm pairs", flush=True)
        results[mode]["checkpoint_compatibility"] = checkpoint_compatibility(reference, root / mode, count, archive)
    return results


def checkpoint_compatibility(reference, folder, count, archive):
    request = setup(folder, count, archive)
    failed_at = count // 2
    before = drive(request, folder / "partial.json", fail_at=failed_at, implementation=reference)
    folder_checkpoint = Path(request["checkpoints"])
    original = {path.name: path.read_bytes() for path in folder_checkpoint.glob("region_*.json")}
    assert len(original) == failed_at - 1
    assert not (folder / "partial.json").exists()
    candidate_out, rollback_out = folder / "resumed.json", folder / "rollback.json"
    resumed = drive(request, candidate_out)
    assert resumed["transcribe_calls"] == count - len(original)
    assert all((folder_checkpoint / name).read_bytes() == body for name, body in original.items())
    rollback = drive(request, rollback_out, implementation=reference)
    assert rollback["transcribe_calls"] == 0 and business_hash(rollback_out) == business_hash(candidate_out)
    changed_checkpoints = folder / "changed-checkpoints"
    shutil.copytree(folder_checkpoint, changed_checkpoints)
    changed = drive({**request, "checkpoints": str(changed_checkpoints), "prompt": "different fixture"},
                    folder / "changed.json")
    assert changed["transcribe_calls"] == count
    return {"original_regions_preserved": len(original), "interrupted": before, "resume": resumed,
            "rollback": rollback, "changed_prompt": changed, "business_sha256": business_hash(candidate_out)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference_wheel", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--regions", type=int, default=16)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if args.regions < 4 or args.samples < 5:
        parser.error("at least four regions and five paired samples are required")
    args.output.mkdir(parents=True, exist_ok=False)
    reference = reference_worker(args.reference_wheel, args.output / "reference-worker")
    results = compare(reference, args.output, args.regions, args.samples)
    record = {"scope": "controlled speech and actual filesystem writes",
              "reference_sha256": hashlib.sha256(Path(reference.__file__).read_bytes()).hexdigest(),
              "candidate_sha256": hashlib.sha256(Path(worker.__file__).read_bytes()).hexdigest(),
              "samples": args.samples, "regions": [args.regions, 2 * args.regions], "results": results}
    with (args.output / "comparison.json").open("x", encoding="utf-8") as output:
        json.dump(record, output, indent=2)


if __name__ == "__main__":
    main()
