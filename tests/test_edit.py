import json
import subprocess
from PIL import Image
from common import *
from app.engines import media

FF = tools.find("ffmpeg")
R, G, B, Y = (220, 30, 30), (30, 170, 60), (40, 70, 220), (230, 210, 40)


class Edit(Case):
    """四角颜色不同的视频：左上红、右上绿、左下蓝、右下黄。"""

    def clip(self, name="a.mp4", size=(320, 240), sec=2, sound=True, color=None, extra=()):
        im = Image.new("RGB", size, color or R)
        if not color:
            w, h = size[0] // 2, size[1] // 2
            im.paste(G, (w, 0, size[0], h))
            im.paste(B, (0, h, w, size[1]))
            im.paste(Y, (w, h, size[0], size[1]))
        im.save(self.dir / "f.png")
        p = self.dir / name
        subprocess.run([FF, "-v", "error", "-y", "-loop", "1", "-r", "25", "-t", str(sec), "-i", self.dir / "f.png",
                        *(["-f", "lavfi", "-i", f"sine=440:d={sec}"] if sound else []), "-pix_fmt", "yuv420p",
                        "-c:v", "libx264", "-preset", "ultrafast", *extra, p], check=True)
        return p

    def look(self, p, at=0.5):
        """返回 (大小, 时长, 有没有声音, 四角颜色, 图片)。"""
        d = json.loads(subprocess.run([FF.parent / "ffprobe.exe", "-v", "error", "-print_format", "json", "-show_format",
                                       "-show_streams", p], capture_output=True, text=True).stdout)
        subprocess.run([FF, "-v", "error", "-y", "-ss", str(at), "-i", p, "-frames:v", "1", self.dir / "o.png"], check=True)
        im = Image.open(self.dir / "o.png").convert("RGB")
        im.load()
        w, h = im.size
        near = lambda c: min("RGBYK", key=lambda k: sum((a - b) ** 2 for a, b in zip(c, dict(R=R, G=G, B=B, Y=Y, K=(0, 0, 0))[k])))
        corners = "".join(near(im.getpixel(q)) for q in ((6, 6), (w - 7, 6), (6, h - 7), (w - 7, h - 7)))
        return im.size, float(d["format"]["duration"]), any(s["codec_type"] == "audio" for s in d["streams"]), corners, im

    def test_rotate_and_flip(self):
        src = self.clip()
        self.assertEqual(self.look(src)[3], "RGBY")
        for opts, corners, size in (({"rotate": 90}, "BRYG", (240, 320)), ({"rotate": 180}, "YBGR", (320, 240)),
                                    ({"rotate": 270}, "GYRB", (240, 320)), ({"flip_h": True}, "GRYB", (320, 240)),
                                    ({"flip_v": True}, "BYRG", (320, 240)), ({"rotate": 90, "flip_h": True}, "RBGY", (240, 320))):
            with self.subTest(opts):
                got = self.look(self.conv(src, "mp4", **opts))
                self.assertEqual((got[3], got[0]), (corners, size))

    def test_crop_is_applied_after_rotation(self):
        src = self.clip()
        got = self.look(self.conv(src, "mp4", crop=[0.5, 0, 0.5, 0.5]))
        self.assertEqual((got[0], got[3]), ((160, 120), "GGGG"))
        got = self.look(self.conv(src, "mp4", rotate=90, crop=[0.5, 0, 0.5, 0.5]))
        self.assertEqual((got[0], got[3]), ((120, 160), "RRRR"))
        for bad in ([0.6, 0, 0.6, 1], [0, 0, 0, 1], ["x", 0, 1, 1], [0, 0, 1]):
            with self.subTest(bad), self.assertRaises(ConvertError):
                self.conv(src, "mp4", crop=bad)

    def test_speed_trim_volume(self):
        src = self.clip(sec=4)
        for opts, sec in (({"speed": 2}, 2), ({"speed": 0.25, "end": "1"}, 4), ({"speed": 4}, 1),
                          ({"start": "1", "end": "3", "speed": 0.5}, 4)):
            with self.subTest(opts):
                _, d, sound, *_ = self.look(self.conv(src, "mp4", **opts), 0.2)
                self.assertAlmostEqual(d, sec, delta=0.15)
                self.assertTrue(sound)

        def level(p):
            t = subprocess.run([FF, "-i", p, "-af", "volumedetect", "-f", "null", "NUL"], capture_output=True, text=True).stderr
            return float(t.split("mean_volume:")[1].split()[0])
        base = level(self.conv(src, "wav"))
        self.assertAlmostEqual(level(self.conv(src, "wav", volume=50)), base - 6, delta=0.5)
        self.assertGreater(level(self.conv(src, "wav", volume=200)), base + 4)
        self.assertAlmostEqual(self.look_audio(self.conv(src, "mp3", speed=2)), 2, delta=0.15)

    def look_audio(self, p):
        return float(subprocess.run([FF.parent / "ffprobe.exe", "-v", "error", "-show_entries", "format=duration", "-of",
                                     "csv=p=0", p], capture_output=True, text=True).stdout)

    def test_other_targets(self):
        src = self.clip()
        for t in ("webm", "avi", "gif", "mkv"):
            with self.subTest(t):
                got = self.look(self.conv(src, t, rotate=90, speed=2, crop=[0, 0, 1, 0.5]), 0.2)
                self.assertEqual(got[3], "BRBR")
                self.assertAlmostEqual(got[1], 1, delta=0.2)
        out = self.conv(src, "mp4", rotate=90, target_mb=0.2)
        self.assertLessEqual(out.stat().st_size, 0.2 * 2**20)

    def test_phone_video_with_rotation_mark(self):
        src = self.clip()
        phone = self.dir / "phone.mp4"
        subprocess.run([FF, "-v", "error", "-display_rotation:v:0", "-90", "-i", src, "-c", "copy", phone], check=True)
        info = media.probe(self.ctx(phone, "mp4"))
        self.assertEqual(media.display_size(info["video"]), (240, 320))
        shown = self.look(phone)
        got = self.look(self.conv(phone, "mp4", crop=[0, 0, 0.5, 0.5]))
        self.assertEqual((got[0], set(got[3])), ((120, 160), {shown[3][0]}))

    def test_merge(self):
        a, b = self.clip("a.mp4", sec=2), self.clip("b.mov", (240, 320), 3, sound=False)
        c = self.clip("c.mkv", (640, 360), 1, color=G)
        ctx = self.ctx(a, "mp4", clips=[{}, {"start": "1", "speed": 2}, {"rotate": 90}])
        out = media.merge(ctx, [a, b, c])[0]
        size, sec, sound, corners, _ = self.look(out, 1)
        self.assertEqual((size, sound, corners), ((320, 240), True, "RGBY"))
        self.assertAlmostEqual(sec, 2 + 1 + 1, delta=0.15)
        size, *_, corners, im = self.look(out, 2.5)
        self.assertEqual(corners, "KKKK", "竖屏放进横屏应补黑边")
        self.assertGreater(im.getpixel((120, 60))[0], 180)
        self.assertGreater(self.look(out, 3.6)[4].getpixel((160, 120))[1], 140)
        self.assertGreater(len(self.seen), 1)
        for t, canvas, want in (("webm", "720v", (720, 1280)), ("mp4", "square", (1080, 1080))):
            ctx = self.ctx(a, t, canvas=canvas)
            self.assertEqual(self.look(media.merge(ctx, [a, c])[0])[0], want)
        ctx = self.ctx(b, "mp4", target_mb=0.3)
        out = media.merge(ctx, [b, b])[0]
        self.assertLessEqual(out.stat().st_size, 0.3 * 2**20)
        self.assertFalse(self.look(out)[2], "都没有声音时不应加声音")
        for bad in ([a], [a, self.file("x.mp4", b"junk")]):
            with self.assertRaises(ConvertError):
                media.merge(self.ctx(a, "mp4"), bad)


if __name__ == "__main__":
    unittest.main()
