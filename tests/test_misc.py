import glob
import tarfile
import zipfile
from common import *

SRT = "1\n00:00:01,000 --> 00:00:02,500\n你好 <i>世界</i>\n\n2\n00:01:03,120 --> 00:01:05,000\n第二行\n换行 {\\an8}\n"


class Misc(Case):
    def test_archives(self):
        z = self.dir / "资料.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("文件夹/说明.txt", "你好" * 500)
            f.writestr("空/", "")
        for t in formats.ARCHIVE_OUT:
            if t == "zip":
                continue
            with self.subTest(t):
                back = self.conv(self.conv(z, t), "zip")
                with zipfile.ZipFile(back) as f:
                    self.assertEqual(f.read("文件夹/说明.txt").decode(), "你好" * 500)
                    self.assertIn("空/", f.namelist())

    def test_old_zip_names(self):
        for enc, name in (("gbk", "我们的文件说明.txt"), ("big5", "我們的檔案說明.txt")):
            z = self.dir / f"{enc}.zip"
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("X" * len(name.encode(enc)), "hi")
            z.write_bytes(z.read_bytes().replace(b"X" * len(name.encode(enc)), name.encode(enc)))
            with self.subTest(enc), tarfile.open(self.conv(z, "tar")) as t:
                self.assertEqual(t.getnames(), [name])

    def test_path_escape_blocked(self):
        for bad in ("../evil.txt", "C:/evil.txt", "/evil.txt", "a/../../evil.txt"):
            z = self.dir / "bad.zip"
            with zipfile.ZipFile(z, "w") as f:
                f.writestr(bad, "x")
            with self.subTest(bad), self.assertRaises(ConvertError):
                self.conv(z, "tar")
        self.assertEqual([p for p in self.dir.rglob("evil.txt")], [])

    def test_subtitles(self):
        src = self.file("a.srt", SRT)
        for t in ("vtt", "ass", "lrc"):
            with self.subTest(t):
                text = self.conv(self.conv(src, t), "srt").read_text("utf-8")
                self.assertIn("00:00:01,000 -->", text)
                self.assertIn("00:01:03,120", text)
                self.assertIn("你好", text)
        self.assertEqual(self.conv(src, "txt").read_text("utf-8"), "你好 世界\n第二行\n换行\n")

    def test_fonts(self):
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.t2CharStringPen import T2CharStringPen
        from fontTools.ttLib import TTFont
        win = Path("C:/Windows/Fonts/arial.ttf")
        for t in ("woff", "woff2"):
            out = self.conv(win, t)
            self.assertEqual(TTFont(self.conv(out, "ttf")).getBestCmap(), TTFont(win).getBestCmap())
        fb = FontBuilder(1000, isTTF=False)
        fb.setupGlyphOrder([".notdef", "A"])
        fb.setupCharacterMap({65: "A"})
        chars = {}
        for g in (".notdef", "A"):
            pen = T2CharStringPen(600, None)
            pen.moveTo((50, 0)); pen.curveTo((50, 400), (550, 400), (550, 0)); pen.closePath()
            chars[g] = pen.getCharString()
        fb.setupCFF("T", {}, chars, {})
        fb.setupHorizontalMetrics({".notdef": (600, 50), "A": (600, 50)})
        fb.setupHorizontalHeader(ascent=800, descent=-200)
        fb.setupNameTable({"familyName": "T", "styleName": "Regular"}); fb.setupOS2(); fb.setupPost()
        p = self.dir / "t.otf"
        fb.save(p)
        f = TTFont(self.conv(p, "ttf"))
        self.assertIn("glyf", f)
        self.assertGreater(f["glyf"]["A"].numberOfContours, 0)
        with self.assertRaises(ConvertError):
            self.conv(self.conv(win, "woff"), "otf")

    def test_place_never_overwrites(self):
        self.file("a.txt", "原来的")
        new = self.dir / "w"
        new.mkdir()
        (new / "a.txt").write_text("新的", encoding="utf-8")
        out = convert.place([new / "a.txt"], self.dir, "a", "txt")
        self.assertEqual(out[0].name, "a (1).txt")
        self.assertEqual((self.dir / "a.txt").read_text("utf-8"), "原来的")


if __name__ == "__main__":
    unittest.main()
