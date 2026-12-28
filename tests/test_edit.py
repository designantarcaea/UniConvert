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

    def text_rows(self, p, at, color=(255, 255, 255)):
        """这一帧里有没有字幕，返回文字所在的上下范围（占画面高度的比例）。"""
        im = self.look(p, at)[4]
        w, h = im.size
        px = im.load()
        rows = [y for y in range(h) if sum(all(abs(a - b) < 45 for a, b in zip(px[x, y], color)) for x in range(0, w, 2)) >= 3]
        return (rows[0] / h, rows[-1] / h) if rows else None

    def test_subtitles(self):
        src = self.clip(size=(640, 360), sec=6)
        subs = {"cues": [[1, 2, "第一句字幕"], [3, 5, "第二句很长的字幕", "第二句\n很长的字幕"], [4, 4.5, "  "]]}
        out = self.conv(src, "mp4", subs=subs)
        self.assertEqual([bool(self.text_rows(out, t)) for t in (0.5, 1.5, 2.5, 3.5, 5.5)], [False, True, False, True, False])
        one, two = self.text_rows(out, 1.5), self.text_rows(out, 3.5)
        self.assertGreater(one[0], 0.8)
        self.assertGreater(two[1] - two[0], (one[1] - one[0]) * 1.6, "应该是两行")
        with self.subTest("截取和变速后仍对得上"):
            out = self.conv(src, "mp4", subs=subs, start="2.5", speed=2)  # 第二句应在 0.25~1.25 秒
            self.assertEqual([bool(self.text_rows(out, t)) for t in (0.1, 0.5, 1.1, 1.5)], [False, True, True, False])
        with self.subTest("样式"):
            plain = self.clip("p.mp4", (640, 360), 3, color=B)
            out = self.conv(plain, "mp4", subs={**subs, "place": "top", "size": "l", "color": "yellow"}, rotate=90)
            top = self.text_rows(out, 1.5, (255, 225, 0))
            self.assertLess(top[1], 0.25, "旋转后字幕仍应是正的，在最上面")
        with self.subTest("特殊字符"):
            odd = {"cues": [[0, 2, "{\\b1}a\\Nb%,;:'[x]"]]}
            self.assertTrue(self.text_rows(self.conv(src, "mp4", subs=odd), 1))
        self.assertTrue(self.text_rows(self.conv(src, "gif", subs=subs), 1.5))
        out = self.conv(src, "mp4", subs=subs, target_mb=0.3)
        self.assertTrue(self.text_rows(out, 1.5))
        for bad in ({"cues": [["a", 1, "x"]]}, {"cues": [[0, 1, "x"]], "size": "xx"}):
            with self.assertRaises(ConvertError):
                self.conv(src, "mp4", subs=bad)

    def level(self, p, start, length, freq=None):
        band = f"bandpass=f={freq}:w=60," if freq else ""
        t = subprocess.run([FF, "-ss", str(start), "-t", str(length), "-i", p, "-af", band + "volumedetect", "-f", "null", "NUL"],
                           capture_output=True, text=True).stderr
        return float(t.split("mean_volume:")[1].split()[0])

    def test_music(self):
        src = self.clip(sec=6)  # 原声 440 Hz
        song = self.dir / "配乐 1.mp3"  # 2 秒的 1500 Hz，需要循环
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=1500:d=2", song], check=True)
        out = self.conv(src, "mp4", music={"path": str(song), "volume": 100})
        self.assertAlmostEqual(self.look(out)[1], 6, delta=0.15)
        for at in (0.5, 3, 4.3):
            self.assertGreater(self.level(out, at, 0.5, 1500), -35, f"第 {at} 秒应有配乐（自动循环）")
            self.assertGreater(self.level(out, at, 0.5, 440), -35, "原声应保留")
        self.assertLess(self.level(out, 5.8, 0.15, 1500), self.level(out, 3, 0.5, 1500) - 12, "结尾应淡出")
        low = self.conv(src, "mp4", music={"path": str(song), "volume": 25, "fade": False})
        self.assertAlmostEqual(self.level(out, 3, 0.5, 1500) - self.level(low, 3, 0.5, 1500), 12, delta=2)
        self.assertGreater(self.level(low, 5.7, 0.2, 1500), self.level(low, 3, 0.5, 1500) - 3)
        for opts in ({"mute": True}, {"speed": 2}):
            with self.subTest(opts):
                got = self.conv(src, "mp4", music={"path": str(song)}, **opts)
                self.assertGreater(self.level(got, 0.5, 0.5, 1500), -40, "配乐不受静音和变速影响")
                self.assertEqual(self.level(got, 0.5, 0.5, 440) < -50, "mute" in opts, "变速不改变音高")
        quiet = self.clip("无声.mp4", sound=False, sec=3)
        self.assertTrue(self.look(self.conv(quiet, "webm", music={"path": str(song)}))[2])
        self.conv(src, "mp4", music={"path": str(song)}, target_mb=0.3)
        self.assertAlmostEqual(self.look_audio(self.conv(src, "mp3", music={"path": str(song)})), 6, delta=0.2)
        for bad in ("没有.mp3", quiet):
            with self.assertRaises(ConvertError):
                self.conv(src, "mp4", music={"path": str(bad)})

    def test_merge_with_subtitles_and_music(self):
        a, b = self.clip("a.mp4", (640, 360), 3), self.clip("b.mp4", (360, 640), 3, sound=False)
        song = self.dir / "s.wav"
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=1500:d=9", song], check=True)
        clips = [{"subs": {"cues": [[1, 2, "甲"]]}}, {"start": "1", "subs": {"cues": [[1.5, 2.5, "乙乙乙乙"]], "size": "l"}}]
        for sources, sound in (([a, b], True), ([b, b], False)):
            out = media.merge(self.ctx(a, "mp4", clips=clips, music={"path": str(song), "volume": 80}), sources)[0]
            self.assertEqual([bool(self.text_rows(out, t)) for t in (0.5, 1.5, 2.5, 3.2, 4, 4.8)], [False, True, False, False, True, False])
            self.assertGreater(self.level(out, 4, 0.5, 1500), -35)
            self.assertEqual(self.level(out, 1, 0.5, 440) > -40, sound)
            self.assertAlmostEqual(self.look(out)[1], 5, delta=0.15)


if __name__ == "__main__":
    unittest.main()
