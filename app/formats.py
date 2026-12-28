"""格式登记表：哪些文件能转成哪些格式、由谁来转、需要哪些辅助工具。"""
from __future__ import annotations

from pathlib import Path

CATEGORY_NAMES = {
    "image": "图片", "video": "视频", "audio": "音频", "doc": "文档", "pdf": "PDF",
    "slides": "演示文稿", "sheet": "表格", "data": "数据", "archive": "压缩包",
    "font": "字体", "subtitle": "字幕",
}

INPUTS = {
    "image": "png jpg jpeg jfif webp avif heic heif gif bmp tif tiff ico icns tga jp2 psd ppm pgm pcx dds svg",
    "video": "mp4 m4v mkv mov webm avi wmv flv mpg mpeg ts m2ts mts 3gp ogv vob",
    "audio": "mp3 wav flac ogg oga m4a aac opus wma aiff aif ac3 amr ape mka",
    "doc": "docx doc odt rtf md markdown html htm epub txt rst tex org ipynb",
    "pdf": "pdf",
    "slides": "pptx ppt odp",
    "sheet": "xlsx xlsm xls ods",
    "data": "csv tsv json jsonl yaml yml xml toml",
    "archive": "zip 7z tar tar.gz tgz tar.xz txz tar.bz2 tbz2 tar.zst rar iso cab",
    "font": "ttf otf woff woff2 ttc",
    "subtitle": "srt vtt ass ssa lrc",
}
CATEGORY = {ext: cat for cat, exts in INPUTS.items() for ext in exts.split()}

ALIAS = {
    "jpeg": "jpg", "jfif": "jpg", "tif": "tiff", "heif": "heic", "htm": "html", "markdown": "md",
    "yml": "yaml", "tgz": "tar.gz", "txz": "tar.xz", "tbz2": "tar.bz2", "aif": "aiff", "oga": "ogg",
    "mpeg": "mpg", "ssa": "ass", "m2ts": "ts", "mts": "ts",
}

IMAGE_OUT = "png jpg webp avif heic gif bmp tiff ico icns tga jp2 pdf".split()
VIDEO_OUT = "mp4 mkv mov webm avi wmv flv mpg ts m4v gif".split()
AUDIO_OUT = "mp3 wav flac m4a ogg opus aac wma aiff ac3".split()
PANDOC_OUT = "docx md html epub odt rtf txt rst tex".split()
PAGE_IMAGES = "png jpg webp tiff".split()
DATA_OUT = "xlsx csv tsv json jsonl yaml xml toml md html".split()
ARCHIVE_OUT = "zip 7z tar tar.gz tar.xz tar.bz2 tar.zst".split()

TARGETS = {
    "image": IMAGE_OUT + ["txt"],
    "video": VIDEO_OUT + AUDIO_OUT,
    "audio": AUDIO_OUT,
    "doc": ["pdf"] + PANDOC_OUT,
    "pdf": ["docx", "txt"] + PAGE_IMAGES,
    "slides": ["pdf", "pptx", "odp", "txt"] + PAGE_IMAGES,
    "sheet": ["xlsx", "pdf", "csv", "ods", "tsv", "json", "jsonl", "yaml", "xml", "toml", "md", "html"],
    "data": DATA_OUT,
    "archive": ARCHIVE_OUT,
    "font": ["ttf", "otf", "woff2", "woff"],
    "subtitle": ["srt", "vtt", "ass", "lrc", "txt"],
}

DEFAULT_TARGET = {
    "image": "png", "video": "mp4", "audio": "mp3", "doc": "pdf", "pdf": "docx", "slides": "pdf",
    "sheet": "csv", "data": "xlsx", "archive": "zip", "font": "woff2", "subtitle": "srt",
}

