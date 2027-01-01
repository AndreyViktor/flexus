"""Serve the panel on this computer only: python -m panel --project-dir ."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import threading
from typing import Callable

from panel import chat, context, control, machine
from panel.source import Source
from panel.workflows import models
from runner.install import data_folder
from runner.records import prices
from runner.records.telemetry import REASONS, runs_directory

ADDRESS = "127.0.0.1"
STATIC = Path(__file__).with_name("static")
KINDS = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}
# Only the files that exist when the panel starts are served, by their exact names.
FILES = {"/" if path.name == "index.html" else f"/{path.relative_to(STATIC).as_posix()}": path
         for path in STATIC.rglob("*") if path.suffix in KINDS}
POLICY = ("default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; "
          "form-action 'none'; frame-ancestors 'none'")
VIEWS = ("status", "tasks", "workflows", "configuration", "flexus", "progress")
VIEW = re.compile(rf"/api/projects/([a-z0-9-]+)/({'|'.join(VIEWS)})")
TASK = re.compile(r"/api/projects/([a-z0-9-]+)/tasks/(T\d{3})")
# The tabs of Statistics, which a person may restrict to the tasks that ran with or without the context package.
STATISTICS = re.compile(r"/api/projects/([a-z0-9-]+)/(costs|performance|quality|comparison/tasks|comparison)"
                        r"(?:(?<=tasks)/(T\d{3})/(T\d{3}))?(?:\?package=(with|without))?")
CYCLE = re.compile(r"/api/projects/([a-z0-9-]+)/cycles(?:/(\d{8}T\d{6}-\d+)/(T\d{3}))?")
SESSION = re.compile(r"/api/projects/([a-z0-9-]+)/sessions/(\d{8}T\d{6}-\d+)/(T\d{3})/(\d{1,4})")
ANSWER = re.compile(r"/api/chat/([0-9a-f]{32})")
TOKEN = "{{token}}"
MAXIMUM = 65536
# A connection that promises more than it sends does not hold its thread for longer.
TIMEOUT = 30
FAILURES = (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError)


class Panel:
    """The projects, given once or listed again at each reading, and what the person allowed."""

    def __init__(self, projects: list[Path] | Callable[[], list[Path]], runtime: Path | None = None,
                 actions: bool = False, assistant: chat.Chat | None = None, version: str | None = None):
        self.listing = projects if callable(projects) else None
        self.sources: dict[str, Source] = {}
        # A name stays with its project while the panel runs, also after it leaves the list.
        self._named: dict[str, Source] = {}
        self.runtime = runtime
        self.actions = actions
        self.assistant = assistant
        self.version = version
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        for project in [] if self.listing else projects:
            self._add(Source(project, runtime))
        self._list()

    def _add(self, source: Source) -> str:
        base = re.sub(r"[^a-z0-9]+", "-", source.project.name.lower()).strip("-") or "projeto"
        name, number = base, 2
        while name in self._named:
            name, number = f"{base}-{number}", number + 1
        self._named[name] = self.sources[name] = source
        return name

    def _list(self) -> None:
        """Read the list again. A folder that cannot be opened stays out of it. The caller holds the lock."""
        if not self.listing:
            return
        known = {source.project: name for name, source in self._named.items()}
        self.sources = {}
        for project in self.listing():
            if name := known.get(project):
                self.sources[name] = self._named[name]
                continue
            try:
                self._add(Source(project, self.runtime))
            except FAILURES:
                continue

    def overview(self) -> dict:
        """The projects of this moment and what does not change while the panel runs."""
        usable = [model for model in models(prices.load_table(), None) if model["harness"] == "claude-code"]
        with self.lock:
            self._list()
            found = [{"id": name, "name": source.project.name, "path": str(source.project)}
                     for name, source in self.sources.items()]
        return {"projects": found, "version": self.version,
                "actions": self.actions, "reasons": list(REASONS),
                "chat": {"enabled": self.assistant is not None, "budget": chat.BUDGET_USD, "maximum": chat.MAXIMUM,
                         "models": [{key: model[key] for key in ("id", "efforts", "price")} for model in usable],
                         "skills": [{key: skill[key] for key in ("id", "title", "hint", "model", "effort")}
                                    for skill in chat.skills()]}}

    def summaries(self) -> list[dict]:
        found = []
        for name, source in self._listed().items():
            row = {"id": name, "error": None}
            try:
                row.update(source.reading().summary())
            except FAILURES as exc:
                row["error"] = str(exc) or type(exc).__name__
            found.append(row)
        return found

    def _listed(self) -> dict[str, Source]:
        """The projects of this moment. The lock only protects the list, so that a slow screen does not hold the others."""
        with self.lock:
            return dict(self.sources)

    def _source(self, name: object) -> Source | None:
        """The project with the records of this moment, which stay the same while the request is answered."""
        source = self._listed().get(name) if isinstance(name, str) else None
        return source and source.reading()

    def _status(self, name: str, source: Source) -> dict:
        """The status of a project with what the machine does."""
        found, statuses = source.status(), []
        for other, item in self._listed().items():
            if other == name:
                statuses.append((other, item.project.name, found))
                continue
            try:
                statuses.append((other, item.project.name, item.reading().status()))
            except FAILURES:
                continue
        return {**found, "machine": machine.machine(statuses, name)}

    def get(self, path: str) -> object:
        if path == "/api/overview":
            return self.overview()
        if (match := ANSWER.fullmatch(path)) and self.assistant:
            return self.assistant.answer(match[1])
        if path == "/api/projects":
            with self.lock:
                self._list()
            return self.summaries()
        if (match := VIEW.fullmatch(path)) and (source := self._source(match[1])):
            if match[2] == "status":
                return self._status(match[1], source)
            return getattr(source, match[2])()
        if (match := CYCLE.fullmatch(path)) and (source := self._source(match[1])):
            # The list and the open task go together, so that the page does not blink when another one opens.
            return {"cycles": source.cycles(), "open": match[2] and source.cycles(match[2], match[3]),
                    "gates": source.described_gates()}
        if (match := STATISTICS.fullmatch(path)) and (source := self._source(match[1])):
            return source.statistics(match[2], match[5] or "all", [name for name in match.group(3, 4) if name])
        if (match := TASK.fullmatch(path)) and (source := self._source(match[1])):
            return source.task(match[2])
        if (match := SESSION.fullmatch(path)) and (source := self._source(match[1])):
            return source.session(match[2], match[3], int(match[4]))
        return None

    def post(self, path: str, body: dict) -> object:
        """Only a preparation, the choice of a skill and what the person enabled. None is an unknown path."""
        if path == "/api/skill":
            return chat.choose(str(body.get("text", "")))
        if path not in ("/api/propose", "/api/context", "/api/action", "/api/chat", "/api/chat/stop"):
            return None
        source = self._source(body.get("project"))
        if source is None:
            raise ValueError("Projeto desconhecido.")
        if path == "/api/propose":
            return source.propose(body.get("changes"))
        if path == "/api/context":
            return {"data": context.build(source, str(body.get("skill")), str(body.get("text", "")))}
        trial = path == "/api/action" and source.experimenting()
        if path == "/api/action":
            if not self.actions or self.runtime is None:
                raise control.Refused("Ações desligadas. Inicie o painel com --allow-actions.")
            return {"output": control.act(source.project, self.runtime, source.common, body.get("action"),
                                          body.get("task"), body.get("reason"), trial,
                                          execution=body.get("execution"))}
        if self.assistant is None:
            raise control.Refused("Assistente desligado. Inicie o painel com --enable-chat.")
        if path == "/api/chat/stop":
            self.assistant.stop()
            return {}
        return {"id": self.assistant.send(source.project, *(body.get(key) for key in (
            "text", "skill", "model", "effort", "session", "data")))}


class Server(ThreadingHTTPServer):
    # Each page asks for its modules at the same time, and the default queue of five refuses the others.
    request_queue_size = 64


def server(panel: Panel, port: int) -> Server:
    class Handler(BaseHTTPRequestHandler):
        timeout = TIMEOUT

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
            if found is None:
                return self._json(404, {"error": "Não encontrado nos registros deste projeto."})
            self._json(200, found)

        def do_GET(self) -> None:
            if not self._local():
                return
            if file := FILES.get(self.path):
                content = file.read_bytes()
                if self.path == "/":
                    content = content.replace(TOKEN.encode(), panel.token.encode())
                self._send(200, KINDS[file.suffix], content)
            else:
                self._answer(lambda: panel.get(self.path))

        def do_POST(self) -> None:
            if not self._local():
                return
            length = self.headers.get("Content-Length", "")
            token = self.headers.get("X-Flexus-Token", "")
            if self.headers.get("Origin") != f"http://{self.headers['Host']}" \
                    or not secrets.compare_digest(token.encode(), panel.token.encode()) \
                    or self.headers.get("Content-Type") != "application/json":
                return self._json(403, {"error": "Pedido recusado. Recarregue a página."})
            if not re.fullmatch(r"[0-9]{1,9}", length) or int(length) > MAXIMUM:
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

    return Server((ADDRESS, port), Handler)


def _interrupt(*_) -> None:
    raise KeyboardInterrupt


def serve(running: Server, assistant: chat.Chat | None, ready: Callable[[], None]) -> None:
    """Serve until Ctrl-C or a signal, and end with the session of the assistant. Ready runs before the first request."""
    # Closing the terminal or ending the process stops the panel as Ctrl-C does, unless nohup asked otherwise.
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, _interrupt)
    try:
        ready()
        running.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        running.server_close()
        if assistant:
            assistant.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m panel", description="Painel local do Flexus.")
    parser.add_argument("--project-dir", type=Path, action="append", metavar="CAMINHO",
                        help="projeto a acompanhar, repetido para mais de um (padrão: diretório atual)")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--allow-actions", action="store_true", help="permite pausar e cancelar pelo painel")
    parser.add_argument("--enable-chat", action="store_true",
                        help="permite enviar mensagens ao Claude Code, que consomem cota ou custo")
    parser.add_argument("--runtime", type=Path, metavar="CAMINHO",
                        help="runtime promovido (padrão: o da instalação deste repositório)")
    options = parser.parse_args(argv)
    try:
        runtime = options.runtime
        if not runtime:
            common = runs_directory(Path(__file__).parent).parent
            runtime = data_folder.stable(common.parent, common)
        assistant = chat.Chat() if options.enable_chat else None
        running = server(Panel(options.project_dir or [Path(".")], runtime, options.allow_actions, assistant),
                         options.port)
    except FAILURES as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    serve(running, assistant, lambda: print(
        f"Painel em http://{ADDRESS}:{running.server_address[1]} (Ctrl-C encerra)", flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
