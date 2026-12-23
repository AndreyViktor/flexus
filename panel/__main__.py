"""Serve the panel on this computer only: python -m panel --project-dir ."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading

from panel import chat, control, settings
from panel.data import Source
from runner.telemetry import REASONS, runs_directory

ADDRESS = "127.0.0.1"
STATIC = Path(__file__).with_name("static")
# Only these files are served, by their exact names.
FILES = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
         **{f"/{name}.js": (f"{name}.js", "text/javascript") for name in ("app", "ui", "views", "assistant")}}
POLICY = ("default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; "
          "form-action 'none'; frame-ancestors 'none'")
DATA = re.compile(r"/api/projects/([a-z0-9-]+)(?:/tasks/(T\d{3}))?")
ANSWER = re.compile(r"/api/chat/([0-9a-f]{32})")
TOKEN = "{{token}}"
MAXIMUM = 65536
FAILURES = (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError)


class Panel:
    """Projects given in the command line and what the person allowed."""

    def __init__(self, projects: list[Path], runtime: Path | None = None, actions: bool = False,
                 assistant: chat.Chat | None = None):
        self.sources: dict[str, Source] = {}
        for project in projects:
            source = Source(project)
            base = re.sub(r"[^a-z0-9]+", "-", source.project.name.lower()).strip("-") or "projeto"
            name, number = base, 2
            while name in self.sources:
                name, number = f"{base}-{number}", number + 1
            self.sources[name] = source
        self.runtime = runtime
        self.actions = actions
        self.assistant = assistant
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()

    def overview(self) -> dict:
        projects = []
        for name, source in self.sources.items():
            row = {"id": name, "name": source.project.name, "path": str(source.project), "error": None}
            try:
                row.update(source.summary())
            except FAILURES as exc:
                row["error"] = str(exc) or type(exc).__name__
            projects.append(row)
        return {"projects": projects, "actions": self.actions, "reasons": list(REASONS),
                "chat": {"enabled": self.assistant is not None, "models": list(chat.MODELS),
                         "budget": chat.BUDGET_USD,
                         "skills": [{key: skill[key] for key in ("id", "title", "hint")} for skill in chat.skills()]}}

    def get(self, path: str) -> object:
        if path == "/api/projects":
            with self.lock:
                return self.overview()
        if (match := DATA.fullmatch(path)) and match[1] in self.sources:
            with self.lock:
                source = self.sources[match[1]]
                return source.task(match[2]) if match[2] else source.read()
        if (match := ANSWER.fullmatch(path)) and self.assistant:
            return self.assistant.answer(match[1])
        return None

    def post(self, path: str, body: dict) -> object:
        """Only a preparation, the choice of a skill and what the person enabled. None is an unknown path."""
        if path == "/api/skill":
            return {"skill": chat.choose(str(body.get("text", "")))}
        if path not in ("/api/propose", "/api/action", "/api/chat", "/api/chat/stop"):
            return None
        source = self.sources.get(body.get("project"))
        if source is None:
            raise ValueError("Projeto desconhecido.")
        if path == "/api/propose":
            return settings.propose(source.project, body.get("role"), body.get("model"), body.get("effort"))
        if path == "/api/action":
            if not self.actions or self.runtime is None:
                raise control.Refused("Ações desligadas. Inicie o painel com --allow-actions.")
            return {"output": control.act(source.project, self.runtime, source.common, body.get("action"),
                                          body.get("task"), body.get("reason"))}
        if self.assistant is None:
            raise control.Refused("Assistente desligado. Inicie o painel com --enable-chat.")
        if path == "/api/chat/stop":
            self.assistant.stop()
            return {}
        return {"id": self.assistant.send(source.project, body.get("text"), body.get("skill"), body.get("model"),
                                          body.get("session"))}


def server(panel: Panel, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, kind: str, body: bytes) -> None:
            self.send_response(code)
            for name, value in (("Content-Type", f"{kind}; charset=utf-8"), ("Content-Length", str(len(body))),
                                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                                ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", POLICY)):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, value: object) -> None:
            self._send(code, "application/json", json.dumps(value, ensure_ascii=False).encode())

        def _local(self) -> bool:
            # Another site that resolves its own name to this address must not read the records.
            port = self.server.server_address[1]
            if self.headers.get("Host") in (f"{ADDRESS}:{port}", f"localhost:{port}"):
                return True
            self._json(403, {"error": "Host recusado."})
            return False

        def _answer(self, produce) -> None:
            try:
                found = produce()
            except control.Refused as exc:
                return self._json(409, {"error": str(exc)})
            except FAILURES as exc:
                return self._json(400 if self.command == "POST" else 500, {"error": str(exc) or type(exc).__name__})
            self._json(404, {"error": "Não encontrado."}) if found is None else self._json(200, found)

        def do_GET(self) -> None:
            if not self._local():
                return
            if self.path in FILES:
                name, kind = FILES[self.path]
                content = (STATIC / name).read_bytes()
                self._send(200, kind, content.replace(TOKEN.encode(), panel.token.encode()) if self.path == "/"
                           else content)
            else:
                self._answer(lambda: panel.get(self.path))

        def do_POST(self) -> None:
            if not self._local():
                return
            length = self.headers.get("Content-Length", "")
            if self.headers.get("Origin") != f"http://{self.headers['Host']}" \
                    or not secrets.compare_digest(self.headers.get("X-Flexus-Token", "").encode(), panel.token.encode()) \
                    or self.headers.get("Content-Type") != "application/json":
                return self._json(403, {"error": "Pedido recusado. Recarregue a página."})
            if not length.isdigit() or int(length) > MAXIMUM:
                return self._json(413, {"error": "Pedido grande demais."})
            try:
                body = json.loads(self.rfile.read(int(length)))
            except ValueError:
                body = None
            if not isinstance(body, dict):
                return self._json(400, {"error": "JSON inválido."})
            self._answer(lambda: panel.post(self.path, body))

        def log_message(self, *_) -> None:
            pass

    return ThreadingHTTPServer((ADDRESS, port), Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m panel", description="Painel local do Flexus.")
    parser.add_argument("--project-dir", type=Path, action="append", metavar="CAMINHO",
                        help="projeto a acompanhar, repetido para mais de um (padrão: diretório atual)")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--allow-actions", action="store_true", help="permite pausar e cancelar pelo painel")
    parser.add_argument("--enable-chat", action="store_true",
                        help="permite enviar mensagens ao Claude Code, que consomem cota ou custo")
    parser.add_argument("--runtime", type=Path, metavar="CAMINHO",
                        help="runtime promovido (padrão: flexus-runtime ao lado do repositório)")
    options = parser.parse_args(argv)
    try:
        runtime = options.runtime or runs_directory(Path(__file__).parent).parents[2] / "flexus-runtime"
        running = server(Panel(options.project_dir or [Path(".")], runtime, options.allow_actions,
                               chat.Chat() if options.enable_chat else None), options.port)
    except FAILURES as exc:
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
