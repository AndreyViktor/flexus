"""Ensaio do piloto de T008 em clones temporários, com agente simulado e gates reais do Meeting Copilot.

Uso, da raiz do Flexus, com o ambiente virtual do guia de configuração:

    .venv/bin/python docs/evidence/T008-ensaio.py --consumer /caminho/do/meeting-copilot-codex

Nada é gravado nos checkouts de origem. Os clones ficam em um diretório temporário, apagado ao final
(use --keep para conservá-lo). Os repositórios usam commits sem assinatura, pela configuração local do clone.
O resultado é um relatório em Markdown na saída padrão.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

FLEXUS = Path(__file__).resolve().parents[2]
BASE = "0843302"
PROFILES = ("typescript", "react", "electron")
GATE_LINE = re.compile(r"^(PASS|FAIL|NOT_APPLICABLE|BLOCKED)\s+(\S+) · ")
SIMULATED = {"T900": "aprovada", "T901": "após o rollback", "T902": "com falha introduzida"}

AGENT = r'''import json, os, re, subprocess, sys
from pathlib import Path

harness = sys.argv.pop(1)
if "--help" in sys.argv:
    print("--approve-for-me --json --model --print --output-format \"stream-json\" --verbose --permission-mode"
          " \"auto\" --permission-prompts --strict-mcp-config --settings --effort --config")
    raise SystemExit(0)
model = sys.argv[sys.argv.index("--model") + 1]
print(json.dumps({"type": "thread.started", "thread_id": f"simulado-{os.getpid()}"}), flush=True)
fixture = Path(os.environ["FLEXUS_ENSAIO"])
prompt = sys.stdin.read()
task = re.search(r"^Tarefa: (T\d+)$", prompt, re.M)[1]
role = re.search(r"^Papel: (\w+)$", prompt, re.M)[1]
with (fixture / "prompts.jsonl").open("a") as log:
    print(json.dumps({"task": task, "role": role, "cwd": str(Path.cwd()), "model": model, "args": sys.argv[1:]}), file=log)
backlog = Path("docs/TASKS.md")
content = backlog.read_text()
handoff = {"version": "0.1.0", "task": task, "role": role}
low = task.lower()
if role == "technical_planner":
    content = content.replace(f"| {task} | TODO |", f"| {task} | IN_PROGRESS |")
    handoff.update(criteria=[{"criterion": "simulado", "verification": "teste Python do ensaio"}], steps=["x"], files=["x"])
elif role == "tester":
    Path(f"tests/runner/test_{low}.py").write_text(
        "import unittest\nfrom pathlib import Path\n\nROOT = Path(__file__).resolve().parents[2]\n\n\n"
        f"class Test{task}(unittest.TestCase):\n    def test_{low}(self):\n"
        f"        self.assertTrue((ROOT / 'docs/evidence/{task}-run.md').exists())\n")
    handoff["red"] = {"gate": "test-python", "test": f"test_{low}", "cause": "AssertionError: False is not true"}
elif role == "reviewer":
    content = content.replace(f"| {task} | IN_PROGRESS |", f"| {task} | DONE |")
    handoff.update(verdict="approved", summary="simulado")
else:
    record = Path(f"docs/evidence/{task}-run.md")
    record.write_text("Ensaio simulado.\n")
    handoff.update(summary="simulado", evidence=[str(record)])
    content = re.sub(rf"(\| {task} \|.*)evidence \|", rf"\1[Evidências](evidence/{record.name}) |", content)
    if (fixture / "fail-test").exists():
        Path(f"tests/tooling/{low}-falha.test.ts").write_text(
            "import { expect, test } from 'vitest';\n\ntest('falha introduzida pelo ensaio', () => {\n"
            "  expect(1).toBe(2);\n});\n")
backlog.write_text(content)
path = Path(re.search(r"^Handoff a gravar: (\S+)$", prompt, re.M)[1])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(handoff))
subprocess.run(["git", "add", "."], check=True)
subprocess.run(["git", "commit", "-qm", f"feat({task}): simulado"], check=True)
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 0}}), flush=True)
'''


def run(command, cwd, env=None, timeout=1500):
    started = time.monotonic()
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    return result.returncode, round(time.monotonic() - started, 1), result.stdout + result.stderr


def git(path, *args):
    return subprocess.run(["git", *args], cwd=path, capture_output=True, text=True, check=True).stdout.strip()


def identify(path):
    for key, value in (("user.name", "Ensaio Flexus"), ("user.email", "ensaio@example.invalid"),
                       ("commit.gpgsign", "false"), ("tag.gpgSign", "false"), ("maintenance.auto", "false")):
        git(path, "config", key, value)


def blocks(markdown, heading):
    section = markdown.split(heading, 1)[1]
    return (re.search(r"```yaml\n(.*?)```", section, re.S)[1], re.search(r"```json\n(.*?)```", section, re.S)[1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--consumer", type=Path, required=True, help="checkout do Meeting Copilot, somente leitura")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    source = args.consumer.resolve()
    before = (git(source, "rev-parse", "HEAD"), git(source, "status", "--porcelain"))
    work = Path(tempfile.mkdtemp(prefix="flexus-ensaio-")).resolve()
    report = []
    try:
        report.extend(rehearse(source, work))
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)
    after = (git(source, "rev-parse", "HEAD"), git(source, "status", "--porcelain"))
    report.append(f"\nCheckout real do consumidor: HEAD `{after[0][:7]}`, "
                  f"{'inalterado' if before == after else 'ALTERADO'}, árvore {'limpa' if not after[1] else 'suja'}. "
                  f"Clones {'conservados em ' + str(work) if args.keep else 'apagados'}.")
    print("\n".join(report))
    return 0


def rehearse(source, work):
    report, python = [], sys.executable
    flexus, consumer, fixture = work / "flexus", work / "consumer", work / "fixture"
    fixture.mkdir()
    for name in ("codex", "claude"):
        command = fixture / name
        command.write_text(f'#!/bin/sh\nexec "{python}" -B "{fixture / "agent.py"}" {name} "$@"\n')
        command.chmod(0o700)
    (fixture / "agent.py").write_text(AGENT)
    node = "/opt/homebrew/bin"
    env = dict(os.environ, PATH=os.pathsep.join([str(fixture), node, os.environ["PATH"]]), FLEXUS_ENSAIO=str(fixture))
    report.append(f"Node: {run(['node', '-v'], work, env)[2].strip()} · Python: {sys.version.split()[0]} · "
                  f"Git: {git(work, '--version').split()[-1]}")

    # Flexus: clone e runtime ativo.
    git(work, "clone", "--quiet", "--no-hardlinks", str(FLEXUS), str(flexus))
    identify(flexus)
    version1 = git(flexus, "rev-parse", "HEAD")
    runtime = work / "flexus-runtime"
    cli = [python, "-B", str(runtime / "scripts/flexus-worktree.py")]
    code, seconds, output = run([python, "-B", str(flexus / "scripts/flexus-worktree.py"), "init", version1], work, env)
    report.append(f"- `init {version1[:7]}`: código {code}, {seconds} s.")
    assert code == 0, output

    # Meeting Copilot em 0843302, sem tocar o checkout real.
    git(work, "clone", "--quiet", "--no-hardlinks", str(source), str(consumer))
    identify(consumer)
    git(consumer, "checkout", "-q", "-b", "ensaio", BASE)
    shutil.copytree(source / "node_modules", consumer / "node_modules", symlinks=True)
    proposal = (FLEXUS / "docs/PILOT.md").read_text(encoding="utf-8")
    yaml_full, catalog = blocks(proposal, "## Configuração proposta")
    yaml_clone = yaml_full.replace("0" * 40, version1).replace("[typescript, react, electron, swift]",
                                                                f"[{', '.join(PROFILES)}]")
    assert yaml_clone != yaml_full.replace("0" * 40, version1)
    (consumer / "flexus.yaml").write_text(yaml_clone, encoding="utf-8")
    (consumer / "quality-gates").mkdir()
    (consumer / "quality-gates/project.json").write_text(catalog, encoding="utf-8")
    with (consumer / ".prettierignore").open("a", encoding="utf-8") as ignore:
        ignore.write("docs/handoffs/\n")
    backlog = (consumer / "docs/TASKS.md").read_text(encoding="utf-8").splitlines()
    last = max(index for index, line in enumerate(backlog) if line.startswith("| T"))
    rows = [f"| {task} | TODO | — | Ensaio do Flexus ({label}) | critério simulado evidence |" for task, label in SIMULATED.items()]
    backlog[last + 1:last + 1] = rows
    text = "\n".join(backlog) + "\n"
    text = re.sub(r"(\| T038 \| BLOCKED \|[^\n]*?)(\s\|\s*)$", r"\1 [AGUARDA_HUMANO] ensaio: decisão da pessoa sobre T038 \2",
                  text, count=1, flags=re.M)
    assert "[AGUARDA_HUMANO] ensaio" in text
    (consumer / "docs/TASKS.md").write_text(text, encoding="utf-8")
    prettier = ["npx", "--no-install", "prettier", "--write", "flexus.yaml", "quality-gates/project.json"]
    code, _, output = run(prettier, consumer, env)
    assert code == 0, output
    git(consumer, "add", ".")
    git(consumer, "commit", "-qm", "chore: configurar o Flexus no ensaio")
    base = git(consumer, "rev-parse", "HEAD")
    report.append(f"- Consumidor: `{BASE}` + configuração do ensaio em `{base[:7]}`, runtime `{version1[:7]}`, profiles sem `swift`.")
    report.append(f"- Mudança em T038: `[AGUARDA_HUMANO] ensaio` na linha, só para permitir a seleção. Tarefas fictícias: "
                  f"{', '.join(SIMULATED)}.")

    # As duas versões da configuração passam em flexus_config e na leitura do catálogo.
    sys.path.insert(0, str(FLEXUS))
    from flexus_config.configuration import resolve_config
    from runner import gates
    probe = work / "probe"
    probe.mkdir()
    (probe / "flexus.yaml").write_text(yaml_full.replace("0" * 40, version1), encoding="utf-8")
    full = resolve_config(probe)["profiles"]
    clone = resolve_config(consumer)["profiles"]
    parsed = gates.read_catalog((consumer / "quality-gates/project.json").read_text(encoding="utf-8"), "ensaio", gates.PROJECT)
    report.append(f"- `flexus_config`: perfis `{', '.join(full)}` na proposta e `{', '.join(clone)}` no clone. "
                  f"Catálogo lido: {len(parsed.gates)} gates.")

    # Gates reais do consumidor no commit inicial, um a um.
    report.append("\n### Gates reais no commit inicial do consumidor\n")
    report.append("| Gate | Comando | Código | Duração |\n| --- | --- | --- | --- |")
    for gate in parsed.gates:
        if "task" in gate.stages and "swift" not in gate.profiles:
            code, seconds, _ = run(list(gate.command), consumer, env)
            report.append(f"| {gate.id} | `{' '.join(gate.command)}` | {code} | {seconds} s |")
            assert code == 0, gate.id
    code, seconds, output = run([python, "-m", "runner.gates", "--project-dir", str(consumer), "--stage", "task",
                                 "--base", base, "--catalog", "quality-gates/project.json"], flexus, env)
    results = [line for line in output.splitlines() if GATE_LINE.match(line)]
    report.append(f"\nRunner de gates, etapa task, base `{base[:7]}`: código {code}, {seconds} s. "
                  f"Status: {', '.join(f'{GATE_LINE.match(line)[2]}={GATE_LINE.match(line)[1]}' for line in results)}.")
    assert code == 0, output

    def cycle(task, *extra, dry=False):
        command = [*cli, "run", "--project-dir", str(consumer), "--harness", "codex", "--tasks", task, *extra]
        return run(command + (["--dry-run"] if dry else []), work, env)

    def summary(label, code, seconds, output):
        # The last block is the gate round that ended the delivery: the approved commit or the one that stopped the cycle.
        block = output.split("Resultados da etapa")[-1]
        statuses = [GATE_LINE.match(line) for line in block.splitlines() if GATE_LINE.match(line)]
        shown = ", ".join(f"{match[2]}={match[1]}" for match in statuses)
        tail = [line for line in output.splitlines() if line.startswith("ERRO") or re.match(r"T9\d\d: DONE", line)]
        report.append(f"- {label}: código {code}, {seconds} s. Última rodada de gates: {shown or 'nenhuma'}. "
                      f"{tail[-1] if tail else ''}")

    report.append("\n### Ciclo no consumidor\n")
    summary("`run T900` com agente simulado", *cycle("T900"))
    after_first = git(consumer, "rev-parse", "HEAD")
    report.append(f"- Commits de T900: {git(consumer, 'log', '--format=%h %s', f'{base}..{after_first}').count(chr(10)) + 1}, "
                  f"árvore {'limpa' if not git(consumer, 'status', '--porcelain') else 'SUJA'}, T900 `{'DONE' if '| T900 | DONE |' in (consumer / 'docs/TASKS.md').read_text() else 'não concluída'}`.")

    # Promoção de outra versão: o consumidor fixado na anterior é recusado.
    (flexus / "docs").mkdir(exist_ok=True)
    (flexus / "docs/ensaio-promocao.md").write_text("Segunda versão do ensaio.\n", encoding="utf-8")
    git(flexus, "add", ".")
    git(flexus, "commit", "-qm", "docs: segunda versão do ensaio")
    version2 = git(flexus, "rev-parse", "HEAD")
    code, seconds, output = run([*cli, "promote", version2], work, env)
    report.append(f"- `promote {version2[:7]}`: código {code}, {seconds} s.")
    assert code == 0, output
    before_refusal = len((fixture / "prompts.jsonl").read_text().splitlines())
    refused = {}
    for label, dry in (("dry-run", True), ("execução", False)):
        code, seconds, output = cycle("T901", dry=dry)
        refused[label] = (code, "declara o runtime" in output and version1 in output and version2 in output)
    report.append(f"- Consumidor fixado em `{version1[:7]}` com o runtime em `{version2[:7]}`: "
                  f"dry-run código {refused['dry-run'][0]}, execução código {refused['execução'][0]}, "
                  f"mensagem com os dois commits: {all(flag for _, flag in refused.values())}.")
    after_refusal = len((fixture / "prompts.jsonl").read_text().splitlines())

    # Rollback e nova execução.
    code, seconds, output = run([*cli, "rollback", version1], work, env)
    report.append(f"- `rollback {version1[:7]}`: código {code}, {seconds} s.")
    assert code == 0, output
    legacy = run([python, "scripts/run-codex-tasks.py", "--dry-run", "--tasks", "T901"], consumer, env)
    first_line = next((line for line in legacy[2].splitlines() if line.strip()), "")
    report.append(f"- Entrada da fase A no consumidor, `--dry-run --tasks T901`: código {legacy[0]}, `{first_line}`.")
    summary("`run T901` após o rollback", *cycle("T901"))
    report.append(f"- Sessões abertas antes das recusas: {before_refusal}. Depois delas: {after_refusal}.")

    # Falha introduzida.
    (fixture / "fail-test").touch()
    summary("`run T902` com teste Vitest quebrado pelo developer", *cycle("T902"))
    state = re.search(r"\| T902 \| (\w+) \|", (consumer / "docs/TASKS.md").read_text())[1]
    report.append(f"- T902 após a parada: `{state}`, árvore {'limpa' if not git(consumer, 'status', '--porcelain') else 'SUJA'}.")

    # Métricas simuladas do lado Flexus.
    report.append("\n### Registro simulado do lado Flexus\n")
    report.append("| Tarefa | Papel | Harness | Modelo | Esforço | Duração (s) | Tokens de entrada | Resultado |\n"
                  "| --- | --- | --- | --- | --- | --- | --- | --- |")
    for file in sorted((consumer / ".git/flexus-runs").glob("*.jsonl")):
        for line in file.read_text().splitlines():
            record = json.loads(line)
            report.append(f"| {record['task']} | {record['role']} | {record['harness']} | {record['model']} | "
                          f"{record.get('effort')} | {record['duration_seconds']:.2f} | {record.get('input_tokens')} | "
                          f"{record['result']} |")
    report.append(f"\nEstado final do clone do consumidor: `{git(consumer, 'rev-parse', '--short', 'HEAD')}`.")
    return report


if __name__ == "__main__":
    raise SystemExit(main())
