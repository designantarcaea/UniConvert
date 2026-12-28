import atexit
import os
import shutil
import time
import zipfile
from common import *

os.environ["UNICONVERT_DATA"] = str(Path(tempfile.mkdtemp(prefix="uc-data-")))
atexit.register(shutil.rmtree, os.environ["UNICONVERT_DATA"], ignore_errors=True)
from PIL import Image  # noqa: E402
from app import i18n, jobs, net, settings, watch  # noqa: E402


def wait(cond, sec=20):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.03)
    return False


class Jobs(Case):
    def setUp(self):
        super().setUp()
        shutil.rmtree(settings.data_dir(), ignore_errors=True)
        self.events = []
        self.m = jobs.Manager(lambda kind, data: self.events.append((kind, data)))

    def tearDown(self):
        self.m.shutdown()
        super().tearDown()

    def png(self, name):
        p = self.dir / name
        Image.new("RGB", (50, 50), "red").save(p)
        return str(p)

    def run_all(self, sid):
        self.m.start([i["id"] for i in self.m.session(sid)["items"]])
        self.assertTrue(wait(lambda: not self.m.busy()))
        return self.m.session(sid)["items"]

    def test_batch_folder_and_history(self):
        s = self.m.create()
        (self.dir / "子").mkdir()
        for n in ("a.png", "b.png", "子/c.png"):
            self.png(n)
        self.file("d.xyz", "?")
        r = self.m.add_paths(s["id"], [str(self.dir), str(self.dir / "d.xyz")])
        self.assertEqual((r["added"], r["skipped"]), (3, ["d.xyz"]))
        self.m.edit([i["id"] for i in s["items"]], "webp", {"quality": 50, "evil": 1})
        self.assertEqual(s["items"][0]["opts"], {"quality": 50})
        items = self.run_all(s["id"])
        self.assertEqual({i["status"] for i in items}, {"done"}, items)
        self.assertTrue((self.dir / "子" / "c.webp").is_file())
        self.assertTrue((self.dir / "a.png").is_file())
        self.m.save_now()
        self.assertEqual(jobs.Manager(lambda *a: None).sessions[0]["items"][0]["status"], "done")
        s2 = self.m.create()
        self.m.add_paths(s2["id"], [str(self.dir / "a.png")])
        self.assertEqual(s2["items"][0]["target"], "webp", "应记住上次的格式")

    def test_changing_format_keeps_edits(self):
        s = self.m.create()
        self.m.add_paths(s["id"], [str(self.file("a.mov", "x"))])
        it = s["items"][0]
        edits = {"crop": [0, 0, 0.5, 1], "subs": {"cues": [[0, 1, "字"]]}, "music": {"path": "x.mp3"}, "tone": {"effect": "invert"}, "start": "0:01"}
        self.m.edit([it["id"]], "mp4", {**edits, "quality": "high"})
        self.m.edit([it["id"]], "mkv", None)
        self.assertEqual(it["opts"], edits, "画质随格式重置，编辑内容必须保留")

    def test_output_folder(self):
        out = self.dir / "结果"
        settings.save({"output_mode": "folder", "output_dir": str(out)})
        s = self.m.create()
        self.m.add_paths(s["id"], [self.png("a.png")])
        self.m.edit([s["items"][0]["id"]], "jpg", None)
        for _ in range(2):
            self.run_all(s["id"])
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["a (1).jpg", "a.jpg"])

    def test_errors_do_not_stop_queue(self):
        s = self.m.create()
        self.m.add_paths(s["id"], [str(self.file("bad.png", "x")), self.png("gone.png"), self.png("ok.png")])
        self.m.edit([i["id"] for i in s["items"]], "jpg", None)
        os.remove(self.dir / "gone.png")
        items = self.run_all(s["id"])
        self.assertEqual([i["status"] for i in items], ["error", "error", "done"])
        self.assertTrue(items[0]["message"] and "不存在" in items[1]["message"])
        self.assertEqual([p.name for p in self.dir.glob("*uc-part*")], [])

    def test_missing_tool_waits_then_resumes(self):
        s = self.m.create()
        self.m.add_paths(s["id"], [str(self.file("a.md", "# 你好"))])
        it = s["items"][0]
        self.m.edit([it["id"]], "docx", None)
        real = tools.find
        fake = {"on": False}
        tools.find = lambda t: real(t) if t != "pandoc" else (Path(PANDOC) if fake["on"] else None)
        install = tools.install
        tools.install = lambda t, p, c: (p(5, 10), fake.update(on=True))
        try:
            self.m.start([it["id"]])
            self.assertEqual((it["status"], it["needs"]), ("need_tool", ["pandoc"]))
            self.m.install_tools(["pandoc"])
            self.assertTrue(wait(lambda: it["status"] in ("done", "error")))
            self.assertEqual(it["status"], "done", it["message"])
        finally:
            tools.find, tools.install = real, install

    def test_pdf_tools(self):
        s = self.m.create()
        a, b = self.png("a.png"), self.png("b.png")
        self.m.tool_job(s["id"], "merge", [a, b], {}, "合同/全")
        self.assertTrue(wait(lambda: not self.m.busy()))
        out = Path(s["items"][0]["output"])
        self.assertEqual(out.name, "合同_全.pdf")
        self.m.tool_job(s["id"], "split", [str(out)], {"mode": "each"})
        self.assertTrue(wait(lambda: not self.m.busy()))
        self.assertEqual(len(list(Path(s["items"][1]["output"]).iterdir())), 2)
        with self.assertRaises(ConvertError):
            self.m.tool_job(s["id"], "merge", [a], {})

    def test_watch(self):
        folder = self.dir / "监视"
        folder.mkdir()
        self.png("监视/old.png")
        w = watch.Watcher(self.m, 0.1)
        rule = w.add(str(folder), "jpg")
        with self.assertRaises(ValueError):
            w.add(str(folder), "jpg")
        time.sleep(0.4)
        self.png("监视/new.png")
        self.assertTrue(wait(lambda: (folder / i18n.ui("已转换") / "new.jpg").is_file()))
        time.sleep(0.5)
        self.assertEqual([p.name for p in (folder / i18n.ui("已转换")).iterdir()], ["new.jpg"], "旧文件不应转换，也不应重复")
        w.update(rule["id"], False)
        self.png("监视/skip.png")
        time.sleep(0.4)
        w.update(rule["id"], True)
        time.sleep(0.4)
        self.assertFalse((folder / i18n.ui("已转换") / "skip.jpg").exists())
        w.stop.set()

    def test_download_resume_and_checksum(self):
        import hashlib
        import http.server
        import threading
        body = os.urandom(900_000)
        hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                hits.append(start)
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(body) - start))
                self.end_headers()
                self.wfile.write(body[start:start + 300_000])  # 每次都中途断线

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}/f.bin"
        dest = self.dir / "f.bin"
        net.download(url, dest, hashlib.sha256(body).hexdigest())
        self.assertEqual(dest.read_bytes(), body)
        self.assertEqual(hits, [0, 300_000, 600_000])
        with self.assertRaises(net.DownloadError):
            net.download(url, self.dir / "g.bin", "0" * 64)
        self.assertEqual(list(self.dir.glob("g.bin*")), [], "校验失败的文件必须删除")
        srv.shutdown()


    def test_slow_connection_is_replaced(self):
        import hashlib
        import http.server
        import threading
        body = os.urandom(3_000_000)
        hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if self.path == "/gone":
                    return self.send_error(404)
                start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(body) - start))
                self.end_headers()
                try:
                    if self.path == "/slow":
                        for i in range(start, len(body), 2000):  # 约 40 KB/s，全部下完要一分多钟
                            self.wfile.write(body[i:i + 2000])
                            time.sleep(0.05)
                    else:
                        self.wfile.write(body[start:])
                except OSError:
                    pass

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base, digest = f"http://127.0.0.1:{srv.server_port}", hashlib.sha256(body).hexdigest()
        t0 = time.time()
        net.download([base + "/slow", base + "/gone", base + "/fast"], self.dir / "s.bin", digest, patience=0.5)
        self.assertEqual((self.dir / "s.bin").read_bytes(), body)
        self.assertEqual(hits, ["/slow", "/gone", "/fast"])
        self.assertLess(time.time() - t0, 5)
        with self.assertRaisesRegex(net.DownloadError, "404"):
            net.download(base + "/gone", self.dir / "n.bin", digest)
        srv.shutdown()


PANDOC = os.environ.get("UC_PANDOC", "")

if __name__ == "__main__":
    unittest.main()
