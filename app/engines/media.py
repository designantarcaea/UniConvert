from __future__ import annotations

import json
import re

from .. import tools
from . import ConvertError, Ctx

X264 = ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p"]
AUDIO_CODEC = {
    "mp3": "libmp3lame", "wav": "pcm_s16le", "flac": "flac", "m4a": "aac", "ogg": "libvorbis", "opus": "libopus",
    "aac": "aac", "wma": "wmav2", "aiff": "pcm_s16be", "ac3": "ac3",
}
LOSSLESS_AUDIO = {"wav", "flac", "aiff"}
CRF = {"high": 18, "medium": 23, "small": 28}
VP9 = {"high": 24, "medium": 32, "small": 38}
MPEG_Q = {"high": 2, "medium": 4, "small": 8}
H264_FAMILY = {"mp4", "m4v", "mov", "mkv", "flv", "ts"}


def parse_time(text) -> float | None:
    """接受 90、1:30、00:01:30.5。"""
    text = str(text or "").strip().replace("：", ":")
    if not text:
        return None
    if not re.fullmatch(r"(\d+:){0,2}\d+(\.\d+)?", text):
        raise ConvertError(f"时间格式不正确：{text}（例如 1:30）")
    value = 0.0
    for part in text.split(":"):
        value = value * 60 + float(part)
    return value


def probe(ctx: Ctx) -> dict:
    exe = tools.find("ffmpeg").parent / "ffprobe.exe"
    try:
        data = json.loads(ctx.run([exe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams",
                                   ctx.src], timeout=60, keep=0))
    except (ConvertError, ValueError):
        raise ConvertError("无法读取这个文件，可能已损坏。")
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    duration = float(data.get("format", {}).get("duration") or (video or audio or {}).get("duration") or 0)
    return {"video": video, "audio": audio, "duration": duration}


def convert(ctx: Ctx) -> list:
    info = probe(ctx)
    t, o = ctx.target, ctx.opts
    start, end = parse_time(o.get("start")), parse_time(o.get("end"))
    if end is not None and end <= (start or 0):
        raise ConvertError("结束时间必须晚于开始时间。")
    if info["duration"] and start and start >= info["duration"]:
        raise ConvertError("开始时间超过了文件总时长。")
    span = info["duration"]
    if start or end:
        span = min(end or span or 1e9, span or 1e9) - (start or 0)
    clip = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{span:.3f}"] if end else [])

    if t in AUDIO_CODEC:
        if not info["audio"]:
            raise ConvertError("这个文件里没有声音。")
        return _audio(ctx, clip, span)
    if not info["video"]:
        raise ConvertError("这个文件里没有画面。")
    if t == "gif":
        return _gif(ctx, clip, span)
    return _video(ctx, info, clip, span)


