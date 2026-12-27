import hashlib
import http.server
import json
import os
import threading
import time
from unittest import mock
from common import *
from app import VERSION, net, settings, update

SETUP = os.urandom(400_000)


class Update(Case):
    def setUp(self):
        super().setUp()
        self.release, self.hits = {}, []
        case = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                case.hits.append(self.path)
                if self.path.endswith(".exe"):
                    body = SETUP
                elif case.release:
                    body = json.dumps(case.release).encode()
                else:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_port}"
        for p in (mock.patch.dict(os.environ, {"UNICONVERT_DATA": str(self.dir / "data")}),
                  mock.patch.object(update, "API", self.base), mock.patch.object(update, "SITE", self.base),
                  mock.patch.object(update, "installed", lambda: True)):
            p.start()
            self.addCleanup(p.stop)
        self.events = []
        self.u = update.Updater(lambda kind, data: self.events.append(data))

    def publish(self, version, digest=None, url=None):
        name = f"UniConvert-setup-{version}.exe"
        self.release = {"tag_name": f"v{version}", "assets": [
            {"name": f"UniConvert-portable-{version}.zip", "size": 1, "digest": "sha256:" + "0" * 64, "browser_download_url": "x"},
            {"name": name, "size": len(SETUP), "digest": digest or "sha256:" + hashlib.sha256(SETUP).hexdigest(),
             "browser_download_url": url or f"{self.base}/{update.REPO}/releases/download/v{version}/{name}"}]}

    def wait(self, state):
        end = time.time() + 8
        while time.time() < end and not (self.events and self.events[-1]["state"] == state):
            time.sleep(0.02)
        self.assertEqual(self.events[-1]["state"], state, self.events[-1])

    def test_versions(self):
        self.assertIsNone(self.u.check(True), "还没有发布过")
        patcher = mock.patch.object(update, "VERSION", "1.0.9")
        patcher.start()
        self.addCleanup(patcher.stop)
        for v, newer in (("1.0.9", False), ("1.0.8", False), ("1.0.10", True), ("2.0.0", True)):
            self.publish(v)
            with self.subTest(v):
                self.assertEqual(bool(self.u.check(True)), newer)
        self.release["tag_name"] = "latest-build"
        self.assertIsNone(self.u.check(True))

    def test_untrusted_assets_are_not_installed(self):
        for bad in ({"digest": "md5:1"}, {"url": "https://example.com/UniConvert-setup-9.0.0.exe"}):
            self.publish("9.0.0", **bad)
            with self.subTest(bad):
                self.assertFalse(self.u.check(True)["installed"])
                self.u.download()
                self.assertFalse(self.u.busy)

    def test_download_and_launch(self):
        self.publish("9.0.0")
        self.u.check(True)
        self.assertFalse([h for h in self.hits if h.endswith(".exe")], "没点下载就不能下载")
        self.u.download()
        self.wait("ready")
        with mock.patch("subprocess.Popen") as run:
            self.u.launch()
            self.assertIn("/UPDATE", run.call_args[0][0])
            self.u._file().write_bytes(b"changed")
            with self.assertRaises(net.DownloadError):
                self.u.launch()
            self.assertEqual(run.call_count, 1, "被改动过的安装包绝不能运行")

    def test_bad_checksum(self):
        self.publish("9.0.0", digest="sha256:" + "0" * 64)
        self.u.check(True)
        self.u.download()
        self.wait("available")
        self.assertIn("校验", self.events[-1]["error"])
        self.assertFalse(self.u._file().exists())

    def test_automatic_check(self):
        self.publish("9.0.0")
        settings.save({"auto_update": False})
        self.u.start(0.02, 0.05)
        time.sleep(0.3)
        self.assertEqual(self.hits, [], "关闭后不能联网")
        settings.save({"auto_update": True})
        self.wait("available")
        time.sleep(0.3)
        self.assertEqual(len(self.hits), 1, "一天只查一次")
        settings.save({"skip_version": "9.0.0", "last_check": 0})
        time.sleep(0.3)
        self.assertEqual((len(self.hits), len(self.events)), (2, 1), "跳过的版本不再提醒")
        self.publish("9.0.1")
        settings.save({"last_check": 0})
        time.sleep(0.3)
        self.assertEqual(self.events[-1]["version"], "9.0.1")
        self.u.stop.set()

    def test_old_installers_are_removed(self):
        d = settings.data_dir() / "downloads"
        d.mkdir()
        for v in ("0.9.0", VERSION, "9.0.0"):
            (d / f"UniConvert-setup-{v}.exe").write_bytes(b"x")
        self.u.clean()
        self.assertEqual([f.name for f in d.iterdir()], ["UniConvert-setup-9.0.0.exe"])


if __name__ == "__main__":
    unittest.main()
