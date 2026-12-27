import difflib
import pypdf
from PIL import Image, ImageDraw, ImageFont
from common import *
from app import i18n
from app.engines import pdfs


class Pdf(Case):
    def scan(self, name, text, pages=1, size=56):
        ims = []
        for i in range(pages):
            im = Image.new("RGB", (1400, 400), "white")
            font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", size)
            ImageDraw.Draw(im).text((60, 150), f"{text}", fill="black", font=font)
            ims.append(im)
        p = self.dir / name
        ims[0].save(p, save_all=True, append_images=ims[1:]) if name.endswith("pdf") else ims[0].save(p)
        return p

    def test_images_and_pages(self):
        src = self.scan("扫描.pdf", "x", 12)
        out = self.conv(src, "png")
        self.assertEqual((len(out), out[0].name), (12, i18n.ui("第 01 页.png")))
        self.assertEqual(len(self.conv(src, "jpg", pages="2-4,9")), 4)
        for bad in ("0", "13", "3-1", "a"):
            with self.subTest(bad), self.assertRaises(ConvertError):
                self.conv(src, "png", pages=bad)

    def test_merge_split(self):
        a, b, img = self.scan("a.pdf", "x", 3), self.scan("b.pdf", "y", 2), self.scan("c.png", "z")
        ctx = self.ctx(a, "pdf")
        out = pdfs.merge(ctx, [a, img, b])[0]
        self.assertEqual(len(pypdf.PdfReader(str(out)).pages), 6)
        count = lambda **o: [len(pypdf.PdfReader(str(p)).pages) for p in pdfs.split(self.ctx(out, "pdf", **o))]
        self.assertEqual(count(mode="each"), [1] * 6)
        self.assertEqual(count(mode="every", every=4), [4, 2])
        self.assertEqual(count(mode="ranges", pages="1-2；3，5-6"), [2, 3])
        self.assertEqual(count(mode="extract", pages="6,1"), [2])

    def test_ocr(self):
        want = "请在下周五之前把报告发送给负责人2026"
        for name, size, least in (("s.png", 56, 0.9), ("s.pdf", 56, 0.9), ("small.png", 14, 0.8)):
            with self.subTest(name):
                out = self.conv(self.scan(name, want, size=size), "txt", ocr=True, ocr_language="zh-Hans-CN")
                text = "".join(out.read_text("utf-8").split())
                self.assertGreater(difflib.SequenceMatcher(None, want, text).ratio(), least, text)

    def test_scan_without_text_and_encrypted(self):
        src = self.scan("s.pdf", "x")
        with self.assertRaises(ConvertError):
            self.conv(src, "txt")
        w = pypdf.PdfWriter(clone_from=str(src))
        w.encrypt("secret")
        p = self.dir / "e.pdf"
        w.write(str(p))
        with self.assertRaisesRegex(ConvertError, "密码"):
            self.conv(p, "png")
        with self.assertRaisesRegex(ConvertError, "密码"):
            pdfs.split(self.ctx(p, "pdf"))


if __name__ == "__main__":
    unittest.main()