GROUPS = {  # 目标格式在菜单里的分组
    "图片": IMAGE_OUT[:-1], "视频": VIDEO_OUT[:-1], "音频": AUDIO_OUT,
    "文档": ["pdf", "docx", "pptx", "odt", "odp", "rtf", "md", "html", "epub", "txt", "rst", "tex"],
    "表格和数据": ["xlsx", "ods", "csv", "tsv", "json", "jsonl", "yaml", "xml", "toml"],
    "压缩包": ARCHIVE_OUT, "字体": ["ttf", "otf", "woff", "woff2"], "字幕": ["srt", "vtt", "ass", "lrc"],
}


def ext_of(path) -> str:
    name = Path(path).name.lower()
    for double in ("tar.gz", "tar.xz", "tar.bz2", "tar.zst"):
        if name.endswith("." + double):
            return double
    return name.rsplit(".", 1)[1] if "." in name else ""


def stem_of(path) -> str:
    name = Path(path).name
    ext = ext_of(name)
    return name[: -(len(ext) + 1)] if ext and len(name) > len(ext) + 1 else name


def canon(ext: str) -> str:
    return ALIAS.get(ext, ext)


def category(ext: str) -> str | None:
    return CATEGORY.get(ext)


def targets_for(ext: str) -> list[str]:
    cat = category(ext)
    if not cat:
        return []
    out = list(TARGETS[cat])
    if ext == "gif":
        out = ["mp4", "webm"] + out
    if ext in ("ttf", "ttc"):
        out.remove("otf")  # 二次曲线转三次曲线没有可靠做法
    own = canon(ext)
    # 图片、音视频、PDF 转同一格式有意义（压缩、改尺寸、裁剪）；其余没有
    if cat not in ("image", "video", "audio") and own in out:
        out.remove(own)
    if cat == "image" and ext == "svg":
        out = [t for t in out if t != "icns"]
    return out


def default_target(ext: str) -> str | None:
    options = targets_for(ext)
    if not options:
        return None
    preferred = DEFAULT_TARGET[category(ext)]
    if preferred in options and preferred != canon(ext):
        return preferred
    return next((t for t in options if t != canon(ext)), options[0])


def tools_needed(ext: str, target: str) -> list[str]:
    cat = category(ext)
    if cat in ("video", "audio") or target in ("mp4", "webm"):
        return ["ffmpeg"]
    if cat == "doc":
        need = []
        if ext == "doc":
            need.append("libreoffice")
            if target in ("docx", "odt", "rtf", "pdf", "txt"):
                return need
        if ext in ("docx", "odt", "rtf") and target in ("pdf", "odt", "docx", "rtf"):
            return ["libreoffice"]
        if target == "pdf" and ext in ("html", "htm", "txt"):
            return []
        if target == "txt" and ext in ("md", "markdown", "rst", "tex", "org"):
            return ["pandoc"]
        return need + ["pandoc"]
    if cat == "pdf":
        return ["libreoffice"] if target == "docx" else []
    if cat == "slides":
        return ["libreoffice"]
    if cat == "sheet":
        return ["libreoffice"] if ext in ("xls", "ods") or target in ("pdf", "ods") else []
    return []


def office_step(ext: str, target: str) -> tuple[str, str] | None:
    """这次转换里由 Office 类程序完成的那一步，例如 xls→json 是先 xls→xlsx。"""
    if "libreoffice" not in tools_needed(ext, target):
        return None
    cat, ext = category(ext), canon(ext)
    if cat == "slides":
        return ext, target if target in ("pdf", "pptx", "odp") else "pdf"
    if cat == "sheet":
        return ext, target if target in ("pdf", "ods") else "xlsx"
    if ext == "doc" and target not in ("docx", "odt", "rtf", "pdf", "txt"):
        return ext, "docx"
    return ext, target


def describe(path: str) -> dict:
    ext = ext_of(path)
    cat = category(ext)
    return {
        "ext": ext,
        "category": cat,
        "categoryName": CATEGORY_NAMES.get(cat, "不支持"),
        "targets": targets_for(ext),
        "target": default_target(ext),
    }
