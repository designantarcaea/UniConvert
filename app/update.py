"""检查更新。只在用户点击后才下载安装包；自动检查每天最多一次，只读取版本信息（几 KB）。"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from . import VERSION, net, settings

REPO = "designantarcaea/UniConvert"
API = "https://api.github.com"
SITE = "https://github.com"
INTERVAL = 24 * 3600


def parse(tag: str) -> Optional[tuple[int, ...]]:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag or "")
    return tuple(map(int, m.groups())) if m else None


def installed() -> bool:
    """安装版旁边有卸载程序；免安装版和开发环境没有，只能去下载页面手动更新。"""
    return bool(getattr(sys, "frozen", False)) and (Path(sys.executable).parent / "unins000.exe").is_file()


def latest(attempts: int = 3) -> Optional[dict]:
    """有更新的版本时返回它的信息，否则返回 None。"""
    try:
        data = net.get_json(f"{API}/repos/{REPO}/releases/latest", attempts)
    except net.NotFound:  # 还没有发布过
        return None
    version = parse(data.get("tag_name", ""))
    if not version or version <= parse(VERSION):
        return None
    name = "%d.%d.%d" % version
    found = {"version": name, "page": f"{SITE}/{REPO}/releases/tag/{data['tag_name']}", "installed": installed(),
             "size": 0, "url": None, "sha256": None}
    for a in data.get("assets", []):
        digest, url = a.get("digest") or "", a.get("browser_download_url") or ""
        # 没有校验值，或不是本项目发布页上的文件，一律不自动安装
        if (a.get("name") == f"UniConvert-setup-{name}.exe" and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                and url.startswith(f"{SITE}/{REPO}/releases/download/")):
            found.update(size=a["size"], url=url, sha256=digest[7:])
    if not found["url"]:
        found["installed"] = False
    return found


class Updater:
    def __init__(self, emit: Callable[[str, dict], None]):
        self.emit = emit
        self.info: Optional[dict] = None
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.cancel = threading.Event()
        self.busy = False

    def start(self, first_delay: float = 6, every: float = 1800) -> None:
        def loop():
            wait = first_delay
            while not self.stop.wait(wait):
                wait = every
                cfg = settings.load()
                if cfg["auto_update"] and not 0 <= time.time() - cfg["last_check"] < INTERVAL:
                    try:
                        self.check(manual=False)
                    except Exception:  # noqa: BLE001 —— 自动检查失败时不打扰用户，下次再试
                        pass

        threading.Thread(target=loop, daemon=True).start()

    def check(self, manual: bool) -> Optional[dict]:
        found = latest(3 if manual else 1)
        settings.save({"last_check": time.time()})
        if found and (manual or found["version"] != settings.load()["skip_version"]) and not self.busy:
            self.info = found
            self.emit("update", {"state": "available", **self._public()})
        return self._public() if found else None

    def _public(self) -> dict:
        return {k: self.info[k] for k in ("version", "size", "installed")} if self.info else {}

    def _file(self) -> Path:
        return settings.data_dir() / "downloads" / f"UniConvert-setup-{self.info['version']}.exe"

    def download(self) -> None:
        with self.lock:
            if self.busy or not self.info or not self.info["installed"]:
                return
            self.busy = True
            self.cancel.clear()
        threading.Thread(target=self._download, daemon=True).start()

    def _download(self) -> None:
        last = [0.0]

        def progress(done, total):
            if time.time() - last[0] > 0.2:
                last[0] = time.time()
                self.emit("update", {"state": "downloading", "done": done, "total": total or self.info["size"], **self._public()})

        try:
            progress(0, self.info["size"])
            net.download(self.info["url"], self._file(), self.info["sha256"], progress, self.cancel.is_set)
            result = {"state": "ready"}
        except net.Cancelled:
            result = {"state": "available"}
        except (net.DownloadError, OSError) as e:
            result = {"state": "available", "error": str(e)}
        self.busy = False
        self.emit("update", {**result, **self._public()})

    def launch(self) -> None:
        """运行安装程序。它会等本应用退出后再覆盖文件，完成后重新打开应用。"""
        setup = self._file()
        if not setup.is_file() or net.sha256_of(setup) != self.info["sha256"]:  # 下载之后可能被改动
            setup.unlink(missing_ok=True)
            raise net.DownloadError("安装包已损坏，请重新下载。")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
        subprocess.Popen([str(setup), "/SILENT", "/NORESTART", "/UPDATE"], env=env, close_fds=True)

    def clean(self) -> None:
        """删掉已经装好的旧安装包。"""
        for f in (settings.data_dir() / "downloads").glob("UniConvert-setup-*.exe*"):
            v = re.search(r"setup-(\d+\.\d+\.\d+)\.exe", f.name)
            if v and parse(v[1]) <= parse(VERSION):
                try:
                    f.unlink()
                except OSError:
                    pass
