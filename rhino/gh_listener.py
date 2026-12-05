#! python3
# -*- coding: utf-8 -*-
"""grasshopper-revit-mcp, Rhino side: the WiseRhino listener plus Grasshopper jobs.

Based on WiseRhino MCP's listener (same author, MIT). Same rules: 127.0.0.1 only, token, one job at a time
on Rhino's UI thread, a job that outlasts the wait keeps running and is fetched by id.
It shares WiseRhino's token file, so one token serves both, and listens on its own port (9656).

Runs in Rhino 8 or newer (CPython 3). Start it with start_listener.py, stop it with stop_listener.py.

- Binds to 127.0.0.1 only. Nothing leaves your computer, and Rhino needs no internet access.
- Every request must carry the token stored in ~/.wise-rhino/token (created on first start).
- Code runs on Rhino's UI thread, one job at a time, so it can change the document and capture views.
- A job that outlasts the caller's wait keeps running. Fetch its result later by id.
"""
import io
import json
import os
import secrets
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import Rhino
import scriptcontext as sc

HOST = "127.0.0.1"
PORT = int(os.environ.get("GH_REVIT_MCP_PORT", "9656"))
HOME = os.path.join(os.path.expanduser("~"), ".wise-rhino")
TOKEN_FILE = os.path.join(HOME, "token")
VERSION = "0.1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
MAX_BODY = 5 * 1024 * 1024


def _token():
    if not os.path.isdir(HOME):
        os.makedirs(HOME)
    if not os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "w") as f:
            f.write(secrets.token_hex(24))
    with open(TOKEN_FILE) as f:
        return f.read().strip()


class Jobs(object):
    """Queue filled by the HTTP thread, drained on Rhino's UI thread by the Idle event."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pending = []
        self.results = {}
        self.events = {}

    def submit(self, kind, payload):
        jid = uuid.uuid4().hex[:12]
        ev = threading.Event()
        with self.lock:
            self.pending.append((jid, kind, payload))
            self.events[jid] = ev
            self.results[jid] = {"id": jid, "state": "queued", "submitted": time.time()}
        return jid, ev

    def next(self):
        with self.lock:
            return self.pending.pop(0) if self.pending else None

    def finish(self, jid, result):
        with self.lock:
            self.results[jid] = result
            ev = self.events.pop(jid, None)
            # keep the last 200 results
            if len(self.results) > 200:
                for old in sorted(self.results, key=lambda k: self.results[k].get("submitted", 0))[:50]:
                    self.results.pop(old, None)
        if ev:
            ev.set()


JOBS = Jobs()


def _doc_info():
    doc = sc.doc
    return {
        "rhino": str(Rhino.RhinoApp.Version),
        "python": sys.version.split()[0],
        "document": doc.Name or "untitled",
        "path": doc.Path or "",
        "units": str(doc.ModelUnitSystem),
        "tolerance": doc.ModelAbsoluteTolerance,
        "objects": doc.Objects.Count,
        "listener": VERSION,
    }


def _run(kind, payload):
    """Runs on the UI thread. Returns a JSON-able result. Never raises."""
    started = time.time()
    out = io.StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    result = {"state": "done", "ok": True}
    try:
        sys.stdout = sys.stderr = out
        if kind == "ping":
            result["info"] = _doc_info()
        elif kind in ("python", "file"):
            if kind == "file":
                path = payload["path"]
                with open(path, encoding="utf-8") as f:
                    code = f.read()
                name = path
            else:
                code, name = payload["code"], "<ai>"
            g = {"__name__": "__main__", "__file__": name, "Rhino": Rhino, "sc": sc}
            exec(compile(code, name, "exec"), g)
            if "result" in g:
                try:
                    json.dumps(g["result"])
                    result["result"] = g["result"]
                except (TypeError, ValueError):
                    result["result"] = repr(g["result"])
        elif kind == "gh":
            import wise_gh_ops
            result["result"] = wise_gh_ops.dispatch(payload.get("op", ""), payload.get("args") or {})
        elif kind == "capture":
            result["capture"] = _capture(payload)
        elif kind == "save_copy":
            opts = Rhino.FileIO.FileWriteOptions()
            opts.UpdateDocumentPath = False   # a copy: the open document keeps its own file
            opts.SuppressAllInput = True
            path = payload["path"]
            if os.path.exists(path) and not payload.get("overwrite"):
                raise IOError("exists, not overwriting: " + path)
            result["saved"] = bool(sc.doc.WriteFile(path, opts))
            result["path"] = path
        else:
            raise ValueError("unknown job kind: " + kind)
    except Exception:
        result["ok"] = False
        result["error"] = traceback.format_exc(limit=6)
    finally:
        sys.stdout, sys.stderr = old_out, old_err
    result["output"] = out.getvalue()[-20000:]
    result["seconds"] = round(time.time() - started, 3)
    return result


def _capture(p):
    import System

    views = [v for v in sc.doc.Views]
    view = None
    if p.get("view"):
        view = next((v for v in views if v.ActiveViewport.Name == p["view"]), None)
        if view is None:
            idx = sc.doc.NamedViews.FindByName(p["view"])
            if idx >= 0:
                view = sc.doc.Views.ActiveView
                sc.doc.NamedViews.Restore(idx, view.ActiveViewport)
    view = view or sc.doc.Views.ActiveView
    cap = Rhino.Display.ViewCapture()
    cap.Width = int(p.get("width", 1600))
    cap.Height = int(p.get("height", 1000))
    cap.DrawGrid = False
    cap.DrawAxes = False
    cap.TransparentBackground = bool(p.get("transparent", False))
    bmp = cap.CaptureToBitmap(view)
    folder = os.path.dirname(p["path"])
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    bmp.Save(p["path"], System.Drawing.Imaging.ImageFormat.Png)
    return {"path": p["path"], "view": view.ActiveViewport.Name}


def _drain():
    """Run every queued job, on the UI thread."""
    while True:
        job = JOBS.next()
        if job is None:
            return
        jid, kind, payload = job
        with JOBS.lock:
            JOBS.results[jid]["state"] = "running"
        res = _run(kind, payload)
        res["id"] = jid
        res["submitted"] = JOBS.results.get(jid, {}).get("submitted", time.time())
        JOBS.finish(jid, res)


def _wake_ui():
    """Ask Rhino's UI thread to drain the queue now. The Idle event is the fallback."""
    try:
        import System

        Rhino.RhinoApp.InvokeOnUiThread(System.Action(_drain))
    except Exception:
        pass


