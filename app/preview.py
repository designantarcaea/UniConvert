"""视频编辑器的预览：能直接播放的用原文件；不能的先给静态画面，同时在后台生成小尺寸的预览视频。"""
from __future__ import annotations

import base64
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from . import formats, tools
from .engines import ConvertError, Ctx, media
from .jobs import _remove, friendly, new_id
from .net import Cancelled

PLAYABLE = {  # 扩展名 → (画面编码, 声音编码)。界面使用的浏览器内核能直接播放的组合
    "mp4": ({"h264"}, {"aac", "mp3"}), "m4v": ({"h264"}, {"aac", "mp3"}), "mov": ({"h264"}, {"aac", "mp3"}),
    "webm": ({"vp8", "vp9", "av1"}, {"opus", "vorbis"}),
}
SQUARE = "scale=trunc(iw*sar/2)*2:trunc(ih/2)*2,setsar=1"


class Previews:
    def __init__(self, emit: Callable[[str, dict], None]):
        self.emit = emit
        self.open_ones: dict[str, dict] = {}
        self.lock = threading.Lock()

    def open(self, path: str) -> dict:
        src = Path(path)
        ext = formats.ext_of(src)
        if formats.category(ext) != "video" or not src.is_file():
            raise ConvertError("文件不存在，或不是视频。")
        if tools.missing(["ffmpeg"]):
            return {"needs": ["ffmpeg"]}
        work = Path(tempfile.mkdtemp(prefix="uc-"))
        ctx = Ctx(src, ext, "mp4", work, "preview")
        try:
            info = media.probe(ctx)
            if not info["video"] or not info["duration"]:
                raise ConvertError("这个文件里没有画面。")
        except ConvertError:
            _remove(work)
            raise
        pid = new_id()
        with self.lock:
            self.open_ones[pid] = {"ctx": ctx, "info": info, "count": 0}
        w, h = media.display_size(info["video"])
        return {"id": pid, "name": src.name, "duration": info["duration"], "width": w, "height": h,
                "sound": bool(info["audio"]), "fps": round(media.frame_rate(info["video"]), 3),
                "url": src.resolve().as_uri() if self._playable(ext, info) else None}

    @staticmethod
    def _playable(ext: str, info: dict) -> bool:
        video, audio = PLAYABLE.get(ext, (set(), set()))
        v, a = info["video"], info["audio"]
        return (v["codec_name"] in video and v.get("pix_fmt") in ("yuv420p", "yuvj420p")
                and (a is None or a["codec_name"] in audio))

    @staticmethod
    def sound(path: str) -> dict:
        src = Path(path)
        ext = formats.ext_of(src)
        if formats.category(ext) not in ("audio", "video") or not src.is_file():
            raise ConvertError("请选择音频文件。")
        if tools.missing(["ffmpeg"]):
            return {"needs": ["ffmpeg"]}
        info = media.probe(Ctx(src, ext, "mp3", src.parent, "sound"))
        if not info["audio"]:
            raise ConvertError("这个文件里没有声音。")
        plays = ext in ("mp3", "wav", "ogg", "oga", "opus", "flac", "m4a", "aac", "mp4", "webm")
        return {"path": str(src), "name": src.name, "duration": info["duration"], "url": src.resolve().as_uri() if plays else None}

    def _get(self, pid: str) -> dict:
        with self.lock:
            if pid not in self.open_ones:
                raise ConvertError("预览已关闭。")
            return self.open_ones[pid]

    def _shot(self, p: dict, at: float, height: int) -> str:
        with self.lock:
            p["count"] += 1
            out = p["ctx"].work / f"s{p['count']}.jpg"
        at = max(0.0, min(at, p["info"]["duration"] - 0.05))
        p["ctx"].run([tools.find("ffmpeg"), "-v", "error", "-nostdin", "-y", "-ss", f"{at:.3f}", "-i", p["ctx"].src,
                      "-frames:v", 1, "-vf", f"{SQUARE},scale=-2:'min({height},ih)'", "-q:v", 4, out], timeout=30)
        try:
            return "data:image/jpeg;base64," + base64.b64encode(out.read_bytes()).decode()
        finally:
            out.unlink(missing_ok=True)

    def frame(self, pid: str, at: float) -> str:
        return self._shot(self._get(pid), float(at), 540)

    def strip(self, pid: str, count: int) -> None:
        """时间条上的缩略图，一张一张送到界面。"""
        p, count = self._get(pid), max(4, min(int(count), 20))

        def work():
            for i in range(count):
                try:
                    data = self._shot(p, p["info"]["duration"] * (i + 0.5) / count, 72)
                    self.emit("preview", {"id": pid, "kind": "strip", "index": i, "data": data})
                except Cancelled:
                    return
                except (ConvertError, OSError):
                    continue

        threading.Thread(target=work, daemon=True).start()

    def proxy(self, pid: str) -> None:
        """生成 480p 的预览视频，关键帧密集，拖动时跟手。"""
        p = self._get(pid)
        if p.get("proxy"):
            return
        p["proxy"] = True

        def work():
            ctx, last = p["ctx"], [0.0]
            out = ctx.work / "proxy.mp4"

            def progress(done):
                if time.time() - last[0] > 0.3:
                    last[0] = time.time()
                    self.emit("preview", {"id": pid, "kind": "proxy", "progress": round(done, 3)})

            job = Ctx(ctx.src, ctx.ext, "mp4", ctx.work, "proxy", {}, progress, ctx.cancel)
            sound = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "96k", "-ac", 2] if p["info"]["audio"] else ["-an"]
            try:
                media._ffmpeg(job, ["-i", ctx.src], ["-map", "0:v:0", *sound, "-sn", "-dn", "-vf",
                              f"{SQUARE},scale=-2:'min(480,ih)',fps={min(30, media.frame_rate(p['info']['video'])):.3f}",
                              "-c:v", "libx264", "-preset", "ultrafast", "-crf", 27, "-g", 15, "-pix_fmt", "yuv420p",
                              "-movflags", "+faststart"], p["info"]["duration"], out)
                self.emit("preview", {"id": pid, "kind": "proxy", "progress": 1, "url": out.as_uri()})
            except Cancelled:
                pass
            except Exception as e:  # noqa: BLE001 —— 没有预览也能编辑，只是不能播放
                self.emit("preview", {"id": pid, "kind": "proxy", "error": friendly(e)})

        threading.Thread(target=work, daemon=True).start()

    def close(self, pid: str) -> None:
        with self.lock:
            p = self.open_ones.pop(pid, None)
        if p:
            p["ctx"].cancel.set()
            threading.Thread(target=_remove, args=(p["ctx"].work,), daemon=True).start()

    def shutdown(self) -> None:
        with self.lock:
            left, self.open_ones = list(self.open_ones.values()), {}
        for p in left:
            p["ctx"].cancel.set()
        for p in left:
            _remove(p["ctx"].work)
