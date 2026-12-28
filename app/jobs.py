"""会话、任务和转换队列。Python 端保存唯一的状态，界面只负责显示。"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from . import convert, formats, i18n, native, settings, tools
from .engines import ConvertError, Ctx, NeedTool
from .net import Cancelled, DownloadError

HISTORY = "history.json"
MAX_SESSIONS = 60
WORKERS = 3
ACTIVE = ("queued", "running", "need_tool")
OPTION_KEYS = {
    "quality", "max_side", "target_mb", "background", "strip_metadata", "start", "end", "height", "fps", "mute",
    "audio_kbps", "sample_rate", "mono", "dpi", "pages", "ocr", "ocr_language", "mode", "every",
    "rotate", "flip_h", "flip_v", "crop", "speed", "volume", "subs", "music", "tone", "fx",
}
CLIP_KEYS = {"start", "end", "mute", "rotate", "flip_h", "flip_v", "crop", "speed", "volume", "subs", "tone", "fx"}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class Manager:
    def __init__(self, emit: Callable[[str, dict], None]):
        self.emit = emit
        self.lock = threading.RLock()
        self.wake = threading.Condition(self.lock)
        self.sessions: list[dict] = self._load()
        self.queue: list[tuple[str, str]] = []
        self.cancels: dict[str, threading.Event] = {}
        self.heavy = {"ffmpeg": threading.Semaphore(1), "libreoffice": threading.Semaphore(1)}
        self.installs: dict[str, dict] = {}
        self.stopping = False
        self._save_timer: Optional[threading.Timer] = None
        for _ in range(WORKERS):
            threading.Thread(target=self._worker, daemon=True).start()

    # ---------- 保存 ----------
    def _load(self) -> list[dict]:
        sessions = settings.load_named(HISTORY, [])
        if not isinstance(sessions, list):
            return []
        for s in sessions:
            for it in s["items"]:
                if it["status"] in ACTIVE:
                    it.update(status="ready", progress=0, message="上次没有完成")
        return sessions

    def _save_soon(self) -> None:
        with self.lock:
            if self._save_timer:
                return
            self._save_timer = threading.Timer(0.8, self.save_now)
            self._save_timer.daemon = True
            self._save_timer.start()

    def save_now(self) -> None:
        with self.lock:
            self._save_timer = None
            settings.save_named(HISTORY, [s for s in self.sessions if s["items"]][:MAX_SESSIONS])

    # ---------- 会话 ----------
    def snapshot(self) -> list[dict]:
        with self.lock:
            return [dict(s, items=[dict(i) for i in s["items"]]) for s in self.sessions]

    def session(self, sid: str) -> dict:
        for s in self.sessions:
            if s["id"] == sid:
                return s
        raise ConvertError("找不到这个会话。")

    def create(self, title: str = "") -> dict:
        with self.lock:
            s = {"id": new_id(), "title": title, "created": time.time(), "items": []}
            self.sessions.insert(0, s)
            self.emit("session", dict(s, items=[]))
            return s

    def delete(self, sid: str) -> None:
        with self.lock:
            for it in self.session(sid)["items"]:
                self._cancel(it)
            self.sessions = [s for s in self.sessions if s["id"] != sid]
            self.emit("session_deleted", {"id": sid})
            self._save_soon()

    def _touch(self, s: dict) -> None:
        if not s["title"] and s["items"]:
            first = Path(s["items"][0]["name"]).name
            s["title"] = first if len(s["items"]) == 1 else f"{first} 等 {len(s['items'])} 个文件"
            self.emit("session_title", {"id": s["id"], "title": s["title"]})
        self._save_soon()

    # ---------- 文件 ----------
    def add_paths(self, sid: str, paths: list[str]) -> dict:
        """加入文件；文件夹会展开（含子文件夹）。返回加入数量和跳过的文件。"""
        files, skipped = [], []
        for p in map(Path, paths):
            if p.is_dir():
                found = (Path(root) / n for root, dirs, names in os.walk(p) for n in sorted(names))
                files += [f for f in found if formats.category(formats.ext_of(f))][:2000]
            elif p.is_file():
                (files if formats.category(formats.ext_of(p)) else skipped).append(p)
            else:
                skipped.append(p)
        remembered = settings.load()["last_target"]
        with self.lock:
            s = self.session(sid)
            have = {(i["src"], i["kind"]) for i in s["items"] if i["status"] == "ready"}
            added = []
            for f in files:
                if (str(f), "convert") in have:
                    continue
                d = formats.describe(str(f))
                last = remembered.get(d["category"])
                target = last if last in d["targets"] else d["target"]
                s["items"].append(self._item(str(f), target, {}, d["category"]))
                added.append(s["items"][-1]["id"])
            if len(s["items"]) == len(added) and len(files) > 1:
                s["title"] = ""
            self._touch(s)
            self.emit("items", {"id": sid, "items": [dict(i) for i in s["items"]]})
        return {"added": len(added), "ids": added, "skipped": [p.name for p in skipped]}

    @staticmethod
    def _item(src: str, target: str, opts: dict, cat: str, kind="convert", sources=None) -> dict:
        try:
            size = sum(os.path.getsize(p) for p in (sources or [src]))
        except OSError:
            size = 0
        return {"id": new_id(), "kind": kind, "src": src, "sources": sources, "name": Path(src).name, "size": size,
                "category": cat, "target": target, "opts": opts, "status": "ready", "progress": 0, "message": "",
                "output": None, "out_size": None, "needs": [], "added": time.time()}

    def find(self, iid: str) -> tuple[dict, dict]:
        for s in self.sessions:
            for it in s["items"]:
                if it["id"] == iid:
                    return s, it
        raise ConvertError("找不到这个任务。")

    def _push(self, sid: str, it: dict, light: bool = False) -> None:
        """light 用于频繁的进度更新：不带参数，因为里面可能有几千条字幕。"""
        self.emit("item", {"id": sid, "item": {k: v for k, v in it.items() if not (light and k == "opts")}})

    def edit(self, ids: list[str], target: Optional[str], opts: Optional[dict]) -> None:
        with self.lock:
            for iid in ids:
                s, it = self.find(iid)
                if it["status"] in ACTIVE:
                    continue
                if target and it["kind"] == "convert":
                    if target not in formats.targets_for(formats.ext_of(it["src"])):
                        continue
                    if target != it["target"]:
                        # 画质等参数随格式而变，要重置；裁切、字幕、颜色这些编辑内容必须留下
                        it["opts"] = {k: v for k, v in it["opts"].items() if k in CLIP_KEYS or k == "music"}
                        it.pop("skip_native", None)
                    it["target"] = target
                    remembered = settings.load()["last_target"]
                    if remembered.get(it["category"]) != target:
                        settings.save({"last_target": {**remembered, it["category"]: target}})
                if opts is not None:
                    it["opts"] = {k: v for k, v in opts.items() if k in OPTION_KEYS and v not in (None, "", False)}
                if it["status"] != "ready":  # 改了设置就可以重新转换
                    it.update(status="ready", progress=0, message="", output=None, out_size=None)
                self._push(s["id"], it)
            self._save_soon()

    def remove(self, ids: list[str]) -> None:
        with self.lock:
            for iid in ids:
                s, it = self.find(iid)
                self._cancel(it)
                s["items"].remove(it)
                self.emit("items", {"id": s["id"], "items": [dict(i) for i in s["items"]]})
            self._save_soon()

    # ---------- 开始与取消 ----------
    def start(self, ids: list[str], dest: Optional[str] = None) -> None:
        with self.lock:
            for iid in ids:
                s, it = self.find(iid)
                if it["status"] in ("queued", "running"):
                    continue
                it.update(progress=0, message="", output=None, out_size=None, dest=dest,
                          via="", needs=self._missing(it))
                it["status"] = "need_tool" if it["needs"] else "queued"
                if not it["needs"]:
                    self.cancels[iid] = threading.Event()
                    self.queue.append((s["id"], iid))
                self._push(s["id"], it)
            self.wake.notify_all()
            self._save_soon()

    @staticmethod
    def _needs(it: dict) -> list[str]:
        return tools.CATALOG and (formats.tools_needed(formats.ext_of(it["src"]), it["target"])
                                  if it["kind"] == "convert" else ["ffmpeg"] if it["kind"] == "vmerge" else [])

    def _missing(self, it: dict) -> list[str]:
        """还缺哪些工具。装了 Office 或 WPS 时先不要求 LibreOffice，它们失败了再提示。"""
        needs = tools.missing(self._needs(it))
        if "libreoffice" in needs and not it.get("skip_native"):
            step = formats.office_step(formats.ext_of(it["src"]), it["target"])
            if step and native.plan(*step):
                needs.remove("libreoffice")
        return needs

    def _cancel(self, it: dict) -> None:
        if it["id"] in self.cancels:
            self.cancels[it["id"]].set()
        self.queue = [q for q in self.queue if q[1] != it["id"]]
        if it["status"] in ("queued", "need_tool"):
            it.update(status="cancelled", message="已取消", needs=[])

    def cancel(self, ids: list[str]) -> None:
        with self.lock:
            for iid in ids:
                s, it = self.find(iid)
                self._cancel(it)
                self._push(s["id"], it)
            self._save_soon()

    def tool_job(self, sid: str, kind: str, paths: list[str], opts: dict, name: str = "") -> None:
        """PDF 工具：merge 用多个来源；split 和 ocr 每个文件一个任务。"""
        opts = {k: v for k, v in opts.items() if k in OPTION_KEYS and v not in (None, "")}
        paths = [p for p in paths if Path(p).is_file()]
        for p in paths:
            ext = formats.ext_of(p)
            if ext != "pdf" and (kind == "split" or formats.category(ext) != "image"):
                raise ConvertError(f"不能用于这个文件：{Path(p).name}")
        if not paths or (kind == "merge" and len(paths) < 2):
            raise ConvertError("请至少选择两个文件。" if kind == "merge" else "请先选择文件。")
        with self.lock:
            s = self.session(sid)
            if kind == "merge":
                it = self._item(paths[0], "pdf", opts, "pdf", "merge", paths)
                it["name"] = (name.strip() or f"{formats.stem_of(paths[0])}_" + i18n.ui("合并"))
                made = [it]
            else:
                made = [self._item(p, "pdf" if kind == "split" else "txt",
                                   {**opts, **({"ocr": True} if kind == "ocr" else {})},
                                   formats.category(formats.ext_of(p)), kind) for p in paths]
            s["items"] += made
            self._touch(s)
            self.emit("items", {"id": sid, "items": [dict(i) for i in s["items"]]})
        self.start([i["id"] for i in made])

    def video_merge(self, sid: str, clips: list[dict], target: str, opts: dict, name: str = "") -> str:
        """合并视频。clips 是 [{path, edit}]，按顺序。返回任务编号。"""
        paths = [str(c.get("path", "")) for c in clips]
        if len(paths) < 2:
            raise ConvertError("请至少选择两个视频。")
        if target not in formats.VIDEO_OUT or target == "gif":
            raise ConvertError("不支持这种格式。")
        for p in paths:
            if formats.category(formats.ext_of(p)) != "video" or not Path(p).is_file():
                raise ConvertError(f"不能用于这个文件：{Path(p).name}")
        edits = [{k: v for k, v in (c.get("edit") or {}).items() if k in CLIP_KEYS and v not in (None, "", False)} for c in clips]
        keep = {k: v for k, v in opts.items() if k in ("canvas", "quality", "target_mb", "music") and v not in (None, "")}
        with self.lock:
            s = self.session(sid)
            it = self._item(paths[0], target, {**keep, "clips": edits}, "video", "vmerge", paths)
            it["name"] = name.strip() or f"{formats.stem_of(paths[0])}_" + i18n.ui("合并")
            s["items"].append(it)
            self._touch(s)
            self.emit("items", {"id": sid, "items": [dict(i) for i in s["items"]]})
        self.start([it["id"]])
        return it["id"]

    # ---------- 辅助工具 ----------
    def install_tools(self, wanted: list[str]) -> None:
        for t in wanted:
            with self.lock:
                if t not in tools.CATALOG or t in self.installs:
                    continue
                self.installs[t] = {"cancel": threading.Event()}
            threading.Thread(target=self._install, args=(t,), daemon=True).start()

    def cancel_install(self, tool: str) -> None:
        with self.lock:
            if tool in self.installs:
                self.installs[tool]["cancel"].set()

    def _install(self, tool: str) -> None:
        stop, last = self.installs[tool]["cancel"], [0.0]

        def progress(done, total):
            if time.time() - last[0] > 0.2 or done == total:
                last[0] = time.time()
                self.emit("tool", {"id": tool, "state": "unpacking" if total and done >= total else "downloading",
                                   "done": done, "total": total or tools.CATALOG[tool]["size"]})

        self.emit("tool", {"id": tool, "state": "downloading", "done": 0, "total": tools.CATALOG[tool]["size"]})
        try:
            tools.install(tool, progress, stop.is_set)
            state, msg = "ready", ""
        except Cancelled:
            state, msg = "cancelled", ""
        except (DownloadError, OSError) as e:
            state, msg = "error", friendly(e)
        with self.lock:
            self.installs.pop(tool, None)
            waiting = [it for s in self.sessions for it in s["items"]
                       if it["status"] == "need_tool" and tool in it["needs"]]
            if state == "ready":
                self.start_waiting(waiting)
        self.emit("tool", {"id": tool, "state": state, "message": msg, "tools": tools.info()})

    def start_waiting(self, waiting: list[dict]) -> None:
        for it in waiting:
            it["needs"] = self._missing(it)
            if it["needs"]:
                self._push(self.find(it["id"])[0]["id"], it)
            else:
                self.start([it["id"]], it.get("dest"))

    # ---------- 执行 ----------
    def _worker(self) -> None:
        while True:
            with self.wake:
                while not self.queue and not self.stopping:
                    self.wake.wait()
                if self.stopping:
                    return
                sid, iid = self.queue.pop(0)
                try:
                    _, it = self.find(iid)
                except ConvertError:
                    continue
                cancel = self.cancels.setdefault(iid, threading.Event())
            self._run(sid, it, cancel)

    def _set(self, sid: str, it: dict, **changes) -> None:
        with self.lock:
            it.update(changes)
            self._push(sid, it)

    def _run(self, sid: str, it: dict, cancel: threading.Event) -> None:
        src, last = Path(it["src"]), [0.0]
        gates = [self.heavy[t] for t in ("ffmpeg", "libreoffice") if t in self._needs(it)]
        work = None
        try:
            for g in gates:
                while not g.acquire(timeout=0.3):
                    if cancel.is_set():
                        gates = gates[:gates.index(g)]
                        raise Cancelled()
        except Cancelled:
            for g in gates:
                g.release()
            self._set(sid, it, status="cancelled", message="已取消", progress=0)
            return
        try:
            self._set(sid, it, status="running", started=time.time())
            missing = next((p for p in (it["sources"] or [it["src"]]) if not Path(p).is_file()), None)
            if missing:
                raise ConvertError(f"文件不存在，可能已被移动或删除：{Path(missing).name}")
            work = Path(tempfile.mkdtemp(prefix="uc-"))

            def progress(p: float) -> None:
                if time.time() - last[0] > 0.12:
                    last[0] = time.time()
                    with self.lock:
                        it["progress"] = round(p, 4)
                        self._push(sid, it, light=True)

            stem = it["name"] if it["kind"] in ("merge", "vmerge") else formats.stem_of(src)
            ctx = Ctx(src, formats.ext_of(src), it["target"], work, _safe_name(stem), dict(it["opts"]), progress, cancel)
            if it.get("skip_native"):
                ctx.opts["skip_native"] = True
            if ctx.opts.get("ocr") and not ctx.opts.get("ocr_language"):
                ctx.opts["ocr_language"] = settings.load()["ocr_language"]
            outputs = self._engine(it, ctx)
            ctx.check()
            size = sum(f.stat().st_size for p in outputs for f in ([p] if p.is_file() else p.rglob("*")) if f.is_file())
            label = i18n.ui("拆分") if it["kind"] == "split" else it["target"]
            final = convert.place(outputs, self._dest(it, src), ctx.stem, label)[0]
            self._set(sid, it, status="done", progress=1, output=str(final), out_size=size,
                      count=len(outputs), finished=time.time(), via=ctx.via)
        except Cancelled:
            self._set(sid, it, status="cancelled", message="已取消", progress=0)
        except NeedTool as e:  # Office 或 WPS 没能完成，装好 LibreOffice 后直接用它
            self._set(sid, it, status="need_tool", needs=e.needs, message=str(e), progress=0, skip_native=True)
        except Exception as e:  # noqa: BLE001 —— 任何错误都要显示给用户，不能让队列停下
            self._set(sid, it, status="error", message=friendly(e), progress=0)
        finally:
            for g in gates:
                g.release()
            if work:
                _remove(work)
            with self.lock:
                self.cancels.pop(it["id"], None)
                self._save_soon()

    @staticmethod
    def _engine(it: dict, ctx: Ctx) -> list[Path]:
        if it["kind"] == "convert":
            return convert.run_engine(ctx)
        if it["kind"] == "vmerge":
            from .engines import media
            return media.merge(ctx, [Path(p) for p in it["sources"]])
        from .engines import ocr, pdfs
        if it["kind"] == "merge":
            return pdfs.merge(ctx, [Path(p) for p in it["sources"]])
        return pdfs.split(ctx) if it["kind"] == "split" else ocr.convert(ctx)

    @staticmethod
    def _dest(it: dict, src: Path) -> Path:
        if it.get("dest"):
            return Path(it["dest"])
        cfg = settings.load()
        return Path(cfg["output_dir"]) if cfg["output_mode"] == "folder" and cfg["output_dir"] else src.parent

    def busy(self) -> int:
        with self.lock:
            return sum(i["status"] in ("queued", "running") for s in self.sessions for i in s["items"])

    def shutdown(self) -> None:
        with self.lock:
            self.stopping = True
            for ev in self.cancels.values():
                ev.set()
            for i in self.installs.values():
                i["cancel"].set()
            self.wake.notify_all()
        deadline = time.time() + 6
        while self.cancels and time.time() < deadline:  # 等外部程序退出、临时文件清理完
            time.sleep(0.1)
        self.save_now()


def _safe_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")[:150] or "文件"


def _remove(path: Path) -> None:
    for _ in range(5):  # 外部程序刚退出时文件可能还被占用
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(0.4)


def friendly(e: Exception) -> str:
    if isinstance(e, (ConvertError, DownloadError)):
        return str(e)
    if isinstance(e, PermissionError):
        return "没有权限写入目标文件夹，或文件正被其他程序占用。"
    if isinstance(e, MemoryError):
        return "内存不足，文件太大了。"
    if isinstance(e, OSError) and getattr(e, "winerror", None) in (39, 112):
        return "磁盘空间不足。"
    if isinstance(e, OSError) and getattr(e, "winerror", None) == 206:
        return "文件路径太长，请换一个更短的位置。"
    return f"转换失败：{str(e)[:300] or type(e).__name__}"
