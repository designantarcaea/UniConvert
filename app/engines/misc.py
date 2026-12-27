"""压缩包、字体、字幕。"""
from __future__ import annotations

import os
import re
import tarfile
import zipfile
from pathlib import Path

from ..formats import canon
from . import ConvertError, Ctx, decode_text, read_text

# ---------- 压缩包 ----------
TAR_MODE = {"tar": "", "tar.gz": "gz", "tar.xz": "xz", "tar.bz2": "bz2"}


def _fix_zip_name(info: zipfile.ZipInfo) -> str:
    """旧压缩软件不标记编码，中文名会变成乱码，这里还原。"""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return decode_text(info.filename.encode("cp437"))
    except UnicodeEncodeError:
        return info.filename


def _safe(root: Path, name: str) -> Path:
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or re.match(r"^[a-zA-Z]:", name) or name.startswith(("/", "\\")):
        raise ConvertError(f"压缩包里有不安全的路径，已停止：{name[:80]}")
    clean = [re.sub(r'[<>:"|?*\x00-\x1f]', "_", p).rstrip(". ") or "_" for p in parts]
    return root.joinpath(*clean)


def unpack(ctx: Ctx, root: Path) -> None:
    ext = canon(ctx.ext)
    try:
        if ext == "zip":
            with zipfile.ZipFile(ctx.src) as z:
                items = z.infolist()
                if any(i.flag_bits & 1 for i in items):
                    raise ConvertError("这个压缩包设有密码，暂不支持。")
                for n, i in enumerate(items):
                    dest = _safe(root, _fix_zip_name(i))
                    if i.is_dir():
                        dest.mkdir(parents=True, exist_ok=True)
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(i) as a, open(dest, "wb") as b:
                        while block := a.read(1 << 20):
                            ctx.check()
                            b.write(block)
                    _touch(dest, i.date_time)
                    ctx.progress(0.5 * (n + 1) / len(items))
        elif ext == "7z":
            import py7zr
            with py7zr.SevenZipFile(ctx.src) as z:
                if z.needs_password():
                    raise ConvertError("这个压缩包设有密码，暂不支持。")
                for name in z.getnames():
                    _safe(root, name)
                z.extractall(root)
        elif ext in TAR_MODE:
            with tarfile.open(ctx.src) as t:
                t.extractall(root, filter="data")
        elif ext == "tar.zst":
            from backports.zstd import tarfile as ztar
            with ztar.open(ctx.src) as t:
                t.extractall(root, filter="data")
        else:  # rar / iso / cab：用 Windows 自带的 tar（libarchive）
            exe = Path(os.environ["SystemRoot"]) / "System32" / "tar.exe"
            if not exe.is_file():
                raise ConvertError("这个版本的 Windows 不能读取 RAR、ISO 和 CAB。")
            ctx.run([exe, "-xf", ctx.src, "-C", root])
    except ConvertError:
        raise
    except Exception as e:
        from ..net import Cancelled
        if isinstance(e, Cancelled) or isinstance(e, OSError) and getattr(e, "winerror", None) == 112:
            raise
        raise ConvertError(f"压缩包已损坏或无法读取：{str(e)[:160]}") from e


def _touch(path: Path, date_time) -> None:
    import time
    try:
        ts = time.mktime((*date_time, 0, 0, -1))
        os.utime(path, (ts, ts))
    except (OverflowError, ValueError, OSError):
        pass


def archive(ctx: Ctx) -> list:
    root, out, t = ctx.work / "x", ctx.out(), ctx.target
    root.mkdir()
    unpack(ctx, root)
    ctx.progress(0.5)
    files = sorted(p for p in root.rglob("*"))
    total = max(1, len(files))
    if t == "zip":
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6, strict_timestamps=False) as z:
            for n, p in enumerate(files):
                z.write(p, p.relative_to(root).as_posix())
                ctx.progress(0.5 + 0.5 * (n + 1) / total)
    elif t == "7z":
        import py7zr
        with py7zr.SevenZipFile(out, "w") as z:
            for n, p in enumerate(files):
                z.write(p, p.relative_to(root).as_posix())
                ctx.progress(0.5 + 0.5 * (n + 1) / total)
    else:
        if t == "tar.zst":
            from backports.zstd import tarfile as ztar
            handle = ztar.open(out, "w:zst")
        else:
            handle = tarfile.open(out, "w:" + TAR_MODE[t])
        with handle as z:
            for n, p in enumerate(files):
                z.add(p, p.relative_to(root).as_posix(), recursive=False)
                ctx.progress(0.5 + 0.5 * (n + 1) / total)
    return [out]


