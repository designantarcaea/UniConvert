import json
import openpyxl
from common import *

CSV = "编号,名称,价格,备注\n007,苹果,3.5,\"a,b\"\n12345678901234567890,=1+1,2,\n"


class Data(Case):
    def test_all_pairs(self):
        base = self.file("数据.csv", CSV)
        for a in ("xlsx", "tsv", "json", "jsonl", "yaml", "xml"):
            mid = self.conv(base, a)
            for b in formats.targets_for(a):
                if b in ("pdf", "ods", "md", "html"):
                    continue
                with self.subTest(f"{a}→{b}"):
                    self.conv(mid, b)

    def test_values_survive(self):
        base = self.file("数据.csv", CSV)
        for path in ("json", "xlsx", "yaml", "tsv", "jsonl"):
            with self.subTest(path):
                mid = self.conv(base, path)
                out = mid if path == "json" else self.conv(mid, "json")
                rows = json.loads(out.read_text("utf-8"))
                self.assertEqual(rows[0]["编号"], "007")
                self.assertEqual(rows[1]["编号"], "12345678901234567890")
                self.assertEqual(rows[1]["名称"], "=1+1")
                self.assertEqual(rows[0]["价格"], 3.5)
                self.assertEqual(rows[0]["备注"], "a,b")

    def test_no_formula_injection(self):
        wb = openpyxl.load_workbook(self.conv(self.file("a.csv", CSV), "xlsx"))
        self.assertEqual(wb.active["B3"].data_type, "s")

    def test_multi_sheet(self):
        wb = openpyxl.Workbook()
        wb.active.title = "一月"
        wb.active.append(["a", "b"])
        wb.active.append([1, 2])
        wb.create_sheet("二月").append(["c"])
        p = self.dir / "多表.xlsx"
        wb.save(p)
        out = self.conv(p, "csv")
        self.assertEqual(sorted(x.name for x in out), ["多表_一月.csv", "多表_二月.csv"])
        self.assertEqual(set(json.loads(self.conv(p, "json").read_text("utf-8"))), {"一月", "二月"})

    def test_legacy_encodings(self):
        text = "姓名,城市\n张三,我们在上海的办公室\n"
        trad = "姓名,城市\n王小明,我們在臺北的辦公室\n"
        for enc, s in (("gbk", text), ("big5", trad), ("utf-16", text), ("utf-8-sig", trad)):
            with self.subTest(enc):
                rows = json.loads(self.conv(self.file(f"{enc}.csv", s.encode(enc)), "json").read_text("utf-8"))
                self.assertEqual(rows[0]["城市"], s.split("\n")[1].split(",")[1])

    def test_nested(self):
        src = self.file("c.toml", 'title="x"\n[a]\nb=[1,2]\nd=2024-01-02\n')
        self.assertEqual(json.loads(self.conv(src, "json").read_text("utf-8"))["a"], {"b": [1, 2], "d": "2024-01-02"})
        for t in ("yaml", "xml", "csv", "xlsx", "md", "html"):
            self.conv(src, t)
        xml = self.file("x.xml", '<r><i id="1">a</i><i id="2">b</i></r>')
        self.assertEqual(json.loads(self.conv(xml, "json").read_text("utf-8")),
                         {"r": {"i": [{"@id": 1, "#text": "a"}, {"@id": 2, "#text": "b"}]}})
        self.assertIn('id="2"', self.conv(self.conv(xml, "json"), "xml").read_text("utf-8"))

    def test_bad(self):
        for name in ("a.json", "a.toml", "a.xml", "a.xlsx"):
            with self.subTest(name), self.assertRaises(ConvertError):
                self.conv(self.file(name, "{[<"), "csv")


if __name__ == "__main__":
    unittest.main()
