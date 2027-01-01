"""What a prompt tells a role: facts that the Runner checked, claims of earlier roles and the original requirement."""
from __future__ import annotations

from dataclasses import dataclass
import difflib
from pathlib import Path
from typing import Any, Sequence

from runner.context.prompt import CLAIMS, FACTS, REQUIREMENT, linked_sections, listed, quoted, section, task_row
from runner.cycle.reading import git
from runner.delivery import refusals
from runner.delivery.roles import (BACKLOG, DEVELOPER, HANDOFFS, PLANNER, REVIEWER, REVIEWERS, SECOND_REVIEWER,
                                   TRACKING, altered_tests, changes)
from runner.gates import code_limits, file_sizes

# Neither review learns about the other one.
OTHER_REVIEW = {REVIEWER: SECOND_REVIEWER, SECOND_REVIEWER: REVIEWER}


@dataclass(frozen=True)
class Known:
    """What the delivery knows of the task when it builds a prompt."""
    root: Path
    task_id: str
    base: str
    # The commit that the change is measured against: the last source merged, or the initial commit.
    measured: str
    stages: Sequence[dict]
    red: str
    exception: str | None
    integrations: Sequence[dict]
    refused: Sequence[dict]
    # The Delivery, for the events of the run and the changes that no test notices.
    delivery: Any
    # Files of the accepted plan, or None without one.
    planned: set[str] | None

    def _visible(self, role: str) -> list[dict]:
        """The accepted stages that a role is told about."""
        return [stage for stage in self.stages if stage["role"] != OTHER_REVIEW.get(role)]

    def facts(self, role: str, head: str, extra: Sequence[str]) -> list[str]:
        """What the Runner checked in Git and in its own gates, before the session opens. No output or free text."""
        return [f"## {FACTS}", f"Commit inicial da tarefa: {self.base}", f"Commit atual: {head}",
                *self._accepted(role), self._difference(head), self.red,
                *(f"Integração recusada: {item['review']} · origem {item['source']} · atualização {item['commit']} · "
                  f"conflitos: {listed(item['conflicts'])}" for item in self.integrations),
                *self._gates(), *self._tests(), *(self._reviewed(role) if role in REVIEWERS else []),
                *self._sizes(role, head), *extra]

    def _sizes(self, role: str, head: str) -> list[str]:
        """The planner is told about the files that the requirement cites, and a review about those of the task."""
        if role == PLANNER:
            return file_sizes.lines(self.root, lambda: file_sizes.cited(
                self.root, "\n".join(requirement(self.root, self.task_id, self.base))))
        if role not in REVIEWERS:
            return []
        return file_sizes.lines(self.root, lambda: {*(self.planned or ()),
                                                    *changes(self.root, self.measured, head)})

    def _accepted(self, role: str) -> list[str]:
        lines = []
        for stage in self._visible(role):
            changed = changes(self.root, stage["base"], stage["commit"])
            lines.append(f"Etapa aceita: {stage['role']} · {stage['handoff']} · {stage['base']}..{stage['commit']} · "
                         + (", ".join(f"{status} {path}" for path, status in sorted(changed.items())) or "nenhum"))
        return lines

    def _difference(self, head: str) -> str:
        added = removed = files = 0
        for row in git(self.root, "diff", "--numstat", "--no-renames", self.measured, head).splitlines():
            plus, minus, _ = row.split("\t", 2)
            files += 1
            added += int(plus) if plus.isdigit() else 0
            removed += int(minus) if minus.isdigit() else 0
        since = f"da tarefa sobre a origem {self.measured}" if self.measured != self.base else "desde o commit inicial"
        return f"Diferença {since}: {files} arquivo(s) · +{added} · -{removed}"

    def _gates(self) -> list[str]:
        ran = [event for event in self.delivery.records.events if event["event"] == "gate" and event.get("task") == self.task_id]
        return [f"Gate executado: {event['commit']} · {event['gate']} · {event['status']} · "
                f"{event['duration_seconds'] or 0:.1f}s" for event in ran] or [
            "Gates da etapa task executados pelo Runner: nenhum nesta execução; a confirmação do RED fica na linha RED"]

    def _tests(self) -> list[str]:
        history = altered_tests(self.root, self.stages)
        return [f"Testes existentes alterados: {listed(history)}",
                *(f"Mudança em teste existente: {path} · {stage['role']} · "
                  f"{'remoção' if stage['removed'] else 'alteração'} · {stage['base']}..{stage['commit']} · "
                  f"{stage['handoff']}" for path, stages in sorted(history.items()) for stage in stages)]

    def _reviewed(self, role: str) -> list[str]:
        """What only a review is told: the resolved refusals and the changes that no test notices."""
        developed = [stage["commit"] for stage in self.stages if stage["role"] == DEVELOPER]
        return [*(refusals.line(item) for item in self.refused if item["role"] != OTHER_REVIEW[role]),
                *(line for commit in developed[-1:] for line in self.delivery.unnoticed(self.measured, commit))]

    def claims(self, role: str, extra: Sequence[str]) -> list[str]:
        """Conclusions of earlier roles, each with the handoff it comes from."""
        return [f"## {CLAIMS}",
                f"Handoffs anteriores: {', '.join(stage['handoff'] for stage in self._visible(role)) or 'nenhum'}",
                *([self.exception] if self.exception else []), *extra,
                *(code_limits.claims(self.root, self.measured, git(self.root, "rev-parse", "HEAD"))
                  if role in REVIEWERS else [])]


def requirement(root: Path, task_id: str, base: str) -> list[str]:
    """The backlog row and its linked sections at the initial commit, and their difference up to HEAD."""
    def show(revision: str, path: str) -> str | None:
        try:
            return git(root, "show", f"{revision}:{path}")
        except Exception:
            return None

    def row(text: str | None) -> str | None:
        return task_row(text, task_id)

    def stateless(line: str | None) -> str | None:
        return None if line is None else "|".join(cell for index, cell in enumerate(line.split("|")) if index != 2)

    lines = [f"## {REQUIREMENT}", f"Commit do requisito: {base}"]
    original, current = row(show(base, BACKLOG)), row(show("HEAD", BACKLOG))
    if original is None:
        return [*lines, f"Linha da tarefa em {BACKLOG} no commit inicial: inexistente"]
    lines += [f"Linha da tarefa em {BACKLOG}:", *quoted([original])]
    diffs = []
    if stateless(original) != stateless(current):
        diffs += difflib.unified_diff([original], [current] if current else [], BACKLOG, BACKLOG, lineterm="")
    for path, anchor in linked_sections(original):
        before = section(show(base, path), anchor)
        if before is None:
            lines.append(f"Seção {path}#{anchor} no commit inicial: inexistente")
            continue
        lines += [f"Seção {path}#{anchor}:", *quoted(before)]
        after = section(show("HEAD", path), anchor)
        if before != after:
            diffs += difflib.unified_diff(before, after or [], path, path, lineterm="")
    lines.append(f"Requisito alterado desde o commit inicial: {'sim' if diffs else 'não'}")
    return [*lines, *diffs]


def unplanned(root: Path, stages: Sequence[dict], planned: set[str] | None, deviations: set[str]) -> str:
    """Files that the accepted developer stages changed outside the plan without a declared deviation."""
    if planned is None:
        return "não verificado"
    changed = {path for stage in stages if stage["role"] == DEVELOPER
               for path in changes(root, stage["base"], stage["commit"])}
    return listed(path for path in changed - planned - deviations
                  if path not in TRACKING and not path.startswith(f"{HANDOFFS}/"))
