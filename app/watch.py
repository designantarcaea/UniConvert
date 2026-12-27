"""自动转换文件夹：应用打开期间，新放进去的文件按设定的格式自动转换。"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from . import formats, i18n, settings
from .jobs import Manager, new_id

SEEN = "watch-seen.json"
OUT_NAME = "已转换"


class Watcher:
    def __init__(self, manager: Manager, interval: float = 2.0):
        self.m, self.interval = manager, interval
        self.lock = threading.RLock()
        self.seen: dict[str, dict[str, list]] = settings.load_named(SEEN, {})
        self.pending: dict[str, tuple] = {}
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def add(self, folder: str, target: str) -> dict:
        path = Path(folder)
        if not path.is_dir():
            raise ValueError("文件夹不存在。")
        if not any(target in ts for ts in formats.TARGETS.values()):
            raise ValueError("不支持这种格式。")
        with self.lock:
            rules = settings.load()["watch"]
            if any(os.path.normcase(r["folder"]) == os.path.normcase(str(path)) and r["target"] == target for r in rules):
                raise ValueError("这条规则已经存在。")
            rule = {"id": new_id(), "folder": str(path), "target": target, "enabled": True}
            # 已有的文件不动，只处理以后新放进来的
            self.seen[rule["id"]] = {n: sig for n, sig in self._scan(rule).items()}
            settings.save_named(SEEN, self.seen)
            settings.save({"watch": rules + [rule]})
        return rule

    def update(self, rid: str, enabled: bool) -> None:
        with self.lock:
            rules = settings.load()["watch"]
            for r in rules:
                if r["id"] == rid:
                    if enabled and not r["enabled"]:  # 停用期间放进来的文件不补做
                        self.seen[rid] = self._scan(r)
                    r["enabled"] = enabled
            settings.save({"watch": rules})
            settings.save_named(SEEN, self.seen)

    def remove(self, rid: str) -> None:
        with self.lock:
            settings.save({"watch": [r for r in settings.load()["watch"] if r["id"] != rid]})
            self.seen.pop(rid, None)
            settings.save_named(SEEN, self.seen)

    @staticmethod
    def _scan(rule: dict) -> dict[str, list]:
        out = {}
        try:
            with os.scandir(rule["folder"]) as entries:
                for e in entries:
                    ext = formats.ext_of(e.name)
                    if e.is_file() and formats.canon(ext) != rule["target"] and rule["target"] in formats.targets_for(ext):
                        st = e.stat()
                        out[e.name] = [st.st_size, int(st.st_mtime)]
        except OSError:
            pass  # 文件夹暂时不可用（例如 U 盘已拔出）
        return out

    def _loop(self) -> None:
        while not self.stop.wait(self.interval):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 —— 监视线程不能因一次意外而停掉
                pass

    def tick(self) -> None:
        with self.lock:
            changed = False
            for rule in settings.load()["watch"]:
                if not rule["enabled"]:
                    continue
                seen = self.seen.setdefault(rule["id"], {})
                ready = []
                for name, sig in self._scan(rule).items():
                    if seen.get(name) == sig:
                        continue
                    path = os.path.join(rule["folder"], name)
                    key = rule["id"] + name
                    if self.pending.get(key) == tuple(sig) and _unlocked(path):  # 大小不再变化 = 已复制完
                        ready.append(path)
                        seen[name] = sig
                        self.pending.pop(key)
                        changed = True
                    else:
                        self.pending[key] = tuple(sig)
                if ready:
                    self._convert(rule, ready)
            if changed:
                settings.save_named(SEEN, self.seen)

    def _convert(self, rule: dict, paths: list[str]) -> None:
        with self.m.lock:
            title = f"自动转换：{Path(rule['folder']).name}"
            s = next((s for s in self.m.sessions if s.get("rule") == rule["id"] and len(s["items"]) < 200), None)
            if not s:
                s = self.m.create(title)
                s["rule"] = rule["id"]
            items = [self.m._item(p, rule["target"], {}, formats.category(formats.ext_of(p))) for p in paths]
            s["items"] += items
            self.m.emit("items", {"id": s["id"], "items": [dict(i) for i in s["items"]]})
        self.m.start([i["id"] for i in items], str(Path(rule["folder"]) / i18n.ui(OUT_NAME)))


def _unlocked(path: str) -> bool:
    try:
        with open(path, "rb"):
            return True
    except OSError:
        return False
