"""画面效果：模糊、马赛克、锐化、暗角，以及只遮住一部分的区域。

顺序：区域遮挡 → 裁切 → 模糊 → 马赛克 → 锐化 → 颜色 → 暗角。预览（fx.js）用同样的顺序和公式。
所有大小都按画面短边的比例计算，所以同一个强度在不同清晰度下看起来一样。
"""
from __future__ import annotations

import functools
import math

from PIL import Image, ImageFilter

from . import ConvertError, color

SLIDERS = ("blur", "mosaic", "sharpen", "vignette")
KINDS = ("mosaic", "blur")
MAX_AREAS = 12
# 界面启动时从这里取得，两边不会不一致
SCALE = {
    "blur": 0.05, "area_blur": 0.2,  # 强度 100 时的模糊半径，占短边的比例；遮挡用的更强
    "mosaic_min": 0.004, "mosaic": 0.156,  # 方块边长占短边的比例
    "sharpen": 1.5, "sharpen_size": 0.0015,
    "vignette": 0.9, "vignette_from": 0.3,
    "areas": MAX_AREAS,
}


def _whole(v: float) -> int:
    return math.floor(v + 0.5)  # 与 JavaScript 的 Math.round 一致


def parse(fx: dict | None) -> tuple[dict, list]:
    """返回 ({效果: 强度}, [(种类, 强度, [x, y, 宽, 高])])，没有用到的不包含在内。"""
    if not fx:
        return {}, []
    try:
        level = {k: float(fx.get(k) or 0) for k in SLIDERS}
        areas = [(a["kind"], float(a["amount"]), [float(v) for v in a["box"]]) for a in fx.get("areas") or []]
        ok = all(0 <= v <= 100 for v in level.values()) and len(areas) <= MAX_AREAS
        for kind, amount, (x, y, w, h) in areas:
            ok = ok and kind in KINDS and 1 <= amount <= 100 and x >= 0 and y >= 0 and w >= 0.005 and h >= 0.005 and x + w <= 1.001 and y + h <= 1.001
    except (AttributeError, KeyError, TypeError, ValueError):
        ok = False
    if not ok:
        raise ConvertError("画面效果的参数无效。")
    return {k: v for k, v in level.items() if v}, areas


def active(o: dict) -> bool:
    level, areas = parse(o.get("fx"))
    return bool(level or areas)


def _sigma(amount: float, w: int, h: int, area: bool = False) -> float:
    return max(0.3, amount / 100 * SCALE["area_blur" if area else "blur"] * min(w, h))


def _cells(amount: float, w: int, h: int) -> tuple[int, int]:
    block = max(2.0, min(w, h) * (SCALE["mosaic_min"] + amount / 100 * SCALE["mosaic"]))
    return max(1, _whole(w / block)), max(1, _whole(h / block))


def _sharp(amount: float, w: int, h: int) -> tuple[float, float]:
    return max(0.6, min(w, h) * SCALE["sharpen_size"]), amount / 100 * SCALE["sharpen"]


def _rect(box: list, w: int, h: int) -> tuple[int, int, int, int]:
    x, y = min(_whole(box[0] * w), w - 2), min(_whole(box[1] * h), h - 2)
    return x, y, max(2, min(_whole((box[0] + box[2]) * w), w) - x), max(2, min(_whole((box[1] + box[3]) * h), h) - y)


@functools.lru_cache(maxsize=1)
def _falloff() -> Image.Image:
    """暗角的形状：中间是 0，四个角是 255。"""
    n, start, values = 256, SCALE["vignette_from"], bytearray()
    for j in range(n):
        for i in range(n):
            d = math.hypot((i + 0.5) / n * 2 - 1, (j + 0.5) / n * 2 - 1) / math.sqrt(2)
            t = max(0.0, (d - start) / (1 - start))
            values.append(round(255 * t * t * (3 - 2 * t)))
    return Image.frombytes("L", (n, n), bytes(values))


@functools.lru_cache(maxsize=2)
def _shade(amount: float, w: int, h: int) -> Image.Image:
    k = amount / 100 * SCALE["vignette"]
    return _falloff().resize((w, h), Image.BICUBIC).point([round(v * k) for v in range(256)])


# ---------- 图片 ----------
def _filtered(im, change):
    """带透明度的图片先换成预乘，边缘才不会混进看不见的颜色。"""
    return change(im.convert("RGBa")).convert("RGBA") if im.mode == "RGBA" else change(im)


