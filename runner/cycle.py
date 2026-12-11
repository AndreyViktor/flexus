"""Run backlog tasks with one fresh session of the resolved agent per task.

Selection and Git checks come from the phase A script, which stays frozen for the pilot.
"""
from __future__ import annotations

from pathlib import Path
import shutil
from typing import Callable

from providers import Agent, HarnessError
from providers.contract import Metrics
from runner.backlog import BASELINE, Task, check_records, effective, parse_tasks, validate_acceptance

eligible_task = BASELINE["eligible_task"]
check_pending_tasks = BASELINE["check_pending_tasks"]
validate_selection = BASELINE["validate_selection"]
validate_split = BASELINE["validate_split"]
git = BASELINE["git"]


def report(kind: str, text: str) -> None:
    prefix = {"started": "Sessão ", "warning": "Aviso: "}.get(kind, "")
    print(f"{prefix}{text}", flush=True)


def describe(metrics: Metrics) -> str:
    parts = [f"{metrics.duration_seconds:.1f}s"]
    for label, value in (("tokens de entrada", metrics.input_tokens), ("em cache", metrics.cached_input_tokens),
                         ("de saída", metrics.output_tokens), ("recusas", metrics.denials)):
        if value is not None:
            parts.append(f"{label} {value}")
    if metrics.cost_usd is not None:
        parts.append(f"custo estimado US$ {metrics.cost_usd:.4f}")
    return " · ".join(parts)


def verify_delivery(root: Path, task_id: str, before: str, after: str) -> None:
    if before == after:
        raise RuntimeError(f"{task_id} marcada DONE sem commit. Parado.")
    messages = git(root, "log", "--format=%s", f"{before}..{after}").splitlines()
    if not any(task_id in message for message in messages):
        raise RuntimeError(f"{task_id} não aparece no título de commit. Parado.")


def run(root: Path, maximum: int, dry_run: bool, selected: list[str] | None, *, agent: Agent | None,
        make_prompt: Callable, check_clean_git: Callable[[Path], None]) -> int:
    task_file = root / "docs/TASKS.md"
    if not task_file.is_file():
        raise RuntimeError(f"docs/TASKS.md não encontrado em {root}")

    def backlog() -> list[Task]:
        tasks = parse_tasks(task_file.read_text(encoding="utf-8"))
        check_records(tasks, task_file.parent)
        check_pending_tasks(tasks)
        return tasks

    if dry_run:
        tasks = effective(backlog())
        if selected is not None:
            validate_selection(tasks, selected)
            print(f"Sequência selecionada: {', '.join(selected[:maximum])}")
            return 0
        task = eligible_task(tasks)
        print(f"Próxima tarefa elegível: {task.id}" if task else "Nenhuma tarefa elegível.")
        return 0
    if agent is None:
        raise HarnessError("A execução exige um agente resolvido.")
    if not shutil.which("git"):
        raise RuntimeError("Git não encontrado no PATH.")
    agent.harness.check()

    tasks = backlog()
    existing_wait = [task.id for task in tasks if task.awaits_person]
    if existing_wait:
        print(f"Aguardando intervenção humana: {', '.join(existing_wait)}.", flush=True)
    if selected is not None:
        validate_selection(effective(tasks), selected)
    queue = list(selected or ())
    waiting: list[str] = []
    skipped: list[str] = []
    index = 0
    while index < maximum:
        check_clean_git(root)
        tasks = backlog()
        ready = effective(tasks)
        if selected is None:
            task = eligible_task(ready)
            if task is None:
                break
        else:
            if not queue:
                break
            task_id = queue.pop(0)
            by_id = {item.id: item for item in ready}
            task = by_id.get(task_id)
            if task is None or task.state != "TODO":
                raise RuntimeError(f"{task_id}: estado alterado inesperadamente durante o ciclo.")
            missing = [dep for dep in task.dependencies if dep not in by_id or by_id[dep].state != "DONE"]
            if missing:
                skipped.append(f"{task.id} (depende de {', '.join(missing)})")
                print(f"{task.id}: aguardando dependências {', '.join(missing)}.", flush=True)
                continue
        index += 1
        print(f"\n[{index}/{maximum}] Nova sessão {agent.harness.label} para {task.id} · {agent.model}", flush=True)
        before = git(root, "rev-parse", "HEAD")
        try:
            session = agent.harness.launch(make_prompt(task), root, agent.model, report)
        except HarnessError as exc:
            raise HarnessError(f"{exc} {task.id} interrompida; confira o estado Git.") from exc
        print(f"{task.id}: sessão {session.id} · {describe(session.metrics)}", flush=True)
        updated = backlog()
        current = next((item for item in updated if item.id == task.id), None)
        if current is None or current.state not in {"DONE", "BLOCKED"}:
            state = current.state if current else None
            raise RuntimeError(f"{task.id} terminou como {state!r}; corrigir ou tratar bloqueio. Parado.")
        after = git(root, "rev-parse", "HEAD")
        verify_delivery(root, task.id, before, after)
        check_clean_git(root)
        validate_acceptance(tasks, updated)
        if current.state == "BLOCKED":
            waiting.append(task.id)
            print(f"{task.id}: aguardando intervenção humana; commit {after[:8]} verificado.", flush=True)
            continue
        validate_split(tasks, updated, task.id)
        if current.continuation:
            waiting.append(f"{task.id} → {current.continuation}")
        if current.awaits_person:
            waiting.append(f"{task.id} (aceite manual)")
        print(f"{task.id}: DONE, commit local {after[:8]} verificado. Contexto encerrado.", flush=True)
    if waiting or skipped:
        print(f"Pendências: aguardam ação humana: {', '.join(waiting) or 'nenhuma'}; "
              f"dependências: {', '.join(skipped) or 'nenhuma'}.")
        return 2
    print("Ciclo concluído. Revise os commits antes de continuar.")
    return 0
