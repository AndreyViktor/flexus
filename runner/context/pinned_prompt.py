"""Prompt of a role: the header, the pinned instructions and, when the cycle asked for it, the package of context."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shlex
import sys

from runner.context import context
from runner.cycle.checkouts import git
from runner.machine.state import Execution


@dataclass(frozen=True)
class Instructions:
    """The instructions of a cycle, already read. Texts has each one by path, without the optional ones that lack."""
    texts: dict[str, str]
    # Paths of every role, in order. The one of the role enters after the first.
    common: tuple[str, ...]
    roles: dict[str, str]
    # Paths that a consumer brings from its own project. Flexus has none.
    local: tuple[str, ...] = ()

    def of(self, role: str) -> list[str]:
        return [path for path in (self.common[0], self.roles[role], *self.common[1:]) if path in self.texts]


@dataclass(frozen=True)
class PinnedPrompt:
    """Entry is the script of the commands. Document is the recorded execution that a resumption continues."""
    worktrees: object
    revision: str
    target: object
    entry: Path
    required: str
    instructions: Instructions
    execution: Execution
    document: dict | None = None

    def __call__(self, task, role: str, details: list[str]) -> str:
        self.worktrees.require_active(self.revision)
        header = "\n".join((*self._header(task, role), *details))
        texts = [self.instructions.texts[path] for path in self.instructions.of(role)]
        recorded = self.execution.document or self.document or {}
        if not (recorded.get("cycle") or {}).get("context_builder"):
            return "\n\n".join((header, *texts))
        return "\n\n".join((header, *texts, self._package(task, role, recorded)))

    def _header(self, task, role: str) -> tuple[str, ...]:
        root, base = self.target.root, self.target.base
        check = shlex.join([sys.executable, "-I", "-B", str(self.entry), "_check", str(root),
                            git(root, "rev-parse", "HEAD")])
        sources = ((f"Regras locais: {', '.join(self.instructions.local)} do projeto em {base}",
                    f"Demais instruções: Flexus em {self.revision}") if self.target.consumer else ())
        return (f"Tarefa: {task.id}", f"Papel: {role}", f"Desenvolvimento: {root}",
                f"Runtime: {self.revision}", f"Gates obrigatórios do runtime: {self.required}",
                f"Conferência da entrega: {check}", *sources)

    def _package(self, task, role: str, recorded: dict) -> str:
        root, base, local = self.target.root, self.target.base, self.instructions.local
        rules = [context.Rule(context.PROJECT if path in local else context.RUNTIME, path,
                              base if path in local else self.revision, self.instructions.texts[path])
                 for path in self.instructions.of(role)]
        stages = recorded.get("task") or {}
        # Rebuilt from the current HEAD at every prompt, so a resume never offers the commit of the stop.
        return context.build(root, git(root, "rev-parse", "HEAD"), task.id, role,
                             stages.get("base") or base, stages.get("roles") or [], rules,
                             runtime=self.revision, attempt=stages.get("attempt") or 1,
                             previous_attempts=bool(recorded["cycle"].get("previous_attempts")))
