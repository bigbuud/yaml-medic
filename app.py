#!/usr/bin/env python3
"""YAML Medic - tiny web server. Paste broken YAML, copy the repaired version.

No data is stored or logged; everything happens in memory per request.
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import ai
from fixer import repair

PORT = int(os.environ.get("PORT", "2222"))
MAX_BODY = 1_000_000  # 1 MB
STATIC = Path(__file__).parent / "static"

# path -> (file, content-type, cacheable)
FILES = {
    "/": ("index.html", "text/html; charset=utf-8", False),
    "/index.html": ("index.html", "text/html; charset=utf-8", False),
    "/logo.svg": ("logo.svg", "image/svg+xml", True),
    "/logo.png": ("logo.png", "image/png", True),
    "/favicon.ico": ("logo.png", "image/png", True),
    "/apple-touch-icon.png": ("logo.png", "image/png", True),
}


class Handler(BaseHTTPRequestHandler):
    server_version = "YAMLMedic/2.0"

    def _send(self, code, body, ctype="application/json; charset=utf-8", cacheable=False):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=86400" if cacheable else "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in FILES:
            name, ctype, cacheable = FILES[path]
            return self._send(200, (STATIC / name).read_bytes(), ctype, cacheable)
        if path == "/health":
            return self._send(200, '{"status":"ok"}')
        if path == "/api/config":
            return self._send(200, json.dumps({"ai": bool(ai.api_key()), "model": ai.model()}))
        self._send(404, '{"error":"not found"}')

    def do_POST(self):
        if self.path not in ("/api/fix", "/api/ai"):
            return self._send(404, '{"error":"not found"}')
        # No CORS + JSON only: other websites cannot use this server (or your Gemini key).
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return self._send(415, '{"error":"Content-Type moet application/json zijn"}')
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
            return self._send(400, '{"error":"expected JSON {\\"yaml\\": \\"...\\", \\"mode\\": \\"auto|homepage|generic\\"}"}')
        mode = payload.get("mode", "auto")
        if self.path == "/api/ai":
            try:
                result = ai.ai_repair(text, mode)
            except ai.AIError as exc:
                return self._send(502, json.dumps({"error": str(exc)}, ensure_ascii=False))
        else:
            result = repair(text, mode)
        self._send(200, json.dumps(result, ensure_ascii=False))

    def log_message(self, fmt, *args):  # keep content out of logs
        pass


if __name__ == "__main__":
    print(f"YAML Medic listening on http://0.0.0.0:{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
