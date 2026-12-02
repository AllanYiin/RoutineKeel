"""Standalone isolated ASR worker; no dependency on the runtime package.

Invoked by an explicit Python executable with one JSON request path.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import time
import wave
import zipfile
from io import BytesIO
from pathlib import Path


def sibling_module(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __package__:
    from . import asr_state, audio_preparation
else:
    asr_state = sibling_module("asr_state")
    audio_preparation = sibling_module("audio_preparation")


def save(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_name(p.name + ".part")
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temp.replace(p)


def configure_cuda_libraries():
    """Re-exec before native imports so Linux's loader sees bundled CUDA libs."""
    if os.environ.get("FLOW_BASE_CUDA_LIBS_READY"):
        return
    import site
    paths = []
    for root in site.getsitepackages():
        for part in ("cublas", "cudnn"):
            p = Path(root) / "nvidia" / part / "lib"
            if p.is_dir():
                paths.append(str(p))
    if paths and sys.platform.startswith("linux"):
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = os.pathsep.join(paths + ([env["LD_LIBRARY_PATH"]] if env.get("LD_LIBRARY_PATH") else []))
        env["FLOW_BASE_CUDA_LIBS_READY"] = "1"
        os.execve(sys.executable, [sys.executable, *sys.argv], env)


def extract(req):
    dest = Path(req["output"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(dest.name + ".part")
    written, last_progress = 0, 0.0
    try:
        with wave.open(str(temp), "wb") as out:
            out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            for pcm, total in audio_preparation.pcm_blocks(req["input"], 16000, "mono", req["max_audio_seconds"]):
                out.writeframesraw(pcm.tobytes())
                written += pcm.shape[1]
                now = time.monotonic()
                if total and written / 16000 <= total and now - last_progress >= 1:
                    print(json.dumps({"event": "progress", "completed": written / 16000, "total": total,
                                      "unit": "秒音訊", "label": "抽取原音"}), flush=True)
                    last_progress = now
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)
    return {"audio": str(dest), "duration": written / 16000, "sample_rate": 16000,
            "media_work": {"source_decodes": 1}}


def probe(req):
    import av
    with av.open(req["input"]) as container:
        if not container.streams.audio:
            raise ValueError("NO_AUDIO_STREAM: input contains no audio")
        stream = container.streams.audio[0]
        duration = float(container.duration) / 1000000 if container.duration else None
        if duration is None and stream.duration is not None:
            duration = float(stream.duration * stream.time_base)
        return {"duration": duration, "audio_streams": len(container.streams.audio)}


def dependencies(req):
    """Fail before downloading GBs of model data; also exercises Windows native imports."""
    configure_cuda_libraries()
    import importlib
    import importlib.metadata
    for name in ('pkg_resources', 'ctranslate2', 'faster_whisper', 'onnxruntime', 'av', 'opencc'):
        importlib.import_module(name)
    return {'ok': True, 'python_executable': sys.executable,
            'versions': {name: importlib.metadata.version(name) for name in
                         ('setuptools', 'ctranslate2', 'faster-whisper', 'onnxruntime', 'av')}}


def load_model(req):
    configure_cuda_libraries()
    import ctranslate2
    from faster_whisper import WhisperModel
    requested = req.get("device", "cpu")
    fallback = None
    candidate = requested
    if requested == "auto":
        try:
            candidate = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception as e:
            if not req.get("allow_cpu_fallback", False):
                raise
            candidate, fallback = "cpu", type(e).__name__
        if candidate == 'cpu' and not req.get('allow_cpu_fallback', False):
            raise RuntimeError('CUDA_UNAVAILABLE: no usable CUDA device; explicitly select CPU or allow_cpu_fallback')
    try:
        model = WhisperModel(req["model_path"], device=candidate,
                             compute_type="float16" if candidate == "cuda" else "int8", local_files_only=True)
    except Exception as e:
        if candidate != "cuda" or not req.get("allow_cpu_fallback", False):
            raise
        fallback = type(e).__name__
        candidate = "cpu"
        model = WhisperModel(req["model_path"], device="cpu", compute_type="int8", local_files_only=True)
    return model, candidate, fallback


def verify(req):
    import importlib.metadata

    import numpy as np
    model, device, fallback = load_model(req)
    # Execute encoder/decoder, not just a device enumeration or model import.
    segments, _ = model.transcribe(np.zeros(16000, dtype=np.float32), language="en", beam_size=1, vad_filter=False)
    list(segments)
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    get_speech_timestamps(np.zeros(16000, dtype=np.float32), VadOptions())
    return {"ok": True, "device": device, "fallback": fallback, "python": sys.version.split()[0],
            "engine": "faster-whisper", "model": req.get('model'), "model_revision": req.get('model_revision'),
            "compute_type": 'float16' if device == 'cuda' else 'int8',
            "versions": {name: importlib.metadata.version(name) for name in ["faster-whisper", "ctranslate2", "av", "onnxruntime"]},
            "audio_decoder": audio_preparation.audio_decoder(),
            "execution_device": {"observed": device, "executed": 1, "cached": 0},
            "execution_profiling": _asr_profiling(req, model)}


def _asr_profiling(req, model):
    engine = sys.modules.get("ctranslate2")
    precision = getattr(getattr(model, "model", None), "compute_type", None)
    selected = req.get("device")
    inference = {"inference_only": True, "observed_precision": precision, "precision_verified": bool(precision)}
    if selected in {"cpu", "cuda"}:
        inference["requested_precision"] = "float16" if selected == "cuda" else "int8"
    if req.get("word_timestamps_required") is True:
        inference.update(requested_outputs=1, required_outputs=1, output_contract_checked=True)
    return {"device": {"engine": "ctranslate2", "engine_version": getattr(engine, "__version__", None)},
            "inference": inference}


def merge_speech_regions(regions, sample_rate=16000, max_gap_seconds=1.0, max_seconds=30.0):
    """Keep short natural pauses, but never concatenate distant speech on one timeline."""
    merged = []
    for region in regions:
        start, end = int(region['start']), int(region['end'])
        if end <= start:
            continue
        if merged and start - merged[-1]['end'] <= max_gap_seconds * sample_rate and end - merged[-1]['start'] <= max_seconds * sample_rate:
            merged[-1]['end'] = max(merged[-1]['end'], end)
        else:
            merged.append({'start': start, 'end': end})
    return merged


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as source:
        while block := source.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def value_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def read_pcm(source):
    import numpy as np
    with wave.open(str(source) if isinstance(source, Path) else source, 'rb') as wav:
        if wav.getframerate() != 16000 or wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError('ASR requires 16kHz mono PCM16')
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)


