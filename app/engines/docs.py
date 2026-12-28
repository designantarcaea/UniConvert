from __future__ import annotations

import html
import re
import shutil
import threading
import zipfile
from pathlib import Path

from .. import tools
from ..formats import canon
from .. import native
from . import ConvertError, Ctx, NeedTool, read_text

_office_lock = threading.Lock()  # LibreOffice 同一时间只能跑一个

PANDOC_IN = {"md": "markdown", "html": "html", "epub": "epub", "docx": "docx", "odt": "odt", "rtf": "rtf",
             "rst": "rst", "tex": "latex", "org": "org", "ipynb": "ipynb"}
PANDOC_OUT = {"md": "gfm", "html": "html5", "epub": "epub3", "docx": "docx", "odt": "odt", "rtf": "rtf",
              "txt": "plain", "rst": "rst", "tex": "latex"}
OFFICE_FILTER = {
    "docx": "docx:MS Word 2007 XML", "xlsx": "xlsx:Calc MS Excel 2007 XML", "pptx": "pptx:Impress MS PowerPoint 2007 XML",
    "txt": "txt:Text (encoded):UTF8", "html": "html:HTML (StarWriter)",
}
CSS = """
html{font-family:"Segoe UI","Microsoft YaHei","Microsoft JhengHei","Yu Gothic UI",sans-serif;line-height:1.7;color:#1a1a1a}
body{max-width:46em;margin:2em auto;padding:0 1.2em;font-size:16px}
h1,h2,h3{line-height:1.3}pre{background:#f5f4ef;padding:.9em 1.1em;border-radius:6px;white-space:pre-wrap;overflow-wrap:anywhere}
code{font-family:"Cascadia Code",Consolas,"Microsoft YaHei",monospace;font-size:.92em}
table{border-collapse:collapse;margin:1em 0}td,th{border:1px solid #ccc;padding:.4em .7em}
blockquote{margin:1em 0;padding-left:1em;border-left:3px solid #ddd;color:#555}img{max-width:100%}
@media print{body{max-width:none;margin:0;padding:0;font-size:11pt}h1,h2,h3{break-after:avoid}pre,table,img{break-inside:avoid}}
@page{margin:20mm 18mm}
"""


def convert(ctx: Ctx) -> list:
    src, ext, t = ctx.src, canon(ctx.ext), ctx.target
    needed_office = set(_route_office(ext, t))
    if needed_office:
        return [office(ctx, src, t)]
    if ext == "doc":
        src, ext = office(ctx, src, "docx", ctx.work / "step"), "docx"
        ctx.progress(0.4)
    if t == "pdf":
        page = src if ext == "html" else ctx.work / "page.html"
        if ext == "txt":
            page.write_text(_txt_html(ctx, src), encoding="utf-8")
        elif ext != "html":
            pandoc(ctx, src, ext, "html", page)
        ctx.progress(0.5)
        return [print_pdf(ctx, page, ctx.out())]
    pandoc(ctx, src, ext, t, ctx.out())
    media = ctx.work / f"{ctx.stem}_files"
    return [ctx.out()] + ([media] if media.is_dir() else [])


def _route_office(ext: str, t: str):
    if ext == "doc" and t in ("docx", "odt", "rtf", "pdf", "txt"):
        yield True
    if ext in ("docx", "odt", "rtf") and t in ("pdf", "odt", "docx", "rtf"):
        yield True


def _txt_html(ctx: Ctx, src: Path) -> str:
    text = html.escape(read_text(src))
    paragraphs = re.split(r"\n\s*\n", text.strip("\n"))
    body = "\n".join("<p>" + p.replace("\n", "<br>\n") + "</p>" for p in paragraphs if p.strip())
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(ctx.stem)}</title>"
            f"<style>{CSS}</style></head><body>{body}</body></html>")


def pandoc(ctx: Ctx, src: Path, ext: str, target: str, out: Path) -> None:
    exe = tools.find("pandoc")
    base = src.parent
    if ext == "txt":
        page = ctx.work / "input.html"
        page.write_text(_txt_html(ctx, src), encoding="utf-8")
        src, ext = page, "html"
    elif ext in ("md", "html", "rst", "tex", "org"):  # Pandoc 只认 UTF-8
        page = ctx.work / f"input.{ext}"
        page.write_text(read_text(src), encoding="utf-8")
        src = page
    cmd = [exe, src, "-f", PANDOC_IN[ext], "-t", PANDOC_OUT[target], "-o", out, "-s", "--wrap=none",
           f"--resource-path={base}", "-M", f"pagetitle={ctx.stem}"]
    if target in ("html", "epub"):
        css = ctx.work / "style.css"
        css.write_text(CSS, encoding="utf-8")
        cmd += ["--mathml", "--css", css]
        if target == "html":
            cmd.append("--embed-resources")
        else:
            cmd += ["-M", f"title={ctx.stem}"]
    if target in ("md", "rst", "tex") and ext in ("docx", "odt", "epub", "ipynb", "rtf"):
        cmd.append(f"--extract-media={ctx.stem}_files")
    ctx.run(cmd, timeout=600, cwd=ctx.work)


