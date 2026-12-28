import subprocess
from PIL import Image, ImageChops, ImageFilter, ImageStat
from common import *
from app.engines import color, fx, media

FF = tools.find("ffmpeg")


def mean_gap(a, b) -> float:
    """两张图的平均色差（0~255）。"""
    return max(ImageStat.Stat(ImageChops.difference(a.convert("RGB"), b.convert("RGB"))).mean)


class Fx(Case):
    def picture(self, size=(640, 360)):
        """有细节的测试图：渐变、色块和细线。"""
        im = Image.merge("RGB", (Image.linear_gradient("L").resize(size), Image.linear_gradient("L").rotate(90).resize(size), Image.radial_gradient("L").resize(size)))
        w, h = size
        im.paste((230, 40, 40), (w // 8, h // 6, w // 3, h // 2))
        im.paste((250, 250, 250), (w // 2, h // 5, w // 2 + w // 5, h * 3 // 5))
        for x in range(w // 2, w * 9 // 10, 8):
            im.paste((20, 20, 20), (x, h * 2 // 3, x + 4, h * 9 // 10))
        im.save(self.dir / "p.png")
        return self.dir / "p.png"

    def clip(self, size=(640, 360), name="v.mp4", *extra):
        subprocess.run([FF, "-v", "error", "-y", "-loop", "1", "-t", "1", "-r", "10", "-i", self.picture(size), "-vf", "scale=out_color_matrix=smpte170m:out_range=tv,format=yuv444p",
                        "-colorspace", "smpte170m", *extra, "-c:v", "libx264", "-crf", "4", "-preset", "ultrafast", self.dir / name], check=True)
        return self.dir / name

    def frame(self, p, at=0.5):
        subprocess.run([FF, "-v", "error", "-y", "-ss", str(at), "-i", p, "-frames:v", "1", "-vf", "scale=in_color_matrix=smpte170m:in_range=tv,format=gbrp", self.dir / "f.png"], check=True)
        im = Image.open(self.dir / "f.png").convert("RGB")
        im.load()
        return im

    ONE = [{"blur": 40}, {"mosaic": 40}, {"sharpen": 60}, {"vignette": 80}]
    BOX = {"kind": "mosaic", "amount": 60, "box": [0.1, 0.1, 0.3, 0.5]}

    def test_parse(self):
        self.assertEqual(fx.parse(None), ({}, []))
        self.assertFalse(fx.active({"fx": {"blur": 0, "areas": []}}))
        for bad in ({"blur": 101}, {"mosaic": -1}, {"blur": "x"}, "blur", {"areas": [{}]}, {"areas": [{**self.BOX, "box": [0.9, 0, 0.3, 1]}]},
                    {"areas": [{**self.BOX, "kind": "x"}]}, {"areas": [{**self.BOX, "box": [0, 0, 1]}]}, {"areas": [self.BOX] * 13}):
            with self.subTest(bad), self.assertRaises(ConvertError):
                fx.parse(bad)

    def test_images(self):
        src = self.picture()
        plain = Image.open(src).convert("RGB")
        out = Image.open(self.conv(src, "png", fx={"mosaic": 50}))
        cols, rows = fx._cells(50, 640, 360)
        self.assertLessEqual(len(set(out.getdata())), cols * rows)
        self.assertTrue(10 <= rows <= 14, rows)
        blurred = Image.open(self.conv(src, "png", fx={"blur": 40}))
        self.assertLess(mean_gap(blurred, plain.filter(ImageFilter.GaussianBlur(0.02 * 360))), 0.5)
        sharp = Image.open(self.conv(src, "png", fx={"sharpen": 100}))
        edge = lambda im: ImageStat.Stat(im.convert("L").filter(ImageFilter.FIND_EDGES)).mean[0]
        self.assertGreater(edge(sharp), edge(plain) * 1.1)
        dark = Image.open(self.conv(src, "png", fx={"vignette": 100}))
        self.assertLess(max(dark.getpixel((0, 0))), 30)
        self.assertEqual(dark.getpixel((320, 180)), plain.getpixel((320, 180)), "中间不应变暗")

    def test_area_only_changes_inside(self):
        src = self.picture()
        plain = Image.open(src).convert("RGB")
        for kind in fx.KINDS:
            with self.subTest(kind):
                out = Image.open(self.conv(src, "png", fx={"areas": [{**self.BOX, "kind": kind}]})).convert("RGB")
                box = ImageChops.difference(out, plain).getbbox()
                self.assertTrue(box[0] >= 64 and box[1] >= 36 and box[2] <= 256 and box[3] <= 216, box)
                self.assertGreater(mean_gap(out.crop((64, 36, 256, 216)), plain.crop((64, 36, 256, 216))), 4)

    def test_order_and_transparency(self):
        src = self.picture()
        out = Image.open(self.conv(src, "png", fx={"vignette": 100}, tone={"effect": "invert"}))
        self.assertLess(max(out.getpixel((0, 0))), 30, "反色后暗角仍应是暗的")
        im = Image.new("RGBA", (200, 200), (0, 255, 0, 0))  # 看不见的绿色不能混进边缘
        im.paste((200, 0, 0, 255), (0, 0, 100, 200))
        im.save(self.dir / "t.png")
        for one in self.ONE:
            with self.subTest(one):
                got = Image.open(self.conv(self.dir / "t.png", "png", fx=one))
                self.assertEqual(got.mode, "RGBA")
                self.assertEqual(got.getpixel((190, 100))[3], 0)
                self.assertLess(max(p[1] for p in got.getdata() if p[3] > 20), 12)

    def test_gray_photo_with_profile(self):
        Image.new("L", (64, 64), 120).save(self.dir / "g.jpg", icc_profile=b"gray profile")
        for opts in ({"tone": {"effect": "sepia"}}, {"fx": {"blur": 20}}):
            self.assertNotIn("icc_profile", Image.open(self.conv(self.dir / "g.jpg", "jpg", **opts)).info)

    def test_video_matches_image(self):
        """同样的画面，视频滤镜和图片应得到几乎一样的结果；完整导出只允许多出视频压缩本身的损失。"""
        clip = self.clip()
        self.frame(clip).save(self.dir / "s.png")
        still = Image.open(self.dir / "s.png").convert("RGB")
        tone = {"saturation": 20}
        jobs = [{}, *self.ONE, {"areas": [self.BOX, {**self.BOX, "kind": "blur", "box": [0.5, 0.15, 0.31, 0.47]}]},
                {"blur": 10, "mosaic": 30, "sharpen": 40, "vignette": 60, "areas": [self.BOX]}]
        base = 0
        for one in jobs:
            with self.subTest(one):
                o = {"fx": one}
                chain = ["format=gbrp", *fx.area_filters(o, 640, 360, ""), *fx.picture_filters(o, 640, 360), *fx.sharpen_filters(o, 640, 360, ""), *fx.vignette_filters(self.dir, o, 640, 360, "")]
                subprocess.run([FF, "-v", "error", "-y", "-i", "s.png", "-vf", ",".join(chain), "-frames:v", "1", "r.png"], check=True, cwd=self.dir)
                self.assertLess(mean_gap(Image.open(self.dir / "r.png"), fx.apply_image(still, o)), 1.3)
                want = Image.open(self.conv(self.dir / "s.png", "png", fx=one, tone=tone))
                gap = mean_gap(self.frame(self.conv(clip, "mp4", fx=one, tone=tone, quality="high")), want)
                base = base or gap
                self.assertLess(gap, base + 1.3)

    def test_video_shapes(self):
        """旋转、裁切、奇数大小、非方形像素和各种目标格式都能用。"""
        every = {"blur": 10, "mosaic": 20, "sharpen": 30, "vignette": 50, "areas": [self.BOX, {**self.BOX, "kind": "blur", "box": [0.7, 0.7, 0.3, 0.3]}]}
        clip = self.clip()
        for opts in ({"rotate": 90, "crop": [0.1, 0.2, 0.5, 0.4]}, {"flip_h": True, "speed": 2}, {"crop": [0.5, 0.5, 0.05, 0.08]}, {"height": 240, "target_mb": 0.2},
                     {"subs": {"cues": [[0, 1, "字幕"]]}}):
            with self.subTest(opts):
                p = self.conv(clip, "mp4", fx=every, **opts)
                self.assertGreater(media.probe(self.ctx(p, "mp4"), p)["duration"], 0.3)
        odd, tall = self.clip((321, 181), "odd.mkv"), self.clip((720, 576), "sar.mp4", "-aspect", "16:9")
        self.assertEqual(self.frame(self.conv(odd, "mp4", fx=every)).size, (320, 180))
        self.assertAlmostEqual(self.frame(self.conv(tall, "mp4", fx=every)).size[0] / 576, 16 / 9, delta=0.02)
        for target in ("gif", "webm", "avi"):
            self.conv(clip, target, fx=every)
        out = media.merge(self.ctx(clip, "mp4", clips=[{"fx": every}, {"fx": {"vignette": 100, "areas": [self.BOX]}}]), [clip, tall])[0]
        self.assertLess(max(self.frame(out, 1.5).getpixel((2, 2))), 40)
        frames = [Image.new("RGB", (160, 120), c) for c in ("#c81414", "#1414c8")]
        frames[0].save(self.dir / "a.gif", save_all=True, append_images=frames[1:], duration=200)
        self.assertEqual(Image.open(self.conv(self.dir / "a.gif", "webp", fx=every)).n_frames, 2)
        self.conv(self.dir / "a.gif", "mp4", fx=every)


if __name__ == "__main__":
    unittest.main()
