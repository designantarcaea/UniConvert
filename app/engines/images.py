from __future__ import annotations

import io

from PIL import Image, ImageCms, ImageOps, ImageSequence
import pillow_heif

from . import ConvertError, Ctx, color, fx

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = 400_000_000  # 防止恶意图片耗尽内存

PIL_FORMAT = {
    "png": "PNG", "jpg": "JPEG", "webp": "WEBP", "avif": "AVIF", "heic": "HEIF", "gif": "GIF", "bmp": "BMP",
    "tiff": "TIFF", "ico": "ICO", "icns": "ICNS", "tga": "TGA", "jp2": "JPEG2000", "pdf": "PDF",
}
NO_ALPHA = {"jpg", "bmp", "pdf"}
LOSSY = {"jpg", "webp", "avif", "heic"}
MULTI = {"gif", "webp", "tiff", "pdf"}


def open_image(path, ext: str, width=None) -> Image.Image:
    if ext == "svg":
        import resvg_py
        args = {"svg_string": _svg_text(path), "resources_dir": str(path.parent)}
        if width:
            args["width"] = int(width)
        try:
            return Image.open(io.BytesIO(bytes(resvg_py.svg_to_bytes(**args))))
        except (ValueError, RuntimeError) as e:
            raise ConvertError(f"SVG 无法解析：{e}")
    try:
        im = Image.open(path)
        im.load()
        return im
    except Image.DecompressionBombError:
        raise ConvertError("图片尺寸过大，无法处理。")
    except (OSError, SyntaxError, ValueError) as e:
        raise ConvertError("图片已损坏，或内容与扩展名不符。") from e


def _svg_text(path) -> str:
    from . import read_text
    return read_text(path)


def flatten(im: Image.Image, color="#ffffff") -> Image.Image:
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", rgba.size, color)
        return Image.alpha_composite(base, rgba).convert("RGB")
    return im if im.mode in ("RGB", "L") else im.convert("RGB")


def to_srgb(im: Image.Image) -> Image.Image:
    """手机照片常用广色域（如 Display P3）。调颜色前先换成 sRGB，预览和导出才会一致。"""
    icc = im.info.get("icc_profile")
    if not icc or im.mode not in ("RGB", "RGBA"):
        return im
    try:
        out = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"), outputMode=im.mode)
    except (ImageCms.PyCMSError, OSError, ValueError):
        return im  # 色彩描述损坏时按原样处理
    out.info = {k: v for k, v in im.info.items() if k != "icc_profile"}
    return out


def _resize(im: Image.Image, ctx: Ctx) -> Image.Image:
    limit = ctx.num("max_side", 1, 30000)
    if limit and max(im.size) > limit:
        ratio = limit / max(im.size)
        im = im.resize((max(1, round(im.width * ratio)), max(1, round(im.height * ratio))), Image.LANCZOS)
    return im


def _prepare(im: Image.Image, ctx: Ctx, target: str) -> Image.Image:
    im = fx.apply_image(_resize(im, ctx), ctx.opts)
    if target in NO_ALPHA:
        return flatten(im, ctx.opts.get("background") or "#ffffff")
    if target in ("webp", "avif", "heic", "ico", "icns", "tga", "jp2") and im.mode not in ("RGB", "RGBA", "L"):
        has_alpha = im.mode in ("LA", "PA") or "transparency" in im.info
        return im.convert("RGBA" if has_alpha else "RGB")
    if target == "png" and im.mode in ("CMYK", "YCbCr", "LAB", "HSV", "F"):
        return im.convert("RGB")
    return im


def save_image(im: Image.Image, path, target: str, quality: int, extra=None) -> None:
    args = dict(extra or {})
    if target in LOSSY:
        args["quality"] = quality
    if target == "jpg":
        args.update(optimize=True, progressive=True)
    elif target == "png":
        args["optimize"] = im.width * im.height < 20_000_000
    elif target == "webp":
        args["method"] = 5
    elif target == "tiff":
        args["compression"] = "tiff_lzw"
    elif target == "pdf":
        args["resolution"] = 150
    im.save(path, PIL_FORMAT[target], **args)


