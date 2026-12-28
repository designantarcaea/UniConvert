"""使用电脑上已装的 Microsoft Office 或 WPS 来转换。

实际操作在单独的进程里进行（见 office_worker.py）：Office 弹出对话框或卡住时，可以放弃它并改用 LibreOffice。
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import time
import winreg
from ctypes import wintypes
from pathlib import Path
from typing import Optional

from . import settings
from .engines import ConvertError, Ctx, kill_tree

PROGIDS = {
    "word": ("Word.Application", "KWps.Application", "wps.Application"),
    "excel": ("Excel.Application", "Ket.Application", "et.Application"),
    "ppt": ("PowerPoint.Application", "KWpp.Application", "wpp.Application"),
}
NAMES = {"ms": "Microsoft Office", "wps": "WPS Office"}
MS_EXE = {"winword.exe", "excel.exe", "powerpnt.exe"}
WPS_EXE = {"wps.exe", "et.exe", "wpp.exe", "ksolaunch.exe", "wpsoffice.exe"}
# (能读取, 能写出)。WPS 对 ODF 和 PDF 的支持随版本变化，不用它处理这些
ROUTES = {
    ("word", "ms"): ({"doc", "docx", "odt", "rtf"}, {"pdf", "docx", "odt", "rtf", "txt"}),
    ("word", "wps"): ({"doc", "docx", "rtf"}, {"pdf", "docx", "rtf"}),
    ("excel", "ms"): ({"xls", "xlsx", "xlsm", "ods"}, {"pdf", "xlsx", "ods"}),
    ("excel", "wps"): ({"xls", "xlsx", "xlsm"}, {"pdf", "xlsx"}),
    ("ppt", "ms"): ({"ppt", "pptx", "odp"}, {"pdf", "pptx", "odp"}),
    ("ppt", "wps"): ({"ppt", "pptx"}, {"pdf", "pptx"}),
}
MAIN_WINDOWS = {"OpusApp", "XLMAIN", "PPTFrameClass", "PP12FrameClass"}
START_LIMIT, WORK_LIMIT = 90, 600
_broken: set[str] = set()  # 本次运行中打不开的程序，不再反复等它


class Failed(Exception):
    pass


def _server(progid: str) -> Optional[Path]:
    """ProgID → 实际会启动的程序。卸载后残留的登记会被忽略。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{progid}\CLSID") as k:
            clsid = winreg.QueryValueEx(k, None)[0]
    except OSError:
        return None
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32", 0, winreg.KEY_READ | view) as k:
                m = re.match(r'\s*"([^"]+)"|\s*(.+?\.exe)', os.path.expandvars(winreg.QueryValueEx(k, None)[0]), re.I)
        except OSError:
            continue
        if m and Path(m[1] or m[2]).is_file():
            return Path(m[1] or m[2])
    return None


def _version(progid: str) -> int:
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{progid}\CurVer") as k:
            return int(winreg.QueryValueEx(k, None)[0].rsplit(".", 1)[1])
    except (OSError, ValueError, IndexError):
        return 0


def providers(kind: str) -> list[dict]:
    """已安装的程序，Microsoft Office 在前。以实际程序为准：WPS 可能会把自己登记成 Word。"""
    found = {}
    for progid in PROGIDS[kind]:
        exe = _server(progid)
        name = exe.name.lower() if exe else ""
        vendor = "ms" if name in MS_EXE else "wps" if name in WPS_EXE else None
        if vendor and vendor not in found:
            found[vendor] = {"kind": kind, "vendor": vendor, "progid": progid, "exe": exe.name, "version": _version(progid)}
    return [found[v] for v in ("ms", "wps") if v in found]


def names() -> list[str]:
    vendors = {p["vendor"] for k in PROGIDS for p in providers(k)}
    return [NAMES[v] for v in ("ms", "wps") if v in vendors]


def plan(ext: str, target: str) -> list[dict]:
    """能完成这次转换的程序，按优先顺序。"""
    if not settings.load()["use_office"]:
        return []
    out = []
    for kind in PROGIDS:
        for p in providers(kind):
            reads, writes = ROUTES[kind, p["vendor"]]
            pdf_to_word = ext == "pdf" and target == "docx" and kind == "word" and p["vendor"] == "ms" and p["version"] >= 15
            if p["progid"] not in _broken and (pdf_to_word or (ext in reads and target in writes and ext != target)):
                out.append(p)
    return sorted(out, key=lambda p: p["vendor"] != "ms")


