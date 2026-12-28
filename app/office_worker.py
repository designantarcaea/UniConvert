"""在单独的进程里通过 COM 操作 Office / WPS。用法：UniConvert.exe --office-worker 任务.json

原则：只打开副本；禁止宏；不更新外部链接；用户自己开着的窗口和文档一概不动。
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import time

BUSY = {0x80010001, 0x8001010A}  # Office 正忙，稍后再试
MACRO_FILES = {"doc", "xls", "ppt", "xlsm", "rtf"}
FORMATS = {
    "word": {"pdf": 17, "docx": 16, "odt": 23, "rtf": 6, "txt": 7},
    "excel": {"xlsx": 51, "ods": 60},
    "ppt": {"pdf": 32, "pptx": 24, "odp": 35},
}


class OfficeError(Exception):
    pass


class Com:
    """最小的后期绑定封装。只用按位置传参，兼容 WPS。"""

    def __init__(self, obj):
        self._obj = obj

    def _invoke(self, name, flag, args):
        import System
        from System.Reflection import BindingFlags, TargetInvocationException
        values = System.Array[System.Object]([_box(a) for a in args])
        for attempt in range(200):
            try:
                result = self._obj.GetType().InvokeMember(
                    name, getattr(BindingFlags, flag), None, self._obj, values, System.Globalization.CultureInfo("en-US"))
                # 数字、文字等简单值已经自动转成 Python 类型，只有对象才需要继续包装
                return Com(result) if hasattr(result, "GetType") and result.GetType().IsCOMObject else result
            except (TargetInvocationException, System.Exception) as e:
                inner = e
                while getattr(inner, "InnerException", None) is not None:
                    inner = inner.InnerException
                code = inner.HResult & 0xFFFFFFFF
                if code in BUSY and attempt < 199:
                    time.sleep(0.3)
                    continue
                raise OfficeError(f"{name}: {inner.Message} (0x{code:08X})") from None

    def call(self, name, *args):
        return self._invoke(name, "InvokeMethod", args)

    def get(self, name):
        return self._invoke(name, "GetProperty", ())

    def set(self, name, value):
        self._invoke(name, "SetProperty", (value,))


SKIP = object()  # 省略这个参数


def _box(v):
    import System
    if v is SKIP:
        return System.Reflection.Missing.Value
    if isinstance(v, bool):
        return System.Boolean(v)
    if isinstance(v, int):
        return System.Int32(v)
    return v


class Settings:
    """临时改动程序设置，结束时还原——可能是用户正开着的窗口。"""

    def __init__(self, app: Com):
        self.app, self.saved = app, []

    def change(self, name, value) -> bool:
        try:
            old = self.app.get(name)
            self.app.set(name, value)
            self.saved.append((name, old))
            return True
        except OfficeError:
            return False

    def restore(self):
        for name, old in reversed(self.saved):
            try:
                self.app.set(name, old)
            except OfficeError:
                pass


def convert(app: Com, job: dict, stage) -> None:
    kind, target, src, out = job["kind"], job["target"], job["src"], job["out"]
    cfg = Settings(app)
    try:
        safe = cfg.change("AutomationSecurity", 3)  # 强制禁用宏
        if not safe and job["ext"] in MACRO_FILES:
            raise OfficeError("无法确认已禁用宏，为安全起见不打开")
        cfg.change("DisplayAlerts", {"word": 0, "excel": False, "ppt": 1}[kind])
        # 密码填一个不可能的值：没有密码的文件会忽略它，有密码的会直接报错，而不是弹窗等待
        if kind == "word":
            group = app.get("Documents")
            stage("opening")
            doc = group.call("Open", src, False, True, False, "*uc*", "", False, "", "", SKIP, SKIP, False, False, SKIP, True)
        elif kind == "excel":
            cfg.change("EnableEvents", False)
            cfg.change("AskToUpdateLinks", False)
            group = app.get("Workbooks")
            stage("opening")
            doc = group.call("Open", src, 0, True, SKIP, "*uc*", SKIP, True, SKIP, SKIP, False, False, SKIP, False)
        else:
            group = app.get("Presentations")
            stage("opening")
            doc = group.call("Open", src, -1, 0, 0)  # 只读、不显示窗口
        try:
            stage("saving")
            _save(kind, doc, target, out)
        finally:
            try:
                doc.call("Close", *{"word": (0,), "excel": (False,), "ppt": ()}[kind])
            except OfficeError:
                pass
    finally:
        cfg.restore()


def _save(kind: str, doc: Com, target: str, out: str) -> None:
    attempts = []
    if target == "pdf" and kind == "word":
        attempts.append(lambda: doc.call("ExportAsFixedFormat", out, 17, False, 0, 0, 1, 1, 0, True, True, 1))
    if target == "pdf" and kind == "excel":
        attempts.append(lambda: doc.call("ExportAsFixedFormat", 0, out))
    code = FORMATS[kind].get(target)
    if code is not None:
        if kind == "word":
            attempts.append(lambda: doc.call("SaveAs2", out, code))
        attempts.append(lambda: doc.call("SaveAs", out, code))
    last = None
    for attempt in attempts:
        try:
            attempt()
            if os.path.isfile(out) and os.path.getsize(out):
                return
            last = OfficeError("没有生成文件")
        except OfficeError as e:
            last = e
    raise last


def _finish(app: Com, job: dict) -> None:
    """只退出由我们启动、并且里面没有其他文档的程序。"""
    if job["shared"] and (job["vendor"] == "wps" or job["kind"] == "ppt"):
        return  # 这类程序全机共用一个进程，用户可能正在用
    group = {"word": "Documents", "excel": "Workbooks", "ppt": "Presentations"}[job["kind"]]
    try:
        if app.get(group).get("Count") == 0:
            app.call("Quit")
        else:  # 转换期间用户恰好打开了文档，把窗口交给用户
            app.set("Visible", True if job["kind"] != "ppt" else -1)
    except Exception:  # noqa: BLE001 —— 收尾失败不影响已经得到的结果
        pass


def main(path: str) -> int:
    with open(path, encoding="utf-8") as f:
        job = json.load(f)

    def stage(name, **more):
        tmp = job["status"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"stage": name, **more}, f, ensure_ascii=False)
        for _ in range(20):
            try:
                os.replace(tmp, job["status"])
                return
            except PermissionError:  # 主程序正在读取
                time.sleep(0.02)

    ctypes.windll.ole32.CoInitializeEx(None, 2)  # Office 需要单线程单元，必须在加载 .NET 之前
    app, current = None, [""]

    def note(name):
        current[0] = name
        stage(name)

    try:
        import clr  # noqa: F401
        import System
        kind = System.Type.GetTypeFromProgID(job["progid"])
        if kind is None:
            raise OfficeError("程序没有登记")
        try:
            app = Com(System.Activator.CreateInstance(kind))
        except System.Exception as e:
            raise OfficeError(f"无法启动：{e.Message}") from None
        note("created")
        convert(app, job, note)
    except Exception as e:  # noqa: BLE001 —— 原因写回主程序
        text = str(e)
        locked = bool(re.search(r"password|passwort|密码|密碼|パスワード|800A1520", text, re.I))
        if app:
            _finish(app, job)
        stage(current[0], error=text[:400], password=locked)
        return 1
    _finish(app, job)
    stage("done")
    return 0