def convert(ctx: Ctx) -> list:
    target = ctx.target
    if target == "txt":
        from . import ocr
        return ocr.convert(ctx)
    limit = ctx.num("max_side", 1, 30000)
    im = open_image(ctx.src, ctx.ext, limit)
    ctx.progress(0.2)
    quality = int(ctx.num("quality", 1, 100) or 88)
    out = ctx.out()
    keep_meta = not ctx.opts.get("strip_metadata")
    extra = {}
    if keep_meta and target in ("jpg", "png", "webp", "tiff", "avif", "heic") and im.info.get("icc_profile"):
        if im.mode != "CMYK":
            extra["icc_profile"] = im.info["icc_profile"]

    frames = getattr(im, "n_frames", 1)
    if frames > 1 and target in MULTI:
        return _animated(ctx, im, target, quality, out)

    exif = im.getexif() if keep_meta else None
    im = ImageOps.exif_transpose(im)  # 先把方向转正，再写出
    if exif and target in ("jpg", "webp", "tiff", "avif", "heic"):
        exif.pop(0x0112, None)
        try:
            extra["exif"] = exif.tobytes()
        except (ValueError, TypeError, KeyError, OSError):
            pass

    if color.matrix(ctx.opts.get("tone")) or fx.active(ctx.opts):
        if im.mode in ("P", "PA"):
            im = im.convert("RGBA" if im.mode == "PA" or "transparency" in im.info else "RGB")
        im = to_srgb(im)
        if im.mode not in ("RGB", "RGBA") or "icc_profile" not in im.info:  # 灰度等图片会变成 RGB，原来的色彩描述不再适用
            extra.pop("icc_profile", None)

    if target in ("ico", "icns"):
        im = _prepare(im, ctx, target).convert("RGBA")
        side = max(im.size)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        if target == "ico":
            sizes = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256) if s <= max(side, 16)]
            if side < 16:
                square = square.resize((16, 16), Image.LANCZOS)
            square.save(out, "ICO", sizes=sizes)
        else:
            square.resize((1024, 1024) if side >= 1024 else (512, 512), Image.LANCZOS).save(out, "ICNS")
        return [out]

    im = _prepare(im, ctx, target)
    ctx.progress(0.5)
    size_mb = ctx.num("target_mb", 0.005, 2000)
    if size_mb:
        if target not in LOSSY:
            raise ConvertError("只有 JPG、WebP、AVIF、HEIC 可以指定目标大小。")
        _fit_size(ctx, im, target, extra, int(size_mb * 1024 * 1024), out)
    else:
        save_image(im, out, target, quality, extra)
    return [out]


def _fit_size(ctx: Ctx, im, target, extra, limit: int, out) -> None:
    """先降质量，仍然太大再缩小尺寸，直到不超过 limit。"""
    scale = 1.0
    for _ in range(12):
        cur = im if scale == 1 else im.resize(
            (max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
        low, high, best = 20, 95, None
        while low <= high:
            ctx.check()
            mid = (low + high) // 2
            buf = io.BytesIO()
            save_image(cur, buf, target, mid, extra)
            if buf.tell() <= limit:
                best, low = buf.getvalue(), mid + 1
            else:
                high = mid - 1
        if best:
            out.write_bytes(best)
            return
        scale *= 0.75
    raise ConvertError("目标大小太小，无法达到。")


def _animated(ctx: Ctx, im, target, quality, out) -> list:
    frames, durations = [], []
    total = im.n_frames
    for i, f in enumerate(ImageSequence.Iterator(im)):
        durations.append(f.info.get("duration", 100) or 100)
        f = _prepare(f.copy() if target in ("tiff", "pdf") else f.convert("RGBA"), ctx, target)
        frames.append(f)
        ctx.progress(0.2 + 0.6 * (i + 1) / total)
    args = {"save_all": True, "append_images": frames[1:]}
    if target in ("gif", "webp"):
        args.update(duration=durations, loop=im.info.get("loop", 0))
        if target == "gif":
            args["disposal"] = 2
        else:
            args["quality"] = quality
    elif target == "tiff":
        args["compression"] = "tiff_lzw"
    frames[0].save(out, PIL_FORMAT[target], **args)
    return [out]
