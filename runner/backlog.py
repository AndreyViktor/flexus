"""Backlog contract with separate technical and manual acceptance axes.

Rows without the new notation keep the meaning of the phase A parser. That parser does not match a row whose state
cell carries an acceptance, so it never releases the dependents of that row.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import re
import runpy

from flexus_config.workflows import NAMES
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
# Profile declared by a person: any [FLUXO...] is a marker, and only the names of the profiles are valid.
PROFILE = re.compile(r"\[FLUXO([^\]\n|]*)\]")
# A person forbids two tasks from running together: any [SEPARAR...] is a marker.
SEPARATE = re.compile(r"\[SEPARAR([^\]\n|]*)\]")
# The reason of a marker: its text up to the first period, the next marker or the end of the cell.
REASON = re.compile(r"\s*([^|]*?)\s*(?:\.|\s\[|\||$)")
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
    profile: str | None = None
    profile_reason: str | None = None
    trivial_reason: str | None = None
    # Each task that must not run with this one, with the reason.
    separations: tuple[tuple[str, str], ...] = ()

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
    profile, profile_reason = parse_profile(task_id, text, bool(trivial))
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
                tuple(dict.fromkeys(found for found in CORRECTS.findall(text) if found != task_id)),
                profile, profile_reason, reason_after(text, trivial.start() + len("[TRIVIAL]")) if trivial else None,
                parse_separations(task_id, text))


def parse_separations(task_id: str, text: str) -> tuple[tuple[str, str], ...]:
    """The tasks named by [SEPARAR:Txxx] motivo, refusing a malformed, repeated or self marker."""
    found: dict[str, str] = {}
    for marker in SEPARATE.finditer(text):
        name = marker.group(1)[1:] if marker.group(1).startswith(":") else ""
        if not re.fullmatch(r"T\d{3}", name):
            raise RuntimeError(f"{task_id}: marcador [SEPARAR] inválido; use [SEPARAR:Txxx] motivo.")
        if name == task_id or name in found:
            raise RuntimeError(f"{task_id}: [SEPARAR:{name}] repete a tarefa ou aponta para ela mesma.")
        reason = reason_after(text, marker.end())
        if not reason:
            raise RuntimeError(f"{task_id}: [SEPARAR:{name}] exige o motivo.")
        found[name] = reason
    return tuple(found.items())


def reason_after(text: str, position: int) -> str | None:
    return REASON.match(text, position).group(1) or None


def parse_profile(task_id: str, text: str, trivial: bool) -> tuple[str | None, str | None]:
    """The profile declared by [FLUXO:<perfil>] motivo and its reason, refusing a malformed or combined marker."""
    found = list(PROFILE.finditer(text))
    if not found:
        return None, None
    if len(found) > 1:
        raise RuntimeError(f"{task_id}: [FLUXO] aparece mais de uma vez na linha.")
    marker = found[0]
    name = marker.group(1)[1:] if marker.group(1).startswith(":") else None
    if name not in NAMES:
        raise RuntimeError(f"{task_id}: marcador [FLUXO] inválido; use [FLUXO:{'|'.join(NAMES)}] motivo.")
    if trivial:
        raise RuntimeError(f"{task_id}: [FLUXO] não pode ser combinado com [TRIVIAL].")
    reason = reason_after(text, marker.end())
    if not reason:
        raise RuntimeError(f"{task_id}: [FLUXO:{name}] exige o motivo.")
    return name, reason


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
        for other, _ in task.separations:
            if other not in by_id:
                raise RuntimeError(f"{task.id}: [SEPARAR:{other}] aponta para uma tarefa que não existe.")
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


def validate_profiles(before: list[Task], after: list[Task]) -> None:
    """Refuse sessions that include, remove or change the declared profile of any task."""
    old = {task.id: task.profile for task in before}
    new = {task.id: task.profile for task in after}
    changed = sorted(task_id for task_id in old.keys() | new.keys() if old.get(task_id) != new.get(task_id))
    if changed:
        raise BacklogViolation(f"{', '.join(changed)}: a sessão alterou o marcador [FLUXO]; somente uma pessoa pode "
                               "fazê-lo.")


def validate_separations(before: list[Task], after: list[Task]) -> None:
    """Refuse sessions that include, remove or change a separation of any task."""
    old = {task.id: task.separations for task in before}
    new = {task.id: task.separations for task in after}
    changed = sorted(task_id for task_id in old.keys() | new.keys() if old.get(task_id, ()) != new.get(task_id, ()))
    if changed:
        raise BacklogViolation(f"{', '.join(changed)}: a sessão alterou o marcador [SEPARAR]; somente uma pessoa pode "
                               "fazê-lo.")


def validate_trivial(before: list[Task], after: list[Task]) -> None:
    """Refuse sessions that choose the simplified flow for a later task."""
    marked = {task.id for task in after if task.trivial} - {task.id for task in before if task.trivial}
    if marked:
        raise BacklogViolation(f"{', '.join(sorted(marked))}: a sessão marcou [TRIVIAL]; somente uma pessoa pode fazê-lo.")
