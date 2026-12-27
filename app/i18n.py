"""界面文字用简体编写；繁體版由 scripts/make_tw.py 生成的对照表转换（台湾用词）。"""
from __future__ import annotations

import ctypes
import json
import re
import winreg
from functools import lru_cache
from pathlib import Path

RUN = re.compile(r"[\u4e00-\u9fff]+")


@lru_cache(maxsize=1)
def table() -> dict:
    with open(Path(__file__).with_name("ui") / "tw.json", encoding="utf-8") as f:
        return json.load(f)


def _convert_run(m: re.Match) -> str:
    text, t = m[0], table()
    if text in t["runs"]:
        return t["runs"][text]
    out, i = [], 0
    while i < len(text):
        for n in range(min(8, len(text) - i), 0, -1):
            part = text[i:i + n]
            if part in t["words"]:
                out.append(t["words"][part])
                i += n
                break
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def to_tw(text: str) -> str:
    return RUN.sub(_convert_run, text)


def detect() -> str:
    """看 Windows 的语言列表，取第一个中文；没有中文时看区域格式。"""
    tags = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\International\User Profile") as k:
            tags = list(winreg.QueryValueEx(k, "Languages")[0])
    except OSError:
        pass
    buf = ctypes.create_unicode_buffer(85)
    ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85)
    for tag in tags + [buf.value]:
        if tag.lower().startswith("zh"):
            return "zh-TW" if re.search(r"hant|tw|hk|mo", tag, re.I) else "zh-CN"
    return "zh-CN"


def resolve(setting: str) -> str:
    return setting if setting in ("zh-CN", "zh-TW") else detect()


def ui(text: str) -> str:
    """按当前界面语言转换；自动生成的文件名和文件夹名也用它，与界面保持一致。"""
    from . import settings
    return tr(text, resolve(settings.load()["language"]))


def tr(text: str, lang: str) -> str:
    return to_tw(text) if lang == "zh-TW" else text