# ---------- 进程 ----------
def _pids(exe: str) -> set[int]:
    import psutil
    return {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == exe.lower()}


def _has_user_window(pid: int, vendor: str) -> bool:
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32 = ctypes.windll.user32
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
            name = ctypes.create_unicode_buffer(100)
            user32.GetClassNameW(hwnd, name, 100)
            if vendor == "wps" or name.value in MAIN_WINDOWS:
                found.append(name.value)
        return True

    ctypes.windll.user32.EnumWindows(each, 0)
    return bool(found)


def _stop_leftovers(p: dict, before: set[int]) -> None:
    """只结束由我们启动、在后台自动化模式下运行、且没有用户窗口的进程，绝不影响用户打开的文档。"""
    import psutil
    for pid in _pids(p["exe"]) - before:
        try:
            line = " ".join(psutil.Process(pid).cmdline()).lower()
        except psutil.Error:
            continue
        if ("-embedding" in line or "/automation" in line) and not _has_user_window(pid, p["vendor"]):
            kill_tree(pid)


def _log(text: str) -> None:
    """只记录程序和错误，不记录文件名，方便用户反馈问题。"""
    path = settings.data_dir() / "office.log"
    try:
        old = path.read_text("utf-8").splitlines()[-150:] if path.exists() else []
        path.write_text("\n".join(old + [f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}"]) + "\n", "utf-8")
    except OSError:
        pass


def worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--office-worker"]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "run.py"), "--office-worker"]


def convert(ctx: Ctx, p: dict, src: Path, target: str, out: Path) -> Path:
    """用程序 p 转换。失败时抛出 Failed（可以换别的办法）；文件有密码时抛出 ConvertError。"""
    folder = ctx.work / f"native-{p['vendor']}"
    folder.mkdir(exist_ok=True)
    job, status = folder / "job.json", folder / "status.json"
    before = _pids(p["exe"])
    job.write_text(json.dumps({**p, "src": str(src), "ext": src.suffix[1:].lower(), "target": target, "out": str(out),
                               "status": str(status), "shared": bool(before)}), "utf-8")
    status.unlink(missing_ok=True)
    t0 = time.monotonic()
    proc = subprocess.Popen([*worker_command(), str(job)], creationflags=subprocess.CREATE_NO_WINDOW,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    state, started, late = {}, None, ""
    try:
        while proc.poll() is None:
            ctx.check()
            state = _status(status) or state
            if state.get("stage") and started is None:
                started = time.monotonic()
            if started is None and time.monotonic() - t0 > START_LIMIT:
                late = "启动超时"
            elif started and time.monotonic() - started > WORK_LIMIT:
                late = "转换超时"
            if late:
                break
            time.sleep(0.15)
        state = _status(status) or state
    finally:
        done = proc.poll() is not None and state.get("stage") == "done"
        if proc.poll() is None:
            kill_tree(proc.pid)
            proc.wait()
        if not done:
            _stop_leftovers(p, before)
    label = f"{NAMES[p['vendor']]} {p['progid']} {p['version'] or ''} {src.suffix[1:]}→{target}"
    good = out.is_file() and out.stat().st_size and _looks_right(out, target)
    if done and good:
        _log(f"成功 {label} {time.monotonic() - t0:.1f}s")
        return out
    out.unlink(missing_ok=True)
    error = late or state.get("error") or ("结果文件无效" if done else f"进程异常退出（{proc.returncode}）")
    _log(f"失败 {label} 阶段={state.get('stage')} {error}")
    if state.get("password"):
        raise ConvertError("这个文件设有密码，请先解除密码。")
    if started is None or late:
        _broken.add(p["progid"])
    raise Failed(error)


def _status(path: Path) -> dict:
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _looks_right(path: Path, target: str) -> bool:
    with open(path, "rb") as f:
        head = f.read(4)
    if target == "pdf":
        return head == b"%PDF"
    return head[:2] == b"PK" if target in ("docx", "xlsx", "pptx", "odt", "ods", "odp") else bool(head)
