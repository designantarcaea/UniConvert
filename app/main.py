from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import threading
import winreg

from . import APP_ID, APP_NAME, formats, i18n, settings, shell, single


def parse(argv):
    p = argparse.ArgumentParser(prog="UniConvert", add_help=False)
    p.add_argument("--to")
    p.add_argument("--unregister", action="store_true")
    p.add_argument("paths", nargs="*")
    args, _ = p.parse_known_args(argv)
    return args


class Dialogs:
    def __init__(self):
        self.window = None

    def _lang(self):
        return i18n.resolve(settings.load()["language"])

    def files(self, kind=""):
        import webview
        only = {"pdf": ["PDF 和图片 (*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff)"],
                **{k: [f"{name} ({';'.join('*.' + e for e in formats.INPUTS[k].split())})"]
                   for k, name in (("video", "视频"), ("audio", "音频"), ("subtitle", "字幕"))}}
        types = [i18n.tr(t, self._lang()) for t in only.get(kind, []) + ["所有文件 (*.*)"]]
        got = self.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=types)
        return list(got or [])

    def folder(self):
        import webview
        got = self.window.create_file_dialog(webview.FileDialog.FOLDER)
        return (got[0] if isinstance(got, (list, tuple)) else got) if got else None

    def close(self):
        # 稍等一下，让界面先收到这次调用的返回值
        threading.Timer(0.4, self.window.destroy).start()

    def restyle(self):
        """标题栏的深浅色和标题文字跟随设置。"""
        theme = settings.load()["theme"]
        dark = theme == "dark" or (theme == "system" and system_dark())
        try:
            self.window.set_title(i18n.tr(APP_NAME, self._lang()))
            hwnd = self.window.native.Handle.ToInt64()
            value = ctypes.c_int(1 if dark else 0)
            for attr in (20, 19):  # 19 用于较早的 Windows 10
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(value), 4) == 0:
                    break
        except Exception:  # noqa: BLE001 —— 只影响外观
            pass


def system_dark() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def confirm_quit(count: int) -> bool:
    text = f"还有 {count} 个文件没有转换完。现在退出会取消它们，确定退出吗？"
    return ctypes.windll.user32.MessageBoxW(None, i18n.ui(text), i18n.ui(APP_NAME), 0x4 | 0x30 | 0x100 | 0x2000) == 6


def has_webview2() -> bool:
    guid = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{guid}"),
                       (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{guid}"), (winreg.HKEY_CURRENT_USER, rf"Software\{guid}")):
        try:
            with winreg.OpenKey(root, path) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def run(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--office-worker"]:  # 由 native.py 启动，只负责操作 Office
        from . import office_worker
        return office_worker.main(argv[1])
    args = parse(argv)
    if args.unregister:  # 卸载程序会调用
        shell.unregister()
        if os.path.isfile(os.path.join(os.environ.get("LOCALAPPDATA", ""), APP_ID, "settings.json")):
            settings.save({"context_menu": False})
        return 0
    message = {"paths": [os.path.abspath(p) for p in args.paths], "to": args.to}
    if not single.acquire():
        return 0 if single.hand_off(message) else 1

    if not has_webview2():
        lang = i18n.resolve(settings.load()["language"])
        text = "缺少 Microsoft Edge WebView2 运行时，无法显示界面。\n请从微软官网免费下载安装：\nhttps://go.microsoft.com/fwlink/p/?LinkId=2124703"
        ctypes.windll.user32.MessageBoxW(None, i18n.tr(text, lang), i18n.tr(APP_NAME, lang), 0x10)
        return 1

    import webview
    from .api import Api

    dialogs = Dialogs()
    api = Api(dialogs)
    cfg = settings.load()
    dark = cfg["theme"] == "dark" or (cfg["theme"] == "system" and system_dark())
    page = settings.bundle_dir() / "app" / "ui" / "index.html"
    window = webview.create_window(i18n.tr(APP_NAME, api._lang), page.as_uri(), js_api=api, width=1120, height=780,
                                   min_size=(720, 540), background_color="#262624" if dark else "#faf9f5",
                                   text_select=True)
    dialogs.window = window

    def send(batch):
        window.evaluate_js(f"window.__events && window.__events({json.dumps(batch)})")

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:
            api._emit("dropped", {"paths": paths})

    def on_loaded():
        from webview.dom import DOMEventHandler
        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
        api._emit.send = send
        dialogs.restyle()
        api._update.clean()
        api._update.start()
        if cfg["context_menu"] and shell.registered_command() != f'{shell.command()} "%1"':
            api._register()  # 程序换了位置，更新右键菜单

    def on_message(msg):
        api._external(msg)
        try:
            window.restore()
            window.show()
            hwnd = window.native.Handle.ToInt64()
            ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
        except Exception:  # noqa: BLE001
            pass

    def on_closing():
        n = api._jobs.busy()
        return not n or confirm_quit(n)

    window.events.loaded += on_loaded
    window.events.closing += on_closing
    window.events.closed += api._shutdown
    single.serve(on_message)
    if message["paths"]:
        api._external(message)
    webview.start(gui="edgechromium", debug=bool(os.environ.get("UNICONVERT_DEBUG")))
    api._shutdown()
    return 0
