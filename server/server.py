"""Static file + JSON API server for the dashboard."""
import json
import os
import posixpath
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "clients", "web")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
         ".json": "application/json"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    collector = None

    def log_message(self, *args):
        pass                                   # keep the console for poll errors

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj), "application/json")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/state":
            return self._json(self.collector.state())
        if path == "/api/history":
            return self._json(self.collector.history())
        if path == "/api/config":
            return self._json({"nodes": config.NODES, "head": config.HEAD,
                               "poll_s": config.NODE_POLL_S,
                               "history_s": config.HISTORY_S,
                               "version": config.VERSION})
        return self._static(path)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/monitoring":
            return self._json({"error": "not found"}, 404)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "bad JSON"}, 400)
        on = self.collector.set_monitoring(payload.get("on", True))
        return self._json({"monitoring": on})

    def _static(self, path):
        if path == "/":
            path = "/index.html"
        # Resolve inside WEB only - no traversal out of the web root.
        rel = posixpath.normpath(path).lstrip("/")
        full = os.path.realpath(os.path.join(WEB, rel))
        if not full.startswith(os.path.realpath(WEB) + os.sep) or not os.path.isfile(full):
            return self._send(404, "not found", "text/plain; charset=utf-8")
        ctype = TYPES.get(os.path.splitext(full)[1], "application/octet-stream")
        with open(full, "rb") as fh:
            self._send(200, fh.read(), ctype)


def serve(collector):
    Handler.collector = collector
    httpd = ThreadingHTTPServer((config.HTTP_HOST, config.HTTP_PORT), Handler)
    httpd.daemon_threads = True
    return httpd
