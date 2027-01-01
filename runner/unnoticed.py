"""Changes that no test notices (T118): change one line at a time in a copy and run the tests that execute it.

The result informs the review and never rejects a delivery. Every limit is a constant of the runtime. The project is
only read: the changes run in temporary clones without a remote, with their own HOME.

Uso: python -m runner.unnoticed [ARQUIVO] --project-dir DIR [--base REF] [--commit REF]
"""
from __future__ import annotations

import argparse
import ast
from contextlib import nullcontext
from dataclasses import dataclass, field
from itertools import zip_longest
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import signal
import subprocess
import sys
import sysconfig
import tempfile
import time
from typing import Callable
import venv

from runner.cycle.reading import checkout, content, git
from runner.delivery.roles import changes
from runner.gates import gates
from runner.gates.line_probe import FAILED, PASSED
from runner.gates.module_imports import imported, resolve
from runner.gates.mutations import Mutation, changed_lines, every_line, mutations
from runner.machine import limits
from runner.records import telemetry

PROBE = Path(__file__).with_name("gates") / "line_probe.py"
TITLE = "Mudanças que nenhum teste nota"
# The whole search, of which the round that measures which tests run each line may use this share.
TOTAL_SECONDS = 600
TRACE_SHARE = 0.5
MUTATIONS = 60
# The limit of one change: a floor plus a multiple of the time of its tests.
FLOOR_SECONDS = 20
FACTOR = 3
# The sum of the test time that one change may select.
TESTS_SECONDS = 60
WORKERS = max(1, min(4, (os.cpu_count() or 1) // 2))
# Characters of each side of a change in the prompt.
TEXT = 80
# Reasons to leave a change out.
QUANTITY, TIME, UNLINKED, BROKEN = "quantidade", "tempo", "nenhum teste ligado", "execução sem resultado"


@dataclass
class Test:
    module: str
    name: str
    seconds: float
    lines: set = field(default_factory=set)


@dataclass
class Plan:
    """A change to test, with the tests that fit its time and how many are linked to it."""
    mutation: Mutation
    tests: list[Test]
    linked: int


@dataclass
class Outcome:
    noticed: int = 0
    exceeded: int = 0
    unnoticed: list[Plan] = field(default_factory=list)
    left: dict[str, list[Mutation]] = field(
        default_factory=lambda: {QUANTITY: [], TIME: [], UNLINKED: [], BROKEN: []})
    measured: int = 0
    modules: int = 0


def _pool(jobs: list, start: Callable, done: Callable) -> None:
    """Run the jobs in WORKERS slots. start gives the process and its deadline, or None to skip the job. done receives
    the exit code, or None when the deadline passed. Every group of processes is killed at the end of its job.
    """
    pending, running = list(jobs), {}
    try:
        while pending or running:
            for slot in range(WORKERS):
                if slot not in running and pending:
                    job = pending.pop(0)
                    started = start(slot, job)
                    if started:
                        running[slot] = (job, *started)
            time.sleep(0.02)
            for slot, (job, process, deadline) in list(running.items()):
                code = process.poll()
                if code is None and time.monotonic() <= deadline:
                    continue
                gates.stop(process)
                del running[slot]
                done(slot, job, code)
    finally:
        for _, process, _ in running.values():
            gates.stop(process)


def _interpreter(directory: Path) -> str:
    """A Python of its own, whose site-packages hold the probe. Unlike PYTHONPATH, it also reaches the processes that a
    test starts with -I. The packages of this interpreter stay available.
    """
    venv.EnvBuilder(symlinks=True, with_pip=False).create(directory)
    packages = next(directory.glob("lib/python*/site-packages"))
    (packages / "parent.pth").write_text(f"import site; site.addsitedir({sysconfig.get_path('purelib')!r})\n",
                                         encoding="utf-8")
    shutil.copyfile(PROBE, packages / "sitecustomize.py")
    return str(directory / "bin" / "python")


class Copies:
    """One clone of the commit for each slot and the Python that runs them, inside a temporary directory."""

    def __init__(self, root: Path, commit: str, directory: Path):
        self.root, self.commit, self.directory = root, commit, directory
        self.clones: dict[int, Path] = {}
        (directory / "home").mkdir()
        self.python = _interpreter(directory / "venv")

    def environment(self, slot: int, **extra: str) -> dict[str, str]:
        # A GIT_DIR inherited from a hook would send the commits of the copy to the project.
        values = {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "FLEXUS_"))}
        temporary = self.directory / f"t{slot}"
        temporary.mkdir(exist_ok=True)
        values.update(HOME=str(self.directory / "home"), TMPDIR=str(temporary), PYTHONDONTWRITEBYTECODE="1", **extra)
        return values

    def git(self, slot: int, where: Path, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=Flexus", "-c", "user.email=flexus@example.invalid",
                        "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={os.devnull}", *args],
                       cwd=where, env=self.environment(slot), capture_output=True, check=True)

    def clone(self, slot: int) -> Path:
        if slot not in self.clones:
            path = self.directory / f"c{slot}"
            self.git(slot, self.directory, "clone", "-q", "--shared", "--no-checkout", str(self.root), str(path))
            self.git(slot, path, "remote", "remove", "origin")
            self.git(slot, path, "checkout", "-q", "--detach", self.commit)
            self.clones[slot] = path
        return self.clones[slot]

    def restore(self, slot: int) -> None:
        self.git(slot, self.clones[slot], "checkout", "-qf", "--detach", self.commit)
        self.git(slot, self.clones[slot], "clean", "-qfdx")

    def start(self, slot: int, arguments: list[str], **extra: str) -> subprocess.Popen:
        return subprocess.Popen([self.python, "-B", str(PROBE), str(self.clones[slot]), *arguments],
                                cwd=self.clones[slot], env=self.environment(slot, **extra), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _records(path: Path) -> list:
    """The lines written so far. A process that was killed may leave the last one cut."""
    if not path.exists():
        return []
    found = []
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n")[:-1]:
        try:
            found.append(json.loads(line))
        except ValueError:
            pass
    return found


def _passed(output: Path, module: str) -> list[Test]:
    """The tests of one module that passed, with the lines that each one ran. A line run outside any test, on import or
    in a setup of the class, links to every test of the module.
    """
    tests = {record["id"]: Test(module, record["id"], record["seconds"])
             for record in _records(output) if record["ok"]}
    shared = set()
    for name, path, line in _records(output.with_suffix(".hits")):
        if not name:
            shared.add((path, line))
        elif name in tests:
            tests[name].lines.add((path, line))
    for test in tests.values():
        test.lines |= shared
    return list(tests.values())


def _trace(copies: Copies, modules: list[str], files: list[str], deadline: float) -> tuple[list[Test], int]:
    """Run each candidate module once with the probe. Return the passing tests and how many modules ended."""
    tests: list[Test] = []
    ended = 0

    def start(slot, job):
        if time.monotonic() >= deadline:
            return None
        number, module = job
        clone = copies.clone(slot)
        output = copies.directory / f"trace{number}.json"
        extra = {"FLEXUS_PROBE_ROOT": str(clone), "FLEXUS_PROBE_FILES": json.dumps(files),
                 "FLEXUS_PROBE_OUTPUT": str(output.with_suffix(".hits"))}
        return copies.start(slot, [str(output), module], **extra), deadline

    def done(slot, job, code):
        nonlocal ended
        ended += code is not None
        tests.extend(_passed(copies.directory / f"trace{job[0]}.json", job[1]))
        copies.restore(slot)

    _pool(list(enumerate(modules)), start, done)
    return tests, ended


def _spread(mutants: list[Mutation]) -> list[Mutation]:
    """Alternate the files and spread the lines of each one, always in the same order."""
    files: dict[str, list[Mutation]] = {}
    for item in mutants:
        files.setdefault(item.path, []).append(item)
    for path, found in files.items():
        width = len(found).bit_length()
        order = sorted(range(len(found)), key=lambda index: format(index, f"0{width}b")[::-1])
        files[path] = [found[index] for index in order]
    return [item for group in zip_longest(*files.values()) for item in group if item]


def _fitting(tests: list[Test]) -> list[Test]:
    """The fastest tests whose times add up to the limit, at least one."""
    chosen, total = [], 0.0
    for test in sorted(tests, key=lambda item: (item.seconds, item.module, item.name)):
        total += test.seconds
        if chosen and total > TESTS_SECONDS:
            break
        chosen.append(test)
    return chosen


def _plan(mutants: list[Mutation], tests: list[Test], outcome: Outcome) -> list[Plan]:
    plans = []
    for item in _spread(mutants):
        linked = [test for test in tests if any((item.path, line) in test.lines for line in item.span)]
        if not linked:
            outcome.left[UNLINKED].append(item)
        elif len(plans) == MUTATIONS:
            outcome.left[QUANTITY].append(item)
        else:
            plans.append(Plan(item, _fitting(linked), len(linked)))
    return plans


def _run(copies: Copies, plans: list[Plan], deadline: float, outcome: Outcome) -> None:
    def start(slot, plan):
        if time.monotonic() >= deadline:
            outcome.left[TIME].append(plan.mutation)
            return None
        clone = copies.clone(slot)
        (clone / plan.mutation.path).write_bytes(plan.mutation.source)
        # Committed, so that a test which requires a clean tree does not count as noticing the change.
        copies.git(slot, clone, "commit", "-qam", "mutation", "--no-verify")
        ids = copies.directory / f"ids{slot}.json"
        ids.write_text(json.dumps([[test.module, test.name] for test in plan.tests]), encoding="utf-8")
        process = copies.start(slot, [str(copies.directory / f"run{slot}.json"), "--ids", str(ids)])
        limit = FLOOR_SECONDS + FACTOR * sum(test.seconds for test in plan.tests)
        return process, min(time.monotonic() + limit, deadline)

    def done(slot, plan, code):
        if code == PASSED:
            outcome.unnoticed.append(plan)
        elif code == FAILED or (code is None and time.monotonic() < deadline):
            outcome.noticed += 1
            outcome.exceeded += code is None
        else:
            outcome.left[TIME if code is None else BROKEN].append(plan.mutation)
        copies.restore(slot)

    _pool(plans, start, done)


def _mentions(root: Path, commit: str, module: str, tracked: set[str]) -> tuple[set[str], str]:
    """The files that a test module imports, directly or through a helper beside it, and the text of both."""
    found, texts, pending = set(), [], [module]
    directory = PurePosixPath(module).parent
    for path in pending:
        data = content(root, commit, path)
        texts.append(data.decode("utf-8", errors="replace"))
        try:
            tree = ast.parse(data)
        except (SyntaxError, ValueError):
            continue
        for options in imported(path, tree):
            names = [*options, *(".".join([*directory.parts, name]) for name in options)]
            target = next(filter(None, (resolve(name, tracked) for name in names)), None)
            if not target:
                continue
            found.add(target)
            helper = PurePosixPath(target)
            if path == module and helper.parent == directory and not helper.name.startswith("test"):
                pending.append(target)
    return found, "\n".join(texts)


def _cites(text: str, path: str) -> bool:
    name, dotted = PurePosixPath(path).name, path[:-3].replace("/", ".")
    return path in text or ("." in dotted and dotted in text) or ("-" in name and name in text)


def candidates(root: Path, commit: str, base: str | None, files: list[str]) -> list[str]:
    """Test modules that may run the files: those that the task changed, then test_<module>.py, then those that import
    a file or cite it.
    """
    tracked = set(filter(None, git(root, "ls-tree", "-r", "-z", "--name-only", commit).split("\0")))
    changed = set(changes(root, base, commit)) if base else set()
    named = {f"test_{PurePosixPath(path).stem.replace('-', '_')}.py" for path in files}
    ranked = []
    for module in sorted(tracked):
        name = PurePosixPath(module).name
        if not name.startswith("test") or not name.endswith(".py"):
            continue
        if module in changed:
            ranked.append((0, module))
        elif name in named:
            ranked.append((1, module))
        else:
            found, text = _mentions(root, commit, module, tracked)
            if found.intersection(files) or any(_cites(text, path) for path in files):
                ranked.append((2, module))
    return [module for _, module in sorted(ranked)]


def _short(text: str) -> str:
    text = " ".join(telemetry.mask(text).split())
    return text if len(text) <= TEXT else text[:TEXT - 1] + "…"


def _sides(before: str, after: str) -> tuple[str, str]:
    """Both sides of a change, cut so that where they differ stays in sight."""
    before, after = (" ".join(telemetry.mask(text).split()) for text in (before, after))
    start = len(os.path.commonprefix([before, after]))
    if start >= TEXT // 2:
        before, after = ("…" + text[start - TEXT // 4:] for text in (before, after))
    return _short(before), _short(after)


def _places(items: list[Mutation]) -> str:
    files: dict[str, list[int]] = {}
    for item in items:
        files.setdefault(item.path, []).append(item.line)
    return "; ".join(f"{path}:{','.join(map(str, sorted(lines)))}" for path, lines in sorted(files.items()))


def _summary(noticed: int = 0, unnoticed: int = 0, left: int = 0, note: str = "") -> str:
    return (f"{TITLE}: testadas: {noticed + unnoticed} · notadas: {noticed} · não notadas: {unnoticed} · "
            f"deixadas de fora: {left}{note}")


def describe(outcome: Outcome, seconds: float) -> list[str]:
    left = sum(map(len, outcome.left.values()))
    lines = [_summary(outcome.noticed, len(outcome.unnoticed), left, f" · {seconds:.0f}s")]
    if left:
        lines.append("Deixadas de fora por motivo: " + " · ".join(
            f"{reason} {len(items)}" for reason, items in outcome.left.items() if items))
    if outcome.exceeded:
        lines.append(f"Notadas por estourar o tempo da alteração: {outcome.exceeded}")
    if outcome.measured < outcome.modules:
        lines.append(f"Módulos de teste candidatos rodados por inteiro: {outcome.measured} de {outcome.modules}")
    if outcome.left[UNLINKED]:
        lines.append(f"Sem teste ligado: {_places(outcome.left[UNLINKED])}")
    if outcome.left[BROKEN]:
        lines.append(f"Sem resultado da execução: {_places(outcome.left[BROKEN])}")
    for plan in sorted(outcome.unnoticed, key=lambda plan: (plan.mutation.path, plan.mutation.line)):
        item = plan.mutation
        part = f" · rodaram {len(plan.tests)} de {plan.linked} testes ligados" if len(plan.tests) < plan.linked else ""
        before, after = _sides(item.before, item.after)
        lines.append(f"Não notada: {item.path}:{item.line} · `{before}` → `{after}`{part}")
    return lines


class Finder:
    """turn(stage, commit) gives the turn of gates of the machine, or None for none."""

    def __init__(self, root: Path, turn: Callable):
        self.root, self.turn = root, turn
        self.found: dict[tuple[str, str], list[str]] = {}

    def __call__(self, reference: str, commit: str) -> list[str]:
        """The lines for the review, searched once for each pair. A failure becomes a line, never an error."""
        if (reference, commit) not in self.found:
            print(f"Procurando {TITLE.lower()} em {commit[:12]}.", flush=True)
            try:
                lines = self.search(reference, commit)
            except Exception as exc:
                lines = [f"{TITLE}: a procura falhou · {_short(f'{type(exc).__name__}: {exc}')}"]
            print(lines[0], flush=True)
            self.found[reference, commit] = lines
        return self.found[reference, commit]

    def search(self, base: str | None, commit: str, only: str | None = None) -> list[str]:
        """Without a base, every line of the file only."""
        lines = changed_lines(self.root, base, commit, only) if base else every_line(self.root, commit, only)
        if not lines:
            return [_summary(note=" · nenhuma linha Python alterada fora de testes")]
        mutants = [item for path, numbers in sorted(lines.items())
                   for item in mutations(path, content(self.root, commit, path), numbers)]
        if not mutants:
            return [_summary(note=" · nenhuma linha alterada admite alteração")]
        files = sorted({item.path for item in mutants})
        modules = candidates(self.root, commit, base, files)
        turn = self.turn("task", commit)
        with turn() if turn else nullcontext():
            started = time.monotonic()
            outcome = self._measure(commit, mutants, files, modules, started)
            return describe(outcome, time.monotonic() - started)

    def _measure(self, commit: str, mutants: list[Mutation], files: list[str], modules: list[str],
                 started: float) -> Outcome:
        outcome = Outcome(modules=len(modules))
        directory = Path(tempfile.mkdtemp(prefix="fx-")).resolve()
        try:
            copies = Copies(self.root, commit, directory)
            tests, outcome.measured = _trace(copies, modules, files, started + TOTAL_SECONDS * TRACE_SHARE)
            _run(copies, _plan(mutants, tests, outcome), started + TOTAL_SECONDS, outcome)
        finally:
            shutil.rmtree(directory, ignore_errors=True)
        return outcome


def _resolve_commit(root: Path, reference: str) -> str:
    return git(root, "rev-parse", "--verify", "--end-of-options", f"{reference}^{{commit}}")


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m runner.unnoticed", description=__doc__.splitlines()[0])
    parser.add_argument("file", nargs="?", metavar="ARQUIVO", help="arquivo Python, relativo à raiz")
    parser.add_argument("--project-dir", type=Path, required=True, help="raiz Git do projeto")
    parser.add_argument("--base", metavar="REF", help="testa só as linhas alteradas desde este commit")
    parser.add_argument("--commit", default="HEAD", metavar="REF", help="commit testado (padrão: HEAD)")
    args = parser.parse_args(arguments)
    if not (args.file or args.base):
        parser.error("informe ARQUIVO ou --base")

    def interrupt(number, frame):
        raise KeyboardInterrupt

    for kind in (signal.SIGINT, signal.SIGTERM):
        signal.signal(kind, interrupt)
    try:
        root = args.project_dir.resolve()
        commit = _resolve_commit(root, args.commit)
        base = args.base and _resolve_commit(root, args.base)
        if checkout(root, "--no-renames").dirty:
            print("Aviso: as alterações locais ficam de fora, só o commit é testado.", flush=True)
        common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        finder = Finder(root, lambda stage, tested: lambda: limits.gate_turn(common, lambda since, seconds: None))
        print("\n".join(finder.search(base, commit, args.file)), flush=True)
    except KeyboardInterrupt:
        print("Interrompido.", file=sys.stderr)
        return 130
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
