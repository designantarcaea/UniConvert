import struct
import subprocess
from PIL import Image, ImageSequence
from common import *
from app.engines import color, media

FF = tools.find("ffmpeg")
SWATCH = [(220, 30, 30), (30, 170, 60), (40, 70, 220), (230, 210, 40), (128, 128, 128), (250, 250, 250), (12, 12, 12), (200, 120, 160)]


def expected(rgb, tone):
    m = color.matrix(tone)
    return tuple(max(0, min(255, round((sum(a * b / 255 for a, b in zip(row, rgb)) + row[3]) * 255))) for row in m)


def display_p3() -> bytes:
    """最小的 Display P3 色彩描述文件。"""
    xyz = lambda *v: b"XYZ \0\0\0\0" + struct.pack(">3i", *(round(x * 65536) for x in v))
    text = b"text\0\0\0\0P3\0\0"
    curve = b"curv\0\0\0\0" + struct.pack(">IHH", 1, round(2.2 * 256), 0)
    tags = {b"desc": b"desc\0\0\0\0" + struct.pack(">I", 3) + b"P3\0" + bytes(79), b"cprt": text, b"wtpt": xyz(0.9642, 1, 0.8249),
            b"rXYZ": xyz(0.51512, 0.2412, -0.00105), b"gXYZ": xyz(0.29198, 0.69225, 0.04189), b"bXYZ": xyz(0.1571, 0.06657, 0.78407),
            b"rTRC": curve, b"gTRC": curve, b"bTRC": curve}
    table, body, at = struct.pack(">I", len(tags)), b"", 128 + 4 + 12 * len(tags)
    for name, data in tags.items():
        data += bytes(-len(data) % 4)
        table += name + struct.pack(">II", at + len(body), len(data))
        body += data
    size = at + len(body)
    head = struct.pack(">I4sI4s4s4s", size, b"\0\0\0\0", 0x02400000, b"mntr", b"RGB ", b"XYZ ") + struct.pack(">6H", 2026, 1, 1, 0, 0, 0) + b"acsp"
    head += bytes(68 - len(head)) + struct.pack(">3i", 63190, 65536, 54061)
    return head + bytes(128 - len(head)) + table + body


