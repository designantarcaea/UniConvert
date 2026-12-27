import json
import subprocess
import threading
import time
from common import *

FF = tools.find("ffmpeg")


def probe(p):
    r = subprocess.run([FF.parent / "ffprobe.exe", "-v", "error", "-print_format", "json", "-show_format",
                        "-show_streams", p], capture_output=True, text=True, encoding="utf-8")
    d = json.loads(r.stdout)
    return {s["codec_type"]: s for s in d["streams"]}, float(d["format"].get("duration", 0))


class Media(Case):
    def video(self, name="影片 1.mp4", size="321x241", sec=3, extra=()):
        p = self.dir / name
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=25:d={sec}", "-f", "lavfi", "-i",
                        f"sine=440:d={sec}", "-pix_fmt", "yuv444p", "-c:v", "libx264", "-preset", "ultrafast", *extra, p],
                       check=True)
        return p

    def test_video_targets(self):
        src = self.video()
        for t in formats.VIDEO_OUT:
            with self.subTest(t):
                s, d = probe(self.conv(src, t))
                self.assertIn("video", s)
                self.assertAlmostEqual(d, 3, delta=0.5)
                self.assertEqual("audio" in s, t != "gif")
                self.assertTrue(self.seen, "没有进度")

    def test_audio_targets(self):
        src = self.video()
        for t in formats.AUDIO_OUT:
            with self.subTest(t):
                out = self.conv(src, t)
                s, d = probe(out)
                self.assertEqual(list(s), ["audio"])
                back = self.conv(out, "wav" if t != "wav" else "flac")  # 裸 AAC 不记录时长，解码后再量
                self.assertAlmostEqual(probe(back)[1], 3, delta=0.2)

    def test_options(self):
        src = self.video(size="1280x720", sec=6)
        s, d = probe(self.conv(src, "mp4", height=360, start="0:01", end="0:03", fps=10, mute=True))
        self.assertEqual((s["video"]["height"], s["video"]["r_frame_rate"], "audio" in s), (360, "10/1", False))
        self.assertAlmostEqual(d, 2, delta=0.2)
        for t in ("mp4", "webm"):
            out = self.conv(src, t, target_mb=0.3)
            self.assertLessEqual(out.stat().st_size, 0.3 * 1024 * 1024, t)
        with self.assertRaises(ConvertError):
            self.conv(src, "mp4", target_mb=0.05)
        with self.assertRaises(ConvertError):
            self.conv(src, "mp4", start="5", end="2")

    def test_copy_is_lossless(self):
        src = self.conv(self.video(), "mp4", quality="high")
        t0 = time.time()
        s, _ = probe(self.conv(src, "mkv"))
        self.assertEqual(s["video"]["codec_name"], "h264")
        self.assertLess(time.time() - t0, 3)

    def test_gif_to_mp4_and_errors(self):
        gif = self.conv(self.video(), "gif")
        self.assertIn("video", probe(self.conv(gif, "mp4"))[0])
        with self.assertRaises(ConvertError):
            self.conv(gif, "webm", start="99")
        with self.assertRaises(ConvertError):
            self.conv(self.file("x.mp4", b"junk"), "mp3")

    def test_cancel(self):
        ctx = self.ctx(self.video(size="1920x1080", sec=20), "webm")
        threading.Timer(1.5, ctx.cancel.set).start()
        t0 = time.time()
        with self.assertRaises(Exception) as e:
            convert.run_engine(ctx)
        self.assertEqual(type(e.exception).__name__, "Cancelled")
        self.assertLess(time.time() - t0, 6)


if __name__ == "__main__":
    unittest.main()
