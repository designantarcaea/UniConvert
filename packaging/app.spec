# PyInstaller 配置。由 packaging/build.sh 调用，环境变量 UC_ASSETS 指向生成的图标和许可说明。
import os
import re
from PyInstaller.utils.hooks import collect_all, collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                 VarStruct, VSVersionInfo)

root = os.path.dirname(SPECPATH)
assets = os.environ["UC_ASSETS"]
datas, binaries, hidden = [(os.path.join(root, "app", "ui"), "app/ui")], [], collect_submodules("app")
for pkg in ("winrt", "pillow_heif", "resvg_py", "pypdfium2", "pypdfium2_raw", "backports.zstd"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
hidden += ["_pillow_heif", "clr_loader", "pythonnet", "psutil", "brotli", "inflate64", "pyppmd", "bcj"]

with open(os.path.join(root, "app", "__init__.py"), encoding="utf-8") as f:
    ver = re.search(r'VERSION = "([\d.]+)"', f.read())[1]
nums = (*map(int, ver.split(".")), 0)
version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=nums, prodvers=nums),
    kids=[StringFileInfo([StringTable("080404B0", [StringStruct(k, v) for k, v in {
        "FileDescription": "格式转换器", "ProductName": "格式转换器", "FileVersion": ver, "ProductVersion": ver,
        "OriginalFilename": "UniConvert.exe", "InternalName": "UniConvert"}.items()])]),
        VarFileInfo([VarStruct("Translation", [0x0804, 1200])])])

a = Analysis([os.path.join(root, "run.py")], pathex=[root], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["tkinter", "unittest", "pip", "setuptools", "numpy", "IPython", "pytest"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="UniConvert", console=False, upx=False,
          icon=os.path.join(assets, "icon.ico"), version=version)
coll = COLLECT(exe, a.binaries, a.datas, name="UniConvert", upx=False)