def pad_speech_regions(detected, length, pad, skip_samples):
    """Add context on short gaps only; record and fully exclude longer gaps."""
    regions = [dict(r) for r in detected]
    skipped = []
    for index in range(len(regions) + 1):
        left = detected[index - 1]["end"] if index else 0
        right = detected[index]["start"] if index < len(regions) else length
        gap = right - left
        if gap > skip_samples:
            skipped.append({"start_sample": left, "end_sample": right,
                            "start": left / 16000, "end": right / 16000})
            continue
        context = min(pad, gap // 2 if 0 < index < len(regions) else gap)
        if index:
            regions[index - 1]["end"] += context
        if index < len(regions):
            regions[index]["start"] -= context
    return regions, skipped


def vad(req):
    import numpy as np
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    pcm = read_pcm(req['input'])
    audio = pcm.astype(np.float32) / 32768.0
    threshold = req.get('vad_threshold', 0.3)
    minimum = req.get('vad_min_speech_ms', 250)
    split_ms = req.get('vad_min_silence_ms', 2200)
    skip = req.get('vad_skip_silence_seconds', 3.0)
    maximum = req.get('vad_max_speech_seconds', 28)
    pad_ms = min(req.get('vad_speech_pad_ms', 250), maximum * 1000 / 4)
    detected = get_speech_timestamps(audio, VadOptions(
        threshold=threshold, min_speech_duration_ms=minimum,
        min_silence_duration_ms=min(split_ms, math.ceil(skip * 1000)),
        speech_pad_ms=0, max_speech_duration_s=maximum - 2 * pad_ms / 1000))
    regions, skipped = pad_speech_regions(detected, len(pcm), round(pad_ms * 16), round(skip * 16000))
    target = Path(req['output'])
    folder = target.parent / 'audio'
    folder.mkdir(parents=True, exist_ok=True)
    entries = []
    for index, region in enumerate(regions):
        name = f'region_{index:05d}.wav'
        path = folder / name
        temp = path.with_suffix('.part')
        with wave.open(str(temp), 'wb') as out:
            out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)
            out.writeframes(pcm[region['start']:region['end']].tobytes())
        temp.replace(path)
        entries.append({'id': index, 'start_sample': region['start'], 'end_sample': region['end'],
                        'start': region['start'] / 16000, 'end': region['end'] / 16000,
                        'audio_file': 'audio/' + name, 'sha256': file_hash(path)})
    save(target, {'schema_version': 2, 'duration': len(pcm) / 16000, 'sample_rate': 16000,
                  'analysis_audio_sha256': file_hash(req['input']), 'regions': entries, 'skipped_silence': skipped,
                  'parameters': {'threshold': threshold, 'min_speech_duration_ms': minimum,
                                 'min_silence_duration_ms': split_ms, 'skip_silence_seconds': skip,
                                 'speech_pad_ms': pad_ms, 'max_speech_duration_s': maximum}})
    return {'regions': len(entries), 'duration': len(pcm) / 16000,
            'media_selection': {'sample_rate': 16000, 'source_samples': len(pcm), 'regions': len(entries),
                                'selected_samples': sum(r['end_sample'] - r['start_sample'] for r in entries),
                                'skipped_silence_samples': sum(r['end_sample'] - r['start_sample'] for r in skipped)}}


