from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .. import tools
from . import ConvertError, Ctx, color, fx

X264 = ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p"]
AUDIO_CODEC = {
    "mp3": "libmp3lame", "wav": "pcm_s16le", "flac": "flac", "m4a": "aac", "ogg": "libvorbis", "opus": "libopus",
    "aac": "aac", "wma": "wmav2", "aiff": "pcm_s16be", "ac3": "ac3",
}
LOSSLESS_AUDIO = {"wav", "flac", "aiff"}
CRF = {"high": 18, "medium": 23, "small": 28}
VP9 = {"high": 24, "medium": 32, "small": 38}
MPEG_Q = {"high": 2, "medium": 4, "small": 8}
EDIT_KEYS = ("rotate", "flip_h", "flip_v", "crop", "speed", "volume", "subs", "music", "tone", "fx")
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


def probe(ctx: Ctx, src=None) -> dict:
    exe = tools.find("ffmpeg").parent / "ffprobe.exe"
    try:
        data = json.loads(ctx.run([exe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams",
                                   src or ctx.src], timeout=60, keep=0))
    except (ConvertError, ValueError):
        raise ConvertError("无法读取这个文件，可能已损坏。")
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    duration = float(data.get("format", {}).get("duration") or (video or audio or {}).get("duration") or 0)
    return {"video": video, "audio": audio, "duration": duration}


def trim(o: dict, duration: float) -> tuple[list, float]:
    """开始和结束时间 → (放在 -i 之前的参数, 保留的时长)。"""
    start, end = parse_time(o.get("start")), parse_time(o.get("end"))
    if end is not None and end <= (start or 0):
        raise ConvertError("结束时间必须晚于开始时间。")
    if duration and start and start >= duration:
        raise ConvertError("开始时间超过了文件总时长。")
    span = duration
    if start or end:
        span = min(end or span or 1e9, span or 1e9) - (start or 0)
    return (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{span:.3f}"] if end else []), span


def convert(ctx: Ctx) -> list:
    info = probe(ctx)
    t, o = ctx.target, ctx.opts
    clip, span = trim(o, info["duration"])
    clip += ["-i", ctx.src]
    edits = edit_filters(o, info, ctx.work)
    span /= edits.speed

    if t in AUDIO_CODEC:
        if not info["audio"]:
            raise ConvertError("这个文件里没有声音。")
        return _audio(ctx, clip, span, edits)
    if not info["video"]:
        raise ConvertError("这个文件里没有画面。")
    if t == "gif":
        return _gif(ctx, clip, span, edits)
    return _video(ctx, info, clip, span, edits)


# ---------- 编辑 ----------
@dataclass
class Edits:
    video: list  # 画面的旋转、翻转、裁切、颜色和效果
    timing: list  # 变速，必须放在字幕之后
    audio: list  # 声音滤镜
    speed: float
    size: tuple  # 编辑后的画面大小


def _number(o: dict, key: str, default: float, low: float, high: float) -> float:
    try:
        v = float(o.get(key) or default)
    except (TypeError, ValueError):
        raise ConvertError("编辑参数无效。")
    if not low <= v <= high:
        raise ConvertError(f"编辑参数超出范围（{low:g} 到 {high:g}）：{v:g}")
    return v


def frame_rate(video: dict | None) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        a, _, b = str((video or {}).get(key) or "0/1").partition("/")
        if float(b or 1) and 1 <= float(a) / float(b or 1) <= 240:
            return float(a) / float(b or 1)
    return 30.0


def display_size(video: dict | None) -> tuple[int, int]:
    """播放时看到的大小：手机视频常常带有旋转标记，FFmpeg 会自动转正。"""
    if not video:
        return 0, 0
    w, h = int(video.get("width") or 0), int(video.get("height") or 0)
    a, _, b = str(video.get("sample_aspect_ratio") or "1:1").partition(":")
    if a.isdigit() and b.isdigit() and int(a) and int(b):
        w = round(w * int(a) / int(b))
    turn = next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d), 0)
    return (h, w) if round(abs(float(turn))) % 180 == 90 else (w, h)


