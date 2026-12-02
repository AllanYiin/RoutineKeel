"""Offline media adapters backed by FFmpeg and content-addressed assets."""

import json
import subprocess
import wave
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory

from .dialogue import require

RATE = 24000
FPS = 25
COVER_FRAMES = 20
WIDTH, HEIGHT = 1080, 1920
SYNC_TOLERANCE_MS = 250
FORMATS = {".wav": "wav", ".mp3": "mp3", ".m4a": "mov",
           ".mp4": "mov", ".png": "png_pipe"}


def ff(tool, *arguments):
    try:
        result = subprocess.run([tool, "-v", "error", *map(str, arguments)],
                                stdin=subprocess.DEVNULL, capture_output=True,
                                check=False, timeout=300)
    except (FileNotFoundError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"{tool} 不可用或處理逾時。") from error
    require(result.returncode == 0,
            f"{tool} 無法處理素材：{result.stderr.decode(errors='replace').strip()[:600]}")
    return result.stdout


def media_input(path):
    format_name = FORMATS.get(path.suffix.lower())
    require(format_name, f"不支援的素材格式：{path.suffix}")
    return ["-protocol_whitelist", "file", "-f", format_name, "-i", path]


def probe(path):
    return json.loads(ff("ffprobe", *media_input(path), "-show_streams", "-show_format", "-of", "json"))


def duration_ms(info):
    duration = round(float(info["format"]["duration"]) * 1000)
    require(duration > 0, "影音長度無法辨識。")
    return duration


def pcm(path):
    samples = array("h")
    samples.frombytes(ff("ffmpeg", *media_input(path), "-map", "0:a:0",
                         "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"))
    require(samples, "音檔沒有可解碼的音訊。")
    return samples


def audible(samples):
    width = RATE // 100
    first, last = None, None
    for start in range(0, len(samples), width):
        block = samples[start:start + width]
        if sum(x*x for x in block) > len(block) * 100**2:
            if first is None:
                first = start
            last = min(start + width, len(samples))
    return (first, last) if first is not None else None


def milliseconds(samples):
    return round(samples * 1000 / RATE)


def write_wave(path, values):
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", ""))
        stream.writeframes(values.tobytes())


def track_tokens(tracks):
    result = {}
    for track in tracks:
        line_id = track["line_id"]
        require(isinstance(line_id, str) and line_id not in result,
                "配音音檔的台詞識別重複。")
        result[line_id] = track["audio"]
    return result


def build_dialogue_timeline(inputs, parameters, *, assets):
    lines = inputs["dialogue_plan"]["lines"]
    lead = track_tokens(inputs["protagonist_tracks"])
    other = track_tokens(inputs["supporting_tracks"])
    require(len({line["line_id"] for line in lines}) == len(lines), "台詞識別重複。")
    require(set(lead) == {line["line_id"] for line in lines if line["role"] == "protagonist"},
            "主角音檔與台詞不完整。")
    require(set(other) == {line["line_id"] for line in lines if line["role"] == "supporting"},
            "配角音檔與台詞不完整。")
    require(bool(lead), "沒有主角音檔。")
    placements, tracks, end, last_start = [], {}, 0, 0
    for line in lines:
        key, role = line["line_id"], line["role"]
        source = (lead if role == "protagonist" else other)[key]
        samples = pcm(assets.resolve(source))
        bounds = audible(samples)
        require(bounds is not None, f"音檔沒有可辨識的聲音：{key}")
        start = last_start if line.get("overlap_with_previous") else end
        end = max(end, start + len(samples))
        placements.append({**line, "start_ms": milliseconds(start + bounds[0]),
                           "end_ms": milliseconds(start + bounds[1])})
        tracks.setdefault(role, []).append((start, samples))
        last_start = start

    with TemporaryDirectory(prefix="dialogue-") as folder:
        paths = {}
        for role in ("protagonist", "supporting"):
            output = array("h", [0]) * end
            for start, samples in tracks.get(role, []):
                stop = start + len(samples)
                output[start:stop] = array("h", (max(-32768, min(32767, a + b))
                                               for a, b in zip(output[start:stop], samples)))
            path = Path(folder) / f"{role}.wav"
            write_wave(path, output)
            paths[role] = assets.store(path)
    return {"protagonist_audio": paths["protagonist"],
            "timeline": {"lines": placements, "dialogue_ms": milliseconds(end),
                         "supporting_audio": paths["supporting"], "supporting_sources": other}}