def _on_idle(sender, e):
    _drain()


class Handler(BaseHTTPRequestHandler):
    server_version = "GrasshopperRevitMCP/" + VERSION

    def log_message(self, *a):  # keep Rhino's command line quiet
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self):
        if self.client_address[0] != "127.0.0.1":
            return False
        return secrets.compare_digest(self.headers.get("X-Token", ""), self.server.token)

    def do_GET(self):
        if not self._authorised():
            return self._send(401, {"error": "bad or missing token"})
        if self.path.startswith("/result/"):
            jid = self.path.split("/result/", 1)[1]
            with JOBS.lock:
                r = JOBS.results.get(jid)
            return self._send(200 if r else 404, r or {"error": "unknown id " + jid})
        if self.path == "/health":
            return self._send(200, {"ok": True, "listener": VERSION})
        return self._send(404, {"error": "unknown path"})

    def do_POST(self):
        if not self._authorised():
            return self._send(401, {"error": "bad or missing token"})
        n = int(self.headers.get("Content-Length", "0"))
        if n > MAX_BODY:
            return self._send(413, {"error": "request too large"})
        try:
            req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except ValueError:
            return self._send(400, {"error": "body is not JSON"})
        kind = self.path.strip("/")
        if kind not in ("ping", "python", "file", "capture", "save_copy", "gh"):
            return self._send(404, {"error": "unknown job " + kind})
        jid, ev = JOBS.submit(kind, req)
        _wake_ui()
        wait = min(float(req.get("timeout", 60)), 600)
        if ev.wait(wait):
            with JOBS.lock:
                return self._send(200, JOBS.results[jid])
        return self._send(202, {"id": jid, "state": "running",
                                "note": "Still running in Rhino. This is not a failure. Fetch the result with this id."})


def start():
    if sc.sticky.get("gh_revit_mcp_server"):
        print("grasshopper-revit-mcp listener already running on %s:%d" % (HOST, PORT))
        return
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.token = _token()
    t = threading.Thread(target=srv.serve_forever, name="GrasshopperRevitMCPListener", daemon=True)
    t.start()
    Rhino.RhinoApp.Idle += _on_idle
    sc.sticky["gh_revit_mcp_server"] = srv
    sc.sticky["gh_revit_mcp_idle"] = _on_idle
    print("grasshopper-revit-mcp listener running on %s:%d (local only, token in %s)" % (HOST, PORT, TOKEN_FILE))


def stop():
    srv = sc.sticky.pop("gh_revit_mcp_server", None)
    handler = sc.sticky.pop("gh_revit_mcp_idle", None)
    if handler is not None:
        try:
            Rhino.RhinoApp.Idle -= handler
        except Exception:
            pass
    if srv is None:
        print("grasshopper-revit-mcp listener was not running")
        return
    srv.shutdown()
    srv.server_close()
    print("grasshopper-revit-mcp listener stopped")
