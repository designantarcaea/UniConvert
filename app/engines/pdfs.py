from __future__ import annotations

import re
from pathlib import Path

import pypdf
import pypdfium2 as pdfium

from .. import i18n
from . import ConvertError, Ctx, images


def parse_pages(text: str, total: int) -> list[int]:
    """「1-3, 5, 8-」→ 从 0 开始的页码列表。"""
    text = (text or "").replace("，", ",").replace("、", ",").replace("－", "-").replace("–", "-")
    if not text.strip():
        return list(range(total))
    pages = []
    for part in filter(None, (p.strip() for p in text.split(","))):
        m = re.fullmatch(r"(\d*)\s*(-?)\s*(\d*)", part)
        if not m or not (m[1] or m[3]):
            raise ConvertError(f"页码格式不正确：{part}（例如 1-3, 5）")
        first = int(m[1] or 1)
        last = int(m[3]) if m[3] else (total if m[2] else first)
        if not 1 <= first <= last <= total:
            raise ConvertError(f"页码超出范围：{part}（共 {total} 页）")
        pages += range(first - 1, last)
    return pages


def open_pdf(path) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise ConvertError("这个 PDF 设有密码，请先解除密码。")
        raise ConvertError("PDF 已损坏，或不是有效的 PDF。")


def _reader(path) -> pypdf.PdfReader:
    try:
        r = pypdf.PdfReader(str(path))
        if r.is_encrypted and not r.decrypt(""):
            raise ConvertError("这个 PDF 设有密码，请先解除密码。")
        len(r.pages)
        return r
    except pypdf.errors.PyPdfError as e:
        raise ConvertError("PDF 已损坏，或不是有效的 PDF。") from e


def convert(ctx: Ctx) -> list:
    if ctx.target == "docx":
        from . import docs
        return [docs.office(ctx, ctx.src, "docx", infilter="writer_pdf_import")]
    if ctx.target == "txt":
        if ctx.opts.get("ocr"):
            from . import ocr
            return ocr.convert(ctx)
        return to_text(ctx, ctx.src)
    return to_images(ctx, ctx.src, "第")


def to_text(ctx: Ctx, path) -> list:
    pdf = open_pdf(path)
    try:
        pages, parts = parse_pages(ctx.opts.get("pages"), len(pdf)), []
        for n, i in enumerate(pages):
            page = pdf[i]
            tp = page.get_textpage()
            parts.append(tp.get_text_bounded().replace("\r\n", "\n").strip())
            tp.close()
            page.close()
            ctx.progress((n + 1) / len(pages))
    finally:
        pdf.close()
    if not any(parts):
        raise ConvertError("这个 PDF 里没有文字，可能是扫描件。请用「PDF 工具」里的文字识别。")
    ctx.out().write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    return [ctx.out()]


def render(page, dpi: float):
    w, h = page.get_size()
    scale = min(dpi / 72, 12000 / max(w, h, 1))
    return page.render(scale=scale).to_pil().convert("RGB")


def to_images(ctx: Ctx, path, prefix: str) -> list:
    dpi = ctx.num("dpi", 30, 1200) or 150
    quality = int(ctx.num("quality", 1, 100) or 90)
    pdf = open_pdf(path)
    out = []
    try:
        pages = parse_pages(ctx.opts.get("pages"), len(pdf))
        width = len(str(len(pdf)))
        for n, i in enumerate(pages):
            page = pdf[i]
            im = render(page, dpi)
            page.close()
            label = i18n.ui(f"{prefix} {i + 1:0{width}d}" + (" 页" if prefix == "第" else ""))
            target = ctx.out() if len(pages) == 1 else ctx.work / f"{label}.{ctx.target}"
            images.save_image(im, target, ctx.target, quality, {"dpi": (dpi, dpi)} if ctx.target != "webp" else None)
            out.append(target)
            ctx.progress((n + 1) / len(pages))
    finally:
        pdf.close()
    return out


def merge(ctx: Ctx, sources: list[Path]) -> list:
    """按顺序合并 PDF 和图片。"""
    from ..formats import category, ext_of
    writer = pypdf.PdfWriter()
    for n, src in enumerate(sources):
        ctx.progress(n / len(sources))
        ext = ext_of(src)
        if ext == "pdf":
            writer.append(_reader(src), outline_item=Path(src).stem)
        elif category(ext) == "image":
            page = ctx.work / f"img{n}.pdf"
            images.flatten(images.open_image(Path(src), ext)).save(page, "PDF", resolution=150)
            writer.append(str(page), outline_item=Path(src).stem)
        else:
            raise ConvertError(f"只能合并 PDF 和图片：{Path(src).name}")
    out = ctx.work / f"{ctx.stem}.pdf"
    writer.write(str(out))
    writer.close()
    return [out]


def split(ctx: Ctx) -> list:
    """mode = each（每页一个）| every（每 N 页）| ranges（用分号分组）| extract（提取成一个）"""
    reader = _reader(ctx.src)
    total, mode = len(reader.pages), ctx.opts.get("mode") or "each"
    if mode == "each":
        groups = [[i] for i in range(total)]
    elif mode == "every":
        n = int(ctx.num("every", 1, 100000) or 1)
        groups = [list(range(i, min(i + n, total))) for i in range(0, total, n)]
    else:
        text = ctx.opts.get("pages") or ""
        if not text.strip():
            raise ConvertError("请填写页码，例如 1-3, 5。")
        parts = text.replace("；", ";").split(";") if mode == "ranges" else [text]
        groups = [parse_pages(p, total) for p in parts if p.strip()]
    out, width = [], len(str(total))
    for n, pages in enumerate(groups):
        w = pypdf.PdfWriter()
        for i in pages:
            w.add_page(reader.pages[i])
        label = f"{pages[0] + 1:0{width}d}" + (f"-{pages[-1] + 1:0{width}d}" if len(pages) > 1 else "")
        path = ctx.work / (f"{ctx.stem}_{i18n.ui('提取')}.pdf" if len(groups) == 1 else f"{ctx.stem}_{label}.pdf")
        k = 2
        while path in out:
            path, k = ctx.work / f"{ctx.stem}_{label}_{k}.pdf", k + 1
        w.write(str(path))
        w.close()
        out.append(path)
        ctx.progress((n + 1) / len(groups))
    return out