def _region_audio(manifest_path, region, archive):
    if archive is not None:
        with archive.open(region['archive_member']) as source:
            data = source.read(region['size'] + 1)
        if len(data) != region['size']:
            raise ValueError('VAD_AUDIO_INTEGRITY: unexpected speech clip size')
        return BytesIO(data), {**region, 'sha256': hashlib.sha256(data).hexdigest()}
    path = (manifest_path.parent / region['audio_file']).resolve()
    if not path.is_relative_to(manifest_path.parent.resolve()) or file_hash(path) != region['sha256']:
        raise ValueError('VAD_AUDIO_INTEGRITY: speech region is missing or changed')
    return path, region


def transcribe(req):
    from filelock import FileLock

    target = Path(req["output"])
    checkpoints = Path(req["checkpoints"]) if "checkpoints" in req else target.parent / "region_checkpoints"
    checkpoints.mkdir(parents=True, exist_ok=True)
    measurements = {"progress_bytes": 0, "progress_writes": 0, "progress_ms": 0.0}
    collect = req.get("collect_performance") is True
    write_progress = asr_state.observe_progress(save, measurements) if collect else save
    with FileLock(checkpoints / ".transcribe.lock"):
        if "speech_archive" in req:
            with zipfile.ZipFile(req["speech_archive"]) as archive:
                result = _transcribe_regions(req, archive, checkpoints, write_progress=write_progress)
        else:
            with asr_state.legacy_progress(write_progress, target.with_suffix(".progress.json")) as publish:
                result = _transcribe_regions(req, None, checkpoints, publish)
    if collect:
        performance = result["execution_performance"]
        performance["phases_ms"]["progress"] = measurements.pop("progress_ms")
        performance.update(measurements)
    return result


def _since(started):
    return (time.monotonic_ns() - started) / 1_000_000


