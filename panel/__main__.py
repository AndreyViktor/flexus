"""Serve the panel on this computer only: python -m panel --project-dir ."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import threading

from panel.data import Source

ADDRESS = "127.0.0.1"
TASK = re.compile(r"/api/tasks/(T\d{3})")
PAGE = Path(__file__).with_name("index.html")
POLICY = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def server(source: Source, port: int) -> ThreadingHTTPServer:
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, kind: str, body: bytes) -> None:
            self.send_response(code)
            for name, value in (("Content-Type", f"{kind}; charset=utf-8"), ("Content-Length", str(len(body))),
                                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                                ("Content-Security-Policy", POLICY)):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            # Another site that resolves its own name to this address must not read the records.
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (f"{ADDRESS}:{port}", f"localhost:{port}"):
                self._send(403, "text/plain", b"Host recusado.")
            elif self.path == "/":
                self._send(200, "text/html", PAGE.read_bytes())
            elif self.path == "/api/data" or TASK.fullmatch(self.path):
                task = TASK.fullmatch(self.path)
                try:
                    with lock:
                        found = source.task(task[1]) if task else source.read()
                    self._send(200, "application/json", json.dumps(found, ensure_ascii=False).encode())
                except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
                    self._send(500, "application/json", json.dumps({"error": str(exc)}).encode())
            else:
                self._send(404, "text/plain", "Não encontrado.".encode())

        def log_message(self, *_) -> None:
            pass

    return ThreadingHTTPServer((ADDRESS, port), Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m panel", description="Painel local, só de leitura, do Flexus.")
    parser.add_argument("--project-dir", type=Path, default=Path("."))
    parser.add_argument("--port", type=int, default=8790)
    options = parser.parse_args(argv)
    try:
        running = server(Source(options.project_dir), options.port)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    print(f"Painel em http://{ADDRESS}:{running.server_address[1]} (Ctrl-C encerra)", flush=True)
    try:
        running.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        running.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
