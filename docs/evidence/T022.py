"""Avaliação de T022: retomada nativa da sessão nos dois harnesses e custo do primeiro pedido.

Uso, da raiz do Flexus, com o ambiente virtual do guia de configuração:

    .venv/bin/python docs/evidence/T022.py retomada
    .venv/bin/python docs/evidence/T022.py custo

`retomada` roda as CLIs reais com configuração isolada (CLAUDE_CONFIG_DIR e CODEX_HOME temporários), chave fictícia
e API simulada por uma porta fechada em 127.0.0.1:9. Nenhum modelo é chamado: o evento init sai antes da API, e cada
processo é encerrado logo após o init ou por timeout. `custo` lê os registros de sessão em flexus-runs, no diretório Git
comum, e os preços de prices/api.json. A saída é Markdown, só com números, nomes de campos e mensagens da CLI.
"""
from __future__ import annotations
import datetime
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

FLEXUS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(FLEXUS))

from providers.claude_code import PERMISSION_MODE, ClaudeCode  # noqa: E402
from providers.codex import Codex  # noqa: E402
from runner import prices, telemetry  # noqa: E402
from runner.delivery import PROVIDER_WAITS  # noqa: E402

MODEL, OTHER_MODEL = "claude-opus-5-5", "claude-haiku-5-5"
EFFORT = "low"
TIMEOUT = 20
FAKE_KEY = "sk-ant-ficticia-T022"
CACHE_HOURS = 1  # validade da escrita de cache usada pelo Claude Code (cache_write_1h nos registros)


def first_event(command: list[str], cwd: Path, env: dict, linger: float = 0) -> tuple[dict | None, str]:
    """Primeiro evento system/init da CLI, ou a última linha de erro. O processo é encerrado em seguida."""
    process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, start_new_session=True)
    process.stdin.write("responda ok\n")
    process.stdin.close()
    deadline = time.monotonic() + TIMEOUT
    init = None
    try:
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "system" and event.get("subtype") == "init":
                init = event
                time.sleep(linger)  # a sessão nova só fica gravada depois de enviar o primeiro pedido
                break
            if event.get("type") == "result":
                return None, f"result {event.get('subtype')}: {str(event.get('result') or event.get('errors'))[:200]}"
            if time.monotonic() > deadline:
                break
    finally:
        process.kill()
        error = process.stderr.read().strip().splitlines()
        process.wait()
    return init, (error[-1][:200] if error else "")


