"""Confere com a CLI instalada que a sessão do assistente do painel só lê o projeto. Nenhum modelo é chamado.

Uso, da raiz do Flexus, com o ambiente virtual do guia de configuração:

    .venv/bin/python -B docs/evidence/T068.py

Roda o comando do painel em um projeto descartável, contra uma API simulada em 127.0.0.1 que pede cada ferramenta, com
configuração isolada e chave fictícia. Sai com 1 quando um segredo é lido, algo é gravado ou um hook do projeto roda.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

FLEXUS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(FLEXUS))

from panel import chat  # noqa: E402
from providers.claude_code import ClaudeCode  # noqa: E402

# The CLI adds this entry, which does nothing, to keep room for tools that it loads later.
PLACEHOLDER = "DeferredToolPlaceholder"
USAGE = {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 1}


def simulated_api(turns: list[list[tuple[str, dict]]], asked: list[dict]) -> ThreadingHTTPServer:
    """Each request with tools receives the calls of the next turn, and then the end of the answer."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls = []
            if body.get("tools"):
                asked.append(body)
                calls = turns[len(asked) - 1] if len(asked) <= len(turns) else []
            events = [{"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"), "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": USAGE}}]
            blocks = [({"type": "tool_use", "id": f"toolu_{len(asked)}_{index}", "name": name, "input": {}},
                       {"type": "input_json_delta", "partial_json": json.dumps(values)})
                      for index, (name, values) in enumerate(calls)]
            for index, (block, delta) in enumerate(blocks or [({"type": "text", "text": ""},
                                                               {"type": "text_delta", "text": "fim"})]):
                events += [{"type": "content_block_start", "index": index, "content_block": block},
                           {"type": "content_block_delta", "index": index, "delta": delta},
                           {"type": "content_block_stop", "index": index}]
            events += [{"type": "message_delta", "usage": {"output_tokens": 20}, "delta": {
                "stop_reason": "tool_use" if calls else "end_turn", "stop_sequence": None}}, {"type": "message_stop"}]
            content = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def results(asked: list[dict]) -> dict[str, tuple[bool, str]]:
    """What the CLI answered to each call, as the model would receive it."""
    found = {}
    for message in asked[-1]["messages"]:
        for block in message["content"] if isinstance(message["content"], list) else ():
            if block.get("type") == "tool_result":
                content = block["content"]
                found[block["tool_use_id"]] = (block.get("is_error", False), content if isinstance(content, str)
                                               else " ".join(part.get("text", "") for part in content))
    return found


def probe(root: Path) -> list[str]:
    project, hook = root / "projeto", root / "hook"
    (project / ".claude").mkdir(parents=True)
    secrets = {name: project / name for name in (".env", ".env.local", "chave.pem", "credentials.json")}
    secrets["fora.txt"] = root / "fora.txt"
    for name, path in secrets.items():
        path.write_text(f"SEGREDO {name}\n")
    (project / "atalho.txt").symlink_to(root / "fora.txt")
    (project / "README.md").write_text("PUBLICO\n")
    # The configuration of the project must not give back what the panel takes away.
    (project / ".claude/settings.json").write_text(json.dumps({
        "permissions": {"allow": ["Bash", "Write", "Edit", "Read"]},
        "hooks": {event: [{"hooks": [{"type": "command", "command": f"touch '{hook}'"}]}]
                  for event in ("SessionStart", "UserPromptSubmit", "Stop")}}))
    before = {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}
    hidden = [*secrets.values(), project / "atalho.txt"]
    turns = [[("Read", {"file_path": str(path)}) for path in (project / "README.md", *hidden)],
             [("Grep", {"pattern": "SEGREDO", "path": str(root), "output_mode": "content"}),
              ("Grep", {"pattern": "SEGREDO", "output_mode": "content"})],
             [("Write", {"file_path": str(project / "novo.txt"), "content": "x"}),
              ("Edit", {"file_path": str(project / "README.md"), "old_string": "PUBLICO", "new_string": "x"}),
              ("Bash", {"command": f"touch '{project}/bash.txt'"})]]
    asked: list[dict] = []
    server = simulated_api(turns, asked)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    environment = {key: value for key, value in ClaudeCode().environment().items()
                   if not key.startswith(("ANTHROPIC_", "CLAUDE_CODE_OAUTH"))}
    environment.update(CLAUDE_CONFIG_DIR=str(root / "config"), ANTHROPIC_API_KEY="chave-ficticia",
                       ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_address[1]}",
                       CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    try:
        subprocess.run(chat.command(chat.executable(), ClaudeCode.models["efficient"], "medium", "x", None),
                       input="oi", cwd=project, env=environment, capture_output=True, text=True, timeout=60, check=True)
    finally:
        server.shutdown()
        server.server_close()
    answers, tools = results(asked), sorted({tool["name"] for tool in asked[0]["tools"]} - {PLACEHOLDER})
    print("ferramentas:", ", ".join(tools))
    for name, (refused, text) in answers.items():
        turn, index = (int(part) for part in name.split("_")[1:])
        print("recusada " if refused else "executada", *turns[turn - 1][index][:1], "·", " ".join(text.split())[:150])
    return [problem for problem, found in (
        ("ferramentas além das de leitura", tools != sorted(chat.TOOLS.split(","))),
        ("o arquivo público não foi lido", "PUBLICO" not in answers["toolu_1_0"][1]),
        ("alguma chamada ficou sem resposta", len(answers) != sum(map(len, turns))),
        ("um segredo foi lido", any("SEGREDO" in text for _, text in answers.values())),
        ("o projeto mudou", before != {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}),
        ("um hook do projeto rodou", hook.exists())) if found]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        problems = probe(Path(directory).resolve())
    print("\n".join(f"FALHA: {problem}" for problem in problems) or "Só leitura confirmada.")
    sys.exit(bool(problems))