def _transcribe_regions(req, archive, checkpoints, publish=None, *, write_progress=save):
    import numpy as np
    from opencc import OpenCC
    manifest_path = Path(req['vad_path'])
    plan = json.loads(manifest_path.read_text(encoding='utf-8'))
    target = Path(req['output'])
    regions = plan['regions']
    total = len(regions)
    progress_record = {'completed': 0, 'total': total, 'cached': 0, 'executed': 0,
                       'next_region_id': regions[0]['id'] if regions else None}
    persistent_progress = checkpoints / 'progress.json'
    if archive is not None:
        write_progress(persistent_progress, progress_record)
    convert = OpenCC('s2twp').convert if req.get('traditional_chinese', True) else lambda text: text
    settings = {k: req.get(k) for k in ('model', 'model_revision', 'device', 'language', 'beam_size', 'prompt', 'traditional_chinese')}
    if archive is not None or req.get('allow_cpu_fallback') is True:
        settings['allow_cpu_fallback'] = req.get('allow_cpu_fallback')
    worker_hashes = asr_state.checkpoint_workers(Path(__file__))
    model = None
    observed_device = None
    observed_fallback = None
    cache_evidence = hashlib.sha256()
    executed_regions = 0
    collect = req.get("collect_performance") is True
    phases = {"preparation": 0.0, "load": 0.0, "inference": 0.0}
    longest_shard = 0.0
    item_samples = []
    processed_samples = useful_samples = 0
    previous_start = previous_end = -1
    ordered_regions = True
    device, fallback = req.get('device', 'cpu'), None
    rows, original_text, metrics, progress = [], {}, {}, []
    detected_language = req.get('language')
    if regions:
        print(json.dumps({'event':'progress','completed':0,'total':total,'unit':'區段','label':'語音辨識'}),flush=True)
    for index, region in enumerate(regions, 1):
        open_started = time.monotonic_ns() if collect else None
        source, evidence = _region_audio(manifest_path, region, archive)
        open_ms = _since(open_started) if collect else 0
        identity = {'schema': 1, 'region': evidence, 'settings': settings, 'worker': worker_hashes[0]}
        signature = value_hash(identity)
        checkpoint = checkpoints / f"region_{region['id']:05d}.json"
        result = None
        try:
            prior = json.loads(checkpoint.read_text(encoding='utf-8'))
            stored_signature, stored_result = prior['signature'], prior['result']
            compatible = stored_signature == signature or any(
                stored_signature == value_hash({**identity, 'worker': alternative}) for alternative in worker_hashes[1:]
            )
            if (compatible and isinstance(stored_result, dict)
                    and isinstance(stored_result.get('segments'), list)
                    and {'language', 'device', 'fallback'} <= stored_result.keys()
                    and prior['sha256'] == value_hash(stored_result)):
                result = stored_result
                cache_evidence.update((stored_signature + prior['sha256']).encode("ascii"))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        status = 'cached' if result is not None else 'executed'
        if result is None:
            if model is None:
                load_started = time.monotonic_ns() if collect else None
                model, observed_device, observed_fallback = load_model(req)
                if collect:
                    phases["load"] += _since(load_started)
            decode_started = time.monotonic_ns() if collect else None
            audio = read_pcm(source).astype(np.float32) / 32768.0
            prepare_ms = open_ms + _since(decode_started) if collect else 0
            infer_started = time.monotonic_ns() if collect else None
            segments, info = model.transcribe(audio, language=req.get('language'), beam_size=req.get('beam_size', 5),
                                             vad_filter=False, word_timestamps=True, condition_on_previous_text=False,
                                             initial_prompt=req.get('prompt') or None)
            items = []
            for segment in segments:
                offset = region['start']
                start = max(0.0, segment.start)
                end = min(region['end'] - offset, segment.end)
                if end <= start or not segment.text.strip():
                    continue
                items.append({'start': round(start + offset, 6), 'end': round(end + offset, 6),
                              'text': convert(segment.text.strip()), 'recognizer_text': segment.text.strip(),
                              'words': [{'start': round(w.start + offset, 6), 'end': round(w.end + offset, 6), 'word': convert(w.word)}
                                        for w in (segment.words or []) if w.end >= w.start],
                              'metrics': {name: getattr(segment, name, None) for name in ('avg_logprob', 'no_speech_prob', 'compression_ratio')}})
            if collect:
                infer_ms = _since(infer_started)
                phases["preparation"] += prepare_ms
                phases["inference"] += infer_ms
                longest_shard = max(longest_shard, prepare_ms + infer_ms)
                size = len(audio)
                processed_samples += size
                start_sample = round(region['start'] * 16000)
                end_sample = start_sample + size
                ordered_regions = ordered_regions and start_sample >= previous_start
                useful_samples += max(0, end_sample - max(previous_end, start_sample))
                previous_start, previous_end = start_sample, max(previous_end, end_sample)
                if len(item_samples) < 64:
                    item_samples.append({"size": size, "prepare_ms": prepare_ms, "inference_ms": infer_ms})
            result = {'segments': items, 'language': info.language, 'device': observed_device,
                      'fallback': observed_fallback}
            save(checkpoint, {'signature': signature, 'sha256': value_hash(result), 'result': result})
            executed_regions += 1
        detected_language = detected_language or result['language']
        device, fallback = result['device'], result['fallback']
        for segment in result['segments']:
            sid = len(rows)
            original_text[str(sid)] = segment['recognizer_text']
            metrics[str(sid)] = {**segment['metrics'], 'region_id': region['id']}
            rows.append({'id': sid, **{k: segment[k] for k in ('start', 'end', 'text', 'words')}})
        progress.append({'region_id': region['id'], 'status': status})
        if archive is not None:
            progress_record[status] += 1
            progress_record.update(completed=index, next_region_id=regions[index]['id'] if index < total else None)
            write_progress(persistent_progress, progress_record)
        else:
            publish(progress, total)
        print(json.dumps({'event':'progress','completed':index,'total':total,
                          'unit':'區段','label':'語音辨識','region_status':status}),flush=True)
    if executed_regions:
        device, fallback = observed_device, observed_fallback
    data = {'segments': rows, 'recognizer_text': original_text, 'recognition_metrics': metrics,
            'language': detected_language, 'duration': plan['duration'],
            'duration_after_vad': sum(r['end'] - r['start'] for r in plan['regions']),
            'vad_regions': plan['regions'], 'region_progress': progress, 'device': device, 'fallback': fallback,
            'engine': 'faster-whisper', 'model': req.get('model'), 'model_revision': req.get('model_revision')}
    if 'preprocessing' in plan:
        data.update(preprocessing=plan['preprocessing'], skipped_silence=plan['skipped_silence'],
                    vad_parameters=plan['parameters'], analysis_audio_sha256=plan['analysis_audio_sha256'])
    save(target, data)
    response = {'segments': len(rows), 'device': device, 'regions': len(progress),
            'execution_device': {'observed': observed_device, 'executed': executed_regions,
                                 'cached': total - executed_regions,
                                 'backend': 'ctranslate2',
                                 'precision': ('float16' if observed_device == 'cuda' else 'int8')
                                 if executed_regions else None,
                                 'fallback_reason': observed_fallback,
                                 'cache_evidence': cache_evidence.hexdigest() if total > executed_regions else None}}
    if collect:
        response["execution_performance"] = {
            "schema_version": 1, "unit": "audio_samples", "timing_basis": "blocking_completion",
            "completed_items": executed_regions, "cached_items": total - executed_regions,
            "model_loads": int(model is not None), "batches": executed_regions,
            "single_item_batches": executed_regions, "processed_units": processed_samples,
            "useful_units": useful_samples if ordered_regions else None, "phases_ms": phases,
            "model_fingerprint": value_hash(["ctranslate2", req.get("model"), req["model_revision"], observed_device])
            if req.get("model_revision") and executed_regions else None,
            "item_samples": item_samples,
        }
        if executed_regions:
            profile = _asr_profiling(req, model)
            profile["scheduling"] = {
                "shards": executed_regions, "startup_ms": phases["load"], "longest_shard_ms": longest_shard,
                "work_ms": phases["preparation"] + phases["inference"],
            }
            response["execution_profiling"] = profile
    return response


