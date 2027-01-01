"""What a dry run shows of a cycle, without opening a session or writing anything."""
from __future__ import annotations

from pathlib import Path

from runner import parallel
from runner.cycle.backlog import BASELINE, Task, effective
from runner.cycle.cycle_backlog import opening_backlog
from runner.cycle.cycle_continuation import Resumed
from runner.cycle.cycle_profiles import CycleProfiles
from runner.machine.state import Execution

eligible_task = BASELINE["eligible_task"]
validate_selection = BASELINE["validate_selection"]


def preview(root: Path, maximum: int, selected: list[str] | None, limit: int | None, resumed: Resumed | None,
            execution: Execution, profiles: CycleProfiles) -> None:
    if resumed:
        _preview_resumption(resumed, maximum)
    else:
        _preview_cycle(root, maximum, selected, limit, execution, profiles)


def _preview_resumption(resumed: Resumed, maximum: int) -> None:
    task, cycle, queue = resumed.task, resumed.cycle, resumed.cycle["queue"]
    if resumed.concluded:
        print(f"{task.id}: encerrada antes da interrupção. A retomada segue a fila "
              f"({'pela ordem do backlog' if queue is None else ', '.join(queue) or 'vazia'}), com "
              f"{cycle['started']} de {maximum} tarefa(s) do limite já abertas.")
    elif resumed.approved:
        print(f"{task.id}: aprovada em {resumed.approved[:8]}, com a integração pendente. Nenhuma sessão nova.")
    else:
        print("\n".join(resumed.lines))


def _preview_cycle(root: Path, maximum: int, selected: list[str] | None, limit: int | None, execution: Execution,
                   profiles: CycleProfiles) -> None:
    """Limit is the number of tasks of run --parallel, which shows groups instead of one sequence."""
    known = opening_backlog(root, execution)
    tasks = effective(known)
    if selected is not None:
        validate_selection(tasks, selected)
        execution.require_free(selected[:maximum])
    if limit:
        print("\n".join(parallel.describe(known, selected, maximum, limit, profiles.workflows)))
    elif selected is not None:
        print(f"Sequência selecionada: {', '.join(selected[:maximum])}")
        by_id = {task.id: task for task in tasks}
        for task_id in selected[:maximum]:
            print("\n".join(profiles.described(by_id[task_id])))
    else:
        _preview_next(eligible_task(tasks), execution, profiles)


def _preview_next(task: Task | None, execution: Execution, profiles: CycleProfiles) -> None:
    execution.require_free([task.id] if task else [])
    print(f"Próxima tarefa elegível: {task.id}" if task else "Nenhuma tarefa elegível.")
    if task:
        print("\n".join(profiles.described(task)))
