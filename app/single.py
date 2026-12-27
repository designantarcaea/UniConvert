"""只允许一个窗口：后来启动的实例（例如右键菜单一次选了多个文件）把任务交给第一个。"""
from __future__ import annotations

import ctypes
import hashlib
import json
import secrets
import threading
import time
from multiprocessing.connection import Client, Listener

from . import settings

ERROR_ALREADY_EXISTS = 183


def _names():
    tag = hashlib.sha256(str(settings.data_dir()).lower().encode()).hexdigest()[:16]
    return f"UniConvert-{tag}", rf"\\.\pipe\UniConvert-{tag}"


def acquire() -> bool:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    acquire.handle = k32.CreateMutexW(None, False, _names()[0])  # 保持引用，进程退出时自动释放
    first = ctypes.get_last_error() != ERROR_ALREADY_EXISTS
    acquire.running = k32.CreateMutexW(None, False, "UniConvertRunning")  # 安装程序据此判断应用是否开着
    return first


def _key_file():
    return settings.data_dir() / "pipe.key"


def serve(on_message) -> None:
    key = secrets.token_bytes(32)
    _key_file().write_bytes(key)
    listener = Listener(_names()[1], "AF_PIPE", authkey=key)

    def loop():
        while True:
            try:
                with listener.accept() as conn:
                    msg = json.loads(conn.recv_bytes(1 << 20))
                    conn.send_bytes(b"ok")
                on_message(msg)
            except Exception:  # noqa: BLE001 —— 坏连接不影响后面的
                time.sleep(0.05)

    threading.Thread(target=loop, daemon=True).start()


def hand_off(message: dict, wait: float = 15) -> bool:
    end = time.time() + wait
    while time.time() < end:
        try:
            with Client(_names()[1], "AF_PIPE", authkey=_key_file().read_bytes()) as conn:
                conn.send_bytes(json.dumps(message).encode())
                if conn.poll(5) and conn.recv_bytes() == b"ok":
                    return True
        except Exception:  # noqa: BLE001 —— 第一个实例可能还在启动
            time.sleep(0.15)
    return False