# ---------- 字体 ----------
def font(ctx: Ctx) -> list:
    from fontTools.ttLib import TTFont, TTLibError
    try:
        f = TTFont(ctx.src, fontNumber=0)
        cff = "CFF " in f or "CFF2" in f
    except (TTLibError, OSError, ValueError) as e:
        raise ConvertError("字体文件已损坏，或不是有效的字体。") from e
    t = ctx.target
    if t == "otf" and not cff:
        raise ConvertError("这个字体用的是 TrueType 轮廓，无法可靠地转成 OTF，请选择 TTF。")
    if t == "ttf" and cff:
        _cff_to_ttf(ctx, f)
    f.flavor = t if t in ("woff", "woff2") else None
    f.save(ctx.out())
    f.close()
    return [ctx.out()]


def _cff_to_ttf(ctx: Ctx, f) -> None:
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import newTable
    if "CFF2" in f:
        raise ConvertError("暂不支持把可变 OTF 字体转成 TTF。")
    glyphs, order = f.getGlyphSet(), f.getGlyphOrder()
    glyf = newTable("glyf")
    glyf.glyphOrder, glyf.glyphs = order, {}
    err = f["head"].unitsPerEm / 1000
    for n, name in enumerate(order):
        pen = TTGlyphPen(None)
        glyphs[name].draw(Cu2QuPen(pen, err, reverse_direction=True))
        glyf.glyphs[name] = pen.glyph()
        if n % 200 == 0:
            ctx.progress(0.9 * n / len(order))
    f["loca"], f["glyf"] = newTable("loca"), glyf
    del f["CFF "]
    if "VORG" in f:
        del f["VORG"]
    glyf.compile(f)
    for name in order:  # 左边距必须与新轮廓一致
        g = glyf.glyphs[name]
        f["hmtx"][name] = (f["hmtx"][name][0], getattr(g, "xMin", 0) if g.numberOfContours else 0)
    m = f["maxp"]
    m.tableVersion = 0x00010000
    for k, v in dict(maxZones=1, maxTwilightPoints=0, maxStorage=0, maxFunctionDefs=0, maxInstructionDefs=0,
                     maxStackElements=0, maxSizeOfInstructions=0, maxComponentElements=0, maxPoints=0, maxContours=0,
                     maxCompositePoints=0, maxCompositeContours=0, maxComponentDepth=0).items():
        setattr(m, k, v)
    post = f["post"]
    post.formatType, post.extraNames, post.mapping = 2.0, [], {}
    post.glyphOrder = order
    f.sfntVersion = "\x00\x01\x00\x00"


# ---------- 字幕 ----------
def _ts(h, m, s, frac) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + float("0." + (frac or "0"))


def _fmt(sec: float, sep: str, digits: int, hour_width: int = 2) -> str:
    units = round(max(0, sec) * 10 ** digits)
    s, frac = divmod(units, 10 ** digits)
    return f"{s // 3600:0{hour_width}d}:{s // 60 % 60:02d}:{s % 60:02d}{sep}{frac:0{digits}d}"


