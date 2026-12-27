"""辅助工具：先找电脑上已有的，没有再按需下载（需用户同意）。"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable, Optional

from . import net, settings

# 版本和校验值固定写死：下载到的内容必须和测试过的一致。
CATALOG = {
    "ffmpeg": {
        "name": "FFmpeg", "version": "9.1", "purpose": "转换视频和音频",
        "source": "github.com/GyanD/codexffmpeg", "size": 119_500_000, "disk": 230_000_000,
        "url": "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
        "sha256": "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
        "keep": ("ffmpeg.exe", "ffprobe.exe", "LICENSE"),
    },
    "pandoc": {
        "name": "Pandoc", "version": "3.15", "purpose": "转换 Markdown、EPUB、Word 等文档",
        "source": "github.com/jgm/pandoc", "size": 46_300_000, "disk": 260_000_000,
        "url": "https://github.com/jgm/pandoc/releases/download/3.15/pandoc-3.15-windows-x86_64.zip",
        "sha256": "e2a4ef90759932b574f4e4afcf624b7f8b9b14cbba8744e86266a9096d351247",
        "keep": ("pandoc.exe", "COPYRIGHT.txt", "COPYING.rtf"),
    },
    "libreoffice": {
        "name": "LibreOffice", "version": "26.8.3", "purpose": "转换 Office 文件和 PDF 转 Word",
        "source": "documentfoundation.org", "size": 376_311_808, "disk": 1_600_000_000, 
        # 归档地址永久有效；镜像在新版发布后会失效，只用来轮换
        "url": "https://downloadarchive.documentfoundation.org/libreoffice/old/26.8.3.1/win/x86_64/LibreOffice_26.8.3.1_Win_x86-64.msi",
        "mirrors": ["https://download.documentfoundation.org/libreoffice/stable/26.8.3/win/x86_64/LibreOffice_26.8.3_Win_x86-64.msi"],
        "sha256": "0e6918c273eabbdbbd800ee0dacbbf130a14c13c2e4cec861b06dd59e015bf94",
    },
}

NO_WINDOW = subprocess.CREATE_NO_WINDOW
_locks = {k: threading.Lock() for k in CATALOG}


def tools_dir() -> Path:
    return settings.data_dir() / "tools"


def _candidates(tool: str) -> list[Path]:
    own = tools_dir() / tool
    if tool == "ffmpeg":
        return [own / "ffmpeg.exe"]
    if tool == "pandoc":
        return [own / "pandoc.exe", Path(os.environ.get("LOCALAPPDATA", "")) / "Pandoc" / "pandoc.exe",
                Path(os.environ.get("ProgramFiles", "")) / "Pandoc" / "pandoc.exe"]
    roots = [os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")]
    return [Path(r) / "LibreOffice" / "program" / "soffice.exe" for r in roots if r] + [
        own / "program" / "soffice.exe", own / "LibreOffice" / "program" / "soffice.exe"]


def find(tool: str) -> Optional[Path]:
    for c in _candidates(tool):
        if c.is_file():
            return c
    exe = shutil.which("soffice" if tool == "libreoffice" else tool)
    if exe and (tool != "ffmpeg" or (Path(exe).parent / "ffprobe.exe").is_file()):
        return Path(exe)
    return None


def find_edge() -> Optional[Path]:
    for r in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        p = Path(os.environ.get(r, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if p.is_file():
            return p
    return None


def missing(needed: list[str]) -> list[str]:
    return [t for t in needed if not find(t)]


def info() -> list[dict]:
    out = []
    for key, c in CATALOG.items():
        path = find(key)
        out.append({"id": key, "name": c["name"], "version": c["version"], "purpose": c["purpose"],
                    "source": c["source"], "size": c["size"], "disk": c["disk"], "path": str(path) if path else None,
                    "own": bool(path and tools_dir() in path.parents)})
    return out


def _unpack_msi(archive: Path, folder: Path, cancelled: Callable[[], bool], limit: float = 1800) -> None:
    """用「管理员安装」把 MSI 解到 folder：只解开文件，不需要管理员权限，也不登记到系统。

    直接调用 Windows Installer 接口而不是运行 msiexec：结束 msiexec 并不会停下后台的安装服务，
    只有在回调里返回 IDCANCEL 才能真正取消并回滚。
    """
    msi, end = ctypes.WinDLL("msi"), time.monotonic() + limit
    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p)
    msi.MsiSetExternalUIW.argtypes = [handler_type, ctypes.c_uint, ctypes.c_void_p]
    msi.MsiSetExternalUIW.restype = ctypes.c_void_p
    msi.MsiInstallProductW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    msi.MsiSetInternalUI(2, None)  # 不显示任何窗口
    stop = lambda: cancelled() or time.monotonic() > end
    handler = handler_type(lambda _ctx, _kind, _text: 2 if stop() else 1)  # IDCANCEL / IDOK
    msi.MsiSetExternalUIW(handler, 0x100 | 0x200 | 0x400, None)  # 步骤开始、步骤数据、进度
    try:
        code = 1618
        while code == 1618 and not stop():  # 1618：Windows 正在安装别的东西（例如系统更新），等它结束
            code = msi.MsiInstallProductW(str(archive), f'ACTION=ADMIN REBOOT=ReallySuppress TARGETDIR="{folder}"')
            if code == 1618:
                time.sleep(2)
    finally:
        msi.MsiSetExternalUIW(handler_type(), 0, None)
    if code or not next(folder.rglob("soffice.exe"), None):
        shutil.rmtree(folder, ignore_errors=True)
        if cancelled():
            raise net.Cancelled()
        raise net.DownloadError("LibreOffice 安装超时，请重试。" if stop() else
                                f"LibreOffice 安装失败（{code}），请重试，或到 libreoffice.org 手动安装。")
    # 微软运行库被解到 System64，正常安装时会进系统目录。全新的电脑上没有它们，
    # LibreOffice 会打不开，所以放到程序旁边，让它优先用自带的。
    program = next(folder.rglob("soffice.exe")).parent
    for dll in (folder / "System64").glob("*.dll"):
        if not (program / dll.name).exists():
            shutil.move(str(dll), program / dll.name)
    for extra in ("System", "System64", "help"):  # 32 位运行库和帮助文档，转换用不到
        shutil.rmtree(folder / extra, ignore_errors=True)
    for copy in folder.glob("*.msi"):
        copy.unlink(missing_ok=True)


def _check_space(c: dict, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    need, free = c["size"] + c["disk"] + 200_000_000, shutil.disk_usage(folder).free
    if free < need:
        raise net.DownloadError(f"磁盘空间不足：安装 {c['name']} 需要约 {need / 2**30:.1f} GB，"
                                f"{folder.drive} 盘只剩 {free / 2**30:.1f} GB。")


def install(tool: str, progress: Callable[[int, int], None], cancelled: Callable[[], bool]) -> Path:
    c = CATALOG[tool]
    with _locks[tool]:
        found = find(tool)
        if found:
            return found
        cache = settings.data_dir() / "downloads"
        _check_space(c, cache)
        archive = net.download([c["url"], *c.get("mirrors", [])], cache / c["url"].rsplit("/", 1)[1], c["sha256"], progress, cancelled)
        final, staging = tools_dir() / tool, tools_dir() / (tool + ".new")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        if tool == "libreoffice":
            _unpack_msi(archive, staging, cancelled)
        else:
            with zipfile.ZipFile(archive) as z:
                for m in z.infolist():
                    base = m.filename.rsplit("/", 1)[-1]
                    if base in c["keep"]:
                        with z.open(m) as src, open(staging / base, "wb") as dst:
                            shutil.copyfileobj(src, dst, 1024 * 1024)
        shutil.rmtree(final, ignore_errors=True)
        os.replace(staging, final)
        archive.unlink(missing_ok=True)
        found = find(tool)
        if not found:
            raise net.DownloadError(f"{c['name']} 安装后仍然找不到程序文件")
        return found