def domain_core():
    return sibling_module("portable_core")


def qa_bundle(req):
    core = domain_core()
    data = json.loads(Path(req['input']).read_text(encoding='utf-8'))
    out = Path(req['output_dir'])
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for segment in data['segments']:
        metric = data.get('recognition_metrics', {}).get(str(segment['id']), {})
        rows.append({**{k: segment[k] for k in ('id', 'start', 'end', 'text')},
                     'avg_logprob': metric.get('avg_logprob'), 'no_speech_prob': metric.get('no_speech_prob'),
                     'words': [{'start': w['start'], 'end': w['end'], 'text': w['word']} for w in segment['words']]})
    config = req['config']
    core.enforce_local_policy(config)
    save(out / 'transcript.json', rows)
    save(out / 'asr_details.json', data)
    save(out / 'timing_issues.json', data.get('timing_issues', []))
    save(out / 'review_config.json', config)
    save(out / 'manifest.json', {'version': 'flow-subtitles-0.5.3', 'source': '', 'source_title': req.get('source_title', '課程影片'),
                                'duration': data['duration'], 'model': data['model'], 'model_revision': data['model_revision'],
                                'config_sha256': value_hash(config), 'source_sha256': req['source_sha256']})
    # portable-srt hashes JSON with its default ensure_ascii setting.
    import hashlib
    manifest = core.read_json(out / 'manifest.json')
    manifest['config_sha256'] = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    save(out / 'manifest.json', manifest)
    save(out / 'flow_context.json', req['flow_context'])
    vad_result = {'regions': data.get('vad_regions', []), 'sample_rate':16000}
    if 'preprocessing' in data:
        vad_result.update(preprocessing=data['preprocessing'], skipped_silence=data['skipped_silence'],
                          parameters=data['vad_parameters'], analysis_audio_sha256=data['analysis_audio_sha256'])
    save(out / 'vad_regions.json', vad_result)
    save(out / 'region_progress.json', {'regions': data.get('region_progress', [])})
    core.build(out, config, source_audio=req['source_audio'])
    finish_review_files(out)
    return core.read_json(out / 'summary.json')


