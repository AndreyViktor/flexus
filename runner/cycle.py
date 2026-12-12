"""Select backlog tasks, hand each one to its delivery and verify the result.

Selection and Git checks come from the phase A script, which stays frozen for the pilot.
"""
from __future__ import annotations

from pathlib import Path
import shutil
from typing import Callable, Protocol

from providers import HarnessError
from providers.contract import CONFIGURATION
from runner.backlog import (BASELINE, Task, check_records, effective, parse_tasks, validate_acceptance,
                            validate_trivial)
from runner.delivery import DEVELOPER, MAX_CORRECTIONS, PLANNER, DeliveryError
from runner.state import DONE, HUMAN_WAIT, Execution

eligible_task = BASELINE["eligible_task"]
check_pending_tasks = BASELINE["check_pending_tasks"]
validate_selection = BASELINE["validate_selection"]
validate_split = BASELINE["validate_split"]
git = BASELINE["git"]


class Executor(Protocol):
    def check(self) -> None:
        """Refuse an unavailable harness before any session."""

    def __call__(self, task: Task) -> None:
        """Work on the task and leave its state committed."""


def verify_delivery(root: Path, task_id: str, before: str, after: str) -> None:
    if before == after:
        raise DeliveryError(f"{task_id} marcada DONE sem commit. Parado.")
    messages = git(root, "log", "--format=%s", f"{before}..{after}").splitlines()
    if not any(task_id in message for message in messages):
        raise DeliveryError(f"{task_id} não aparece no título de commit. Parado.")


def run(root: Path, maximum: int, dry_run: bool, selected: list[str] | None, *,
        delivery: Executor | None, check_clean_git: Callable[[Path], None],
        execution: Execution | None = None) -> int:
    """check_clean_git also applies the gates to a HEAD that has not passed them yet."""
    execution = execution or Execution()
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
    if delivery is None:
        raise HarnessError("A execução exige agentes resolvidos.", CONFIGURATION)
    if not shutil.which("git"):
        raise RuntimeError("Git não encontrado no PATH.")
    delivery.check()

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
                execution.advance(queue)
                continue
        index += 1
        print(f"\n[{index}/{maximum}] {task.id}", flush=True)
        before = git(root, "rev-parse", "HEAD")
        execution.begin(task.id, before, DEVELOPER if task.trivial else PLANNER, selection=selected,
                        queue=None if selected is None else list(queue),
                        limit=maximum, started=index, corrections=MAX_CORRECTIONS)
        delivery(task)
        updated = backlog()
        current = next((item for item in updated if item.id == task.id), None)
        if current is None or current.state not in {"DONE", "BLOCKED"}:
            state = current.state if current else None
            raise DeliveryError(f"{task.id} terminou como {state!r}; corrigir ou tratar bloqueio. Parado.")
        after = git(root, "rev-parse", "HEAD")
        verify_delivery(root, task.id, before, after)
        check_clean_git(root)
        validate_acceptance(tasks, updated)
        validate_trivial(tasks, updated)
        if current.state == "BLOCKED":
            execution.conclude(HUMAN_WAIT, after)
            waiting.append(task.id)
            print(f"{task.id}: aguardando intervenção humana; commit {after[:8]} verificado.", flush=True)
            continue
        validate_split(tasks, updated, task.id)
        execution.conclude(DONE, after)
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
