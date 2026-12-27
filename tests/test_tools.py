"""LibreOffice 的安装测试需要真实安装包，用环境变量 UC_LO_MSI 指定；没有时跳过。"""
import os
import shutil
import time
from unittest import mock
from common import *
from app import net, settings

MSI = os.environ.get("UC_LO_MSI", "")


class Tools(Case):
    def setUp(self):
        super().setUp()
        # 故意用带空格和中文的路径，并假装电脑上没有装过
        self.data = self.dir / "有 空格 的用户" / "UniConvert"
        env = {"UNICONVERT_DATA": str(self.data), "PROGRAMFILES": str(self.dir), "PROGRAMFILES(X86)": str(self.dir)}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    @unittest.skipUnless(MSI, "没有指定安装包")
    def test_libreoffice_install(self):
        self.assertIsNone(tools.find("libreoffice"))
        target = settings.data_dir() / "downloads" / tools.CATALOG["libreoffice"]["url"].rsplit("/", 1)[1]
        target.parent.mkdir()
        shutil.copyfile(MSI, target)
        exe = tools.install("libreoffice", lambda *a: None, lambda: False)
        self.assertTrue(str(exe).startswith(str(self.data)))
        for dll in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
            self.assertTrue((exe.parent / dll).is_file(), dll)
        self.assertFalse(target.exists(), "安装包应已删除")

    @unittest.skipUnless(MSI, "没有指定安装包")
    def test_cancel_during_install(self):
        folder = self.dir / "a b"
        folder.mkdir()
        t0 = time.time()
        with self.assertRaises(net.Cancelled):
            tools._unpack_msi(Path(MSI), folder, lambda: time.time() - t0 > 3)
        self.assertLess(time.time() - t0, 12)
        time.sleep(4)
        self.assertFalse(folder.exists(), "取消后安装服务仍在后台解压")

    def test_no_space_is_reported_before_download(self):
        low = shutil._ntuple_diskusage(10**12, 10**12, 5 * 10**8)
        with mock.patch("shutil.disk_usage", return_value=low), mock.patch.object(net, "download") as dl:
            with self.assertRaisesRegex(net.DownloadError, "磁盘空间不足.*0.5 GB"):
                tools.install("libreoffice", lambda *a: None, lambda: False)
            dl.assert_not_called()


if __name__ == "__main__":
    unittest.main()
