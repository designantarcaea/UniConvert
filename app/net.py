"""可续传、可取消、带校验的下载。"""
from __future__ import annotations

import hashlib
import json
import os
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

UA = "UniConvert/1.0"
CHUNK = 256 * 1024
SLOW = 400_000  # 每秒字节数


class DownloadError(Exception):
    pass


class NotFound(DownloadError):
    pass


class Cancelled(Exception):
    pass


def _open(url: str, headers: Optional[dict] = None, timeout: float = 15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    return urllib.request.urlopen(req, timeout=timeout)


def get_json(url: str, attempts: int = 8):
    last: Optional[Exception] = None
    for i in range(attempts):
        try:
            with _open(url) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound("没有找到（404）") from e
            if e.code == 403:
                raise DownloadError(f"服务器拒绝了请求（{e.code}）") from e
            last = e
        except (OSError, ssl.SSLError, ValueError) as e:
            last = e
        time.sleep(min(0.5 * (i + 1), 3))
    raise DownloadError(f"无法连接下载服务器：{last}")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def download(
    urls: str | list[str],
    dest: Path,
    sha256: str,
    progress: Callable[[int, int], None] = lambda done, total: None,
    cancelled: Callable[[], bool] = lambda: False,
    max_stalls: int = 25,
    patience: float = 8,
) -> Path:
    """下载到 dest。断线后从已下载处继续；校验值不符时删除文件并报错。

    urls 可以是内容完全相同的多个来源，断线或太慢时轮换。
    同一台服务器每次连接的速度可能相差几百倍，所以连续 patience 秒低于 SLOW 就重新连接；
    如果重连也没有改善（用户的网络本来就慢），等待时间会逐渐加长，避免频繁重连。
    max_stalls 是连续多少次没有取得任何进展后放弃。
    """
    urls = [urls] if isinstance(urls, str) else list(urls)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if sha256_of(dest) == sha256.lower():
            return dest
        dest.unlink()

    part = dest.with_name(dest.name + ".part")
    stalls = total = 0
    wait = patience
    last: Optional[Exception] = None
    while True:
        if cancelled():
            raise Cancelled()
        have = part.stat().st_size if part.exists() else 0
        if total and have >= total:
            break
        before, url = have, urls.pop(0)
        urls.append(url)  # 用过的排到最后，下次换另一个来源
        progress(have, total)
        try:
            with _open(url, {"Range": f"bytes={have}-"} if have else {}) as r:
                if have and r.status != 206:
                    have = 0  # 服务器不支持续传，从头开始
                length = int(r.headers.get("Content-Length") or 0)
                total = have + length if length else 0
                mark, mark_size = time.monotonic(), have
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        if cancelled():
                            raise Cancelled()
                        block = r.read1(CHUNK)
                        if not block:
                            break
                        f.write(block)
                        have += len(block)
                        progress(have, total)
                        span = time.monotonic() - mark
                        if span >= wait:
                            if (have - mark_size) / span < SLOW:
                                wait = min(wait * 1.5, 60)
                                break
                            wait, mark, mark_size = patience, time.monotonic(), have
            if not total or have >= total:
                break
        except urllib.error.HTTPError as e:
            if e.code == 416:  # 本地片段已完整或已失效，交给校验判断
                break
            if e.code in (401, 403, 404, 410):
                urls.remove(url)
                if not urls:
                    raise DownloadError(f"下载地址不可用（{e.code}）") from e
            last = e
        except (OSError, ssl.SSLError) as e:
            last = e
        now = part.stat().st_size if part.exists() else 0
        stalls = 0 if now > before else stalls + 1
        if stalls >= max_stalls:
            raise DownloadError(f"网络连接反复中断，请稍后重试。已下载的部分会保留。（{last}）")
        time.sleep(min(0.4 * stalls, 4) + 0.1)

    if sha256_of(part) != sha256.lower():
        part.unlink()
        raise DownloadError("文件校验不通过，已删除。请重试。")
    os.replace(part, dest)
    return dest


def github_asset(repo: str, match: Callable[[str], bool], tag: Optional[str] = None) -> dict:
    """返回 {name, url, size, sha256, tag}；没有官方校验值的文件一律不用。"""
    tail = f"tags/{tag}" if tag else "latest"
    data = get_json(f"https://api.github.com/repos/{repo}/releases/{tail}")
    for a in data.get("assets", []):
        digest = a.get("digest") or ""
        if match(a["name"]) and digest.startswith("sha256:"):
            return {
                "name": a["name"],
                "url": a["browser_download_url"],
                "size": a["size"],
                "sha256": digest.split(":", 1)[1],
                "tag": data["tag_name"],
            }
    raise DownloadError(f"在 {repo} 没有找到合适的文件")
