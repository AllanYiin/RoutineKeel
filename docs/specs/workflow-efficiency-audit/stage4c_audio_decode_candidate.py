"""Pair actual PyAV decoding against a previous subtitle wheel."""

import argparse
import hashlib
import io
import json
import statistics
import time
import wave
import zipimport
from importlib.util import module_from_spec
from pathlib import Path

from ai_flow01 import audio_preparation as candidate


def previous_decoder(wheel):
    importer = zipimport.zipimporter(str(wheel.resolve() / "ai_flow01"))
    spec = importer.find_spec("audio_preparation")
    decoder = module_from_spec(spec)
    importer.exec_module(decoder)
    return decoder


def track_fingerprint(blocks):
    result = hashlib.sha256()
    frames = 0
    for pcm, _ in blocks:
        result.update(pcm.T.tobytes())
        frames += pcm.shape[1]
    return {"sha256": result.hexdigest(), "frames": frames}


def _read_tracks(decode):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stereo = decode(out)
    buffer.seek(0)
    with wave.open(buffer, "rb") as reference:
        frames = reference.getnframes()
        pcm = reference.readframes(frames)
    return {"reference_pcm": {"sha256": hashlib.sha256(pcm).hexdigest(), "frames": frames},
            "separator_pcm": stereo}


def independent(source, decoder):
    def decode(reference):
        for pcm, _ in decoder.pcm_blocks(source, 16000, "mono", 300):
            reference.writeframesraw(pcm.tobytes())
        return track_fingerprint(decoder.pcm_blocks(source, 44100, "stereo", 300))

    return _read_tracks(decode)


def paired(source):
    return _read_tracks(lambda reference: track_fingerprint(candidate._reference_and_stereo(source, reference, 300)))


def measured(operation):
    cpu, wall = time.process_time_ns(), time.monotonic_ns()
    result = operation()
    return result, {"cpu_ms": (time.process_time_ns() - cpu) / 1_000_000,
                    "elapsed_ms": (time.monotonic_ns() - wall) / 1_000_000}


def compare(source, baseline):
    paths = {"independent": lambda: independent(source, baseline), "shared": lambda: paired(source)}
    expected = paths["independent"]()
    assert paths["shared"]() == expected
    pairs = []
    for round_index in range(5):
        pair = {}
        for path in paths if round_index % 2 == 0 else reversed(paths):
            result, measurement = measured(paths[path])
            assert result == expected
            pair[path] = measurement
        pairs.append(pair)
    deltas = {key: statistics.median(pair["independent"][key] - pair["shared"][key] for pair in pairs)
              for key in ("cpu_ms", "elapsed_ms")}
    return {"decoder": candidate.audio_decoder(), "before_source_decodes": 2, "after_source_decodes": 1,
            "tracks": expected, "pairs": pairs, "median_reduction_ms": deltas}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("previous_wheel", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = compare(args.source, previous_decoder(args.previous_wheel))
    result["source_sha256"] = hashlib.sha256(args.source.read_bytes()).hexdigest()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
    print(json.dumps({key: result[key] for key in ("tracks", "median_reduction_ms")}))


if __name__ == "__main__":
    main()
