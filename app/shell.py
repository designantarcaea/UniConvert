"""资源管理器右键菜单「转换为…」。只写当前用户的注册表，不需要管理员权限。"""
from __future__ import annotations

import ctypes
import sys
import winreg
from pathlib import Path

from . import formats

BASE = r"Software\Classes\SystemFileAssociations"
KEY = "UniConvert"
MENU = {
    "image": ["png", "jpg", "webp", "ico", "pdf", "txt"], "video": ["mp4", "mkv", "webm", "gif", "mp3"],
    "audio": ["mp3", "wav", "flac", "m4a", "ogg"], "doc": ["pdf", "docx", "md", "html", "epub", "txt"],
    "pdf": ["docx", "txt", "png", "jpg"], "slides": ["pdf", "pptx", "png"],
    "sheet": ["xlsx", "csv", "pdf", "json"], "data": ["xlsx", "csv", "json", "yaml", "xml"],
    "archive": ["zip", "7z", "tar.gz"], "font": ["ttf", "woff2", "woff"], "subtitle": ["srt", "vtt", "ass", "txt"],
}


def command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    main = Path(__file__).resolve().parent.parent / "run.py"
    return f'"{Path(sys.executable).with_name("pythonw.exe")}" "{main}"'


def _extensions():
    for ext, cat in formats.CATEGORY.items():
        if "." not in ext:  # tar.gz 在资源管理器里只看最后一段
            yield ext, cat


def register(title: str = "转换为", more: str = "更多选项…") -> None:
    unregister()
    cmd = command()
    for ext, cat in _extensions():
        options = [t for t in MENU[cat] if t in formats.targets_for(ext) and t != formats.canon(ext)]
        root = rf"{BASE}\.{ext}\shell\{KEY}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root) as k:
            winreg.SetValueEx(k, "MUIVerb", 0, winreg.REG_SZ, title)
            winreg.SetValueEx(k, "SubCommands", 0, winreg.REG_SZ, "")
            winreg.SetValueEx(k, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
            if getattr(sys, "frozen", False):
                winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, f'"{sys.executable}",0')
        entries = [(f"{i:02d}{t}", t.upper(), f'{cmd} --to {t} "%1"') for i, t in enumerate(options)]
        entries.append(("99more", more, f'{cmd} "%1"'))
        for name, label, run in entries:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{root}\shell\{name}") as k:
                winreg.SetValueEx(k, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
                winreg.SetValueEx(k, "MUIVerb", 0, winreg.REG_SZ, label)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{root}\shell\{name}\command") as k:
                winreg.SetValueEx(k, None, 0, winreg.REG_SZ, run)
    _notify()


def unregister() -> None:
    for ext, _ in _extensions():
        _delete_tree(rf"{BASE}\.{ext}\shell\{KEY}")
        if _delete_if_empty(rf"{BASE}\.{ext}\shell"):
            _delete_if_empty(rf"{BASE}\.{ext}")
    _delete_if_empty(BASE)
    _notify()


def _delete_if_empty(path: str) -> bool:
    """只删掉空键，不碰别的程序写的内容。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            if winreg.QueryInfoKey(k)[:2] != (0, 0):
                return False
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        return True
    except OSError:
        return False


def registered_command() -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{BASE}\.png\shell\{KEY}\shell\99more\command") as k:
            return winreg.QueryValueEx(k, None)[0]
    except OSError:
        return None


def _delete_tree(path: str) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    _delete_tree(path + "\\" + winreg.EnumKey(k, 0))
                except OSError:
                    break
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except OSError:
        pass


def _notify() -> None:
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
