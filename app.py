#!/usr/bin/env python3
"""YAML Medic - tiny web server. Paste broken YAML, copy the repaired version.

No data is stored or logged; everything happens in memory per request.
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fixer import repair

PORT = int(os.environ.get("PORT", "2222"))
MAX_BODY = 1_000_000  # 1 MB
INDEX = Path(__file__).parent / "static" / "index.html"


class Handler(BaseHTTPRequestHandler):
    server_version = "YAMLMedic/1.0"

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/health":
            self._send(200, '{"status":"ok"}')
        else:
            self._send(404, '{"error":"not found"}')

    def do_POST(self):
        if self.path != "/api/fix":
            return self._send(404, '{"error":"not found"}')
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self._send(413, '{"error":"body missing or too large (max 1 MB)"}')
        try:
            payload = json.loads(self.rfile.read(length))
            text = payload["yaml"]
            if not isinstance(text, str):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            return self._send(400, '{"error":"expected JSON {\\"yaml\\": \\"...\\", \\"mode\\": \\"homepage|generic\\"}"}')
        result = repair(text, payload.get("mode", "homepage"))
        self._send(200, json.dumps(result, ensure_ascii=False))

    def log_message(self, fmt, *args):  # keep content out of logs
        pass


if __name__ == "__main__":
    print(f"YAML Medic listening on http://0.0.0.0:{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
