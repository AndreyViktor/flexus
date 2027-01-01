"""Bring the approved commit of an execution in a worktree into its source branch, one execution at a time.

This module alone updates the branch of the execution with the source branch, runs the gates of the result and moves the
source branch, always by a fast-forward. Each update has a ref of the Runner, which confirms what the state records.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from typing import Callable

from runner import executions
from runner.context.prompt import failed_note
from runner.cycle.backlog import parse_tasks
from runner.cycle.refs import ancestor, integration_ref, ref_at, update_title
from runner.delivery.outcomes import DeliveryError
from runner.gates.gates import GateFailure
from runner.machine import state, tracking
from runner.machine.limits import POLL
from runner.machine.locks import Busy, exclusive
from runner.records import telemetry

# The first version with git merge-tree --write-tree.
GIT_MINIMUM = (2, 38)


@dataclass(frozen=True)
class Rejection:
    """An approval that could not enter the source branch: conflicts, or gates that failed on the update."""

    review: str
    source: str
    commit: str
    conflicts: tuple[str, ...] = ()
    # What the failed gates name. It is not recorded.
    failed: str | None = None

    def recorded(self) -> dict:
        return {"review": self.review, "source": self.source, "commit": self.commit,
                "conflicts": list(self.conflicts)}


def _git(root: Path, *args: str, data: bytes | None = None, env: dict | None = None,
         accepted: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    result = subprocess.run(["git", *args], cwd=root, input=data, capture_output=True, env=env)
    if result.returncode not in accepted:
        message = (result.stderr.strip() or result.stdout.strip()).decode("utf-8", errors="replace")
        raise DeliveryError(f"git {args[0]} falhou: {message}")
    return result


def _output(root: Path, *args: str, **options) -> str:
    return _git(root, *args, **options).stdout.decode("utf-8").strip()


def require_git() -> None:
    """Refuse, before any session, a Git that cannot integrate."""
    found = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    version = re.search(r"(\d+)\.(\d+)", found)
    if not version or (int(version[1]), int(version[2])) < GIT_MINIMUM:
        raise RuntimeError(f"run --worktree exige Git {GIT_MINIMUM[0]}.{GIT_MINIMUM[1]} ou mais novo para integrar a "
                           f"branch. Encontrado: {found.strip() or 'nenhum'}.")


def _move(root: Path, commit: str) -> None:
    """Move the branch of the execution to an update, never over local changes."""
    _git(root, "merge", "--ff-only", "--no-autostash", "--quiet", commit)


def complete(root: Path, document: dict, refs: str | None) -> None:
    """Finish the movement of the branch that an interruption left undone after a recorded rejection."""
    task = document["task"]
    if not task.get("integrations"):
        return
    last = task["integrations"][-1]
    head = _output(root, "rev-parse", "HEAD")
    if head != last["commit"] and ancestor(root, head, last["commit"]) \
            and ref_at(root, integration_ref(task["id"], last["review"], refs), last["commit"]):
        _move(root, last["commit"])


class Integration:
    """The integration of one execution. Check_gates validates HEAD in the task stage."""

    def __init__(self, record: executions.Record, common: Path, execution: state.Execution,
                 check_gates: Callable[[Path], None], records: telemetry.Telemetry | None = None):
        self.record = record
        self.root = record.worktree
        self.common = common
        self.execution = execution
        self.check_gates = check_gates
        self.records = records or telemetry.Telemetry()
        self.waiting: str | None = None

    @property
    def source(self) -> str:
        return self.record.source

    def integrate(self, review: str, verify: Callable[[str, str], None]) -> str | Rejection:
        """Return the commit that the source branch received, or why it could not.

        Verify judges the backlog of HEAD against the one of the tip of the source before the branch moves. A rejection
        by conflict leaves the branch where it was, until reject() records it.
        """
        task = self.execution.document["task"]["id"]
        ref = integration_ref(task, review, self.execution.refs)
        with self._turn():
            while True:
                self.execution.attend()
                tip = self._tip()
                head = _output(self.root, "rev-parse", "HEAD")
                if ancestor(self.root, head, tip):
                    return head
                if executions._locked(self.common):
                    self._wait("principal", "o ciclo do checkout principal")
                    continue
                self.waiting = None
                self._require_principal(task, tip)
                if ancestor(self.root, tip, head):
                    _git(self.root, "update-ref", ref, head)
                else:
                    head, conflicts = self._update(task, head, tip)
                    _git(self.root, "update-ref", ref, head)
                    if conflicts:
                        return Rejection(review, tip, head, conflicts)
                    _move(self.root, head)
                try:
                    self.check_gates(self.root)
                except GateFailure as exc:
                    print(f"{task}: os gates reprovaram a integração com {self.source}: {exc}", flush=True)
                    return Rejection(review, tip, head, failed=failed_note(exc))
                verify(tip, head)
                if self._advance(task, head, tip):
                    return head

    def refresh(self, plan: str) -> None:
        """Bring the source branch into the branch of the execution after its plan, confirmed by a ref of the Runner.

        Nothing is created when the source has nothing new, and an interrupted movement is only finished.
        """
        task = self.execution.document["task"]["id"]
        ref = integration_ref(task, plan, self.execution.refs)
        head = _output(self.root, "rev-parse", "HEAD")
        left = _output(self.root, "for-each-ref", "--format=%(objectname)", ref)
        if left and left != head and ancestor(self.root, head, left):
            _move(self.root, left)
            head = left
        tip = self._tip()
        if ancestor(self.root, tip, head):
            return
        commit, conflicts = self._update(task, head, tip)
        if conflicts:
            raise DeliveryError(f"{task}: {self.source} conflita com o plano em {', '.join(conflicts)}. Uma pessoa "
                                f"ajusta {self.source} e usa run --resume, ou cancela a execução.")
        _git(self.root, "update-ref", ref, commit)
        _move(self.root, commit)

    def reject(self, rejection: Rejection) -> None:
        """Record a rejection, which spends a correction, and only then move the branch to the conflicts."""
        self.execution.reject(rejection.recorded())
        _move(self.root, rejection.commit)

    def _tip(self) -> str:
        tip = _output(self.root, "for-each-ref", "--format=%(objectname)", f"refs/heads/{self.source}")
        if not tip:
            raise DeliveryError(f"Integração pendente: a branch {self.source} não existe mais. Recrie-a e continue "
                                "com run --resume.")
        return tip

    def _wait(self, reason: str, what: str) -> None:
        """Say and record a wait once, when it begins."""
        if reason != self.waiting:
            self.waiting = reason
            print(f"Integração aguardando {what}.", flush=True)
            self.records.integration_waiting(reason)
        self.execution.attend()
        time.sleep(POLL)

    @contextmanager
    def _turn(self):
        """One integration at a time in the repository, on the directory of the executions so that no file is added."""
        descriptor = os.open(self.common / executions.DIRECTORY, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    self._wait("turn", "a vez de outra execução")
            self.waiting = None
            self.records.integration_open()
            yield
        finally:
            os.close(descriptor)

    def _require_principal(self, task: str, tip: str) -> None:
        """Refuse to enter under a cycle of the principal checkout that no process runs, which could wait forever."""
        pending = f"{task}: integração pendente"
        document = state.Execution(self.common / state.DIRECTORY).load()
        if document and document["state"] not in state.ENDED:
            raise DeliveryError(f"{pending}: a execução principal, de {document['task']['id']}, não terminou. "
                                "Continue ou cancele essa execução e depois use run --resume.")
        others = [item.id for item in parse_tasks(_output(self.root, "show", f"{tip}:{tracking.BACKLOG}"))
                  if item.state == "IN_PROGRESS" and item.id != task]
        if others:
            raise DeliveryError(f"{pending}: {', '.join(others)} está IN_PROGRESS em {self.source}. Conclua essa tarefa "
                                "e depois use run --resume.")

    def _update(self, task: str, head: str, tip: str) -> tuple[str, tuple[str, ...]]:
        """Commit the merge of the tip into HEAD, without touching the worktree. Return it with the conflicts."""
        merged = _git(self.root, "merge-tree", "--write-tree", "-z", "--name-only", head, tip, accepted=(0, 1))
        fields = merged.stdout.decode("utf-8", errors="surrogateescape").split("\0")
        tree = fields[0]
        conflicts = dict.fromkeys(fields[1:fields.index("", 1)] if merged.returncode else ())
        base = _output(self.root, "merge-base", head, tip)
        documents = {}
        for path in tracking.DOCUMENTS:
            before, ours, theirs = (self._read(commit, path) for commit in (base, head, tip))
            if ours is None or theirs is None:
                continue
            try:
                text = tracking.merge(path, before or "", ours, theirs)
            except tracking.RowConflict as exc:
                raise DeliveryError(f"{task}: integração pendente: a linha de {exc} em {path} mudou em {self.source} "
                                    "e nesta execução. Uma pessoa decide: leve a linha da branch principal ao texto "
                                    "de uma das duas versões anteriores e use run --resume.") from None
            if text is not None:
                documents[path] = text
                conflicts.pop(path, None)
        if documents:
            tree = self._replaced(tree, documents)
        signed = _git(self.root, "config", "--type=bool", "commit.gpgSign", accepted=(0, 1)).stdout.strip() == b"true"
        commit = _output(self.root, "commit-tree", *(["-S"] if signed else []), tree, "-p", head, "-p", tip,
                         "-m", f"{update_title(task)}{self.source}")
        return commit, tuple(conflicts)

    def _read(self, commit: str, path: str) -> str | None:
        if not _git(self.root, "ls-tree", commit, "--", path).stdout:
            return None
        try:
            return _git(self.root, "show", f"{commit}:{path}").stdout.decode("utf-8")
        except UnicodeDecodeError:
            raise DeliveryError(f"Integração pendente: {path} em {commit[:12]} precisa estar em UTF-8.") from None

    def _replaced(self, tree: str, documents: dict[str, str]) -> str:
        with tempfile.TemporaryDirectory(prefix="flexus-integration-") as directory:
            env = {**os.environ, "GIT_INDEX_FILE": str(Path(directory) / "index")}
            _git(self.root, "read-tree", tree, env=env)
            for path, text in documents.items():
                blob = _output(self.root, "hash-object", "-w", "--stdin", data=text.encode("utf-8"))
                _git(self.root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
            return _output(self.root, "write-tree", env=env)

    def _advance(self, task: str, commit: str, tip: str) -> bool:
        """Fast-forward the source branch, under the lock of the principal checkout. False when the branch moved."""
        while True:
            try:
                with exclusive(self.common, self.record.project):
                    self.waiting = None
                    self._require_principal(task, tip)
                    self.execution.attend()
                    if self._tip() != tip:
                        return False
                    checkout = _output(self.root, "for-each-ref", "--format=%(worktreepath)",
                                       f"refs/heads/{self.source}")
                    try:
                        if checkout:
                            _move(Path(checkout), commit)
                        else:
                            _git(self.record.project, "fetch", "--no-write-fetch-head", "--quiet", ".",
                                 f"{self.record.branch}:refs/heads/{self.source}")
                    except DeliveryError as exc:
                        if self._tip() != tip:
                            return False
                        raise DeliveryError(f"{task}: integração pendente: {self.source} não avançou em "
                                            f"{checkout or self.record.project}. {exc} Depois de resolver, use "
                                            "run --resume.") from exc
                    return True
            except Busy:
                self._wait("lock", "o lock do checkout principal")