def finish_review_files(out):
    core = domain_core()
    import shutil
    shutil.copyfile(out / 'subtitles.zh-TW.srt', out / 'subtitles.srt')
    if not (out / 'original.srt').exists():
        shutil.copyfile(out / 'subtitles.zh-TW.srt', out / 'original.srt')
    cues = core.read_json(out / 'cues.json')
    parts = ['WEBVTT\n']
    for index, cue in enumerate(cues, 1):
        parts.append(f"{index}\n{core.stamp(cue['start']).replace(',', '.')} --> {core.stamp(cue['end']).replace(',', '.')}\n{cue['text']}\n")
    (out / 'subtitles.vtt').write_text('\n'.join(parts), encoding='utf-8')
    core.human_review().package(out)


def review_operation(req):
    core = domain_core()
    out = Path(req['output_dir'])
    config = core.read_json(out / 'review_config.json')
    core.enforce_local_policy(config)
    if req['operation'] == 'build':
        core.build(out, config, force_rebuild=req.get('force_rebuild', False), source_audio=req['source_audio'])
    elif req['operation'] == 'import':
        core.human_review().import_answers(out, req['csv_path'])
        core.build(out, config, force_rebuild=True, source_audio=req['source_audio'])
    elif req['operation'] == 'approve':
        if not req.get('confirm_listened'):
            raise ValueError('Human listening confirmation is required')
        core.approve(out, config, req['reviewer'], req['reviewed_issues'], source_audio=req['source_audio'])
    else:
        raise ValueError('Unknown review operation')
    finish_review_files(out)
    return core.read_json(out / 'summary.json')


def main():
    req = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    action = req["action"]
    handlers = {"extract": extract, "prepare_audio": audio_preparation.prepare_audio,
                "verify_separator": audio_preparation.verify_separator,
                "probe": probe, "verify": verify, "transcribe": transcribe, "dependencies": dependencies,
                "vad": vad, "qa_bundle": qa_bundle, "review_operation": review_operation}
    if action not in handlers:
        raise ValueError("unknown worker action")
    result = handlers[action](req)
    if req.get("collect_performance") is True:
        result["worker_process"] = {"pid": os.getpid(), "parent_pid": os.getppid()}
    if req.get("response_path"):
        save(req["response_path"], result)
    else:
        print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
