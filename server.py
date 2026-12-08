#!/usr/bin/env python3
"""BuscaMule ES — buscador Hispashare + red aMule (eD2K/Kad) para tu Raspberry Pi.

Sin dependencias: solo librería estándar de Python 3.
Uso:  python3 server.py [puerto]   ->  http://localhost:8766
"""
import json
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import amule

ROOT = Path(__file__).parent


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _safe(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost") and self.headers.get("X-BM") == "1"

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if not self._safe():
            return self._json({"error": "prohibido"}, 403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if u.path == "/api/config":
                return self._json(amule.update_config(body))
            if u.path == "/api/amule/test":
                amule.amule.reset()
                return self._json(amule.amule.info())
            if u.path == "/api/amule/add":
                added = amule.amule.add_ed2k(body.get("links") or body.get("link") or "", body.get("category"))
                return self._json({"ok": True, "added": added, "count": len(added)})
            if u.path == "/api/amule/action":
                amule.amule.action(body["hash"], body["action"])
                return self._json({"ok": True})
            if u.path == "/api/amule/search":
                q = (body.get("q") or "").strip()
                if not q:
                    return self._json({"error": "escribe algo para buscar"}, 400)
                stype = body.get("type", "Global")
                res = amule.amule.search_network(q, stype)
                return self._json({"results": res})
            if u.path == "/api/amule/download-search":
                amule.amule.download_search_result(body["hash"], body.get("category"))
                return self._json({"ok": True})
            if u.path == "/api/jellyfin/test":
                return self._json(amule.jellyfin_test())
            if u.path == "/api/jellyfin/scan":
                amule.jellyfin_scan()
                return self._json({"ok": True})
        except amule.AmuleError as e:
            return self._json({"error": str(e)}, 502)
        except (KeyError, ValueError) as e:
            return self._json({"error": f"petición inválida: {e}"}, 400)
        self._json({"error": "no existe"}, 404)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path.startswith("/api/"):
            if not self._safe():
                return self._json({"error": "prohibido"}, 403)
            try:
                if u.path == "/api/config":
                    return self._json(amule.public_config())
                if u.path == "/api/amule/downloads":
                    return self._json(amule.amule.downloads())
                if u.path == "/api/amule/categories":
                    return self._json(amule.amule.categories())
            except amule.AmuleError as e:
                return self._json({"error": str(e)}, 502)
            return self._json({"error": "no existe"}, 404)
        if u.path in ("/", "/index.html"):
            return self._send(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        self._send(404, b"404", "text/plain")


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    amule.start_watcher()
    print(f"🐴 BuscaMule ES en http://localhost:{port}  (Ctrl+C para salir)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
