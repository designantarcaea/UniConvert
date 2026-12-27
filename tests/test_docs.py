import base64
import subprocess
import pypdfium2
from common import *

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
MD = "# 标题一\n\n正文 **粗体**，公式 $x^2$。\n\n| 甲 | 乙 |\n|---|---|\n| 1 | 2 |\n\n![图](pic.png)\n"


def pdf_text(p):
    d = pypdfium2.PdfDocument(str(p))
    return "".join(page.get_textpage().get_text_bounded() for page in d)


class PandocDocs(Case):
    def test_md_everywhere(self):
        self.file("pic.png", PNG)
        src = self.file("笔记 1.md", MD)
        for t in formats.targets_for("md"):
            if t == "pdf":
                continue
            with self.subTest(t):
                self.conv(src, t)
        self.assertIn("data:image/png", self.conv(src, "html").read_text("utf-8"))
        back = self.conv(self.conv(src, "docx"), "md")
        self.assertEqual(len(back), 2, "图片应一并导出")
        self.assertIn("标题一", back[0].read_text("utf-8"))
        self.assertTrue(list(back[1].rglob("*.png")))

    def test_epub_html(self):
        self.file("pic.png", PNG)
        epub = self.conv(self.file("b.md", MD), "epub")
        out = self.conv(epub, "html")
        self.assertIn("标题一", (out if isinstance(out, Path) else out[0]).read_text("utf-8"))

    def test_txt_not_mangled(self):
        src = self.file("t.txt", "# 不是标题\n* 不是列表 <b>&\n\n第二段".encode("gbk"))
        text = self.conv(self.conv(src, "docx"), "txt").read_text("utf-8")
        self.assertIn("# 不是标题", text)
        self.assertIn("<b>&", text)


class EdgePdf(Case):
    def test_pdf(self):
        self.file("pic.png", PNG)
        for name, body in (("a.md", MD), ("a.html", "<meta charset=utf-8><p>标题一"), ("a.txt", "标题一\n第二行")):
            with self.subTest(name):
                out = self.conv(self.file(name, body), "pdf")
                self.assertIn("标题一", pdf_text(out))


class OfficeDocs(Case):
    def test_docx(self):
        self.file("pic.png", PNG)
        docx = self.conv(self.file("报告 (终稿).md", MD), "docx")
        pdf = self.conv(docx, "pdf")
        self.assertEqual(pdf.name, "报告 (终稿).pdf")
        self.assertIn("标题一", pdf_text(pdf))
        back = self.conv(pdf, "docx")
        self.assertGreater(back.stat().st_size, 2000)

    def test_sheet(self):
        x = self.conv(self.file("s.csv", "名称,数\n甲,1\n"), "xlsx")
        ods = self.conv(x, "ods")
        self.assertIn("甲,1", self.conv(ods, "csv").read_text("utf-8-sig"))
        self.assertIn("甲", pdf_text(self.conv(x, "pdf")))

    def test_slides(self):
        src = self.dir / "简报.pptx"
        md = self.file("s.md", "# 第一张标题\n\n- 要点\n\n# 第二张\n\n内容\n")
        subprocess.run([tools.find("pandoc"), md, "-o", src], check=True)
        self.assertIn("第一张标题", pdf_text(self.conv(src, "pdf")))
        self.assertEqual(len(self.conv(src, "png")), 2)
        self.assertIn("第二张", "".join(self.conv(src, "txt").read_text("utf-8").split()))  # 版面里会换行
        self.conv(self.conv(src, "odp"), "pptx")

    def test_legacy_office(self):
        """doc / xls / ppt 只能读取，先用 LibreOffice 造样本。"""
        docx = self.conv(self.file("旧.md", "# 旧文档\n\n正文\n"), "docx")
        xlsx = self.conv(self.file("旧表.csv", "名称,数\n甲,1\n"), "xlsx")
        for src, ext in ((docx, "doc"), (xlsx, "xls")):
            subprocess.run([tools.find("libreoffice"), f"-env:UserInstallation={(self.dir / 'lo').as_uri()}", "--headless",
                            "--convert-to", ext, "--outdir", self.dir, src], check=True, capture_output=True)
        doc, xls = self.dir / "旧.doc", self.dir / "旧表.xls"
        self.assertIn("旧文档", pdf_text(self.conv(doc, "pdf")))
        self.assertIn("旧文档", self.conv(doc, "md").read_text("utf-8"))
        self.assertIn("甲,1", self.conv(xls, "csv").read_text("utf-8-sig"))

    def test_broken(self):
        with self.assertRaises(ConvertError):
            self.conv(self.file("x.docx", b"PK junk"), "pdf")
        with self.assertRaisesRegex(ConvertError, "密码"):
            self.conv(self.file("y.xlsx", b"\xd0\xcf\x11\xe0" + b"0" * 600), "pdf")


if __name__ == "__main__":
    unittest.main()
