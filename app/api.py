"""界面能调用的全部功能。每个方法返回 {ok, data} 或 {ok: False, error}。"""
from __future__ import annotations

import base64
import functools
import io
import os
import re
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

from . import VERSION, formats, i18n, native, settings, shell, tools, update
from .engines import ConvertError, color, fx
from .jobs import Manager, friendly
from .preview import Previews
from .watch import Watcher

EDITABLE = {"layout": {"desktop", "list"}, "theme": {"system", "light", "dark"},
            "language": {"auto", "zh-CN", "zh-TW"}, "output_mode": {"beside", "folder"}}
SWITCHES = {"auto_update", "use_office"}


def public(fn):
    @functools.wraps(fn)
    def wrapper(self, *args):
        try:
            return {"ok": True, "data": fn(self, *args)}
        except (ConvertError, ValueError) as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": friendly(e)}
    return wrapper


class Emitter:
    """把事件攒成小批再送到界面，避免大量进度更新拖慢转换。"""

    def __init__(self):
        self.events: list = []
        self.cond = threading.Condition()
        self.send = None
        threading.Thread(target=self._loop, daemon=True).start()

    def __call__(self, kind: str, data: dict) -> None:
        with self.cond:
            if kind == "item":  # 同一任务只保留最新状态；进度更新不带参数，所以要和之前的合并
                old = next((e[1]["item"] for e in self.events if e[0] == "item" and e[1]["item"]["id"] == data["item"]["id"]), {})
                data = {**data, "item": {**old, **data["item"]}}
                self.events = [e for e in self.events if not (e[0] == "item" and e[1]["item"]["id"] == data["item"]["id"])]
            self.events.append((kind, data))
            self.cond.notify()

    def _loop(self) -> None:
        while True:
            with self.cond:
                while not self.events or not self.send:
                    self.cond.wait(1)
                batch, self.events = self.events, []
            try:
                self.send(batch)
            except Exception:  # noqa: BLE001 —— 窗口正在关闭
                pass
            time.sleep(0.05)