def _ffmpeg(ctx: Ctx, clip, args, span, out=None, low=0.0, high=1.0) -> None:
    def line(text: str) -> bool:
        key, _, value = text.partition("=")
        if key == "out_time_us" and value.isdigit() and span:
            ctx.on_progress(low + (high - low) * min(1, int(value) / 1e6 / span))
        return bool(re.fullmatch(r"[a-z_0-9]+=.*", text))

    ctx.run([tools.find("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *clip, "-i", ctx.src,
             "-progress", "pipe:1", "-nostats", *args, out or ctx.out()], on_line=line)


def _audio(ctx: Ctx, clip, span) -> list:
    t = ctx.target
    args = ["-map", "0:a:0", "-vn", "-c:a", AUDIO_CODEC[t]]
    kbps = ctx.num("audio_kbps", 16, 640)
    size = ctx.num("target_mb", 0.01, 100000)
    if size:
        if t in LOSSLESS_AUDIO:
            raise ConvertError("无损音频不能指定目标大小，请选择 MP3、M4A 等格式。")
        kbps = size * 8192 * 0.97 / max(span, 0.1)
        if kbps < 16:
            raise ConvertError("目标大小太小，音质会无法接受。")
        kbps = min(kbps, 320)
    if t not in LOSSLESS_AUDIO:
        args += ["-b:a", f"{int(kbps or 192)}k"]
    rate = ctx.num("sample_rate", 8000, 192000)
    if t == "opus":
        rate = 48000
    if rate:
        args += ["-ar", int(rate)]
    if ctx.opts.get("mono"):
        args += ["-ac", 1]
    if t == "m4a":
        args += ["-movflags", "+faststart", "-f", "ipod"]
    _ffmpeg(ctx, clip, args, span)
    return [ctx.out()]


def _scale(ctx: Ctx, even=True) -> str:
    h = ctx.num("height", 16, 8640)
    if h:
        return f"scale=-2:'min({int(h) // 2 * 2},trunc(ih/2)*2)':flags=lanczos"
    return "scale=trunc(iw/2)*2:trunc(ih/2)*2" if even else ""


def _gif(ctx: Ctx, clip, span) -> list:
    fps = ctx.num("fps", 1, 50) or 12
    h = int(ctx.num("height", 16, 2160) or 360)
    vf = (f"fps={fps:g},scale=-1:'min({h},ih)':flags=lanczos,split[a][b];"
          "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4")
    _ffmpeg(ctx, clip, ["-an", "-vf", vf, "-loop", 0], span)
    return [ctx.out()]


def _can_copy(ctx: Ctx, info) -> bool:
    if any(ctx.opts.get(k) for k in ("height", "fps", "target_mb", "start", "end", "quality", "mute")):
        return False
    v, a = info["video"], info["audio"]
    if ctx.target not in ("mp4", "m4v", "mov", "mkv", "ts") or v["codec_name"] not in ("h264", "hevc"):
        return False
    return v.get("pix_fmt") == "yuv420p" and (a is None or a["codec_name"] in ("aac", "mp3"))


def _video(ctx: Ctx, info, clip, span) -> list:
    t = ctx.target
    q = ctx.opts.get("quality") or "medium"
    if q not in CRF:
        raise ConvertError("画质参数无效。")
    mute = bool(ctx.opts.get("mute")) or not info["audio"]
    tail = ["-movflags", "+faststart"] if t in ("mp4", "m4v", "mov") else []
    maps = ["-map", "0:v:0"] + ([] if mute else ["-map", "0:a:0"]) + ["-sn", "-dn", "-map_metadata", "0"]

    if _can_copy(ctx, info):  # 编码已经兼容：只换封装，速度快且无损
        _ffmpeg(ctx, clip, maps + ["-c", "copy"] + tail, span)
        return [ctx.out()]

    vf = [_scale(ctx)]
    fps = ctx.num("fps", 1, 240)
    if fps:
        vf.append(f"fps={fps:g}")
    elif t == "mpg":
        vf.append("fps=25")
    filters = ["-vf", ",".join(vf)]
    akbps = 128 if t == "webm" else 160
    acodec = {"webm": "libopus", "avi": "libmp3lame", "wmv": "wmav2", "mpg": "mp2"}.get(t, "aac")

    size = ctx.num("target_mb", 0.05, 1_000_000)
    vkbps = None
    if size:
        if not span:
            raise ConvertError("无法得知视频时长，不能指定目标大小。")
        total = size * 8192 * 0.96 / span
        if not mute:
            akbps = 128 if total > 700 else 64 if total > 200 else 32
            if t == "mpg" or t == "wmv":
                akbps = max(akbps, 64)
        vkbps = int(total - (0 if mute else akbps))
        if vkbps < 40:
            raise ConvertError(f"目标太小：{span:.0f} 秒的视频至少需要约 "
                               f"{(40 + (0 if mute else akbps)) * span / 8192 / 0.96:.1f} MB。")
    audio = ["-an"] if mute else ["-c:a", acodec, "-b:a", f"{akbps}k", "-ac", 2] + (
        ["-ar", 44100] if t in ("flv", "wmv", "avi") else [])

    if t in H264_FAMILY or t == "webm":
        if t == "webm":
            codec = ["-c:v", "libvpx-vp9", "-row-mt", 1, "-cpu-used", 4, "-deadline", "good", "-pix_fmt", "yuv420p"]
            rate = ["-crf", VP9[q], "-b:v", 0]
        else:
            codec, rate = X264, ["-crf", CRF[q]]
        if vkbps:
            log = ctx.work / "pass"
            base = filters + codec + ["-b:v", f"{vkbps}k"]
            _ffmpeg(ctx, clip, ["-map", "0:v:0"] + base + ["-pass", 1, "-passlogfile", log, "-an", "-f", "null"],
                    span, "NUL", 0, 0.45)
            _ffmpeg(ctx, clip, maps + base + ["-pass", 2, "-passlogfile", log] + audio + tail, span, None, 0.45, 1)
        else:
            _ffmpeg(ctx, clip, maps + filters + codec + rate + audio + tail, span)
    else:
        codec = {"avi": "mpeg4", "wmv": "wmv2", "mpg": "mpeg2video"}[t]
        rate = ["-b:v", f"{vkbps}k", "-maxrate", f"{vkbps}k", "-bufsize", f"{vkbps * 2}k"] if vkbps else [
            "-q:v", MPEG_Q[q]]
        _ffmpeg(ctx, clip, maps + filters + ["-c:v", codec, "-pix_fmt", "yuv420p"] + rate + audio, span)
    return [ctx.out()]
