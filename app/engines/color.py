"""颜色效果。所有效果都是「每个像素乘一个矩阵再加偏移」，预览（editor.js）和导出用同一套公式，保证看到什么就导出什么。"""
from __future__ import annotations

from . import ConvertError

LUMA = (0.2126, 0.7152, 0.0722)
GRAY = [[*LUMA, 0]] * 3
# 名称 → 三行 [红, 绿, 蓝, 偏移]，数值范围按 0~1 计算。界面启动时从这里取得，两边不会不一致
EFFECTS = {
    "invert": [[-1, 0, 0, 1], [0, -1, 0, 1], [0, 0, -1, 1]],
    "gray": GRAY,
    "negative": [[*(-v for v in LUMA), 1]] * 3,
    "sepia": [[0.393, 0.769, 0.189, 0], [0.349, 0.686, 0.168, 0], [0.272, 0.534, 0.131, 0]],
    "warm": [[1.08, 0.03, 0, 0.02], [0, 1.01, 0, 0.005], [0, 0, 0.84, 0]],
    "cool": [[0.86, 0, 0, 0], [0, 1.0, 0.02, 0], [0, 0.04, 1.08, 0.02]],
    "faded": [[0.72, 0.12, 0.02, 0.1], [0.06, 0.76, 0.03, 0.09], [0.06, 0.12, 0.66, 0.11]],
}
SLIDERS = ("brightness", "contrast", "saturation")


def _then(first: list, second: list) -> list:
    """先做 first 再做 second，合成一个矩阵。中间不截断，和界面的算法一致。"""
    return [[sum(row[k] * first[k][c] for k in range(3)) + (row[3] if c == 3 else 0) for c in range(4)] for row in second]


def matrix(tone: dict | None) -> list | None:
    """效果 → 饱和度 → 对比度 → 亮度。没有任何改动时返回 None。"""
    if not tone:
        return None
    try:
        effect = tone.get("effect") or ""
        b, c, s = (float(tone.get(k) or 0) for k in SLIDERS)
    except (AttributeError, TypeError, ValueError):
        raise ConvertError("颜色参数无效。")
    if effect and effect not in EFFECTS or any(not -100 <= v <= 100 for v in (b, c, s)):
        raise ConvertError("颜色参数无效。")
    if not effect and not (b or c or s):
        return None
    m = EFFECTS[effect] if effect else [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]
    keep, scale = 1 + s / 100, 1 + c / 100
    m = _then(m, [[(1 - keep) * LUMA[k] + (keep if k == row else 0) for k in range(3)] + [0] for row in range(3)])
    shift = (1 - scale) / 2 + b / 200
    return _then(m, [[scale if k == row else 0 for k in range(3)] + [shift] for row in range(3)])


def apply_image(im, tone: dict | None):
    """处理图片，透明度保持不变。"""
    m = matrix(tone)
    if m is None:
        return im
    alpha = None
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
        alpha = im.getchannel("A")
    info = im.info
    out = im.convert("RGB").convert("RGB", [v * 255 if i == 3 else v for row in m for i, v in enumerate(row)])
    if alpha is not None:
        out.putalpha(alpha)
    out.info = {k: v for k, v in info.items() if k != "transparency"}
    return out


def write_cube(path, m: list, size: int = 33) -> None:
    """写成 FFmpeg 的 lut3d 能读取的颜色对照表。超出 0~1 的值不在这里截断：
    公式是线性的，保留原值时插值完全准确，提前截断反而会让鲜艳的颜色出现偏差，最后由 FFmpeg 截断。"""
    steps = [i / (size - 1) for i in range(size)]
    lines = [f"LUT_3D_SIZE {size}"]
    for blue in steps:
        for green in steps:
            for red in steps:
                lines.append(" ".join(f"{r * red + g * green + b * blue + o:.6f}" for r, g, b, o in m))
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def _space(video: dict | None) -> str:
    """没有标明色彩标准的视频，按浏览器的规则处理：720 线以上是 BT.709，否则是 BT.601。"""
    known = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601", "bt2020nc": "bt2020", "bt2020c": "bt2020"}
    return known.get(str((video or {}).get("color_space")), "bt709" if int((video or {}).get("height") or 0) >= 720 else "bt601")


FLAGS = "flags=lanczos+accurate_rnd+full_chroma_int+full_chroma_inp"


def to_rgb(video: dict | None) -> list:
    return [f"scale=in_color_matrix={_space(video)}:{FLAGS}", "format=gbrp"]


def to_yuv(video: dict | None) -> list:
    return [f"scale=out_color_matrix={_space(video)}:out_range=tv:{FLAGS}", "format=yuv420p"]


def video_filters(work, name: str, tone: dict | None) -> list:
    """画面必须已经是 RGB。"""
    m = matrix(tone)
    if m is None:
        return []
    write_cube(work / name, m)
    return [f"lut3d=file={name}:interp=tetrahedral"]
