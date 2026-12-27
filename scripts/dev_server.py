"""仅供开发：用普通浏览器打开界面，连接真实后端。只监听本机，不会打包进应用。"""
import json
import queue
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.api import Api  # noqa: E402

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
UI = ROOT / "app" / "ui"
BRIDGE = """
window.pywebview={api:new Proxy({},{get:(_, name)=>(...args)=>fetch('/api/'+name,{method:'POST',body:JSON.stringify(args)}).then(r=>r.json())})};
const es=new EventSource('/events');es.onmessage=e=>window.__events&&window.__events(JSON.parse(e.data));
es.onopen=()=>setTimeout(()=>window.dispatchEvent(new Event('pywebviewready')),50);
"""


class FakeDialogs:
    files_next, folder_next = [], None

    def files(self, pdf_only=False):
        return self.files_next

    def folder(self):
        return self.folder_next

    def restyle(self):
        pass


api = Api(FakeDialogs())
clients = []
api._emit.send = lambda batch: [q.put(batch) for q in clients]


class H(BaseHTTPRequestHandler):
    def _send(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/events":
            q = queue.Queue()
            clients.append(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            try:
                self.wfile.write(b": hi\n\n")
                self.wfile.flush()
                while True:
                    self.wfile.write(f"data: {json.dumps(q.get())}\n\n".encode())
                    self.wfile.flush()
            except OSError:
                clients.remove(q)
            return
        name = self.path.strip("/") or "index.html"
        if name == "dev-bridge.js":
            return self._send(BRIDGE.encode(), "text/javascript")
        f = UI / name
        if f.parent != UI or not f.is_file():
            return self.send_error(404)
        body = f.read_bytes()
        if name == "index.html":
            body = body.replace(b"<script src=", b'<script src="dev-bridge.js"></script><script src=', 1).replace(
                b"default-src 'none'", b"default-src 'none'; connect-src 'self'")
        kind = {"html": "text/html; charset=utf-8", "css": "text/css", "js": "text/javascript"}.get(f.suffix[1:], "application/json")
        self._send(body, kind)

    def do_POST(self):
        if self.headers.get("Origin") != f"http://localhost:{PORT}":
            return self.send_error(403)
        args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        name = self.path.rsplit("/", 1)[1]
        if name == "dev_dialogs":
            FakeDialogs.files_next, FakeDialogs.folder_next = args
            return self._send(b"{}", "application/json")
        if name.startswith("_"):
            return self.send_error(403)
        self._send(json.dumps(getattr(api, name)(*args)).encode(), "application/json")

    def log_message(self, *a):
        pass


print(f"http://localhost:{PORT}", flush=True)
ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
