"""用模拟的 Office（真实的 COM 接口，见 fake_office.wsc）测试 Office / WPS 支持。"""
import os
import shutil
import subprocess
import time
import uuid
import winreg
from unittest import mock
from common import *
from app import jobs, native, net, settings
from app.engines import docs

PROGID, CLSID = f"UniConvertTest{os.getpid()}.Office", "{%s}" % str(uuid.uuid4()).upper()  # 每次运行各用各的
ROOT_KEY = r"Software\Classes"


def delete_tree(path):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as k:
        while winreg.QueryInfoKey(k)[0]:
            delete_tree(path + "\\" + winreg.EnumKey(k, 0))
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)


class Native(Case):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix="uc-fake-"))
        text = (ROOT / "tests" / "fake_office.wsc").read_text("utf-8")
        (cls.folder / "office.wsc").write_text(text.replace("@PROGID@", PROGID).replace("@CLSID@", CLSID), "utf-8")
        wsc = (cls.folder / "office.wsc").as_uri()
        for key, value in ((rf"{PROGID}\CLSID", CLSID), (rf"CLSID\{CLSID}\InprocServer32", r"C:\Windows\System32\scrobj.dll"),
                           (rf"CLSID\{CLSID}\ScriptletURL", wsc), (rf"CLSID\{CLSID}\ProgID", PROGID)):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{ROOT_KEY}\{key}") as k:
                winreg.SetValueEx(k, None, 0, winreg.REG_SZ, value)

    @classmethod
    def tearDownClass(cls):
        delete_tree(rf"{ROOT_KEY}\{PROGID}")
        delete_tree(rf"{ROOT_KEY}\CLSID\{CLSID}")
        shutil.rmtree(cls.folder, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.log = self.dir / "calls.txt"
        if os.environ.get("UC_WORKER_EXE"):  # 用打包好的程序来测
            p = mock.patch.object(native, "worker_command", lambda: [os.environ["UC_WORKER_EXE"], "--office-worker"])
            p.start()
            self.addCleanup(p.stop)
        for p in (mock.patch.dict(os.environ, {"UNICONVERT_DATA": str(self.dir / "data"), "UC_FAKE_LOG": str(self.log)}),
                  mock.patch.object(native, "_broken", set())):
            p.start()
            self.addCleanup(p.stop)

    def provider(self, kind="word", vendor="ms", progid=PROGID):
        return {"kind": kind, "vendor": vendor, "progid": progid, "exe": "uc-no-such.exe", "version": 16}

    def run_fake(self, mode="", kind="word", vendor="ms", ext="docx", target="pdf", **more):
        os.environ["UC_FAKE_MODE"] = mode
        self.log.unlink(missing_ok=True)
        src = self.file(f"样本 1.{ext}", b"PK original")
        ctx = self.ctx(src, target)
        out = ctx.work / f"out.{target}"
        try:
            return native.convert(ctx, {**self.provider(kind, vendor), **more}, src, target, out)
        finally:
            self.assertEqual(src.read_bytes(), b"PK original", "原文件不能改变")

    def calls(self):
        return self.log.read_text("utf-16").split("\n")[:-1] if self.log.exists() else []

    def test_word_excel_powerpoint(self):
        for kind, ext, target, opened, saved in (
                ("word", "docx", "pdf", "Documents.Open readonly=true security=3 alerts=0", "Export"),
                ("word", "doc", "docx", "Documents.Open readonly=true security=3 alerts=0", "SaveAs2 16"),
                ("word", "pdf", "docx", "Documents.Open readonly=true security=3 alerts=0", "SaveAs2 16"),
                ("excel", "xls", "xlsx", "Workbooks.Open readonly=true security=3 alerts=false", "SaveAs 51"),
                ("excel", "xlsx", "pdf", "Workbooks.Open readonly=true security=3 alerts=false", "Export"),
                ("ppt", "ppt", "pdf", "Presentations.Open readonly=-1 security=3 alerts=1", "SaveAs 32")):
            with self.subTest(f"{ext}→{target}"):
                self.assertTrue(self.run_fake("", kind, ext=ext, target=target).is_file())
                calls = self.calls()
                self.assertIn(opened, calls, "必须只读打开，并且先禁用宏")
                self.assertIn(saved, calls)
                self.assertEqual(calls[-1], "Quit")
                self.assertIn("AutomationSecurity=1", calls[calls.index(opened):], "设置应还原")

    def test_wps_without_newer_methods(self):
        self.run_fake("wps", vendor="wps")
        self.assertIn("SaveAs 17", self.calls())

    def test_macros_must_be_disabled(self):
        with self.assertRaisesRegex(native.Failed, "宏"):
            self.run_fake("nosecurity", vendor="wps", ext="doc")
        self.assertFalse([c for c in self.calls() if "Open" in c], "不能打开可能带宏的文件")
        self.run_fake("nosecurity", vendor="wps", ext="docx")  # docx 不可能带宏

    def test_failures(self):
        with self.assertRaisesRegex(ConvertError, "密码"):
            self.run_fake("password")
        for mode, kind in (("openfail", "word"), ("nosave", "ppt"), ("garbage", "word")):
            with self.subTest(mode), self.assertRaises(native.Failed):
                self.run_fake(mode, kind, ext="pptx" if kind == "ppt" else "docx")
            self.assertEqual(self.calls()[-1], "Quit", "失败后也要退出")
        self.assertEqual(native._broken, set(), "单个文件失败不代表程序不能用")
        with self.assertRaises(native.Failed):
            self.run_fake(progid="UniConvertTest.Missing")
        self.assertEqual(native._broken, {"UniConvertTest.Missing"})
        text = (settings.data_dir() / "office.log").read_text("utf-8")
        self.assertNotIn("样本", text, "日志里不能有文件名")

    def test_hang_and_cancel(self):
        t0 = time.time()
        with mock.patch.object(native, "WORK_LIMIT", 1.5), self.assertRaisesRegex(native.Failed, "超时"):
            self.run_fake("hang")
        self.assertLess(time.time() - t0, 15)
        os.environ["UC_FAKE_MODE"] = "hang"
        src = self.file("b.docx", b"PK original")
        ctx = self.ctx(src, "pdf")
        import threading
        threading.Timer(1.5, ctx.cancel.set).start()
        with self.assertRaises(net.Cancelled):
            native.convert(ctx, self.provider(), src, "pdf", ctx.work / "o.pdf")

    def test_user_documents_are_never_closed(self):
        self.run_fake("userdoc")
        self.assertNotIn("Quit", self.calls())
        self.assertIn("Visible=true", self.calls())
        with mock.patch.object(native, "_pids", return_value={4}):  # 用户已经开着 PowerPoint 或 WPS
            for kind, vendor in (("ppt", "ms"), ("word", "wps")):
                self.run_fake("", kind, vendor, ext="pptx" if kind == "ppt" else "docx")
                self.assertFalse([c for c in self.calls() if c == "Quit" or c.startswith("Visible")])

    def test_only_our_processes_are_stopped(self):
        exe = self.dir / "uc-fake-office.exe"
        shutil.copyfile("C:/Windows/System32/cmd.exe", exe)
        start = lambda flag: subprocess.Popen([exe, "/k", "rem", flag], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                              creationflags=subprocess.CREATE_NO_WINDOW)
        p = {**self.provider(), "exe": exe.name}
        old = start("-Embedding")
        time.sleep(0.3)
        before = native._pids(exe.name)
        user, ours, shown = start("普通打开"), start("/Automation -Embedding"), start("-Embedding")
        time.sleep(0.5)
        try:
            with mock.patch.object(native, "_has_user_window", lambda pid, vendor: pid == shown.pid):
                native._stop_leftovers(p, before)
            time.sleep(0.5)
            self.assertIsNotNone(ours.poll(), "我们启动的应该结束")
            self.assertEqual([old.poll(), user.poll(), shown.poll()], [None] * 3, "用户的进程绝不能动")
        finally:
            for q in (old, user, ours, shown):
                q.kill()
                q.wait()

    def test_detection(self):
        exe = {n: self.file(n, b"x") for n in ("WINWORD.EXE", "wps.exe")}
        servers = {}
        with mock.patch.object(native, "_server", servers.get), mock.patch.object(native, "_version", return_value=16):
            self.assertEqual(native.names(), [])
            servers["Word.Application"] = exe["wps.exe"]  # WPS 把自己登记成 Word
            self.assertEqual(native.names(), ["WPS Office"])
            self.assertEqual(native.plan("pdf", "docx"), [], "WPS 不处理 PDF 转 Word")
            self.assertEqual(len(native.plan("doc", "pdf")), 1)
            servers.update({"Word.Application": exe["WINWORD.EXE"], "KWps.Application": exe["wps.exe"]})
            self.assertEqual([p["vendor"] for p in native.plan("docx", "pdf")], ["ms", "wps"])
            self.assertEqual(len(native.plan("pdf", "docx")), 1)
            settings.save({"use_office": False})
            self.assertEqual(native.plan("docx", "pdf"), [])

    def test_job_falls_back_to_libreoffice(self):
        soffice = tools.find("libreoffice")
        self.assertTrue(soffice)
        have, real = {"lo": False}, tools.find
        md = self.file("报告.md", "# 标题\n")
        docx = self.dir / "报告.docx"
        subprocess.run([tools.find("pandoc") or os.environ["UC_PANDOC"], md, "-o", docx], check=True)
        m = jobs.Manager(lambda *a: None)
        self.addCleanup(m.shutdown)
        settings.save({"output_mode": "beside"})

        def wait(it, *states):
            end = time.time() + 40
            while it["status"] in ("queued", "running", "ready") and time.time() < end:
                time.sleep(0.05)
            self.assertIn(it["status"], states, it["message"])

        with mock.patch.object(tools, "find", lambda t: real(t) if t != "libreoffice" or have["lo"] else None), \
                mock.patch.object(native, "plan", lambda ext, target: [self.provider()]):
            s = m.create()
            m.add_paths(s["id"], [str(docx)])
            it = s["items"][0]
            m.edit([it["id"]], "pdf", None)
            os.environ["UC_FAKE_MODE"] = ""
            m.start([it["id"]])
            wait(it, "done")
            self.assertEqual(it["via"], "Microsoft Office", "有 Office 时不应要求下载")
            os.environ["UC_FAKE_MODE"] = "openfail"
            m.start([it["id"]])
            wait(it, "need_tool")
            self.assertEqual(it["needs"], ["libreoffice"])
            self.assertIn("Microsoft Office", it["message"])
            have["lo"] = True
            m.start_waiting([it])
            wait(it, "done", "error")
            self.assertEqual((it["status"], it["via"]), ("done", ""), it["message"])
            m.edit([it["id"]], "odt", None)  # 换了格式，重新先试 Office；失败后直接用已有的 LibreOffice
            m.start([it["id"]])
            wait(it, "done", "error", "need_tool")
            self.assertEqual((it["status"], it["via"]), ("done", "LibreOffice"), it["message"])


if __name__ == "__main__":
    unittest.main()