def claude_env(config: Path) -> dict:
    env = ClaudeCode.environment(None)
    for name in list(env):
        if name.startswith("ANTHROPIC_") or name.startswith("CLAUDE_CODE_OAUTH"):
            del env[name]
    env.update(CLAUDE_CONFIG_DIR=str(config), ANTHROPIC_API_KEY=FAKE_KEY, ANTHROPIC_BASE_URL="http://127.0.0.1:9",
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    return env


def row(case: str, init: dict | None, error: str, cwd: Path, mode: str, model: str) -> str:
    if init is None:
        return f"| {case} | sem init | {error or 'nenhuma saída'} | | | | | |"
    observed = {"modo": init.get("permissionMode"), "diretório": Path(init.get("cwd", "")).resolve() == cwd.resolve(),
                "modelo": init.get("model"), "sandbox": init.get("sandbox_enabled", init.get("sandbox")),
                "esforço": init.get("effort"), "regras": "permissions" in init or "settings" in init}
    verify = (observed["modo"] == PERMISSION_MODE and observed["diretório"] and observed["modelo"] == MODEL)
    return (f"| {case} | {observed['modo']} (pedido {mode}) | {observed['modelo']} (pedido {model}) | "
            f"{'igual' if observed['diretório'] else 'outro: ' + init.get('cwd', '?').rsplit('/', 1)[-1]} | "
            f"{observed['sandbox']} | {observed['esforço']} | {'presentes' if observed['regras'] else 'ausentes'} | "
            f"{'passa' if verify else 'recusa'} |")


def claude() -> list[str]:
    out = ["## Claude Code", ""]
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    out += [f"Versão: `{version}`. Comando de ClaudeCode.command({MODEL!r}, {EFFORT!r}) com `--resume <id>`.", ""]
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        project, other, config = root / "projeto", root / "outro", root / "config"
        for path in (project, other, config):
            path.mkdir()
            subprocess.run(["git", "init", "-q", str(path)], check=True)
        env = claude_env(config)
        base = ClaudeCode.command(None, MODEL, EFFORT)
        init, error = first_event(base, project, env, linger=8)
        out += ["| Caso | Modo de permissão | Modelo | Diretório | Sandbox | Esforço no init | Regras no init | "
                "Conferência de ClaudeTranscript._verify |", "| --- | --- | --- | --- | --- | --- | --- | --- |",
                row("sessão nova", init, error, project, PERMISSION_MODE, MODEL)]
        if init is None:
            return out + ["", f"Sem init na sessão nova: {error}"]
        session = init["session_id"]
        out.append(f"| init: chaves | {', '.join(sorted(init))[:400]} | | | | | | |")
        changed = [part for part in base]
        changed[changed.index(MODEL)] = OTHER_MODEL
        changed[changed.index(PERMISSION_MODE)] = "default"
        changed[changed.index(EFFORT)] = "high"
        for case, command, cwd, mode, model in (
                ("retomada, flags iguais", base + ["--resume", session], project, PERMISSION_MODE, MODEL),
                ("retomada, modo, modelo e esforço diferentes", changed + ["--resume", session], project, "default",
                 OTHER_MODEL),
                ("retomada a partir de outro diretório", base + ["--resume", session], other, PERMISSION_MODE, MODEL),
                ("retomada de id inexistente", base + ["--resume", "00000000-0000-4000-8000-000000000000"], project,
                 PERMISSION_MODE, MODEL)):
            init, error = first_event(command, cwd, env)
            out.append(row(case, init, error, project, mode, model))
    return out


def codex() -> list[str]:
    out = ["## Codex", ""]
    version = subprocess.run(["codex", "--version"], capture_output=True, text=True).stdout.strip()
    command = Codex.command(None, "gpt-6.2-sol", EFFORT)
    command[1:2] = ["exec", "resume", "00000000-0000-4000-8000-000000000000"]
    with tempfile.TemporaryDirectory() as home:
        env = {**os.environ, "CODEX_HOME": home, "OPENAI_API_KEY": "sk-ficticia-T022"}
        result = subprocess.run(command, input="responda ok\n", capture_output=True, text=True, env=env, timeout=TIMEOUT)
        helptext = subprocess.run(["codex", "exec", "resume", "--help"], capture_output=True, text=True, env=env).stdout
    error = next((line for line in result.stderr.splitlines() if "error" in line.lower()), result.stderr[:200])
    out += [f"Versão: `{version}`. Comando de Codex.command com `exec resume <id>` no lugar de `exec`.", "",
            f"- Retorno {result.returncode}: `{error.strip()}`",
            *(f"- `codex exec resume --help` lista `{flag}`: {'sim' if flag in helptext else 'não'}"
              for flag in ("--approve-for-me", "--sandbox", "--model", "--json", "--config"))]
    return out


def percentile(values: list[int], share: float) -> int:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def cost() -> list[str]:
    common = Path(subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=FLEXUS, capture_output=True, text=True,
                                 check=True).stdout.strip())
    if not common.is_absolute():
        common = FLEXUS / common
    files = sorted((common / telemetry.DIRECTORY).glob("*.jsonl"))
    records, skipped = [], 0
    for path in files:
        try:
            records += telemetry.load(path)
        except ValueError:  # linha de formato desconhecido: lê as válidas, uma a uma
            for value in telemetry.read_lines(path):
                try:
                    records.append(telemetry.normalize(value))
                except ValueError:
                    skipped += 1
    table = prices.load_table()
    usable = [r for r in records if r.get("initial_context_tokens") and r.get("max_context_tokens")]
    out = ["## Custo do primeiro pedido", "",
           f"Arquivos: {len(files)}. Sessões: {len(records)}. Com contexto inicial e máximo: {len(usable)}; "
           f"fora por formato anterior ou sessão sem chamada: {len(records) - len(usable)}; "
           f"linhas de formato desconhecido ignoradas: {skipped}.", "",
           "Sessão nova = contexto inicial × cache_write_1h. Retomada dentro da validade do cache = contexto máximo × "
           "cache_read. Retomada após a validade = contexto máximo × cache_write_1h. Valores em US$, preços da data de "
           "início da sessão, mediana e p90 do contexto por grupo.", "",
           "| Harness | Modelo | Papel | Sessões | Inicial p50 | Inicial p90 | Máximo p50 | Máximo p90 | Nova p50 | "
           "Retomada < 1 h p50 | Retomada > 1 h p50 | Retomada > 1 h p90 |",
           "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    groups: dict[tuple, list] = {}
    for record in usable:
        groups.setdefault((record["harness"], record["model"], record["role"]), []).append(record)
    for (harness, model, role), group in sorted(groups.items(), key=lambda item: tuple(map(str, item[0]))):
        day = min(r["started_at"] or "2026-12-11" for r in group)[:10]
        entry = prices._entry(table, model, max(day, "2026-12-11"))
        initial = [r["initial_context_tokens"] for r in group]
        maximum = [r["max_context_tokens"] for r in group]
        p = {name: (percentile(values, 0.5), percentile(values, 0.9)) for name, values in
             (("inicial", initial), ("maximo", maximum))}
        if entry is None:
            prices_text = ["sem preço"] * 4
        else:
            rate = entry["prices"]
            prices_text = [f"{p['inicial'][0] * rate['cache_write_1h'] / prices.MILLION:.3f}",
                           f"{p['maximo'][0] * rate['cache_read'] / prices.MILLION:.3f}",
                           f"{p['maximo'][0] * rate['cache_write_1h'] / prices.MILLION:.3f}",
                           f"{p['maximo'][1] * rate['cache_write_1h'] / prices.MILLION:.3f}"]
        out.append(f"| {harness} | {model} | {role} | {len(group)} | {p['inicial'][0]} | {p['inicial'][1]} | "
                   f"{p['maximo'][0]} | {p['maximo'][1]} | " + " | ".join(prices_text) + " |")
    causes: dict[tuple, int] = {}
    gaps = []
    for record in records:
        if record.get("cause") in ("quota", "provider", "unknown"):
            causes[(record["harness"], record["cause"])] = causes.get((record["harness"], record["cause"]), 0) + 1
            if record["cause"] == "quota" and record.get("renews_at") and record.get("ended_at"):
                gaps.append((record["harness"], _hours(record["ended_at"], record["renews_at"])))
    out += ["", "| Harness | Causa da interrupção | Sessões |", "| --- | --- | --- |",
            *(f"| {h} | {c} | {n} |" for (h, c), n in sorted(causes.items())), "",
            "Intervalo entre o fim da sessão e a renovação da cota, em horas: "
            + (", ".join(f"{h} {g:.2f}" for h, g in gaps) or "nenhum registro com os dois horários") + ".",
            f"Esperas de provedor (PROVIDER_WAITS, minutos): {', '.join(map(str, PROVIDER_WAITS))}, "
            f"soma {sum(PROVIDER_WAITS)} min; {sum(w < CACHE_HOURS * 60 for w in PROVIDER_WAITS)} das "
            f"{len(PROVIDER_WAITS)} esperas ficam abaixo da validade de {CACHE_HOURS} h, e as demais a atingem."]
    return out


def _hours(start: str, end: str) -> float:
    parse = lambda text: datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))  # noqa: E731
    return (parse(end) - parse(start)).total_seconds() / 3600


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    if part == "retomada":
        print("\n".join(claude() + [""] + codex()))
    elif part == "custo":
        print("\n".join(cost()))
    else:
        raise SystemExit(__doc__)