def print_pdf(ctx: Ctx, page: Path, out: Path) -> Path:
    edge = tools.find_edge()
    if not edge:
        raise ConvertError("没有找到 Microsoft Edge，无法生成 PDF。")
    profile = ctx.work / "edge"
    ctx.run([edge, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", "--disable-sync",
             "--no-pdf-header-footer", f"--user-data-dir={profile}", "--virtual-time-budget=8000",
             f"--print-to-pdf={out}", page.resolve().as_uri()], timeout=180)
    if not out.is_file() or not out.stat().st_size:
        raise ConvertError("Microsoft Edge 没有生成 PDF，请重试。")
    return out


def office(ctx: Ctx, src: Path, target: str, outdir: Path | None = None, infilter: str | None = None) -> Path:
    _check_office_file(src)
    outdir = outdir or ctx.work
    outdir.mkdir(parents=True, exist_ok=True)
    # 复制成简单的文件名再转换，避免特殊字符，也避免锁住原文件
    safe = ctx.work / "office" / f"input{src.suffix.lower()}"
    safe.parent.mkdir(exist_ok=True)
    shutil.copyfile(src, safe)
    final = outdir / f"{ctx.stem}.{target}"
    tried = _native(ctx, safe, target, final)
    if ctx.via:
        return final
    if not tools.find("libreoffice"):
        raise NeedTool(f"{'、'.join(tried)} 没能转换这个文件，需要改用 LibreOffice。" if tried else "需要 LibreOffice。", ["libreoffice"])
    if tried:
        ctx.via = "LibreOffice"
    profile = (ctx.work / "lo").resolve().as_uri()
    cmd = [tools.find("libreoffice"), f"-env:UserInstallation={profile}", "--headless", "--norestore", "--nologo",
           "--nolockcheck", "--nodefault"]
    if infilter:
        cmd.append(f"--infilter={infilter}")
    cmd += ["--convert-to", OFFICE_FILTER.get(target, target), "--outdir", safe.parent / "out", safe]
    while not _office_lock.acquire(timeout=0.3):
        ctx.check()
    try:
        log = ctx.run(cmd, timeout=900)
    finally:
        _office_lock.release()
    made = safe.parent / "out" / f"input.{target}"
    if not made.is_file():
        raise ConvertError("LibreOffice 无法转换这个文件，可能已损坏或设有密码。" + (f"\n{log[-200:]}" if log else ""))
    shutil.move(made, final)
    return final


def _native(ctx: Ctx, src: Path, target: str, final: Path) -> list[str]:
    """先用已装的 Microsoft Office 或 WPS。成功时设置 ctx.via，否则返回试过的程序名。"""
    tried = []
    if ctx.opts.get("skip_native"):
        return tried
    for p in native.plan(src.suffix[1:], target):
        if p["vendor"] == "wps" and tools.find("libreoffice"):
            continue  # 已经有 LibreOffice 时，它比 WPS 可靠
        made = src.parent / f"native.{target}"
        try:
            native.convert(ctx, p, src, target, made)
        except native.Failed:
            tried.append(native.NAMES[p["vendor"]])
            continue
        if target == "txt":  # Word 写出的是 UTF-16
            final.write_text(read_text(made), encoding="utf-8")
        else:
            shutil.move(made, final)
        ctx.via = native.NAMES[p["vendor"]]
        break
    return tried


def _check_office_file(src: Path) -> None:
    """LibreOffice 会把损坏的文件当成纯文本照样转换，所以先检查。"""
    if src.suffix.lower() in (".docx", ".xlsx", ".xlsm", ".pptx", ".odt", ".ods", ".odp") and not zipfile.is_zipfile(src):
        with open(src, "rb") as f:
            if f.read(4) == b"\xd0\xcf\x11\xe0":
                raise ConvertError("这个文件设有密码，请先解除密码。")
        raise ConvertError("文件已损坏，或内容与扩展名不符。")


def slides(ctx: Ctx) -> list:
    t = ctx.target
    if t in ("pdf", "pptx", "odp"):
        return [office(ctx, ctx.src, t)]
    from . import pdfs
    made = office(ctx, ctx.src, "pdf", ctx.work / "step")
    ctx.progress(0.5)
    return pdfs.to_text(ctx, made) if t == "txt" else pdfs.to_images(ctx, made, "幻灯片")
