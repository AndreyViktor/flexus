"""Assistant: picks a skill without a model and runs one read-only Claude Code session per message."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import threading
import unicodedata
import uuid

from providers.claude_code import ClaudeCode
from runner.telemetry import mask

SKILLS = Path(__file__).with_name("skills")
MODELS = ("efficient", "coding", "frontier")
BUDGET_USD = 1.0
MAXIMUM = 8000
FALLBACK = "explain"
TOOLS = "Read,Grep,Glob"
DENY = {"permissions": {"deny": [f"Read({path})" for path in (
    "**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/*credentials*", "~/.ssh/**", "~/.aws/**", "~/.claude/**")]}}


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def skills() -> list[dict]:
    """Each file starts with name, title and words of the choice, then the instructions."""
    found = []
    for path in sorted(SKILLS.glob("*.md")):
        head, body = path.read_text(encoding="utf-8").split("\n---\n", 1)
        fields = dict(line.split(": ", 1) for line in head.splitlines())
        found.append({"id": path.stem, "title": fields["title"], "hint": fields["hint"],
                      "words": [word.strip() for word in fields["words"].split(",") if word.strip()],
                      "instructions": body.strip()})
    return found


def choose(text: str, available: list[dict] | None = None) -> str:
    """The skill with most of its words in the text. A tie leaves the general one. Each word is the start of a word of the text."""
    plain = _plain(text)
    scores = {skill["id"]: sum(bool(re.search(rf"\b{re.escape(_plain(word))}", plain)) for word in skill["words"])
              for skill in available or skills()}
    best = max(scores, key=lambda name: (scores[name], name != FALLBACK))
    return best if scores[best] else FALLBACK


def executable() -> str | None:
    local = Path.home() / ".local/bin/claude"
    return shutil.which("claude") or (str(local) if local.is_file() else None)


def command(program: str, model: str, instructions: str, session: str | None) -> list[str]:
    return [program, "--print", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--model", ClaudeCode.models[model], "--restricted", "--tools", TOOLS, "--strict-mcp-config",
            "--setting-sources", "project", "--settings", json.dumps(DENY), "--disable-slash-commands",
            "--permission-prompts", "none", "--max-budget-usd", str(BUDGET_USD),
            "--append-system-prompt", instructions, *(("--resume", session) if session else ())]


class Chat:
    """Answers in memory only. One message at a time, so a double click never pays twice."""

    def __init__(self, program: str | None = None):
        self.program = program or executable()
        self._lock = threading.Lock()
        self._answers: dict[str, dict] = {}
        self._process: subprocess.Popen | None = None

    def send(self, project: Path, text: str, skill: str, model: str, session: str | None) -> str:
        known = {item["id"]: item for item in skills()}
        if not isinstance(text, str) or not text.strip() or len(text) > MAXIMUM:
            raise ValueError(f"A mensagem precisa ter de 1 a {MAXIMUM} caracteres.")
        if skill not in known or model not in MODELS:
            raise ValueError("Skill ou modelo desconhecido.")
        if session is not None and str(uuid.UUID(session)) != session:
            raise ValueError("Conversa inválida.")
        if not self.program:
            raise ValueError("Claude Code não encontrado.")
        with self._lock:
            if self._process:
                raise ValueError("Já existe uma resposta em andamento.")
            self._process = subprocess.Popen(
                command(self.program, model, known[skill]["instructions"], session), cwd=project,
                env=ClaudeCode().environment(),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                errors="replace", start_new_session=True)
            process = self._process
        name = uuid.uuid4().hex
        answer = self._answers[name] = {"text": "", "state": "running", "cost": None, "session": session,
                                        "error": None, "skill": skill, "tool": None}
        threading.Thread(target=self._read, args=(process, answer, text), daemon=True).start()
        return name

    def _read(self, process: subprocess.Popen, answer: dict, text: str) -> None:
        finished = False
        try:
            process.stdin.write(text)
            process.stdin.close()
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                kind = event.get("type")
                if kind == "stream_event":
                    part = event.get("event") or {}
                    delta = part.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        answer["text"] += delta.get("text", "")
                    block = part.get("content_block") or {}
                    if part.get("type") == "content_block_start":
                        answer["tool"] = block.get("name") if block.get("type") == "tool_use" else None
                        if block.get("type") == "text" and answer["text"]:
                            answer["text"] += "\n\n"
                elif kind == "result":
                    finished = True
                    answer["cost"], answer["session"] = event.get("total_cost_usd"), event.get("session_id")
                    if event.get("is_error") or event.get("subtype") != "success":
                        answer["error"] = str(event.get("result") or event.get("subtype") or "erro")
                    elif not answer["text"]:
                        answer["text"] = str(event.get("result") or "")
        except (OSError, ValueError) as exc:
            answer["error"] = type(exc).__name__
        finally:
            process.stdout.close()
            code = process.wait()
            answer["tool"] = None
            if answer["state"] == "running":
                if not finished and not answer["error"]:
                    answer["error"] = f"O Claude Code saiu com {code} sem concluir a resposta."
                answer["state"] = "failed" if answer["error"] else "done"
            with self._lock:
                self._process = None

    def answer(self, name: str) -> dict | None:
        found = self._answers.get(name)
        return {**found, "text": mask(found["text"]), "error": found["error"] and mask(found["error"])} if found else None

    def stop(self) -> None:
        with self._lock:
            process = self._process
            if not process:
                return
            for answer in self._answers.values():
                if answer["state"] == "running":
                    answer["state"] = "stopped"
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
