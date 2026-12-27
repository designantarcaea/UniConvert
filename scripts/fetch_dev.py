"""开发时用：下载 FFmpeg / Pandoc / Inno Setup 到 .dev/downloads。
用法：python scripts/fetch_dev.py ffmpeg|pandoc|inno
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import net  # noqa: E402

WANTED = {
    "ffmpeg": ("GyanD/codexffmpeg", "9.1", lambda n: n.endswith("-essentials_build.zip")),
    "pandoc": ("jgm/pandoc", "3.15", lambda n: n.endswith("windows-x86_64.zip")),
    "inno": ("jrsoftware/issrc", "is-7_1_1", lambda n: n.endswith("-x64.exe") and n.startswith("innosetup")),
}

repo, tag, match = WANTED[sys.argv[1]]
asset = net.github_asset(repo, match, tag)
print(asset, flush=True)
t0 = last = time.time()


def show(done, total):
    global last
    if time.time() - last > 10:
        last = time.time()
        print(f"{done / 1e6:.1f}/{total / 1e6:.1f} MB  {done / 1e6 / (last - t0):.2f} MB/s", flush=True)


path = net.download(asset["url"], ROOT / ".dev" / "downloads" / asset["name"], asset["sha256"], show)
print("OK 校验通过", path, f"{time.time() - t0:.0f}s", flush=True)
