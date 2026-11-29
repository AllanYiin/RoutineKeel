import io
import wave
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest
from ai_flow01 import audio_preparation as prep
from ai_flow01 import worker
from ai_flow01.contracts import Options


def _stereo_source(path, rate, *, gapped=False):
    import av

    rng = np.random.default_rng(4)
    block = rng.integers(-11000, 11000, (2, 4096), dtype=np.int16)
    with av.open(str(path), mode="w") as container:
        stream = container.add_stream("pcm_s16le", rate=rate)
        stream.layout = "stereo"
        for index, offset in enumerate((0, rate // 3 if gapped else 4096)):
            frame = av.AudioFrame.from_ndarray(np.roll(block, 47 * index, axis=1), format="s16p", layout="stereo")
            frame.sample_rate = rate
            frame.time_base = Fraction(1, rate)
            frame.pts = offset
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


@pytest.mark.parametrize(("rate", "gapped"), [(16000, False), (44100, False), (48000, True)])
def test_shared_source_decode_matches_both_independent_sample_tracks(tmp_path, monkeypatch, rate, gapped):
    import av

    path = tmp_path / "tracks.mka"
    _stereo_source(path, rate, gapped=gapped)
    mono = np.concatenate([pcm for pcm, _ in prep.pcm_blocks(path, 16000, "mono", 10)], axis=1)
    stereo = np.concatenate([pcm for pcm, _ in prep.pcm_blocks(path, 44100, "stereo", 10)], axis=1)
    native_open = av.open
    opens = []

    def observe(filename, *args, **kwargs):
        opens.append(filename)
        return native_open(filename, *args, **kwargs)

    monkeypatch.setattr(av, "open", observe)
    raw = tmp_path / "reference.wav"
    with wave.open(str(raw), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        prepared = np.concatenate([pcm for pcm, _ in prep._reference_and_stereo(path, out, 10)], axis=1)
    assert len(opens) == 1
    assert np.array_equal(prepared, stereo)
    assert np.array_equal(worker.read_pcm(raw), mono[0])
    assert not np.array_equal(prepared[0], prepared[1])
    if gapped:
        assert np.count_nonzero(mono[0][2000:4000]) == 0


def test_shared_prepare_preserves_existing_outputs_on_failure_and_retries_once(tmp_path, monkeypatch):
    source = tmp_path / "tracks.mka"
    _stereo_source(source, 48000, gapped=True)
    baseline_ref, baseline_vocal = tmp_path / "baseline-original.wav", tmp_path / "baseline-vocals.wav"
    original, vocals = tmp_path / "original.wav", tmp_path / "vocals.wav"
    req = {"input": str(source), "max_audio_seconds": 10, "weights": "fixture"}
    monkeypatch.setattr(prep, "load_separator", lambda _weights: None)
    monkeypatch.setattr(prep, "separate_window", lambda pcm, _model, _mode: pcm[0].astype(np.float32) * np.float32(1 / 32768))
    worker.extract({**req, "output": str(baseline_ref)})
    baseline = prep.prepare_audio({**req, "original": str(baseline_ref), "output": str(baseline_vocal)})
    original.write_bytes(baseline_ref.read_bytes())
    vocals.write_bytes(baseline_vocal.read_bytes())
    fused = {**req, "reference_output": str(original), "output": str(vocals), "audio_decoder": prep.audio_decoder()}

    def fail_normalization(*args):
        raise OSError("injected normalization failure")

    with monkeypatch.context() as fault:
        fault.setattr(prep, "normalized_wave", fail_normalization)
        with pytest.raises(OSError, match="injected"):
            prep.prepare_audio(fused)
    assert original.read_bytes() == baseline_ref.read_bytes()
    assert vocals.read_bytes() == baseline_vocal.read_bytes()
    assert not list(tmp_path.glob("*.part"))

    candidate = prep.prepare_audio(fused)
    assert original.read_bytes() == baseline_ref.read_bytes()
    assert vocals.read_bytes() == baseline_vocal.read_bytes()
    assert candidate["normalization"] == baseline["normalization"]
    assert candidate["media_work"] == baseline["media_work"] and candidate["media_work"]["source_decodes"] == 1


@pytest.mark.parametrize("shared", [True, False])
def test_subtitle_extract_uses_shared_worker_only_with_matching_decoders(tmp_path, monkeypatch, shared):
    from ai_flow01 import subtitles

    source = tmp_path / "tracks.mka"
    _stereo_source(source, 48000, gapped=True)
    monkeypatch.setattr(prep, "load_separator", lambda _weights: None)
    monkeypatch.setattr(prep, "separate_window", lambda pcm, _model, _mode: pcm[0].astype(np.float32) * np.float32(1 / 32768))
    monkeypatch.setattr(subtitles, "resource_path", lambda *_args: tmp_path)
    recorded, calls = [], []
    monkeypatch.setattr(subtitles, "record_operation", lambda _runtime, kind, metrics: recorded.append((kind, metrics)))

    def run(_profile, request, **_unused):
        calls.append(request["action"])
        return (worker.extract if request["action"] == "extract" else prep.prepare_audio)(request)

    decoder = prep.audio_decoder()
    prepared = {"audio_decoder": decoder,
                "separator": {"audio_decoder": decoder if shared else {**decoder, "pyav": "older"}}}
    ctx = SimpleNamespace(runtime=SimpleNamespace(worker=run), source=source, logdir=tmp_path, prepared=prepared,
                          workflow=SimpleNamespace(profile="asr-cpu", options=Options()))
    artifact = subtitles.extract(ctx, None, {}, tmp_path / "result.json")
    reference, analysis, _ = subtitles.extracted_tracks(artifact)
    assert len(worker.read_pcm(reference)) == len(worker.read_pcm(analysis))
    assert calls == (["prepare_audio"] if shared else ["extract", "prepare_audio"])
    (kind, work), = recorded
    assert kind == "media_decode" and work["source_decodes"] == len(calls)
    assert work["reference_samples"] == work["analysis_samples"] == len(worker.read_pcm(reference))


def test_separator_profiles_actual_inference_mode_and_padding(monkeypatch):
    torch = pytest.importorskip("torch")

    class Separator(torch.nn.Module):
        sources = ("vocals",)

        def forward(self, tensor):
            return tensor[:, None, :, :]

    monkeypatch.setattr(prep, "WINDOW", 16)
    monkeypatch.setattr(prep, "standard_denoise", lambda audio: audio)
    pcm = np.ones((2, 10), dtype=np.int16)
    model = Separator().eval()
    facts = {"windows": 0, "inference_ms": 0.0, "gradients_enabled": False,
             "training_mode": False, "padding_units": 0, "unpadded_units": 0}
    observed = prep.separate_window(pcm, model, observations=facts)
    assert np.array_equal(observed, prep.separate_window(pcm, model))
    assert facts["windows"] == 1 and facts["padding_units"] == 6 and facts["unpadded_units"] == 10
    assert facts["gradients_enabled"] is False and facts["training_mode"] is False


def test_readability_padding_stays_out_of_skipped_silence():
    from ai_flow01.portable_core import ease_short_cues
    gaps = [{"start": 0, "end": 4.0}, {"start": 5.0, "end": 9.0}]
    cues = [{"start": 4.9, "end": 5.0, "text": "a few words"}]
    result = ease_short_cues(cues, {"min_cue_seconds": .5, "max_cps": 15}, 9.0, gaps)
    assert 4.0 <= result[0]["start"] < 4.9
    assert result[0]["end"] == 5.0


def test_unconditional_silence_skip_uses_original_sample_coordinates():
    rate, pad = 16000, 4000
    speech = [{"start": 4*rate, "end": 5*rate}, {"start": 8*rate, "end": 9*rate},
              {"start": 12*rate+1, "end": 13*rate}]
    regions, skipped = worker.pad_speech_regions(speech, 17*rate, pad, 3*rate)
    assert [(r['start_sample'], r['end_sample']) for r in skipped] == [
        (0, 4*rate), (9*rate, 12*rate+1), (13*rate, 17*rate)]
    assert regions == [{"start": 4*rate, "end": 5*rate+pad}, {"start": 8*rate-pad, "end": 9*rate},
                       {"start": 12*rate+1, "end": 13*rate}]
    assert worker.pad_speech_regions([], 4*rate, pad, 3*rate)[1][0]["end"] == 4
    assert worker.pad_speech_regions([], 3*rate, pad, 3*rate) == ([], [])
    for gap in skipped:
        assert all(r["end"] <= gap["start_sample"] or r["start"] >= gap["end_sample"] for r in regions)


def test_defaults_reach_silero_and_extracted_region_audio(tmp_path, monkeypatch):
    import faster_whisper.vad as vad_module
    calls = []
    def silero(samples, options):
        calls.append(options)
        return [{"start": 64000, "end": 80000}]
    monkeypatch.setattr(vad_module, "get_speech_timestamps", silero)
    source = tmp_path / "vocals.wav"
    signal = np.arange(144000, dtype=np.int16)
    with wave.open(str(source), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(signal.tobytes())
    target = tmp_path / "regions.json"
    opts = Options().model_dump()
    measured = worker.vad({"input": str(source), "output": str(target), **opts})
    assert (calls[0].threshold, calls[0].min_speech_duration_ms, calls[0].min_silence_duration_ms) == (.3,250,2200)
    import json
    plan = json.loads(target.read_text(encoding="utf-8"))
    assert plan["parameters"]["skip_silence_seconds"] == 3
    assert [r["start"] for r in plan["skipped_silence"]] == [0,5]
    assert np.array_equal(worker.read_pcm(tmp_path / plan["regions"][0]["audio_file"]), signal[64000:80000])
    assert measured["media_selection"] == {"sample_rate": 16000, "source_samples": 144000,
                                          "regions": 1, "selected_samples": 16000, "skipped_silence_samples": 128000}


@pytest.mark.parametrize("length", [1, 37, 40, 41, 75, 76, 77, 150])
def test_chunk_crossfade_preserves_sample_positions(monkeypatch, length):
    monkeypatch.setattr(prep, "WINDOW", 40)
    monkeypatch.setattr(prep, "OVERLAP", 4)
    monkeypatch.setattr(prep, "separate_window", lambda pcm, _, mode="standard": pcm[0].astype(np.float32))
    signal = np.tile(np.arange(length, dtype=np.int16), (2,1))
    chunks = ((signal[:, i:i+7], None) for i in range(0, length, 7))
    assert np.allclose(np.concatenate(list(prep.vocal_blocks(chunks, None))), signal[0])


@pytest.mark.parametrize("silent", [False, True])
def test_normalization_preserves_silence_channel_duration_and_target(tmp_path, silent):
    x = np.zeros(32000, dtype="<f4")
    if not silent:
        x[8000:24000] = .02
    dest = tmp_path / "out.wav"
    levels = prep.normalized_wave(io.BytesIO(x.tobytes()), dest, len(x))
    out = worker.read_pcm(dest) / 32768
    assert len(out) == len(x) and np.all(out[x == 0] == 0)
    assert levels["output_peak"] <= 10 ** (-1 / 20)
    if not silent:
        assert np.allclose(out[x != 0], 0.1, atol=1/32768)


def test_denoise_uses_requested_parameters_and_preserves_short_audio(monkeypatch):
    torch = pytest.importorskip("torch")
    nr = pytest.importorskip("noisereduce")
    calls = []

    def reduce_noise(**kwargs):
        calls.append(kwargs)
        return kwargs["y"].copy()

    monkeypatch.setattr(nr, "reduce_noise", reduce_noise)
    audio = torch.full((2, 37), 0.01)
    actual = prep.denoise(audio)
    assert torch.equal(actual, audio)
    assert calls[0]["y"].shape == (2, 1024)
    assert {k: v for k, v in calls[0].items() if k != "y"} == {
        "sr": 44100, "stationary": False, "prop_decrease": 0.75,
        "n_fft": 1024, "win_length": 1024, "hop_length": 256, "use_torch": False,
    }


@pytest.mark.parametrize("length", [1, 37, 2048, 16000])
def test_real_nonstationary_denoise_preserves_finite_sample_timeline(length):
    torch = pytest.importorskip("torch")
    pytest.importorskip("noisereduce")
    x = np.random.default_rng(7).normal(0, 0.01, (2, length)).astype(np.float32)
    output = prep.denoise(torch.from_numpy(x))
    assert output.shape == (2, length)
    assert torch.isfinite(output).all()


def test_denoise_error_does_not_silently_use_unprocessed_audio(monkeypatch):
    torch = pytest.importorskip("torch")
    nr = pytest.importorskip("noisereduce")

    def fail(**kwargs):
        raise RuntimeError("denoiser failed")

    monkeypatch.setattr(nr, "reduce_noise", fail)
    with pytest.raises(RuntimeError, match="denoiser failed"):
        prep.denoise(torch.ones((2, 1024)))


def test_nonstationary_denoise_keeps_an_impulse_at_its_sample_position():
    torch = pytest.importorskip("torch")
    pytest.importorskip("noisereduce")
    audio = np.zeros((2, 44100), dtype=np.float32)
    audio[:, 22050] = 0.5
    output = prep.denoise(torch.from_numpy(audio)).numpy()
    assert np.all(np.argmax(np.abs(output), axis=1) == 22050)


def test_preemphasis_keeps_filter_state_across_arbitrary_pcm_blocks():
    audio = np.random.default_rng(3).normal(0, 0.02, 33001).astype(np.float32)
    whole, expected_last = prep.preemphasize(audio)
    result, previous = [], 0.0
    for block in np.array_split(audio, 73):
        output, previous = prep.preemphasize(block, previous)
        result.append(output)
    assert np.allclose(np.concatenate(result), whole, rtol=0, atol=1e-8)
    assert previous == expected_last == float(audio[-1])
    silent, _ = prep.preemphasize(np.zeros(16000, dtype=np.float32))
    assert np.count_nonzero(silent) == 0


def test_preemphasis_boosts_high_frequency_relative_to_low_frequency():
    t = np.arange(16000, dtype=np.float32) / 16000
    gain = []
    for hz in (200, 4000):
        x = 0.01 * np.sin(2 * np.pi * hz * t)
        y, _ = prep.preemphasize(x)
        gain.append(float(np.sqrt(np.mean(y[100:] ** 2) / np.mean(x[100:] ** 2))))
    assert gain[1] > 10 * gain[0]


def test_enhanced_pcm_stays_below_peak_ceiling_and_preserves_duration(tmp_path):
    audio = np.tile(np.array([-0.9, 0.9], dtype=np.float32), 16000)
    emphasized, _ = prep.preemphasize(audio)
    assert np.max(np.abs(emphasized)) > 1
    target = tmp_path / "enhanced.wav"
    levels = prep.normalized_wave(io.BytesIO(emphasized.astype("<f4").tobytes()), target, len(audio))
    output = worker.read_pcm(target) / 32768
    assert len(output) == len(audio)
    assert np.max(np.abs(output)) <= 10 ** (-1 / 20) + 1 / 32768
    assert levels["input_peak_dbfs"] > 0


def test_changed_preprocessing_has_its_own_cache_settings():
    from ai_flow01.adapter import step_settings
    from ai_flow01.contracts import subtitle_workflow

    settings = step_settings(subtitle_workflow(), "media.extract", {})
    assert settings["preprocessing"]["mode"] == "standard"
    workflow = subtitle_workflow()
    workflow.options.audio_preprocessing = "reference"
    reference = step_settings(workflow, "media.extract", {})
    assert reference["preprocessing"]["revision"] == 2
    assert reference["preprocessing"]["noise_reduction"]["prop_decrease"] == 0.75
    assert reference["preprocessing"]["enhancement"]["pre_emphasis_coefficient"] == 0.97
    assert reference != settings
    updated = step_settings(subtitle_workflow(), "media.extract", {"separator": {"versions": {"noisereduce": "new-test-version"}}})
    assert updated != settings
    assert updated["separator_backend"]["versions"]["noisereduce"] == "new-test-version"


def test_reference_mode_requires_an_explicit_valid_option():
    assert Options().audio_preprocessing == "standard"
    assert Options(audio_preprocessing="reference").audio_preprocessing == "reference"
    with pytest.raises(ValueError):
        Options(audio_preprocessing="unknown")