class Api:
    def __init__(self, dialogs=None):
        self._emit = Emitter()
        self._jobs = Manager(self._emit)
        self._watch = Watcher(self._jobs)
        self._dialogs = dialogs
        self._update = update.Updater(self._emit)
        self._previews = Previews(self._emit)
        self._lang = i18n.resolve(settings.load()["language"])

    # ---------- 启动 ----------
    @public
    def boot(self):
        return {"settings": settings.load(), "lang": self._lang, "sessions": self._jobs.snapshot(), "tools": tools.info(),
                "office": native.names(), "effects": color.EFFECTS, "fx": fx.SCALE,
                "groups": formats.GROUPS, "watchTargets": sorted({t for ts in formats.TARGETS.values() for t in ts}),
                "targets": {e: formats.targets_for(e) for e in formats.CATEGORY},
                "categoryNames": formats.CATEGORY_NAMES, "version": VERSION, "tw": i18n.table()}

    @public
    def ocr_languages(self):
        from .engines import ocr
        return ocr.languages()

    # ---------- 会话和文件 ----------
    @public
    def new_session(self):
        return self._jobs.create()["id"]

    @public
    def delete_session(self, sid):
        self._jobs.delete(sid)

    @public
    def add(self, sid, paths):
        return self._jobs.add_paths(sid, [str(p) for p in paths])

    @public
    def add_external(self, paths, target=None):
        """右键菜单传来的文件：新建会话、设好格式，返回可以直接开始的任务。"""
        sid = self._jobs.create()["id"]
        r = self._jobs.add_paths(sid, [str(p) for p in paths])
        if target:
            self._jobs.edit(r["ids"], target, None)
        with self._jobs.lock:
            go = [i["id"] for i in self._jobs.session(sid)["items"] if target and i["target"] == target]
        return {"session": sid, "start": go, "skipped": r["skipped"]}

    @public
    def pick_files(self, kind=""):
        return self._dialogs.files(kind)

    @public
    def pick_folder(self):
        return self._dialogs.folder()

    @public
    def edit(self, ids, target, opts):
        self._jobs.edit(ids, target, opts)

    @public
    def remove(self, ids):
        self._jobs.remove(ids)

    @public
    def start(self, ids):
        self._jobs.start(ids)

    @public
    def cancel(self, ids):
        self._jobs.cancel(ids)

    @public
    def tool_job(self, sid, kind, paths, opts, name=""):
        if kind not in ("merge", "split", "ocr"):
            raise ConvertError("未知的操作。")
        self._jobs.tool_job(sid, kind, paths, opts, name)

    def _output(self, iid) -> Path:
        with self._jobs.lock:
            out = self._jobs.find(iid)[1]["output"]
        if not out or not Path(out).exists():
            raise ConvertError("文件已被移动或删除。")
        return Path(out)

    @public
    def open_output(self, iid):
        os.startfile(self._output(iid))

    @public
    def reveal_output(self, iid):
        subprocess.Popen(f'explorer /select,"{self._output(iid)}"')

    # ---------- 设置 ----------
    @public
    def save_settings(self, changes):
        clean = {}
        for k, v in changes.items():
            if k in EDITABLE and v in EDITABLE[k]:
                clean[k] = v
            elif k == "output_dir" and isinstance(v, str) and (v == "" or Path(v).is_dir()):
                clean[k] = v
            elif k in SWITCHES and isinstance(v, bool):
                clean[k] = v
            elif k == "ocr_language" and isinstance(v, str):
                clean[k] = v
            else:
                raise ConvertError("设置无效，或文件夹不存在。")
        if clean.get("output_mode") == "folder" and not (clean.get("output_dir") or settings.load()["output_dir"]):
            raise ConvertError("请先选择文件夹。")
        settings.save(clean)
        self._lang = i18n.resolve(settings.load()["language"])
        if "language" in clean and settings.load()["context_menu"]:
            self._register()
        if self._dialogs and ("theme" in clean or "language" in clean):
            self._dialogs.restyle()
        return {"settings": settings.load(), "lang": self._lang}

    def _register(self):
        shell.register(i18n.tr("转换为", self._lang), i18n.tr("更多选项…", self._lang))

    @public
    def set_context_menu(self, on):
        self._register() if on else shell.unregister()
        return settings.save({"context_menu": bool(on)})

    @public
    def install_tools(self, names):
        self._jobs.install_tools(names)

    @public
    def cancel_install(self, name):
        self._jobs.cancel_install(name)

    # ---------- 视频编辑 ----------
    @public
    def video_open(self, path):
        return self._previews.open(path)

    @public
    def video_frame(self, pid, at):
        return self._previews.frame(pid, at)

    @public
    def video_strip(self, pid, count):
        self._previews.strip(pid, count)

    @public
    def video_proxy(self, pid):
        self._previews.proxy(pid)

    @public
    def video_close(self, pid):
        self._previews.close(pid)

    @public
    def image_preview(self, path):
        """图片的小图，用来预览颜色效果。界面不能直接显示 HEIC、TIFF 等格式，所以统一在这里生成。"""
        from .engines import images
        ext = formats.ext_of(path)
        if formats.category(ext) != "image":
            raise ConvertError("请选择图片。")
        im = images.ImageOps.exif_transpose(images.open_image(Path(path), ext, 900 if ext == "svg" else None))
        im.thumbnail((900, 560))
        im = images.to_srgb(im)
        out = io.BytesIO()
        (im if im.mode in ("RGB", "RGBA", "L", "LA") else im.convert("RGBA")).save(out, "PNG")
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()

    @public
    def load_subtitles(self, path):
        """读取字幕文件，返回 [[开始, 结束, 文字]]。"""
        from .engines import misc, read_text
        ext = formats.ext_of(path)
        if formats.category(ext) != "subtitle":
            raise ConvertError("请选择 SRT、VTT、ASS 或 LRC 字幕文件。")
        cues = misc.parse_subs(read_text(Path(path)), formats.canon(ext))
        if len(cues) > 3000:
            raise ConvertError("字幕太多了（超过 3000 条）。")
        return [[round(a, 3), round(b, 3), re.sub(r"</?[biu]>", "", t)] for a, b, t in cues]

    @public
    def music_info(self, path):
        """配乐文件的名称、时长和能否试听。"""
        return self._previews.sound(path)

    @public
    def video_merge(self, sid, clips, target, opts, name=""):
        return self._jobs.video_merge(sid, clips, target, opts, name)

    # ---------- 更新 ----------
    @public
    def check_update(self):
        return self._update.check(manual=True)

    @public
    def download_update(self):
        self._update.download()

    @public
    def cancel_update(self):
        self._update.cancel.set()

    @public
    def install_update(self):
        n = self._jobs.busy()
        if n:
            raise ConvertError(f"还有 {n} 个文件正在转换，请等它们完成后再更新。")
        self._update.launch()
        self._dialogs.close()

    @public
    def skip_update(self):
        settings.save({"skip_version": self._update.info["version"]})

    @public
    def open_update_page(self):
        webbrowser.open(self._update.info["page"])

    # ---------- 自动转换 ----------
    @public
    def watch_add(self, folder, target):
        self._watch.add(folder, target)
        return settings.load()

    @public
    def watch_update(self, rid, enabled):
        self._watch.update(rid, bool(enabled))
        return settings.load()

    @public
    def watch_remove(self, rid):
        self._watch.remove(rid)
        return settings.load()

    # ---------- 供 Python 端使用 ----------
    def _external(self, message: dict) -> None:
        """来自右键菜单或命令行。Explorer 会为每个文件启动一次程序，这里合并成一批。"""
        paths = [p for p in message.get("paths", []) if os.path.exists(p)]
        target = message.get("to")
        with self._jobs.lock:
            box = self.__dict__.setdefault("_inbox", {})
            box.setdefault(target, []).extend(paths)
            if getattr(self, "_inbox_timer", None):
                self._inbox_timer.cancel()
            self._inbox_timer = threading.Timer(0.6, self._flush_inbox)
            self._inbox_timer.daemon = True
            self._inbox_timer.start()

    def _flush_inbox(self) -> None:
        with self._jobs.lock:
            box, self._inbox = self._inbox, {}
        for target, paths in box.items():
            if paths:
                self._emit("external", {"paths": paths, "to": target})

    def _shutdown(self) -> None:
        self._update.stop.set()
        self._update.cancel.set()
        self._watch.stop.set()
        self._previews.shutdown()
        self._jobs.shutdown()
