"""开发时用：启动真正的桌面窗口，用 DevTools 协议模拟拖放并截图。
用法：python scripts/drive_app.py 截图目录 样本目录"""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import webview  # noqa: E402
from app import main  # noqa: E402

shots, samples = Path(sys.argv[1]), Path(sys.argv[2])
real_start = webview.start
log = lambda *a: print(*a, flush=True)


def cdp(win, method, params):
    from System import Action
    box, done = {}, threading.Event()

    def go():
        task = win.native.browser.webview.CoreWebView2.CallDevToolsProtocolMethodAsync(method, json.dumps(params))
        box["task"] = task

    win.native.Invoke(Action(go))
    for _ in range(100):
        if box["task"].IsCompleted:
            break
        time.sleep(0.05)
    return json.loads(box["task"].Result)


def shot(win, name):
    import base64
    (shots / name).write_bytes(base64.b64decode(cdp(win, "Page.captureScreenshot", {"format": "png"})["data"]))


def items(win):
    return win.evaluate_js("(current()?.items||[]).map(i=>[i.name,i.target,i.status,i.message].join(' | '))")


def settle(win, n, sec=25):
    for _ in range(sec * 5):
        now = items(win) or []
        if len(now) >= n and not any(x in i for i in now for x in ("| running", "| queued")):
            return now
        time.sleep(0.2)
    return ["超时", *now]


def drive():
    win = webview.windows[0]
    try:
        for _ in range(100):
            if win.evaluate_js("typeof S!=='undefined' && S.ready"):
                break
            time.sleep(0.1)
        time.sleep(0.5)
        log("标题:", win.title, "| 语言:", win.evaluate_js("S.lang"))
        files = [str(samples / n) for n in ("logo.png", "价格表.csv")]
        data = {"items": [], "files": files, "dragOperationsMask": 1}
        for kind in ("dragEnter", "dragOver", "drop"):
            cdp(win, "Input.dispatchDragEvent", {"type": kind, "x": 600, "y": 380, "data": data})
            time.sleep(0.15)
        time.sleep(1)
        log("拖放后:", items(win))
        shot(win, "win1.png")
        win.evaluate_js("call('save_settings',{output_mode:'beside'}).then(r=>{S.settings=r.settings;startAll()}); 1")
        time.sleep(0.5)
        log("转换后:", settle(win, 2))
        t0 = time.time()
        # 模拟资源管理器：为每个选中的文件各启动一个进程
        ps = [subprocess.Popen([sys.executable, str(ROOT / "run.py"), "--to", "webp", str(samples / n)])
              for n in ("logo.png", "海边照片.png", "价格表.csv")]
        log("第二实例退出码:", [p.wait(20) for p in ps], f"{time.time() - t0:.1f}s")
        time.sleep(1.5)
        log("右键传入:", settle(win, 3))
        shot(win, "win2.png")
        win.evaluate_js("newSession(); 1")
        data = {"items": [], "files": [str(samples)], "dragOperationsMask": 1}
        for kind in ("dragEnter", "dragOver", "drop"):
            cdp(win, "Input.dispatchDragEvent", {"type": kind, "x": 600, "y": 380, "data": data})
            time.sleep(0.15)
        time.sleep(1)
        log("拖入整个文件夹:", len(items(win) or []), "个文件")
        asked = []
        main.confirm_quit = lambda n: asked.append(n) or False
        win.evaluate_js("const v=current().items.find(i=>i.name.endsWith('.mov')); call('edit',[v.id],'webm',null).then(()=>call('start',[v.id])); 1")
        for _ in range(50):
            time.sleep(0.1)
            if any("| running" in i for i in items(win)):
                break
        from System import Action
        win.native.Invoke(Action(win.native.Close))
        time.sleep(0.3)
        log("转换中关闭：询问了", asked, "次数；选否后窗口仍在:", win.evaluate_js("S.ready"))
        main.confirm_quit = lambda n: True
        log("会话数:", win.evaluate_js("S.sessions.filter(s=>s.items.length).length"))
    except Exception as e:  # noqa: BLE001
        log("出错:", repr(e))
    finally:
        win.destroy()


def start(*a, **k):
    real_start(drive, *a, **k)


webview.start = start
t = time.time()
code = main.run([])
log("退出码", code, f"总计 {time.time() - t:.1f}s")
