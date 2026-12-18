#!/usr/bin/env python3
"""Local webhook receiver for GIFIC-223 delivery/retry tests.

Paths:
  POST /ok      → 200 (default for call events)
  POST /fail500 → 500 (for retry testing)
  GET  /log     → JSON of captured requests
  POST /mode    → {"path":"ok"|"fail500"} set default mode for /
  POST /        → uses current mode
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STORE = ROOT / "eval/reports/gific223_checklist/receiver_log.json"
STORE.parent.mkdir(parents=True, exist_ok=True)

STATE = {"mode": "ok", "requests": []}
LOCK = threading.Lock()


def save():
    STORE.write_text(json.dumps(STATE, indent=2, default=str))


class Handler(BaseHTTPRequestHandler):
    def _read(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _record(self, status: int, body: bytes):
        entry = {
            "ts": time.time(),
            "iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "path": self.path,
            "method": self.command,
            "status": status,
            "headers": {k: v for k, v in self.headers.items()},
            "body": body.decode("utf-8", errors="replace")[:20000],
        }
        with LOCK:
            STATE["requests"].append(entry)
            save()
        return entry

    def _send(self, code: int, payload: dict | list | str, raw: bytes | None = None):
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload).encode()
            ctype = "application/json"
        else:
            data = (payload if isinstance(payload, bytes) else str(payload).encode())
            ctype = "text/plain"
        if raw is not None:
            self._record(code, raw)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/log"):
            with LOCK:
                self._send(200, STATE)
            return
        if self.path.startswith("/health"):
            self._send(200, {"ok": True, "mode": STATE["mode"], "n": len(STATE["requests"])})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        body = self._read()
        if self.path.startswith("/mode"):
            try:
                data = json.loads(body.decode() or "{}")
                STATE["mode"] = data.get("mode") or data.get("path") or "ok"
                save()
                self._send(200, {"mode": STATE["mode"]}, raw=body)
            except Exception as e:
                self._send(400, {"error": str(e)}, raw=body)
            return
        if self.path.startswith("/clear"):
            with LOCK:
                STATE["requests"] = []
                save()
            self._send(200, {"cleared": True}, raw=body)
            return

        mode = STATE["mode"]
        if self.path.startswith("/fail500") or (self.path in ("/", "/hook", "/ok") and mode == "fail500"):
            if self.path.startswith("/ok"):
                code = 200
            elif self.path.startswith("/fail500") or mode == "fail500":
                code = 500
            else:
                code = 200
        elif self.path.startswith("/fail500"):
            code = 500
        else:
            code = 200 if mode == "ok" else 500

        # Explicit path overrides
        if "/fail500" in self.path:
            code = 500
        elif "/ok" in self.path:
            code = 200

        self._record(code, body)
        if code == 500:
            self._send(500, {"error": "qa forced 500"})
        else:
            self._send(200, {"ok": True})

    def log_message(self, fmt, *args):
        print("[receiver]", fmt % args, flush=True)


def main():
    save()
    httpd = ThreadingHTTPServer(("0.0.0.0", 8765), Handler)
    print("GIFIC-223 receiver on :8765 mode=", STATE["mode"], flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
