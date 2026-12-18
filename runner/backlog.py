"""Backlog contract with separate technical and manual acceptance axes.

Rows without the new notation keep the meaning of the phase A parser. That parser does not match a row whose state
cell carries an acceptance, so it never releases the dependents of that row.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import re
import runpy

from providers.contract import SECURITY

BASELINE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/run-codex-tasks.py"))
PENDING = "ACEITE_PENDENTE"
ACCEPTED = "ACEITO"
TECHNICAL = "tecnica"
MANUAL = "aceite"
TASK_ROW = re.compile(
    r"^\|\s*(T\d{3})\s*\|\s*(TODO|IN_PROGRESS|BLOCKED|DONE|DEFERRED)\s*(?:\+([^|\n]*))?\|\s*([^|]*)\|([^\n]*)", re.M)
DEPENDENCY = re.compile(r"(T\d{3})(?::(\w+))?")
TRIVIAL = re.compile(r"\[TRIVIAL\](\s+[^|\s])?")
RECORD = re.compile(r"\[Aceite\]\(([^)#\s]+)(?:#[^)\s]*)?\)")
# Task that this one corrects after it was DONE. Only the report reads it.
CORRECTS = re.compile(r"\[CORRIGE:(T\d{3})\]")


class BacklogViolation(RuntimeError):
    """A session changed what only a person decides in the backlog."""

    cause = SECURITY


@dataclass(frozen=True)
class Task:
    id: str
    state: str
    dependencies: tuple[str, ...]
    human_wait: bool = False
    continuation: str | None = None
    acceptance: str | None = None
    record: str | None = None
    technical: frozenset[str] = frozenset()
    manual: frozenset[str] = frozenset()
    trivial: bool = False
    corrects: tuple[str, ...] = ()

    @property
    def awaits_person(self) -> bool:
        return (self.state == "BLOCKED" and self.human_wait) or (self.state == "DONE" and self.acceptance == PENDING)


def parse_row(match: re.Match) -> Task:
    task_id, state, acceptance, dependencies, text = match.groups()
    human_wait = bool(BASELINE["HUMAN_WAIT"].search(text))
    split = BASELINE["SPLIT"].search(text)
    trivial = TRIVIAL.search(text)
    if trivial and not trivial.group(1):
        raise RuntimeError(f"{task_id}: [TRIVIAL] exige o motivo.")
    record = None
    if acceptance is not None:
        acceptance = acceptance.strip()
        if acceptance not in (PENDING, ACCEPTED):
            raise RuntimeError(f"{task_id}: aceite {acceptance!r} inválido; use {PENDING} ou {ACCEPTED}.")
        if acceptance == PENDING and state == "DONE" and not human_wait:
            raise RuntimeError(f"{task_id}: DONE + {PENDING} exige [AGUARDA_HUMANO] com a ação concreta.")
        if acceptance == ACCEPTED:
            found = RECORD.search(text)
            if state != "DONE":
                raise RuntimeError(f"{task_id}: {ACCEPTED} exige estado DONE.")
            if not found:
                raise RuntimeError(f"{task_id}: {ACCEPTED} exige o link da evidência em [Aceite](caminho).")
            record = found.group(1)
    kinds: dict[str, set] = {TECHNICAL: set(), MANUAL: set(), "": set()}
    entries = DEPENDENCY.findall(dependencies)
    for dependency, kind in entries:
        if kind not in kinds:
            raise RuntimeError(f"{task_id}: dependência {dependency}:{kind} inválida; use :{TECHNICAL} ou :{MANUAL}.")
        kinds[kind].add(dependency)
    return Task(task_id, state, tuple(dependency for dependency, _ in entries), human_wait,
                split.group(1) if split else None, acceptance, record,
                # A repeated dependency keeps its strictest kind.
                frozenset(kinds[TECHNICAL] - kinds[MANUAL] - kinds[""]), frozenset(kinds[MANUAL]), bool(trivial),
                tuple(dict.fromkeys(found for found in CORRECTS.findall(text) if found != task_id)))


def parse_tasks(markdown: str) -> list[Task]:
    tasks = [parse_row(match) for match in TASK_ROW.finditer(markdown)]
    by_id = {task.id: task for task in tasks}
    for task in tasks:
        last = by_id[task.id]
        if last is not task and (last.acceptance or task.acceptance):
            raise RuntimeError(f"{task.id}: ID duplicado em tarefa com aceite manual.")
        for dependency in sorted(task.manual):
            if dependency in by_id and by_id[dependency].acceptance is None:
                raise RuntimeError(f"{task.id}: {dependency} não declara aceite manual; use {dependency} sem tipo.")
    return tasks


def effective(tasks: list[Task]) -> list[Task]:
    """Rename dependencies that still need a person, so the phase A selection rules never see them as DONE."""
    pending = {task.id for task in tasks if task.acceptance == PENDING}
    return [replace(task, dependencies=tuple(
        f"{dependency}:{MANUAL}" if dependency in pending - task.technical else dependency
        for dependency in task.dependencies)) for task in tasks]


def check_records(tasks: list[Task], directory: Path) -> None:
    for task in tasks:
        if task.record and not (directory / task.record).is_file():
            raise RuntimeError(f"{task.id}: evidência de aceite não encontrada: {task.record}.")


def validate_acceptance(before: list[Task], after: list[Task]) -> None:
    """Refuse sessions that record an acceptance or release a dependent from one."""
    old = {task.id: task for task in before}
    new = {task.id: task for task in after}
    for task in before:
        if task.acceptance and task.id not in new:
            raise BacklogViolation(f"{task.id}: a sessão removeu uma tarefa com aceite manual.")
    for task in after:
        prior = old.get(task.id)
        if task.acceptance not in (PENDING, prior.acceptance if prior else None):
            raise BacklogViolation(f"{task.id}: a sessão alterou o aceite manual; somente uma pessoa pode registrá-lo.")
        if prior is None:
            continue
        for dependency in prior.dependencies:
            if dependency in prior.technical:
                continue
            target = new.get(dependency)
            weakened = {dependency, target.continuation if target else None} & task.technical
            removed = dependency not in task.dependencies and target and target.acceptance == PENDING
            if weakened or removed:
                names = ", ".join(sorted(weakened)) or dependency
                raise BacklogViolation(f"{task.id}: a sessão enfraqueceu a dependência {names}; revise o backlog.")


def validate_trivial(before: list[Task], after: list[Task]) -> None:
    """Refuse sessions that choose the simplified flow for a later task."""
    marked = {task.id for task in after if task.trivial} - {task.id for task in before if task.trivial}
    if marked:
        raise BacklogViolation(f"{', '.join(sorted(marked))}: a sessão marcou [TRIVIAL]; somente uma pessoa pode fazê-lo.")