def _blur(im, sigma: float):
    return _filtered(im, lambda p: p.filter(ImageFilter.GaussianBlur(sigma)))


def _mosaic(im, amount: float):
    return im.resize(_cells(amount, *im.size), Image.BOX).resize(im.size, Image.NEAREST)


def apply_image(im, o: dict):
    """处理一张图片（或动图的一帧），透明度保持不变。"""
    level, areas = parse(o.get("fx"))
    if not level and not areas:
        return color.apply_image(im, o.get("tone"))
    info = im.info
    clear = im.mode in ("RGBA", "LA", "PA") or "transparency" in info
    im = im.convert("RGBA" if clear else "RGB")
    for kind, amount, box in areas:
        x, y, w, h = _rect(box, *im.size)
        part = im.crop((x, y, x + w, y + h))
        im.paste(_mosaic(part, amount) if kind == "mosaic" else _blur(part, _sigma(amount, w, h, True)), (x, y))
    if "blur" in level:
        im = _blur(im, _sigma(level["blur"], *im.size))
    if "mosaic" in level:
        im = _mosaic(im, level["mosaic"])
    if "sharpen" in level:
        sigma, k = _sharp(level["sharpen"], *im.size)
        im = _filtered(im, lambda p: Image.blend(p.filter(ImageFilter.GaussianBlur(sigma)), p, 1 + k))
    im = color.apply_image(im, o.get("tone"))
    if "vignette" in level:
        alpha = im.getchannel("A") if im.mode == "RGBA" else None
        im = Image.composite(Image.new("RGB", im.size), im.convert("RGB"), _shade(level["vignette"], *im.size))
        if alpha is not None:
            im.putalpha(alpha)
    im.info = {k: v for k, v in info.items() if k != "transparency"}
    return im


# ---------- 视频：返回 FFmpeg 滤镜。画面必须已经是 RGB，w、h 是此时的实际大小 ----------
def _blur_filter(sigma: float) -> str:
    return f"gblur=sigma={sigma:.3f}:steps=4"


def _mosaic_filter(amount: float, w: int, h: int) -> str:
    cols, rows = _cells(amount, w, h)
    return f"scale={cols}:{rows}:flags=area,scale={w}:{h}:flags=neighbor"


def area_filters(o: dict, w: int, h: int, tag: str) -> list:
    out = []
    for n, (kind, amount, box) in enumerate(parse(o.get("fx"))[1]):
        x, y, aw, ah = _rect(box, w, h)
        a, b, c = (f"[fx{tag}n{n}{k}]" for k in "abc")
        change = _mosaic_filter(amount, aw, ah) if kind == "mosaic" else _blur_filter(_sigma(amount, aw, ah, True))
        out.append(f"split{a}{b};{b}crop={aw}:{ah}:{x}:{y},{change}{c};{a}{c}overlay={x}:{y}:format=gbrp")
    return out


def picture_filters(o: dict, w: int, h: int) -> list:
    level, _ = parse(o.get("fx"))
    out = []
    if "blur" in level:
        out.append(_blur_filter(_sigma(level["blur"], w, h)))
    if "mosaic" in level:
        out.append(_mosaic_filter(level["mosaic"], w, h))
    return out


def sharpen_filters(o: dict, w: int, h: int, tag: str) -> list:
    level, _ = parse(o.get("fx"))
    if "sharpen" not in level:
        return []
    sigma, k = _sharp(level["sharpen"], w, h)
    a, b, c = (f"[fx{tag}s{x}]" for x in "abc")
    return [f"split{a}{b};{b}{_blur_filter(sigma)}{c};{a}{c}mix=inputs=2:weights='{1 + k:.4f} {-k:.4f}':scale=1"]


def vignette_filters(work, o: dict, w: int, h: int, tag: str) -> list:
    level, _ = parse(o.get("fx"))
    if "vignette" not in level:
        return []
    name = f"vignette{tag}.png"
    shade = Image.new("RGBA", (w, h))
    shade.putalpha(_shade(level["vignette"], w, h))
    shade.save(work / name, compress_level=1)
    a, b = f"[fx{tag}va]", f"[fx{tag}vb]"
    return [f"null{a};movie=filename={name},format=gbrap{b};{a}{b}overlay=0:0:format=gbrp"]
