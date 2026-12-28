"""设置与历史记录，保存在用户目录里；写入是原子的。"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

from . import APP_ID

_lock = threading.RLock()


def data_dir() -> Path:
    override = os.environ.get("UNICONVERT_DATA")
    base = Path(override) if override else Path(os.environ["LOCALAPPDATA"]) / APP_ID
    base.mkdir(parents=True, exist_ok=True)
    return base


def bundle_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


DEFAULTS = {
    "layout": "desktop",       # desktop | list
    "theme": "system",         # system | light | dark
    "language": "auto",        # auto | zh-CN | zh-TW
    "output_mode": None,       # None = 还没问过 | beside | folder
    "output_dir": "",
    "context_menu": False,
    "ocr_language": "auto",
    "watch": [],               # [{id, folder, target, enabled}]
    "last_target": {},         # {类别: 目标格式}
    "use_office": True,        # 优先使用已装的 Microsoft Office 或 WPS
    "auto_update": True,       # 自动检查更新（只提醒，不自动下载）
    "last_check": 0,
    "skip_version": "",
}


def _read(name: str, fallback):
    try:
        with open(data_dir() / name, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return fallback
    except (OSError, ValueError):
        # 文件损坏：留一份备份，不要悄悄丢掉
        try:
            os.replace(data_dir() / name, data_dir() / (name + ".bad"))
        except OSError:
            pass
        return fallback


def _write(name: str, value) -> None:
    path = data_dir() / name
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load() -> dict:
    with _lock:
        saved = _read("settings.json", {})
        return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def save(changes: dict) -> dict:
    with _lock:
        cur = load()
        cur.update({k: v for k, v in changes.items() if k in DEFAULTS})
        _write("settings.json", cur)
        return cur


def load_named(name: str, fallback):
    with _lock:
        return _read(name, fallback)


def save_named(name: str, value) -> None:
    with _lock:
        _write(name, value)