class Color(Case):
    def strip(self, name="色条.png", size=(640, 360)):
        im, w = Image.new("RGB", size), size[0] // len(SWATCH)
        for i, c in enumerate(SWATCH):
            im.paste(c, (i * w, 0, (i + 1) * w, size[1]))
        im.save(self.dir / name)
        return self.dir / name

    def read(self, p, at=None):
        if at is not None:
            subprocess.run([FF, "-v", "error", "-y", "-ss", str(at), "-i", p, "-frames:v", "1", self.dir / "o.png"], check=True)
            p = self.dir / "o.png"
        im = Image.open(p).convert("RGB")
        w = im.width // len(SWATCH)
        return [im.getpixel((i * w + w // 2, im.height // 2)) for i in range(len(SWATCH))]

    def close(self, got, tone, limit, source=SWATCH):
        worst = max(abs(a - b) for g, c in zip(got, source) for a, b in zip(g, expected(c, tone)))
        self.assertLessEqual(worst, limit, (tone, got))

    TONES = [{"effect": e} for e in color.EFFECTS] + [{"brightness": 30}, {"contrast": -40}, {"saturation": -100}, {"saturation": 60, "contrast": 25},
                                                      {"effect": "sepia", "brightness": -15, "contrast": 20, "saturation": 30}]

    def test_formula(self):
        self.assertIsNone(color.matrix({}))
        self.assertIsNone(color.matrix({"brightness": 0}))
        self.assertEqual(expected((0, 100, 255), {"effect": "invert"}), (255, 155, 0))
        self.assertEqual(expected((255, 0, 0), {"saturation": -100}), expected((255, 0, 0), {"effect": "gray"}))
        for bad in ({"effect": "x"}, {"contrast": 300}, {"brightness": "a"}, "invert"):
            with self.subTest(bad), self.assertRaises(ConvertError):
                color.matrix(bad)

    def test_images(self):
        src = self.strip()
        for tone in self.TONES:
            with self.subTest(tone):
                self.close(self.read(self.conv(src, "png", tone=tone)), tone, 1)
        self.close(self.read(self.conv(src, "jpg", tone={"effect": "invert"}, quality=95)), {"effect": "invert"}, 6)
        self.conv(self.file("a.svg", '<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><rect width="5" height="9"/></svg>'), "webp", tone={"effect": "sepia"})

    def test_every_target(self):
        src = self.strip()
        for target in formats.targets_for("png"):
            if target in ("txt", "ico", "icns", "pdf"):
                continue
            with self.subTest(target):
                out = self.conv(src, target, tone={"effect": "invert"}, quality=95)
                self.close(self.read(out), {"effect": "invert"}, 12)
        self.conv(src, "pdf", tone={"effect": "invert"})
        icon = Image.open(self.conv(src, "ico", tone={"effect": "invert"})).convert("RGB")
        self.assertGreater(icon.getpixel((icon.width // 16, icon.height // 2))[2], 180)

    def test_gif_to_video(self):
        frames = [Image.new("RGB", (160, 120), "#c81414") for _ in range(6)]
        frames[3].putpixel((0, 0), (0, 0, 0))
        frames[0].save(self.dir / "a.gif", save_all=True, append_images=frames[1:], duration=100)
        out = self.conv(self.dir / "a.gif", "mp4", tone={"effect": "invert"})
        self.assertLess(max(abs(a - b) for a, b in zip(self.read(out, 0.2)[4], (55, 235, 235))), 12)

    def test_wide_gamut_photo(self):
        """iPhone 照片是 Display P3。成品应与「先换成 sRGB 再调色」一致，而且不能留下不匹配的色彩描述。"""
        from app.engines import images
        im = Image.open(self.strip())
        blob = display_p3()
        im.save(self.dir / "w.jpg", quality=98, icc_profile=blob, exif=b"Exif\0\0MM\0*\0\0\0\x08\0\0\0\0\0\0")
        raw, base = self.read_image(Image.open(self.dir / "w.jpg")), self.read_image(images.to_srgb(Image.open(self.dir / "w.jpg")))
        self.assertGreater(max(abs(a - b) for p, q in zip(raw, base) for a, b in zip(p, q)), 15, "广色域换成 sRGB 后数值应有明显变化")
        got = Image.open(self.conv(self.dir / "w.jpg", "png", tone={"effect": "invert"}))
        self.assertNotIn("icc_profile", got.info)
        self.close(self.read_image(got), {"effect": "invert"}, 1, base)
        self.assertIn("icc_profile", Image.open(self.conv(self.dir / "w.jpg", "png")).info, "没调颜色时应保留原来的色彩描述")
        im.save(self.dir / "bad.png", icc_profile=b"broken")
        self.close(self.read(self.conv(self.dir / "bad.png", "png", tone={"effect": "gray"})), {"effect": "gray"}, 1)

    def read_image(self, im):
        w = im.width // len(SWATCH)
        return [im.convert("RGB").getpixel((i * w + w // 2, im.height // 2)) for i in range(len(SWATCH))]

    def test_transparency_and_animation(self):
        im = Image.new("RGBA", (60, 60), (0, 0, 0, 0))
        im.paste((200, 0, 0, 255), (0, 0, 30, 60))
        im.save(self.dir / "t.png")
        got = Image.open(self.conv(self.dir / "t.png", "webp", tone={"effect": "invert"}, quality=100)).convert("RGBA")
        self.assertEqual(got.getpixel((50, 30))[3], 0, "透明处应保持透明")
        self.assertLess(got.getpixel((10, 30))[0], 80)
        flat = Image.open(self.conv(self.dir / "t.png", "png", tone={"effect": "invert"}, max_side=30))
        self.assertEqual(flat.getpixel((5, 5)), (55, 255, 255, 255))
        jpg = Image.open(self.conv(self.dir / "t.png", "jpg", tone={"effect": "invert"}))
        self.assertGreater(min(jpg.getpixel((50, 30))), 245, "底色不应被反色")
        frames = [Image.new("RGB", (40, 40), c) for c in ("#c81414", "#1414c8")]
        frames[0].save(self.dir / "a.gif", save_all=True, append_images=frames[1:], duration=100)
        out = Image.open(self.conv(self.dir / "a.gif", "webp", tone={"effect": "invert"}, quality=100))
        seen = [f.convert("RGB").getpixel((20, 20)) for f in ImageSequence.Iterator(out)]
        self.assertTrue(seen[0][0] < 80 < 200 < seen[0][2] and seen[1][2] < 80 < 200 < seen[1][0], seen)

    def test_video(self):
        for size, space in (((640, 360), None), ((1280, 720), None), ((1280, 720), "bt709")):
            png = self.strip(size=size)
            matrix = space or ("bt709" if size[1] >= 720 else "smpte170m")
            clip = self.dir / f"c{size[1]}{space}.mp4"
            tag = ["-colorspace", space, "-color_primaries", space, "-color_trc", space] if space else []
            subprocess.run([FF, "-v", "error", "-loop", "1", "-t", "1", "-i", png, "-vf", f"scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p",
                            "-c:v", "libx264", "-crf", "8", "-preset", "ultrafast", *tag, clip], check=True)
            for tone in ({"effect": "invert"}, {"effect": "sepia"}, {"saturation": 50, "brightness": 10}):
                with self.subTest(f"{size} {space} {tone}"):
                    out = self.conv(clip, "mp4", tone=tone, quality="high")
                    subprocess.run([FF, "-v", "error", "-y", "-i", out, "-frames:v", "1", "-vf", f"scale=in_color_matrix={matrix}:in_range=tv,format=gbrp",
                                    self.dir / "o2.png"], check=True)
                    self.close(self.read(self.dir / "o2.png"), tone, 9)
        self.conv(clip, "gif", tone={"effect": "gray"})
        subs = {"cues": [[0, 1, "字幕"]], "size": "l"}
        im = self.conv(clip, "mp4", tone={"effect": "invert"}, subs=subs)
        subprocess.run([FF, "-v", "error", "-y", "-ss", "0.5", "-i", im, "-frames:v", "1", self.dir / "s.png"], check=True)
        shot = Image.open(self.dir / "s.png").convert("RGB").crop((500, 620, 780, 700))
        self.assertGreater(sum(min(p) > 215 for p in shot.getdata()), 300, "字幕应保持白色，不跟着反色")
        ctx = self.ctx(clip, "mp4", clips=[{"tone": {"effect": "gray"}}, {}])
        out = media.merge(ctx, [clip, clip])[0]
        first, second = self.read(out, 0.4), self.read(out, 1.5)
        self.assertLess(max(max(c) - min(c) for c in first), 8)
        self.assertGreater(max(max(c) - min(c) for c in second), 120, "只影响对应的一段")


if __name__ == "__main__":
    unittest.main()