def parse_subs(text: str, ext: str) -> list[tuple[float, float, str]]:
    cues = []
    if ext in ("srt", "vtt"):
        time = r"(?:(\d+):)?(\d{1,2}):(\d{1,2})[.,](\d{1,3})"
        arrow = re.compile(rf"^\s*{time}\s*-->\s*{time}")
        for block in re.split(r"\n[ \t]*\n", text):
            lines = block.strip("\n").split("\n")
            for i, line in enumerate(lines):
                if m := arrow.match(line):
                    body = re.sub(r"</?(?!/?[biu]>)[^>\n]{1,60}>|\{\\[^}]*\}", "", "\n".join(lines[i + 1:])).strip()
                    if ext == "vtt":
                        body = body.replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " ").replace("&amp;", "&")
                    cues.append((_ts(*m.groups()[:4]), _ts(*m.groups()[4:]), body))
                    break
    elif ext in ("ass", "ssa"):
        fields = ["Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR", "MarginV", "Effect", "Text"]
        events = False
        for line in text.split("\n"):
            if line.startswith("["):
                events = line.strip().lower() == "[events]"
            elif events and line.startswith("Format:"):
                fields = [f.strip() for f in line[7:].split(",")]
            elif events and line.startswith("Dialogue:"):
                row = dict(zip(fields, line[9:].strip().split(",", len(fields) - 1)))
                a, b = (re.match(r"\s*(\d+):(\d+):(\d+)[.:](\d+)", row.get(k, "")) for k in ("Start", "End"))
                if a and b:
                    body = re.sub(r"\{[^}]*\}", "", row.get("Text", "")).replace("\\N", "\n").replace("\\n", "\n")
                    cues.append((_ts(*a.groups()), _ts(*b.groups()), body.replace("\\h", " ").strip()))
    elif ext == "lrc":
        marks = []
        offset = re.search(r"\[offset:\s*([+-]?\d+)\]", text, re.I)
        shift = int(offset[1]) / 1000 if offset else 0
        for line in text.split("\n"):
            times = re.findall(r"\[(\d+):(\d+)(?:[.:](\d+))?\]", line)
            body = re.sub(r"\[[^\]]*\]|<\d+:\d+[.\d]*>", "", line).strip()
            marks += [(max(0, _ts(0, m, s, f) - shift), body) for m, s, f in times]
        marks.sort(key=lambda x: x[0])
        for i, (at, body) in enumerate(marks):
            end = marks[i + 1][0] if i + 1 < len(marks) else at + 5
            if body:
                cues.append((at, end, body))
    if not cues:
        raise ConvertError("没有找到字幕内容，文件可能已损坏。")
    return sorted(cues, key=lambda c: c[0])


def subtitle(ctx: Ctx) -> list:
    cues = parse_subs(read_text(ctx.src), canon(ctx.ext))
    t = ctx.target
    plain = lambda s: re.sub(r"</?[biu]>", "", s)
    if t == "srt":
        text = "\n".join(f"{i}\n{_fmt(a, ',', 3)} --> {_fmt(b, ',', 3)}\n{c}\n" for i, (a, b, c) in enumerate(cues, 1))
    elif t == "vtt":
        esc = lambda s: re.sub(r"<(?!/?[biu]>)", "&lt;", s.replace("&", "&amp;"))
        text = "WEBVTT\n\n" + "\n".join(f"{_fmt(a, '.', 3)} --> {_fmt(b, '.', 3)}\n{esc(c)}\n" for a, b, c in cues)
    elif t == "ass":
        tag = lambda s: re.sub(r"<(/?)([biu])>", lambda m: "{\\" + m[2] + ("0" if m[1] else "1") + "}", s)
        text = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\n\n[V4+ Styles]\n"
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Microsoft YaHei,60,&H00FFFFFF,"
                "&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,3,1,2,60,60,50,1\n\n[Events]\n"
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        text += "".join(f"Dialogue: 0,{_fmt(a, '.', 2, 1)},{_fmt(b, '.', 2, 1)},Default,,0,0,0,,"
                        + tag(c).replace("\n", "\\N") + "\n" for a, b, c in cues)
    elif t == "lrc":
        def stamp(sec):
            u = round(sec * 100)
            return f"[{u // 6000:02d}:{u // 100 % 60:02d}.{u % 100:02d}]"
        text = "".join(stamp(a) + plain(c).replace("\n", " ") + "\n" for a, _, c in cues)
    else:
        text = "\n".join(plain(c) for _, _, c in cues) + "\n"
    ctx.out().write_text(text, encoding="utf-8")
    return [ctx.out()]
