"""Resumption of a cycle: the project and the commits of its record, and the checkout prepared before the session."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from flexus_config.configuration import resolve_config
from providers import resolve_agents
from runner.cycle import attempts
from runner.cycle.checkouts import git, tracked
from runner.cycle.refs import update_commits
from runner.delivery.resumption import config_commit
from runner.machine.state import Execution


@dataclass(frozen=True)
class Stop:
    """The recorded execution, HEAD when it was checked and the commit whose configuration the cycle reads."""
    document: dict
    head: str
    configured: str


def resumed_target(target, revision: str, document: dict):
    """Check that the record belongs here. A consumer keeps the gates and local rules of the initial commit of the cycle.

    The Runner compares that commit with its own ref before any gate or session.
    """
    recorded = document["cycle"]
    branch = git(target.root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch == "HEAD":
        raise RuntimeError(f"Retomada recusada: valide o HEAD de uma branch em {target.root}.")
    for name, then, current in (
            ("projeto", recorded["project"], str(target.root)),
            ("branch", recorded["branch"], branch),
            ("runtime", recorded["runtime"], revision)):
        if then != current:
            raise RuntimeError(f"Retomada recusada: o ciclo registrado usa {name} {then}, e o atual é {current}.")
    return replace(target, base=recorded["base"]) if target.consumer else target


def configuration_revision(root: Path, document: dict, refs: str | None, head: str) -> str:
    """Commit whose configuration a resumed cycle reads: without what an integration brought from the source branch.

    That is HEAD, or the parent of the first update and, after it, the last commit that only changes the agents.
    """
    task = document["task"]
    updates = update_commits(root, task["id"], refs)
    chain = git(root, "rev-list", "--first-parent", "--reverse", f"{task['base']}..{head}").split()
    first = next((index for index, commit in enumerate(chain) if commit in updates), None)
    if first is None:
        return head
    configured = [commit for commit in chain[first:] if config_commit(root, task["id"], commit)]
    return configured[-1] if configured else git(root, "rev-parse", f"{chain[first]}^1")


def recorded_stop(target, document: dict, refs: str | None, isolated: bool) -> Stop:
    head = git(target.root, "rev-parse", "HEAD")
    return Stop(document, head, configuration_revision(target.root, document, refs, head) if isolated else head)


@dataclass(frozen=True)
class Preparation:
    """Check the record again and preserve the partial work, right before the pending role continues.

    Agents are those that the cycle resolved, with the harness and the profile that gave them.
    """
    target: object
    revision: str
    stop: Stop
    execution: Execution
    harness: str | None
    profile: str | None
    agents: dict
    confirmed: bool
    dry_run: bool

    def __call__(self, role: str | None) -> None:
        root, head, document = self.target.root, self.stop.head, self.stop.document
        resumed_target(self.target, self.revision, document)
        if git(root, "rev-parse", "HEAD") != head:
            raise RuntimeError("Retomada recusada: HEAD mudou depois da conferência do ciclo.")
        attempts.preserve(root, head, document, self.execution, role=role, confirmed=self.confirmed,
                          dry_run=self.dry_run)
        if not self.dry_run and resolve_agents(self._restored(), self.harness, self.profile) != self.agents:
            raise RuntimeError("Retomada recusada: os agentes mudaram durante a preparação do checkout.")

    def _restored(self) -> dict:
        root, configured = self.target.root, self.stop.configured
        if configured == self.stop.head:
            return resolve_config(root)
        # After an integration, the files of the worktree also hold what the source branch brought.
        return resolve_config(root, committed_config=tracked(root, configured, "flexus.yaml") or "{}",
                              profile_override=[])
