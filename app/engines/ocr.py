"""文字识别，用 Windows 自带的识别引擎，完全离线。"""
from __future__ import annotations

import asyncio
import re

from PIL import Image, ImageOps

from ..formats import category
from . import ConvertError, Ctx, images

CJK = r"\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef"


def languages() -> list[dict]:
    from winrt.windows.media.ocr import OcrEngine
    return [{"tag": l.language_tag, "name": l.display_name} for l in OcrEngine.available_recognizer_languages]


def _engine(tag: str):
    from winrt.windows.globalization import Language
    from winrt.windows.media.ocr import OcrEngine
    tags = [l["tag"] for l in languages()]
    if not tags:
        raise ConvertError("Windows 没有安装文字识别语言。请在 Windows「设置 → 时间和语言 → 语言」里添加语言包。")
    if tag in (None, "", "auto"):
        engine = OcrEngine.try_create_from_user_profile_languages()
        if engine:
            return engine
        tag = next((t for t in tags if t.startswith("zh")), tags[0])
    elif tag not in tags:
        raise ConvertError(f"Windows 没有安装这种识别语言：{tag}")
    return OcrEngine.try_create_from_language(Language(tag))


def tidy(line: str) -> str:
    """识别引擎会在每个汉字之间加空格，这里去掉。"""
    line = re.sub(rf"(?<=[{CJK}])\s+(?=[{CJK}])", "", line)
    return line.strip()


def recognize(im: Image.Image, tag: str) -> str:
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    limit = OcrEngine.max_image_dimension
    im = images.flatten(im).convert("RGB")
    if max(im.size) > limit:
        im.thumbnail((limit, limit), Image.LANCZOS)
    if min(im.size) < 48:  # 太小的图片识别不了，补上白边
        im = ImageOps.expand(im, 48, "white")
    engine = _engine(tag)

    def scan(picture):
        rgba = picture.convert("RGBA")
        writer = DataWriter()
        writer.write_bytes(rgba.tobytes("raw", "BGRA"))
        bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, *rgba.size)

        async def go():
            return await engine.recognize_async(bitmap)

        return asyncio.run(go())

    result = scan(im)
    heights = sorted(w.bounding_rect.height for l in result.lines for w in l.words)
    if heights and heights[len(heights) // 2] < 26:
        # 实测文字高 32~36 像素时识别最准：只有字太小才放大重来，正常字号放大反而更差
        ratio = min(3.0, 34 / max(heights[len(heights) // 2], 1), limit / max(im.size))
        if ratio > 1.15:
            result = scan(im.resize((round(im.width * ratio), round(im.height * ratio)), Image.LANCZOS))
    return "\n".join(tidy(l.text) for l in result.lines)


def convert(ctx: Ctx) -> list:
    tag = ctx.opts.get("ocr_language") or "auto"
    parts = []
    if category(ctx.ext) == "image":
        im = ImageOps.exif_transpose(images.open_image(ctx.src, ctx.ext))
        ctx.progress(0.3)
        parts.append(recognize(im, tag))
    else:
        from . import pdfs
        pdf = pdfs.open_pdf(ctx.src)
        try:
            pages = pdfs.parse_pages(ctx.opts.get("pages"), len(pdf))
            for n, i in enumerate(pages):
                page = pdf[i]
                parts.append(recognize(pdfs.render(page, 220), tag))
                page.close()
                ctx.progress((n + 1) / len(pages))
        finally:
            pdf.close()
    if not any(p.strip() for p in parts):
        raise ConvertError("没有识别到文字。")
    ctx.out(ext="txt").write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    return [ctx.out(ext="txt")]