def prepend_cover_and_mix(inputs, parameters, *, assets):
    timeline = inputs["timeline"]
    require(track_tokens(inputs["supporting_tracks"]) == timeline["supporting_sources"],
            "配角音軌與時間軸的來源不一致。")
    video, cover = (assets.resolve(inputs[name]) for name in ("talking_video", "cover_frame"))
    supporting = assets.resolve(timeline["supporting_audio"])
    source_info = probe(video)
    require({"video", "audio"} <= {stream["codec_type"] for stream in source_info["streams"]},
            "Akool 回傳影片缺少影片或主角音軌。")
    body_ms = timeline["dialogue_ms"]
    require(abs(duration_ms(source_info) - body_ms) <= SYNC_TOLERANCE_MS,
            "Akool 回傳的時間長度與已排好的對話不符。")
    require(duration_ms(probe(supporting)) == body_ms, "配角聲音長度與時間軸不符。")
    main_samples = pcm(video)
    check_audio_windows(main_samples, [line for line in timeline["lines"]
                                      if line["role"] == "protagonist"])
    for line in timeline["lines"]:
        if line["role"] == "supporting" and not line["overlap_with_previous"]:
            start = line["start_ms"] * RATE // 1000
            end = line["end_ms"] * RATE // 1000
            overlaps = any(other["role"] == "protagonist"
                           and other["start_ms"] < line["end_ms"]
                           and other["end_ms"] > line["start_ms"] for other in timeline["lines"])
            inside = main_samples[start + RATE // 20:end - RATE // 20]
            require(overlaps or audible(inside) is None, "Akool 回傳音軌佔用了配角的靜音區間。")

    cover_ms = round(COVER_FRAMES * 1000 / FPS)
    cover_seconds, body_seconds = cover_ms / 1000, body_ms / 1000
    shape = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
             f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},format=yuv420p")
    filters = (
        f"[0:v]{shape},trim=end_frame={COVER_FRAMES},setpts=PTS-STARTPTS[cover];"
        f"[1:v]{shape},tpad=stop_mode=clone:stop_duration=0.25,"
        f"trim=duration={body_seconds},setpts=PTS-STARTPTS[body];"
        "[cover][body]concat=n=2:v=1:a=0[outv];"
        f"[1:a]aresample={RATE},asetpts=PTS-STARTPTS,apad,atrim=duration={body_seconds}[lead];"
        f"[2:a]aresample={RATE},asetpts=PTS-STARTPTS[other];"
        f"[lead][other]amix=inputs=2:duration=first:normalize=0,"
        f"alimiter=limit=0.95:latency=1,adelay={cover_ms}:all=1[outa]"
    )
    with TemporaryDirectory(prefix="video-mix-") as folder:
        dest = Path(folder) / "short-video.mp4"
        ff("ffmpeg", "-loop", "1", "-framerate", str(FPS), "-t", str(cover_seconds),
           *media_input(cover), *media_input(video), *media_input(supporting),
           "-filter_complex", filters, "-map", "[outv]", "-map", "[outa]",
           "-c:v", "libx264", "-preset", "veryfast", "-threads", "2",
           "-c:a", "aac", "-movflags", "+faststart", dest)
        output_ms = duration_ms(probe(dest))
        token = assets.store(dest)
    return {"master_video": token,
            "final_timeline": {"cover_ms": cover_ms, "video_ms": output_ms,
                               "lines": [{**line, "start_ms": line["start_ms"] + cover_ms,
                                          "end_ms": line["end_ms"] + cover_ms}
                                         for line in timeline["lines"]]}}


def caption_groups(lines, video_ms):
    groups = []
    for line in sorted(lines, key=lambda item: item["start_ms"]):
        start, end, text = line["start_ms"], line["end_ms"], line["text"]
        require(type(start) is int and type(end) is int and 0 <= start < end <= video_ms,
                f"台詞時間超出成片：{line['line_id']}")
        require(isinstance(text, str) and text.strip() and "\n" not in text and "\r" not in text,
                "台詞段落空白或含有未拆分的換行。")
        if groups and start < groups[-1]["end_ms"]:
            previous = groups[-1]
            previous["end_ms"] = max(previous["end_ms"], end)
            previous["text"] += "\n" + text
        else:
            groups.append({"start_ms": start, "end_ms": end, "text": text})
    require(bool(groups), "沒有可產出的字幕。")
    return groups


def stamp(ms):
    hours, ms = divmod(ms, 3600000)
    minutes, ms = divmod(ms, 60000)
    seconds, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def render_srt(groups):
    return "".join(f"{number}\n{stamp(item['start_ms'])} --> {stamp(item['end_ms'])}"
                   f"\n{item['text']}\n\n" for number, item in enumerate(groups, 1))


def check_audio_windows(samples, lines):
    for line in lines:
        start = round(line["start_ms"] * RATE / 1000)
        end = round(line["end_ms"] * RATE / 1000)
        require(audible(samples[start:end]) is not None,
                f"成片在台詞對應位置沒有可辨識的聲音：{line['line_id']}")


def align_script_and_export_srt(inputs, parameters, *, assets):
    timeline = inputs["final_timeline"]
    lines = timeline["lines"]
    source = [(line["line_id"], line["text"]) for line in inputs["dialogue_plan"]["lines"]]
    require([(line["line_id"], line["text"]) for line in lines] == source,
            "字幕台詞或順序與原腳本不符。")
    video = assets.resolve(inputs["master_video"])
    check_audio_windows(pcm(video), lines)
    groups = caption_groups(lines, duration_ms(probe(video)))
    with TemporaryDirectory(prefix="subtitles-") as folder:
        dest = Path(folder) / "short-video.srt"
        dest.write_text(render_srt(groups), encoding="utf-8", newline="\n")
        return {"subtitle_file": assets.store(dest)}


def verify_deliverables(inputs, parameters, *, assets):
    video, subtitle = (assets.resolve(inputs[key]) for key in ("master_video", "subtitle_file"))
    info = probe(video)
    stream = next((item for item in info["streams"] if item["codec_type"] == "video"), None)
    require(stream is not None and stream["width"] * 16 == stream["height"] * 9,
            "交付影片缺少可讀的 9:16 畫面。")
    timeline = inputs["final_timeline"]
    video_ms = duration_ms(info)
    require(abs(video_ms - timeline["video_ms"]) <= round(1000 / FPS),
            "成片長度與最終時間軸不符。")
    require(all(line["start_ms"] >= timeline["cover_ms"] for line in timeline["lines"]),
            "字幕時間早於片頭封面結束。")
    check_audio_windows(pcm(video), timeline["lines"])
    expected = render_srt(caption_groups(timeline["lines"], video_ms))
    require(subtitle.read_text(encoding="utf-8") == expected, "交付字幕的文字或時間碼不符。")
    return {"video_file": inputs["master_video"], "subtitle_file": inputs["subtitle_file"]}
