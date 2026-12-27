from common import *
from PIL import Image, ImageDraw

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect width="100" height="100" fill="red"/></svg>"""


class Images(Case):
    def sample(self, name, size=(320, 200), mode="RGBA"):
        im = Image.new(mode, size, (0, 0, 0, 0) if mode == "RGBA" else (20, 120, 200))
        ImageDraw.Draw(im).ellipse((40, 40, 160, 160), fill=(217, 119, 87, 255) if mode == "RGBA" else (217, 119, 87))
        p = self.dir / name
        im.save(p)
        return p

    def test_every_target(self):
        src = self.sample("标志 图.png")
        for t in formats.IMAGE_OUT:
            with self.subTest(t):
                out = self.conv(src, t)
                if t == "pdf":
                    self.assertTrue(out.read_bytes().startswith(b"%PDF"))
                    continue
                im = Image.open(out)
                im.load()
                if t not in ("ico", "icns"):
                    self.assertEqual(im.size, (320, 200))
                if t in ("jpg", "bmp"):  # 透明处应是白色，不是黑色
                    self.assertTrue(all(c > 240 for c in im.convert("RGB").getpixel((2, 2))))
                if t in ("webp", "avif", "heic", "tiff", "tga", "jp2"):
                    self.assertEqual(im.convert("RGBA").getpixel((2, 2))[3], 0, "透明丢失")

    def test_every_input(self):
        src = self.sample("a.png")
        for t in ("jpg", "webp", "avif", "heic", "gif", "bmp", "tiff", "ico", "icns", "tga", "jp2"):
            with self.subTest(t):
                self.conv(self.conv(src, t), "png")

    def test_svg(self):
        im = Image.open(self.conv(self.file("a.svg", SVG), "png"))
        self.assertEqual((im.size, im.getpixel((10, 10))[:3], im.getpixel((150, 50))[3]), ((200, 100), (255, 0, 0), 0))

    def test_exif_rotation(self):
        im = Image.new("RGB", (300, 100), "blue")
        exif = im.getexif()
        exif[0x0112] = 6
        p = self.dir / "r.jpg"
        im.save(p, exif=exif)
        out = Image.open(self.conv(p, "webp"))
        self.assertEqual(out.size, (100, 300))
        self.assertIn(out.getexif().get(0x0112), (None, 1))

    def test_animation_kept(self):
        frames = [Image.new("RGB", (60, 60), c) for c in ("red", "green", "blue")]
        p = self.dir / "a.gif"
        frames[0].save(p, save_all=True, append_images=frames[1:], duration=[100, 200, 300], loop=0)
        self.assertEqual(Image.open(self.conv(p, "webp")).n_frames, 3)
        self.assertEqual(Image.open(self.conv(p, "tiff")).n_frames, 3)

    def test_options(self):
        im = Image.effect_noise((1200, 900), 80).convert("RGB")
        p = self.dir / "n.png"
        im.save(p)
        self.assertEqual(max(Image.open(self.conv(p, "jpg", max_side=400)).size), 400)
        small = self.conv(p, "jpg", target_mb=0.1)
        self.assertLessEqual(small.stat().st_size, 0.1 * 1024 * 1024)
        self.assertLess(self.conv(p, "jpg", quality=30).stat().st_size, self.conv(p, "jpg", quality=95).stat().st_size)

    def test_broken(self):
        with self.assertRaises(ConvertError):
            self.conv(self.file("x.png", b"not an image"), "jpg")
        with self.assertRaises(ConvertError):
            self.conv(self.file("x.svg", "<svg"), "png")


if __name__ == "__main__":
    unittest.main()
