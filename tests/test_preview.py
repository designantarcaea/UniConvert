import base64
import subprocess
import time
from common import *
from app.preview import Previews

FF = tools.find("ffmpeg")


class Preview(Case):
    def setUp(self):
        super().setUp()
        self.events = []
        self.p = Previews(lambda kind, data: self.events.append(data))
        self.addCleanup(self.p.shutdown)

    def clip(self, name, *codec):
        out = self.dir / name
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=3", "-f", "lavfi", "-i", "sine=d=3",
                        *codec, out], check=True)
        return str(out)

    def wait(self, cond, sec=15):
        end = time.time() + sec
        while time.time() < end and not cond():
            time.sleep(0.03)
        self.assertTrue(cond())

    def test_direct_or_proxy(self):
        h264 = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac")
        got = self.p.open(self.clip("可以 播放.mp4", *h264))
        self.assertTrue(got["url"].startswith("file:///"))
        self.assertEqual((got["width"], got["height"], got["sound"], got["fps"]), (640, 360, True, 25))
        self.assertAlmostEqual(got["duration"], 3, delta=0.1)
        for name, codec in (("a.avi", ("-c:v", "mpeg4", "-c:a", "libmp3lame")), ("b.mp4", ("-c:v", "libx265", "-preset", "ultrafast", "-c:a", "aac"))):
            with self.subTest(name):
                got = self.p.open(self.clip(name, *codec))
                self.assertIsNone(got["url"])
                self.p.proxy(got["id"])
                self.wait(lambda: any(e["id"] == got["id"] and e.get("url") for e in self.events))
                self.assertFalse([e for e in self.events if e.get("error")])

    def test_frames_and_cleanup(self):
        got = self.p.open(self.clip("a.mkv", "-c:v", "mpeg4"))
        for at in (0, 1.5, 99):
            data = self.p.frame(got["id"], at)
            self.assertTrue(base64.b64decode(data.split(",")[1]).startswith(b"\xff\xd8"))
        self.p.strip(got["id"], 6)
        self.wait(lambda: len(self.events) == 6)
        self.assertEqual([e["index"] for e in self.events], list(range(6)))
        work = self.p.open_ones[got["id"]]["ctx"].work
        self.p.proxy(got["id"])
        self.p.close(got["id"])
        self.wait(lambda: not work.exists())
        with self.assertRaises(ConvertError):
            self.p.frame(got["id"], 0)
        with self.assertRaises(ConvertError):
            self.p.open(str(self.file("x.mp4", b"junk")))


if __name__ == "__main__":
    unittest.main()
