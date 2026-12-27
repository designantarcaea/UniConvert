"""把一次转换分派给对应的引擎，并把结果安全地放到目标位置。"""
from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path

from . import formats
from .engines import ConvertError, Ctx

_place_lock = threading.Lock()


def run_engine(ctx: Ctx) -> list[Path]:
    cat = formats.category(ctx.ext)
    if cat in ("video", "audio") or (cat == "image" and ctx.target in ("mp4", "webm")):
        from .engines import media
        return media.convert(ctx)
    if cat == "image":
        from .engines import images
        return images.convert(ctx)
    if cat == "doc":
        from .engines import docs
        return docs.convert(ctx)
    if cat == "slides":
        from .engines import docs
        return docs.slides(ctx)
    if cat == "pdf":
        from .engines import pdfs
        return pdfs.convert(ctx)
    if cat in ("data", "sheet"):
        from .engines import data
        return data.sheet(ctx) if cat == "sheet" else data.convert(ctx)
    from .engines import misc
    fn = {"archive": misc.archive, "font": misc.font, "subtitle": misc.subtitle}.get(cat)
    if not fn:
        raise ConvertError("不支持这种文件。")
    return fn(ctx)


def _free_name(path: Path) -> Path:
    if not path.exists():
        return path
    ext = formats.ext_of(path) if not path.is_dir() else ""
    stem = formats.stem_of(path) if ext else path.name
    n = 1
    while True:
        cand = path.with_name(f"{stem} ({n})" + (f".{ext}" if ext else ""))
        if not cand.exists():
            return cand
        n += 1


def place(outputs: list[Path], dest: Path, stem: str, label: str) -> list[Path]:
    """移动到 dest，绝不覆盖已有文件。多个结果会放进单独的文件夹。"""
    dest.mkdir(parents=True, exist_ok=True)
    if len(outputs) > 1:
        with _place_lock:
            folder = _free_name(dest / f"{stem}_{label}")
            folder.mkdir()
        for p in outputs:
            shutil.move(str(p), folder / p.name)
        return [folder]
    src = outputs[0]
    # 先放到同一磁盘的临时名，再改名：中途断电也不会留下半个文件
    part = dest / f".{os.getpid()}-{threading.get_ident()}.uc-part"
    try:
        shutil.move(str(src), part)
        with _place_lock:
            final = _free_name(dest / src.name)
            os.rename(part, final)
    finally:
        part.unlink(missing_ok=True)
    return [final]
