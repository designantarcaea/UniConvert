"""生成图标和第三方许可说明。用法：python packaging/make_assets.py 输出目录"""
import importlib.metadata as m
import sys
from pathlib import Path

from PIL import Image, ImageDraw

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)

S = 1024
im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle((40, 40, S - 40, S - 40), 220, fill="#c9694a")
for y, x0, x1, way in ((390, 270, 760, 1), (634, 264, 754, -1)):
    d.line((x0, y, x1, y), fill="#fffaf4", width=74)
    for x in (x0, x1):
        d.ellipse((x - 37, y - 37, x + 37, y + 37), fill="#fffaf4")
    tip = x1 if way > 0 else x0
    for dy in (-130, 130):
        d.line((tip, y, tip - way * 130, y + dy), fill="#fffaf4", width=74)
        ex, ey = tip - way * 130, y + dy
        d.ellipse((ex - 37, ey - 37, ex + 37, ey + 37), fill="#fffaf4")
im.resize((256, 256), Image.LANCZOS).save(out / "icon.ico", sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
im.resize((256, 256), Image.LANCZOS).save(out / "icon.png")

SKIP = {"pip", "setuptools", "altgraph", "pefile", "pyinstaller-hooks-contrib", "pywin32-ctypes"}
parts = ["格式转换器使用了下列第三方组件，各自的许可证全文附后。\n"
         "其中 pillow-heif 的安装包含 x265（GPLv2）、libheif 与 libde265（LGPLv3），源代码地址见其许可证部分。\n"
         "FFmpeg、Pandoc、LibreOffice 不包含在本程序内，由用户同意后从各自的官方发布处下载，遵循各自的许可证。\n"]
for dist in sorted(m.distributions(), key=lambda x: x.metadata["Name"].lower()):
    name = dist.metadata["Name"]
    if name.lower() in SKIP:
        continue
    texts = []
    for f in dist.files or []:
        up = str(f).upper()
        if any(k in up for k in ("LICENSE", "COPYING", "NOTICE")) and not up.endswith((".PY", ".PYC")):
            p = Path(f.locate())
            if p.is_file():
                texts.append(p.read_text(encoding="utf-8", errors="replace").strip())
    lic = dist.metadata.get("License-Expression") or (dist.metadata.get("License") or "见下").split("\n")[0]
    parts.append(f"{'=' * 78}\n{name} {dist.version}  —  {lic}\n{dist.metadata.get('Home-page') or ''}\n{'=' * 78}\n" + "\n\n".join(texts))
py = Path(sys.base_prefix) / "LICENSE.txt"
if py.is_file():
    parts.append(f"{'=' * 78}\nPython {sys.version.split()[0]}\n{'=' * 78}\n{py.read_text(encoding='utf-8', errors='replace')}")
(out / "第三方许可.txt").write_text("\n\n".join(parts), encoding="utf-8")
print("许可说明", (out / "第三方许可.txt").stat().st_size // 1024, "KB")
