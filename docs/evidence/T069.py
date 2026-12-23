"""Confere o catálogo de versões de providers/claude_code.py com a CLI instalada. Nenhum modelo é chamado.

Uso, da raiz do Flexus, com o ambiente virtual do guia de configuração:

    .venv/bin/python docs/evidence/T069.py

Roda o comando do Runner para cada versão e esforço contra uma API simulada em 127.0.0.1, com configuração isolada e
chave fictícia. Compara o modo de permissão e o esforço que a CLI pede com o catálogo, e o custo que ela informa com a
tabela de preços, para um consumo fixo. Sai com 1 quando o catálogo diverge.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

FLEXUS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(FLEXUS))

from providers.claude_code import EFFORTS, PERMISSION_MODE, ClaudeCode  # noqa: E402
from runner import prices  # noqa: E402

USAGE = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000}
OUTPUT = 20


def simulated_api(asked: list[dict]) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append(body)
            events = [
                {"type": "message_start", "message": {
                    "id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"), "content": [],
                    "stop_reason": None, "stop_sequence": None, "usage": {**USAGE, "output_tokens": 1}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ok"}},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                 "usage": {"output_tokens": OUTPUT}},
                {"type": "message_stop"}]
            answer = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def session(model: str, effort: str) -> dict:
    """Modo de permissão, modelo, esforço pedido à API e custo informado de uma sessão."""
    asked: list[dict] = []
    server = simulated_api(asked)
    with tempfile.TemporaryDirectory() as root:
        project = Path(root, "projeto")
        project.mkdir()
        env = {name: value for name, value in ClaudeCode().environment().items()
               if not name.startswith(("ANTHROPIC_", "CLAUDE_CODE_OAUTH"))}
        env.update(CLAUDE_CONFIG_DIR=str(Path(root, "config")), ANTHROPIC_API_KEY="sk-ant-ficticia-T069",
                   ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_address[1]}",
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        lines = subprocess.run(ClaudeCode().command(model, effort), input="oi", cwd=project, env=env, text=True,
                               capture_output=True, timeout=60).stdout.splitlines()
    server.shutdown()
    events = [json.loads(line) for line in lines]
    init = next(event for event in events if event.get("subtype") == "init")
    main = next(body for body in asked if body.get("tools"))
    return {"mode": init["permissionMode"], "model": main["model"],
            "effort": (main.get("output_config") or {}).get("effort"), "limit": main["max_tokens"],
            "cost": next(event["total_cost_usd"] for event in events if event["type"] == "result")}


def table_cost(model: str) -> float | None:
    price = next((entry["prices"] for entry in reversed(prices.load_table()["entries"]) if entry["model"] == model), None)
    return price and round((USAGE["input_tokens"] * price["input"] + OUTPUT * price["output"]
                            + USAGE["cache_creation_input_tokens"] * price["cache_write_5m"]
                            + USAGE["cache_read_input_tokens"] * price["cache_read"]) / 1e6, 8)


def main() -> int:
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    catalog = ClaudeCode.versions
    with ThreadPoolExecutor(6) as pool:
        found = list(pool.map(lambda case: session(*case), [(model, effort) for model in catalog for effort in EFFORTS]))
    print(f"CLI `{version}`, comando de `ClaudeCode.command`.\n")
    print("| Versão | Modo | Esforços aplicados | Trocados | Limite de saída | Custo da CLI | Custo da tabela | Catálogo |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    failed = False
    for index, (model, efforts) in enumerate(catalog.items()):
        rows = found[index * len(EFFORTS):][:len(EFFORTS)]
        applied = tuple(effort for effort, row in zip(EFFORTS, rows) if row["effort"] == effort)
        changed = [f"{effort} → {row['effort']}" for effort, row in zip(EFFORTS, rows) if row["effort"] != effort]
        usable = all(row["mode"] == PERMISSION_MODE and row["model"] == model for row in rows)
        agrees = efforts == (applied if usable else ())
        failed |= not agrees
        cost = table_cost(model)
        priced = "—" if cost is None else f"{cost:.7f}"
        print(f"| {model} | {rows[0]['mode']} | {', '.join(applied) or 'nenhum'} | {', '.join(changed) or '—'} | "
              f"{rows[0]['limit']} | {rows[0]['cost']:.7f} | {priced} | "
              f"{'confere' if agrees else 'DIVERGE'} |")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