def edit_filters(o: dict, info: dict, work: Path, tag: str = "") -> Edits:
    """顺序与编辑界面一致：先旋转，再翻转，遮挡部分画面，然后裁切、加效果，最后变速。tag 用来区分合并时的各段。"""
    video, timing, audio = [], [], []
    w, h = display_size(info["video"])
    effects = bool(info["video"]) and fx.active(o)
    if effects:  # 效果需要知道准确的像素大小，所以先统一成偶数、方形像素
        w, h = max(16, w // 2 * 2), max(16, h // 2 * 2)
        video.append(f"scale={w}:{h}:flags=lanczos,setsar=1")
    rotate = int(_number(o, "rotate", 0, 0, 270))
    if rotate not in (0, 90, 180, 270):
        raise ConvertError("编辑参数无效。")
    if rotate:
        video.append({90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}[rotate])
        if rotate != 180:
            w, h = h, w
    video += ["hflip"] * bool(o.get("flip_h")) + ["vflip"] * bool(o.get("flip_v"))
    recolor = effects or color.matrix(o.get("tone")) is not None
    if recolor:
        video += color.to_rgb(info["video"])
        video += fx.area_filters(o, w, h, tag)
    if o.get("crop"):
        try:
            x, y, cw, ch = (float(v) for v in o["crop"])
        except (TypeError, ValueError):
            raise ConvertError("编辑参数无效。")
        if not (0 <= x < 1 and 0 <= y < 1 and 0.02 <= cw <= 1 and 0.02 <= ch <= 1 and x + cw <= 1.001 and y + ch <= 1.001):
            raise ConvertError("裁切范围无效。")
        part = lambda side, v: f"'clip(round({side}*{v:.7f}/2)*2,16,trunc({side}/2)*2)'"  # 取整方式与编辑界面一致
        video.append(f"crop=w={part('iw', cw)}:h={part('ih', ch)}"
                     f":x='min(round(iw*{x:.7f}/2)*2,iw-ow)':y='min(round(ih*{y:.7f}/2)*2,ih-oh)'")
        w, h = max(16, round(w * cw / 2) * 2), max(16, round(h * ch / 2) * 2)
    if recolor:
        video += [*fx.picture_filters(o, w, h), *fx.sharpen_filters(o, w, h, tag), *color.video_filters(work, f"tone{tag}.cube", o.get("tone")),
                  *fx.vignette_filters(work, o, w, h, tag), *color.to_yuv(info["video"])]
    speed = _number(o, "speed", 1, 0.1, 10)
    if speed != 1:
        timing += [f"setpts=(PTS-STARTPTS)/{speed:g}", f"fps={min(frame_rate(info['video']), 60):.3f}"]
        left = speed
        while left > 2:
            audio.append("atempo=2")
            left /= 2
        while left < 0.5:
            audio.append("atempo=0.5")
            left /= 0.5
        audio.append(f"atempo={left:.6g}")
    volume = _number(o, "volume", 100, 1, 400)
    if volume != 100:
        audio.append(f"volume={volume / 100:g}")
        if volume > 100:
            audio.append("alimiter=limit=0.95:level=0")  # 调大时防止爆音
    return Edits(video, timing, audio, speed, (max(16, round(w)) // 2 * 2, max(16, round(h)) // 2 * 2))


# ---------- 字幕 ----------
SUB_SIZE = {"s": 0.05, "m": 0.065, "l": 0.09}  # 占画面短边的比例，与编辑界面一致
SUB_PLACE = {"bottom": 2, "middle": 5, "top": 8}
SUB_COLOR = {"white": "&H00FFFFFF", "yellow": "&H0000E1FF"}
SUB_FONT = "Microsoft YaHei"


def _ass_time(t: float) -> str:
    n = max(0, round(t * 100))
    return f"{n // 360000}:{n // 6000 % 60:02d}:{n // 100 % 60:02d}.{n % 100:02d}"


def burn_filter(ctx: Ctx, o: dict, size: tuple, name: str) -> list:
    """把字幕写成 ASS 文件，返回烧录用的滤镜。字幕时间以原视频为准，这里换算成截取后的时间。

    换行由界面算好（中文没有空格，播放库不会自动换行），所以关闭自动换行。
    """
    subs = o.get("subs")
    if not subs:
        return []
    try:
        ratio, place, color = SUB_SIZE[subs.get("size", "m")], SUB_PLACE[subs.get("place", "bottom")], SUB_COLOR[subs.get("color", "white")]
        cues = [(float(c[0]), float(c[1]), str(c[3] if len(c) > 3 and c[3] else c[2])) for c in subs["cues"]]
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        raise ConvertError("字幕内容无效。")
    shift, last = parse_time(o.get("start")) or 0, parse_time(o.get("end")) or 1e9
    w, h = size
    font, edge = max(8, round(min(w, h) * ratio)), max(1.0, min(w, h) * ratio * 0.055)
    lines = []
    for a, b, text in cues:
        text = text.strip()
        if text and b > a and b > shift and a < last:
            text = text.replace("\\", "\\\u200b").replace("{", "\\{").replace("}", "\\}").replace("\r", "").replace("\n", "\\N")
            lines.append(f"Dialogue: 0,{_ass_time(max(a, shift) - shift)},{_ass_time(min(b, last) - shift)},S,,0,0,0,,{text}")
    if not lines:
        return []
    (ctx.work / name).write_text(
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
        "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: S,{SUB_FONT},{font},{color},&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,{edge:.1f},0,{place},0,0,"
        f"{round(h * 0.05)},1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "\n".join(lines) + "\n", encoding="utf-8")
    return [f"ass={name}"]  # 相对路径，由工作目录决定，避开 Windows 路径的转义问题


# ---------- 配乐 ----------
TONE = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


def music_input(ctx: Ctx) -> tuple[list, str] | None:
    """返回 (输入参数, 音量滤镜)。没有配乐时返回 None。"""
    m = ctx.opts.get("music")
    if not m:
        return None
    path = Path(str(m.get("path") or ""))
    if not path.is_file():
        raise ConvertError(f"找不到配乐文件，可能已被移动或删除：{path.name}")
    if not probe(ctx, path)["audio"]:
        raise ConvertError(f"配乐文件里没有声音：{path.name}")
    return ["-stream_loop", "-1", "-i", path], f"volume={_number(m, 'volume', 50, 1, 200) / 100:g}"


def mix_graph(ctx: Ctx, voice: str | None, music: str, volume: str, span: float) -> str:
    """原声（可以没有）加上循环播放的配乐，总长等于画面长度。"""
    fade = min(2.0, span / 4)
    tail = f",afade=t=out:st={span - fade:.3f}:d={fade:.3f}" if ctx.opts["music"].get("fade", True) else ""
    track = f"[{music}]{TONE},{volume},atrim=duration={span:.3f},asetpts=PTS-STARTPTS{tail}"
    if not voice:
        return track + "[a]"
    return (f"{voice},{TONE},apad,atrim=duration={span:.3f},asetpts=PTS-STARTPTS[voice];{track}[song];"
            "[voice][song]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=0[a]")


CANVAS = {"1080p": (1920, 1080), "1080v": (1080, 1920), "720p": (1280, 720), "720v": (720, 1280), "square": (1080, 1080)}


def merge(ctx: Ctx, sources: list) -> list:
    """按顺序合并视频。每一段可以先单独编辑；大小不同的画面会居中并补黑边。"""
    clips = ctx.opts.get("clips") or [{}] * len(sources)
    if len(clips) != len(sources) or not 2 <= len(sources) <= 50:
        raise ConvertError("请选择 2 到 50 个视频。")
    parts = []
    for n, (src, o) in enumerate(zip(sources, clips)):
        ctx.progress(0)
        info = probe(ctx, src)
        if not info["video"] or not info["duration"]:
            raise ConvertError(f"第 {n + 1} 个文件里没有画面，或已损坏。")
        clip, span = trim(o, info["duration"])
        e = edit_filters(o, info, ctx.work, str(n))
        subs = burn_filter(ctx, o, e.size, f"subs{n}.ass")
        e.timing = subs + e.timing if subs else e.timing
        parts.append((info, o, [*clip, "-i", src], span / e.speed, e))
    canvas = ctx.opts.get("canvas")
    if canvas and canvas not in CANVAS:
        raise ConvertError("画面大小无效。")
    w, h = CANVAS[canvas] if canvas else parts[0][4].size
    fps = min(60, max(frame_rate(p[0]["video"]) for p in parts))
    sound = any(info["audio"] and not o.get("mute") for info, o, *_ in parts)
    graph, joints = [], ""
    for n, (info, o, _, span, e) in enumerate(parts):
        graph.append(f"[{n}:v:0]" + ",".join(["scale=trunc(iw*sar/2)*2:trunc(ih/2)*2,setsar=1", *e.video,
                     f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos", *e.timing,
                     f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "setsar=1", "format=yuv420p", f"fps={fps:.3f}",
                     f"trim=duration={span:.3f}", "setpts=PTS-STARTPTS"]) + f"[v{n}]")
        joints += f"[v{n}]"
        if sound:
            if info["audio"] and not o.get("mute"):
                chain = f"[{n}:a:0]" + ",".join([*e.audio, TONE, "apad"])
            else:
                chain = "anullsrc=r=48000:cl=stereo," + TONE
            graph.append(f"{chain},atrim=duration={span:.3f},asetpts=PTS-STARTPTS[a{n}]")
            joints += f"[a{n}]"
    inputs, total, music = [arg for p in parts for arg in p[2]], sum(p[3] for p in parts), music_input(ctx)
    graph.append(f"{joints}concat=n={len(parts)}:v=1:a={int(sound)}[v]" + (("[joined]" if music else "[a]") if sound else ""))
    if music:
        inputs += music[0]
        graph.append(mix_graph(ctx, "[joined]anull" if sound else None, f"{len(parts)}:a:0", music[1], total))
        sound = True
    maps = ["-map", "[v]"] + (["-map", "[a]"] if sound else [])
    return _encode(ctx, inputs, ["-filter_complex", ";".join(graph)], maps, total, not sound, True)


def _ffmpeg(ctx: Ctx, inputs, args, span, out=None, low=0.0, high=1.0) -> None:
    def line(text: str) -> bool:
        key, _, value = text.partition("=")
        if key == "out_time_us" and value.isdigit() and span:
            ctx.on_progress(low + (high - low) * min(1, int(value) / 1e6 / span))
        return bool(re.fullmatch(r"[a-z_0-9]+=.*", text))

    ctx.run([tools.find("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *inputs,
             "-progress", "pipe:1", "-nostats", *args, out or ctx.out()], on_line=line, cwd=ctx.work)


def _audio(ctx: Ctx, clip, span, edits: Edits) -> list:
    t = ctx.target
    args = ["-map", "0:a:0", "-vn"] + (["-af", ",".join(edits.audio)] if edits.audio else [])
    if music := music_input(ctx):
        clip = clip + music[0]
        args = ["-filter_complex", mix_graph(ctx, "[0:a:0]" + ",".join(edits.audio or ["anull"]), "1:a:0", music[1], span), "-map", "[a]"]
    args += ["-c:a", AUDIO_CODEC[t]]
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


def _gif(ctx: Ctx, clip, span, edits: Edits) -> list:
    fps = ctx.num("fps", 1, 50) or 12
    h = int(ctx.num("height", 16, 2160) or 360)
    subs = burn_filter(ctx, ctx.opts, edits.size, "subs.ass")
    first = [*edits.video, f"scale=-1:'min({h},ih)':flags=lanczos", *subs, *edits.timing]
    vf = ",".join(first) + (f",fps={fps:g},split[a][b];"
          "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4")
    _ffmpeg(ctx, clip, ["-an", "-vf", vf, "-loop", 0], span)
    return [ctx.out()]


def _can_copy(ctx: Ctx, info) -> bool:
    if any(ctx.opts.get(k) for k in ("height", "fps", "target_mb", "start", "end", "quality", "mute", *EDIT_KEYS)):
        return False
    v, a = info["video"], info["audio"]
    if ctx.target not in ("mp4", "m4v", "mov", "mkv", "ts") or v["codec_name"] not in ("h264", "hevc"):
        return False
    return v.get("pix_fmt") == "yuv420p" and (a is None or a["codec_name"] in ("aac", "mp3"))


def _video(ctx: Ctx, info, clip, span, edits: Edits) -> list:
    t = ctx.target
    mute = bool(ctx.opts.get("mute")) or not info["audio"]
    music = music_input(ctx)
    maps = ["-map", "0:v:0"] + (["-map", "[a]"] if music else [] if mute else ["-map", "0:a:0"]) + ["-sn", "-dn", "-map_metadata", "0"]

    if _can_copy(ctx, info):  # 编码已经兼容：只换封装，速度快且无损
        _ffmpeg(ctx, clip, maps + ["-c", "copy"] + _tail(t), span)
        return [ctx.out()]

    vf = [*edits.video, _scale(ctx), *burn_filter(ctx, ctx.opts, edits.size, "subs.ass"), *edits.timing]
    fps = ctx.num("fps", 1, 240)
    if fps:
        vf.append(f"fps={fps:g}")
    elif t == "mpg":
        vf.append("fps=25")
    sound = ["-af", ",".join(edits.audio)] if edits.audio and not mute else []
    if music:
        voice = None if mute else "[0:a:0]" + ",".join(edits.audio or ["anull"])
        clip, sound, mute = clip + music[0], ["-filter_complex", mix_graph(ctx, voice, "1:a:0", music[1], span)], False
    return _encode(ctx, clip, ["-vf", ",".join(vf)], maps, span, mute, False, sound)


def _tail(t: str) -> list:
    return ["-movflags", "+faststart"] if t in ("mp4", "m4v", "mov") else []


def _encode(ctx: Ctx, inputs, filters, maps, span, mute: bool, joined: bool, sound=()) -> list:
    """按目标格式编码。joined 表示画面和声音来自同一个滤镜图，两遍编码时必须一起接上。"""
    t, tail = ctx.target, _tail(ctx.target)
    q = ctx.opts.get("quality") or "medium"
    if q not in CRF:
        raise ConvertError("画质参数无效。")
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
    audio = ["-an"] if mute else [*sound, "-c:a", acodec, "-b:a", f"{akbps}k", "-ac", 2] + (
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
            _ffmpeg(ctx, inputs, (maps if joined else ["-map", "0:v:0"]) + base + ["-pass", 1, "-passlogfile", log]
                    + ([] if joined else ["-an"]) + ["-f", "null"],
                    span, "NUL", 0, 0.45)
            _ffmpeg(ctx, inputs, maps + base + ["-pass", 2, "-passlogfile", log] + audio + tail, span, None, 0.45, 1)
        else:
            _ffmpeg(ctx, inputs, maps + filters + codec + rate + audio + tail, span)
    else:
        codec = {"avi": "mpeg4", "wmv": "wmv2", "mpg": "mpeg2video"}[t]
        rate = ["-b:v", f"{vkbps}k", "-maxrate", f"{vkbps}k", "-bufsize", f"{vkbps * 2}k"] if vkbps else [
            "-q:v", MPEG_Q[q]]
        _ffmpeg(ctx, inputs, maps + filters + ["-c:v", codec, "-pix_fmt", "yuv420p"] + rate + audio, span)
    return [ctx.out()]
