"""检查打包后的成品：用「自动转换文件夹」让 exe 自己转换各类样本，再核对结果。
用法：python scripts/check_package.py exe路径 数据目录（其中 tools 已就绪）"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

exe, data = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
box = Path(tempfile.mkdtemp(prefix="uc-pkg-"))
ff = data / "tools/ffmpeg/ffmpeg.exe"
src = box / "源"
src.mkdir()
im = Image.new("RGBA", (900, 300), "white")
ImageDraw.Draw(im).text((40, 100), "打包后的文字识别 2026", fill="black", font=ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 56))
im.save(src / "图.png")
(src / "矢量.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="90" height="90"><circle cx="45" cy="45" r="40"/></svg>', "utf-8")
(src / "笔记.md").write_text("# 标题\n\n正文 $x^2$\n", "utf-8")
(src / "表.csv").write_text("名称,值\n甲,1\n", "utf-8")
(src / "幕.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n你好\n", "utf-8")
with zipfile.ZipFile(src / "包.zip", "w") as z:
    z.writestr("目录/文.txt", "内容" * 200)
shutil.copy("C:/Windows/Fonts/arial.ttf", src / "字.ttf")
im.convert("RGB").save(src / "页.pdf", save_all=True, append_images=[im.convert("RGB")])
subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:d=1", "-f", "lavfi", "-i", "sine=d=1", src / "影.mp4"], check=True)
subprocess.run([data / "tools/pandoc/pandoc.exe", src / "笔记.md", "-o", src / "稿.docx"], check=True)

PLAN = {"图.png": "heic avif webp pdf ico txt jp2", "矢量.svg": "jpg", "笔记.md": "pdf epub", "表.csv": "xlsx yaml toml",
        "幕.srt": "ass", "包.zip": "7z tar.zst tar.xz", "字.ttf": "woff2", "页.pdf": "docx jpg", "影.mp4": "webm mp3 gif", "稿.docx": "pdf"}
rules, want = [], []
for i, (name, targets) in enumerate(PLAN.items()):
    for t in targets.split():
        folder = box / f"{i}-{t}"
        folder.mkdir()
        rules.append({"id": f"r{i}{t}", "folder": str(folder), "target": t, "enabled": True})
        want.append((name, t, folder))
for f in ("history.json", "watch-seen.json", "settings.json"):
    (data / f).unlink(missing_ok=True)
(data / "settings.json").write_text(json.dumps({"watch": rules, "output_mode": "beside", "auto_update": False}), "utf-8")

t0 = time.time()
p = subprocess.Popen([exe], env={**os.environ, "UNICONVERT_DATA": str(data)})
user32, titles, handles = ctypes.windll.user32, [], []


@ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
def each(h, _):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    if pid.value == p.pid and user32.IsWindowVisible(h):
        buf = ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(h, buf, 200)
        handles.append(h)
        titles.append(buf.value)
    return True


while not handles and time.time() - t0 < 20 and p.poll() is None:
    user32.EnumWindows(each, 0)
    time.sleep(0.1)
print(f"窗口 {time.time() - t0:.1f}s 出现，标题：{titles}")
for name, t, folder in want:
    shutil.copy(src / name, folder / name)


def made():
    return {(n, t): next(iter(f.glob("*/[!.]*")), None) for n, t, f in want}


while time.time() - t0 < 55 and p.poll() is None and not all(made().values()):
    time.sleep(0.4)
result = made()
bad = [f"{n}→{t}" for (n, t), v in result.items() if not v]
print(f"{len(result) - len(bad)}/{len(result)} 项成功，用时 {time.time() - t0:.1f}s")
print("识别文字：", (result[("图.png", "txt")] or Path(__file__)).read_text("utf-8").strip()[:40] if result[("图.png", "txt")] else "无")
time.sleep(1)
user32.PostMessageW(handles[0], 0x0010, 0, 0)  # 像用户一样点关闭
try:
    print("正常关闭，退出码", p.wait(12), f"{time.time() - t0:.1f}s")
except subprocess.TimeoutExpired:
    print("没有自行退出")
    p.kill()
    bad.append("关闭")
if bad:
    print("失败：", bad)
    hist = json.loads((data / "history.json").read_text("utf-8"))
    print(*{i["name"] + "→" + i["target"] + "：" + i["message"] for s in hist for i in s["items"] if i["status"] == "error"}, sep="\n")
shutil.rmtree(box, ignore_errors=True)
sys.exit(bool(bad))
