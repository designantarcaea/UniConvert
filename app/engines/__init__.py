"""转换引擎的公共部分。每个引擎函数接收 Ctx，把结果写进 ctx.work，返回文件列表。"""
from __future__ import annotations

import locale
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..net import Cancelled


class ConvertError(Exception):
    """能直接展示给用户的错误。"""


class NeedTool(ConvertError):
    """需要先下载辅助工具才能继续。"""

    def __init__(self, message: str, needs: list[str]):
        super().__init__(message)
        self.needs = needs


@dataclass
class Ctx:
    src: Path
    ext: str
    target: str
    work: Path
    stem: str
    opts: dict = field(default_factory=dict)
    on_progress: Callable[[float], None] = lambda p: None
    cancel: threading.Event = field(default_factory=threading.Event)
    via: str = ""  # 实际用了哪个 Office 程序，显示给用户看

    def progress(self, fraction: float) -> None:
        self.check()
        self.on_progress(max(0.0, min(1.0, fraction)))

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled()

    def out(self, suffix: str = "", ext: str | None = None) -> Path:
        return self.work / f"{self.stem}{suffix}.{ext or self.target}"

    def num(self, key: str, low: float, high: float):
        """读取数值选项；空值返回 None，超出范围则报错。"""
        v = self.opts.get(key)
        if v in (None, ""):
            return None
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ConvertError(f"参数不是有效的数字：{v}")
        if not low <= v <= high:
            raise ConvertError(f"参数超出范围（{low:g} 到 {high:g}）：{v:g}")
        return v

    def run(self, cmd: list, timeout: float | None = None, on_line=None, cwd=None, keep=40) -> str:
        """运行外部程序，可随时取消。返回合并后的输出（默认只保留末尾 40 行，keep=0 则全部保留）。"""
        self.check()
        p = subprocess.Popen(
            [str(c) for c in cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW, cwd=cwd, text=True, encoding="utf-8", errors="replace",
        )
        done = threading.Event()
        timed_out = threading.Event()

        def guard():
            waited = 0.0
            while not done.wait(0.2):
                waited += 0.2
                if timeout and waited > timeout:
                    timed_out.set()
                if self.cancel.is_set() or timed_out.is_set():
                    kill_tree(p.pid)
                    return

        threading.Thread(target=guard, daemon=True).start()
        tail: list[str] = []
        try:
            for line in p.stdout:
                line = line.rstrip()
                if on_line and on_line(line):
                    continue
                if line:
                    tail.append(line)
                    if keep:
                        del tail[:-keep]
            p.wait()
        finally:
            done.set()
            if p.poll() is None:
                kill_tree(p.pid)
                p.wait()
            p.stdout.close()
        self.check()
        if timed_out.is_set():
            raise ConvertError("转换超时，已停止。")
        text = "\n".join(tail)
        if p.returncode:
            raise ConvertError(text[-600:] or f"程序异常退出（{p.returncode}）")
        return text


def kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)


# 常用字，用来判断没有标记编码的旧文本到底是 GBK 还是 Big5
_COMMON = set(
    "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经"
    "這為個國時來們對會發動過說產種後學經還沒樣開關問題點從現與長東車電話書見請謝"
    "，。、：；？！「」（）《》“”"
)


def decode_text(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    best, best_score = None, -1.0
    for enc in ("gb18030", "big5hkscs", "shift_jis", locale.getpreferredencoding(False)):
        try:
            text = raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        wide = [c for c in text if ord(c) > 0x7F]
        if enc == "shift_jis":
            score = sum("\u3040" <= c <= "\u30ff" for c in wide) / max(1, len(wide)) * 0.9
        else:
            score = sum(c in _COMMON for c in wide) / max(1, len(wide))
        if score > best_score:
            best, best_score = text, score
    return best if best is not None else raw.decode("latin-1")


def read_text(path: Path) -> str:
    return decode_text(Path(path).read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
