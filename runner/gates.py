"""Run methodology and project gates of one stage and decide whether it can be concluded."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
import datetime
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import signal
import subprocess
import sys
import tempfile
import time
from typing import IO, Callable, ContextManager, Iterable, Sequence

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, inside_project, resolve_config, unique_json_object, validate
from providers.contract import CONFIGURATION, DELIVERY, SECURITY
from runner.backlog import TASK_ROW
from runner.prompt import failed_note
from runner.reading import once, text

CHECKOUT = Path(__file__).resolve().parents[1]
METHODOLOGY_CATALOG = "quality-gates/methodology.json"
SCHEMA = CHECKOUT / "schemas/gates-0.1.0.schema.json"
METHODOLOGY = "metodologia"
PROJECT = "projeto"
STAGES = ("task", "feature", "release")
# Files read by flexus_config.detect_profiles, plus the configuration itself.
PROFILE_SOURCES = re.compile(r"flexus\.yaml|package(-lock)?\.json|tsconfig[^/]*\.json|(native/([^/]+/)?)?Package\.swift")
PASS, FAIL, NOT_APPLICABLE, BLOCKED = "PASS", "FAIL", "NOT_APPLICABLE", "BLOCKED"
EVIDENCE = re.compile(r"\[Evidências?\]\(([^)#\s]+)(?:#[^)\s]*)?\)")


# Receives the title and the raw output of one execution, instead of the terminal.
Capture = Callable[[str, str], None]
# Takes the turn of a round of gates and holds it while the context is open.
Turn = Callable[[], ContextManager]
# What varies between two runs of the same failure. Only the first directory below a temporary root is random.
TEMPORARY = "|".join([*(re.escape(root) for root in sorted({tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir())},
                                                           key=len, reverse=True)),
                      r"(?:/private)?/var/folders/[^/\s]+/[^/\s]+/T", r"(?:/private)?(?:/var)?/tmp"])
VOLATILE = (
    (re.compile(rf"(?:{TEMPORARY})/[^/\s'\":,)]+"), "<tmp>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<address>"),
    (re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\]):\d+"), "<address>"),
    (re.compile(r"\b\d{2}:\d{2}:\d{2}(?:[.,]\d+)?"), "<time>"),
    (re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:ms|s|seconds?|segundos?)\b"), "<time>"),
)


class GateError(RuntimeError):
    """The gates cannot support the conclusion of the stage."""

    # A gate that impedes exceeded its time limit again after being repeated.
    exceeded = False


class GateUnavailable(GateError):
    """A mandatory gate could not run or none applies. Another session does not correct this."""

    cause = CONFIGURATION


class GateTampering(GateError):
    """A gate changed the project that it checks."""

    cause = SECURITY


class GateFailure(GateError):
    """A delivery can correct this failure. The fingerprint identifies its output, without exposing it."""

    cause = DELIVERY

    def __init__(self, message: str, fingerprint: str = "", tests: tuple[str, ...] = ()):
        super().__init__(message)
        self.fingerprint = fingerprint
        # Identifiers of the unittest cases that failed, never other lines of the output.
        self.tests = tests


@dataclass(frozen=True)
class Gate:
    id: str
    scope: str
    command: tuple[str, ...] = ()
    verifier: str | None = None
    stages: tuple[str, ...] = STAGES
    required: bool = True
    profiles: tuple[str, ...] = ()
    evidence: str | None = None
    timeout: int | None = None
    excusable: bool = False

    @property
    def execution(self) -> tuple:
        return self.command, self.verifier, self.evidence, self.timeout


@dataclass(frozen=True)
class Waiver:
    reason: str
    expires: datetime.date


@dataclass(frozen=True)
class Catalog:
    gates: tuple[Gate, ...] = ()
    waivers: dict[str, Waiver] = field(default_factory=dict)
    # Most command gates running at the same time. None uses os.cpu_count().
    parallel: int | None = None

    def joined(self, other: Catalog) -> Catalog:
        """Combine two scopes, which cannot share an ID."""
        repeated = {gate.id for gate in self.gates} & {gate.id for gate in other.gates}
        if repeated:
            raise GateError(f"Gate repetido entre metodologia e projeto: {', '.join(sorted(repeated))}.")
        return Catalog(self.gates + other.gates, {**self.waivers, **other.waivers},
                       other.parallel if other.parallel is not None else self.parallel)

    def revised(self, proposed: Catalog) -> Catalog:
        """Add new or changed definitions. Nothing proposed removes a trusted gate or grants an exception."""
        return Catalog(self.gates + tuple(gate for gate in proposed.gates if gate not in self.gates), self.waivers,
                       self.parallel)


@dataclass(frozen=True)
class Context:
    """Base is the tree-ish that the delivery is compared with."""
    root: Path
    base: str
    profiles: frozenset[str]
    backlog: str = "docs/TASKS.md"
    progress: str = "docs/PROGRESS.md"


@dataclass(frozen=True)
class Result:
    gate: Gate
    status: str
    reason: str
    excused: bool = False
    fingerprint: str = ""
    # Seconds of the run. None when the gate did not run: not applicable or sharing the run of same_as.
    duration: float | None = None
    same_as: str | None = None
    # Commit whose PASS this result reuses, without running the command again.
    reused_from: str | None = None
    tests: tuple[str, ...] = ()
    # Wall-clock seconds since the epoch when the run started and ended. None when the gate did not run.
    started: float | None = None
    finished: float | None = None
    # The first run exceeded the time limit, so this result is the one of the second. Exceeded tells that of this run.
    repeated: bool = False
    exceeded: bool = False

    @property
    def impedes(self) -> bool:
        return self.gate.required and self.status in (FAIL, BLOCKED) and not self.excused


def read_catalog(text: str, label: str, scope: str) -> Catalog:
    try:
        raw = json.loads(text, object_pairs_hook=unique_json_object)
    except (ValueError, RecursionError):
        raise ConfigError(f"{label}: JSON inválido ou com chaves duplicadas.") from None
    if isinstance(raw, list):
        # The list is the format that earlier dogfooding runtimes read. They refuse any other field.
        if any(not isinstance(entry, dict) or entry.keys() != {"id", "python"} for entry in raw):
            raise ConfigError(f"{label}: a lista aceita somente id e python; use o objeto com version e gates.")
        raw = {"version": "0.1.0", "gates": raw}
    validate(raw, Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))), label)

    gates: dict[str, Gate] = {}
    for entry in raw["gates"]:
        if entry["id"] in gates:
            raise ConfigError(f"{label}: gate {entry['id']} repetido.")
        command = entry.get("command") or ([sys.executable, "-B", *entry["python"]] if "python" in entry else [])
        gates[entry["id"]] = Gate(
            entry["id"], scope, tuple(command), entry.get("verifier"),
            tuple(stage for stage in STAGES if stage in entry.get("stages", STAGES)),
            entry.get("mode", "required") == "required", tuple(sorted(entry.get("profiles", ()))),
            entry.get("evidence"), entry.get("timeout"), entry.get("exceptions") == "allowed")
    waivers: dict[str, Waiver] = {}
    for entry in raw.get("exceptions", ()):
        name = entry["gate"]
        if name in waivers or name not in gates or not gates[name].excusable:
            raise ConfigError(f"{label}: exceção repetida ou não permitida para o gate {name}.")
        try:
            waivers[name] = Waiver(entry["reason"], datetime.date.fromisoformat(entry["expires"]))
        except ValueError:
            raise ConfigError(f"{label}: data de expiração inválida para o gate {name}.") from None
    return Catalog(tuple(gates.values()), waivers, raw.get("parallel"))


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, text=True, encoding="utf-8", capture_output=True)
    if result.returncode:
        raise GateError(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


@once
def file_at(root: Path, revision: str, path: str) -> str | None:
    """Return a tracked file of a revision, or None when it is absent there."""
    if not git(root, "ls-tree", revision, "--", path):
        return None
    # The same bytes that other readers of this commit use, with the newlines of a text read.
    return text(root, revision, path)


def profiles_since(root: Path, revision: str) -> frozenset[str]:
    """Join the profiles of a trusted revision with the current ones, so a delivery cannot drop a gate with them."""
    with tempfile.TemporaryDirectory(prefix="flexus-profiles-") as directory:
        for path in git(root, "ls-tree", "-r", "-z", "--name-only", revision).split("\0"):
            if PROFILE_SOURCES.fullmatch(path):
                target = Path(directory, path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(git(root, "show", f"{revision}:{path}"), encoding="utf-8")
        trusted = resolve_config(Path(directory))["profiles"]
    return frozenset(trusted) | frozenset(resolve_config(root)["profiles"])


def snapshot(root: Path) -> list[str]:
    lines = git(root, "status", "--porcelain=v2", "--branch", "--untracked-files=all").splitlines()
    # A concurrent fetch moves the distance to the upstream without changing the project.
    return [line for line in lines if not line.startswith("# branch.ab ")]


# Only the name and the class of a failed unittest case, never what follows them on the line.
FAILED_TEST = re.compile(r"(?m)^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)")
MAX_TESTS = 20


def failed_tests(text: str) -> tuple[str, ...]:
    found = dict.fromkeys(f"{name} ({owner})" for name, owner in FAILED_TEST.findall(text))
    return tuple(found)[:MAX_TESTS]


def fingerprint(text: str) -> str:
    for pattern, replacement in VOLATILE:
        text = pattern.sub(replacement, text)
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def check_whitespace(context: Context, output: IO[bytes] | None = None) -> str | None:
    result = subprocess.run(["git", "--no-pager", "diff", "--check", context.base, "--"], cwd=context.root,
                            stdout=output, stderr=None if output is None else subprocess.STDOUT)
    return "encontrou erros de espaço ou marcadores de conflito" if result.returncode else None


def finished_tasks(markdown: str) -> dict[str, str]:
    return {match[1]: match[5] for match in TASK_ROW.finditer(markdown) if match[2] == "DONE"}


def check_evidence(context: Context, output: IO[bytes] | None = None) -> str | None:
    """Require a versionable evidence file for every task finished since the base."""
    backlog = context.root / context.backlog
    if not backlog.is_file():
        return f"não encontrou {context.backlog}"
    before = finished_tasks(file_at(context.root, context.base, context.backlog) or "")
    missing = []
    for task, text in finished_tasks(backlog.read_text(encoding="utf-8")).items():
        if task in before:
            continue
        paths = [posixpath.normpath(posixpath.join(posixpath.dirname(context.backlog), link))
                 for link in EVIDENCE.findall(text)]
        if not paths or not all(versionable(context.root, path) for path in paths):
            missing.append(task)
    return f"não encontrou [Evidências](caminho) versionável em {', '.join(missing)}" if missing else None


def versionable(root: Path, path: str) -> bool:
    return (not path.startswith(("../", "/")) and (root / path).is_file()
            and bool(git(root, "ls-files", "--cached", "--others", "--exclude-standard", "--", f":(literal){path}")))


SECTION = re.compile(r"(?m)^## (.*)$")
TASK_ID = re.compile(r"\bT[0-9]{3}\b")


def check_progress(context: Context, output: IO[bytes] | None = None) -> str | None:
    """Refuse a section of the progress file whose title names a task that is DONE in the backlog."""
    progress, backlog = context.root / context.progress, context.root / context.backlog
    if not progress.is_file():
        return None
    finished = finished_tasks(backlog.read_text(encoding="utf-8")) if backlog.is_file() else {}
    found = sorted({task for title in SECTION.findall(progress.read_text(encoding="utf-8"))
                    for task in TASK_ID.findall(title) if task in finished})
    return (f"{context.progress} mantém seções de tarefas concluídas: {', '.join(found)}; "
            f"mova-as para docs/history/progress/") if found else None


VERIFIERS = {"diff-check": check_whitespace, "task-evidence": check_evidence, "progress": check_progress}


def stop(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        # macOS refuses the signal to a group whose only member is a gate that already ended and was not reaped.
        if process.poll() is None:
            raise
    process.wait()


def evidence_signature(gate: Gate, root: Path) -> tuple | None:
    if not gate.evidence:
        return None
    try:
        status = inside_project(root, root / gate.evidence, gate.evidence).stat()
    except FileNotFoundError:
        return None
    return (status.st_ino, status.st_mtime_ns, status.st_size) if status.st_size else None


def launch(gate: Gate, root: Path, output: IO[bytes] | None = None) -> subprocess.Popen | str:
    """Start the command in its own session, so stop also reaches what it started. Return why it did not start."""
    try:
        return subprocess.Popen(gate.command, cwd=root, stdin=subprocess.DEVNULL, start_new_session=True,
                                stdout=output, stderr=None if output is None else subprocess.STDOUT)
    except OSError as exc:
        return f"não iniciou {gate.command[0]}: {exc.strerror}"


def verdict(gate: Gate, root: Path, code: int, before: tuple | None) -> tuple[str, str]:
    if code:
        return FAIL, f"falhou com código {code}"
    if gate.evidence and evidence_signature(gate, root) in (None, before):
        return BLOCKED, f"evidência ausente: {gate.evidence}"
    return PASS, ""


def overrun(gate: Gate) -> str:
    return f"excedeu o limite de {gate.timeout}s"


def announce_repetition(gate: Gate) -> None:
    print(f"Gate {gate.id} {overrun(gate)}; repetindo uma vez.", flush=True)


def run_command(gate: Gate, root: Path, output: IO[bytes] | None = None) -> tuple[str, str]:
    before = evidence_signature(gate, root)
    process = launch(gate, root, output)
    if isinstance(process, str):
        return BLOCKED, process
    try:
        code = process.wait(gate.timeout)
    except subprocess.TimeoutExpired:
        stop(process)
        return FAIL, overrun(gate)
    except BaseException:
        stop(process)
        raise
    return verdict(gate, root, code, before)


def applicability(gate: Gate, stage: str, profiles: frozenset[str]) -> str | None:
    if stage not in gate.stages:
        return f"fora da etapa {stage}"
    if gate.profiles and not profiles.intersection(gate.profiles):
        return f"exige perfil {' ou '.join(gate.profiles)}"
    return None


def excuse(result: Result, waiver: Waiver | None) -> Result:
    if waiver is None or not result.impedes or not result.gate.excusable:
        return result
    valid = datetime.date.today() <= waiver.expires
    note = f"exceção até {waiver.expires}: {waiver.reason}" if valid else f"exceção vencida em {waiver.expires}"
    return replace(result, reason=f"{result.reason}; {note}", excused=valid)


def captured(run: Callable[[IO[bytes]], tuple[str, str]]) -> tuple[str, str, str]:
    """Return the status, the reason and the output of a run. The file has no name and ends with the run."""
    with tempfile.TemporaryFile() as output:
        status, reason = run(output)
        output.seek(0)
        return status, reason, output.read().decode("utf-8", errors="replace")


@dataclass
class Run:
    """One execution in progress or finished, with its own output."""
    gate: Gate
    output: IO[bytes]
    started: float = 0.0
    wall: float = 0.0
    status: str = ""
    reason: str = ""
    duration: float = 0.0
    finished: float = 0.0
    process: subprocess.Popen | None = None
    before: tuple | None = None
    text: str = ""
    tests: tuple[str, ...] = ()
    repeated: bool = False


def execute(context: Context, stage: str, catalog: Catalog, capture: Capture | None = None,
            report: Callable[[Result], None] | None = None,
            reuse: Callable[[Gate], str | None] | None = None, turn: Turn | None = None,
            opened: Callable[[list[str], list[str]], None] | None = None,
            ended: Callable[[str, str, float, tuple[str, ...]], None] | None = None,
            begun: Callable[[str], None] | None = None, repeat: bool = False) -> list[Result]:
    """Run every applicable gate, sharing a run only between identical executions. Report receives each result.

    Command gates run at the same time, up to catalog.parallel. Outputs, report and terminal follow the catalog order,
    after the tree is found unchanged by the whole round. Reuse returns, for a gate with a command, the commit of a
    PASS still valid for HEAD, or None to run it. Turn is held while commands run, before their time counts.
    Opened receives the gates about to run and the reused ones, begun each gate as it starts, and ended the status, the
    seconds and the failed tests of each one as it finishes. What ended receives is provisional: a round that changed
    the project is discarded as a whole. With repeat, a command that exceeds its time limit runs once more: begun and
    ended are called once for the two runs.
    """
    decided: list[Result | None] = []
    first: dict[tuple, int] = {}
    runs: dict[int, Run] = {}
    for index, gate in enumerate(catalog.gates):
        reason = applicability(gate, stage, context.profiles)
        if reason:
            decided.append(Result(gate, NOT_APPLICABLE, reason))
            continue
        if gate.execution in first:
            decided.append(None)
            continue
        first[gate.execution] = index
        if gate.command and reuse and (commit := reuse(gate)):
            decided.append(Result(gate, PASS, f"PASS reaproveitado de {commit[:12]}", reused_from=commit))
            continue
        decided.append(None)
        runs[index] = Run(gate, tempfile.TemporaryFile())

    def begin(run: Run) -> None:
        run.started, run.wall = time.monotonic(), time.time()
        if begun and not run.repeated:
            begun(run.gate.id)

    def end(run: Run, status: str, reason: str) -> None:
        run.status, run.reason = status, reason
        run.duration, run.finished = time.monotonic() - run.started, time.time()
        run.output.seek(0)
        run.text = run.output.read().decode("utf-8", errors="replace")
        run.tests = failed_tests(run.text) if status == FAIL else ()
        if ended:
            ended(run.gate.id, status, run.duration, run.tests)

    commands = turn is not None and any(run.gate.command for run in runs.values())
    with turn() if commands else nullcontext():
        before = snapshot(context.root)
        try:
            if opened and runs:
                opened([run.gate.id for run in runs.values()],
                       [result.gate.id for result in decided if result and result.reused_from])
            for run in runs.values():
                if run.gate.verifier:
                    begin(run)
                    problem = VERIFIERS[run.gate.verifier](context, run.output)
                    end(run, *((FAIL, problem) if problem else (PASS, "")))
            waiting = [run for run in runs.values() if not run.gate.verifier]
            running: list[Run] = []
            limit = catalog.parallel or os.cpu_count() or 1
            while waiting or running:
                while waiting and len(running) < limit:
                    run = waiting.pop(0)
                    run.before = evidence_signature(run.gate, context.root)
                    begin(run)
                    process = launch(run.gate, context.root, run.output)
                    if isinstance(process, str):
                        end(run, BLOCKED, process)
                    else:
                        run.process = process
                        running.append(run)
                time.sleep(0.02)
                for run in list(running):
                    code = run.process.poll()
                    if code is None and run.gate.timeout is not None and \
                            time.monotonic() - run.started > run.gate.timeout:
                        stop(run.process)
                        if repeat and not run.repeated:
                            announce_repetition(run.gate)
                            run.repeated, run.process = True, None
                            run.output.close()
                            run.output = tempfile.TemporaryFile()
                            running.remove(run)
                            waiting.insert(0, run)
                            continue
                        end(run, FAIL, overrun(run.gate))
                    elif code is not None:
                        end(run, *verdict(run.gate, context.root, code, run.before))
                    else:
                        continue
                    running.remove(run)
        except BaseException:
            for run in runs.values():
                if run.process is not None and run.process.returncode is None:
                    stop(run.process)
            for run in runs.values():
                run.output.close()
            raise
        if snapshot(context.root) != before:
            for run in runs.values():
                run.output.close()
            names = ", ".join(run.gate.id for run in runs.values())
            raise GateTampering(f"A rodada dos gates {names} alterou o projeto. Resultados descartados; confira git status.")

    results: list[Result] = []
    finished: dict[tuple, Result] = {}
    for index, gate in enumerate(catalog.gates):
        result = decided[index]
        if index in runs:
            run = runs[index]
            text = run.text
            run.output.close()
            title = f"Gate {gate.id} · {stage}"
            print(title, flush=True)
            mark = ""
            if capture is None:
                if text:
                    print(text, end="" if text.endswith("\n") else "\n", flush=True)
            else:
                capture(title, text)
                mark = fingerprint(text)
            reason = run.reason or f"{run.duration:.1f}s"
            if run.repeated:
                reason += f"; repetido, pois a primeira execução {overrun(gate)}"
            result = Result(gate, run.status, reason, fingerprint=mark,
                            duration=run.duration, tests=run.tests, started=run.wall, finished=run.finished,
                            repeated=run.repeated, exceeded=run.reason == overrun(gate))
        elif result is None:
            previous = finished[gate.execution]
            note = f"mesma execução de {previous.gate.id}"
            result = replace(previous, gate=gate, reason=f"{previous.reason}; {note}", duration=None,
                             same_as=previous.gate.id, started=None, finished=None)
        if result.status != NOT_APPLICABLE and gate.execution not in finished:
            finished[gate.execution] = result
        results.append(excuse(result, catalog.waivers.get(gate.id)))
        if report:
            report(results[-1])
    return results


# Reuse of a PASS when only the tracking files of the task changed since it.

def tracking_files(task: str) -> tuple[frozenset[str], tuple[str, ...]]:
    """Files and directories that record the progress of the task, never the code that its gates check."""
    return (frozenset({"docs/TASKS.md", "docs/PROGRESS.md", f"docs/history/progress/{task}.md",
                       f"docs/evidence/{task}.md", "docs/FINDINGS.md"}), (f"docs/handoffs/{task}/",))


def definition(gate: Gate, runtime: str, environment: str = "") -> str:
    """Identify what the gate runs, the runtime that runs it and the versions of the tools around it."""
    text = json.dumps([gate.scope, list(gate.command), gate.verifier, gate.evidence, gate.timeout, runtime,
                       *([environment] if environment else [])])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def task_passes(events: Iterable[dict], task: str, attempt: int | None) -> list[dict]:
    """Gate events of the task stage in the given attempt of the task, in the order recorded."""
    current: dict[str, object] = {}
    found = []
    for event in events:
        if event.get("task") != task:
            continue
        if event.get("event") == "task_start":
            current[event.get("cycle")] = event.get("task_attempt")
        elif (event.get("event") == "gate" and event.get("gate_stage") == "task" and attempt is not None
              and current.get(event.get("cycle"), None) == attempt and event.get("definition")):
            found.append(event)
    return found


def reusable(root: Path, gate: Gate, signature: str, events: Sequence[dict], task: str) -> str | None:
    """Reuse within the task: only its tracking files may have changed."""
    return last_pass(root, gate, signature, events, *tracking_files(task))


def last_pass(root: Path, gate: Gate, signature: str, events: Sequence[dict],
              files: frozenset[str], directories: tuple[str, ...]) -> str | None:
    """Return the commit of the last event of this definition when it is a PASS that HEAD can reuse.

    Since that commit, only the given files and the files under the given directories may have changed.
    """
    last = next((event for event in reversed(events)
                 if event.get("gate") == gate.id and event.get("definition") == signature), None)
    if last is None or last.get("status") != PASS:
        return None
    commit = last.get("commit")
    if not isinstance(commit, str) or not commit:
        return None
    try:
        git(root, "cat-file", "-e", f"{commit}^{{commit}}")
        git(root, "merge-base", "--is-ancestor", commit, "HEAD")
    except GateError:
        return None
    if any(not line.startswith("#") for line in snapshot(root)):
        return None
    changed = git(root, "diff", "--name-only", "--no-renames", "-z", commit, "HEAD", "--").split("\0")
    if all(path in files or path.startswith(directories) for path in changed if path):
        return commit
    return None


def confirm_failure(context: Context, stage: str, catalog: Catalog, gate_id: str, expected: tuple[str, ...],
                    capture: Capture | None = None, report: Callable[[Result, bool], None] | None = None,
                    turn: Turn | None = None, opened: Callable[[list[str], list[str]], None] | None = None,
                    repeat: bool = False) -> None:
    """Prove that a mandatory project gate fails with every expected text in its output.

    Opened receives the gate about to run. Report receives the result and whether it confirmed RED, after the project is
    found unchanged.
    """
    gate = next((gate for gate in catalog.gates if gate.id == gate_id and gate.scope == PROJECT and gate.required
                 and gate.command and gate.id not in catalog.waivers
                 and not applicability(gate, stage, context.profiles)), None)
    if gate is None:
        raise GateFailure(f"RED exige um gate obrigatório do projeto, sem exceção, na etapa {stage}. "
                          f"{gate_id} não atende.")
    print(f"RED · gate {gate.id}", flush=True)
    with turn() if turn else nullcontext():
        before = snapshot(context.root)
        if opened:
            opened([gate.id], [])
        for repeated in (False, True):
            started = time.monotonic()
            status, reason, text = captured(lambda output: run_command(gate, context.root, output))
            duration = time.monotonic() - started
            if capture:
                capture(f"RED · gate {gate.id}", text)
            if snapshot(context.root) != before:
                raise GateTampering(f"Gate {gate.id} alterou o projeto. Resultados descartados; confira git status.")
            missing = [item for item in expected if item not in text]
            confirmed = status == FAIL and not missing
            if report:
                report(Result(gate, status, reason, duration=duration, repeated=repeated), confirmed)
            exceeded = reason == overrun(gate)
            if confirmed or repeated or not (repeat and exceeded):
                break
            announce_repetition(gate)
    if status == FAIL and not missing:
        print(f"RED confirmado · {gate.id} {reason} · {' · '.join(expected)}", flush=True)
        return
    if capture is None:
        print(text, flush=True)
    if status == PASS:
        raise GateFailure(f"RED não confirmado: o gate {gate.id} passou sem a implementação.", fingerprint(text))
    if status == BLOCKED:
        raise GateUnavailable(f"RED não confirmado: o gate {gate.id} {reason}.")
    error = GateFailure(f"RED não confirmado: o gate {gate.id} {reason}, sem a causa esperada: {' · '.join(missing)}.",
                        fingerprint(text))
    error.exceeded = repeated and exceeded
    raise error


def conclude(results: list[Result], stage: str) -> None:
    """Report every result and raise when the stage lacks mandatory evidence."""
    print(f"Resultados da etapa {stage}:")
    seen = set()
    for result in results:
        mode = "obrigatório" if result.gate.required else "diagnóstico"
        # Trusted definitions come first, so a repeated ID is the one that the delivery proposes.
        if result.gate.id in seen:
            mode += " · definição proposta"
        seen.add(result.gate.id)
        print(f"{result.status:<14} {result.gate.id} · {result.gate.scope} · {mode} · {result.reason}", flush=True)
        if result.status == FAIL and result.tests:
            print(f"Testes que falharam: {failed_note(result)}", flush=True)
    impeding = [result for result in results if result.impedes]
    problems = [f"Gate {result.gate.id} {result.reason}." for result in impeding]
    correctable = all(result.status == FAIL for result in impeding)
    if not any(result.gate.scope == PROJECT and result.gate.required and result.status != NOT_APPLICABLE
               for result in results):
        problems.append(f"Nenhuma evidência: nenhum gate obrigatório do projeto se aplica à etapa {stage}.")
        correctable = False
    if not problems:
        return
    if correctable:
        tests = tuple(dict.fromkeys(test for result in impeding for test in result.tests))[:MAX_TESTS]
        error = GateFailure(" ".join(problems), " ".join(result.fingerprint for result in impeding), tests)
    else:
        error = GateUnavailable(" ".join(problems))
    error.exceeded = any(result.repeated and result.exceeded for result in impeding)
    raise error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, required=True, help="raiz Git do projeto")
    parser.add_argument("--stage", choices=STAGES, required=True)
    parser.add_argument("--base", required=True, metavar="REF",
                        help="commit aprovado cujos gates e exceções valem para a entrega")
    parser.add_argument("--catalog", required=True, metavar="CAMINHO", help="catálogo do projeto, relativo à raiz")
    args = parser.parse_args()

    def interrupt(number, frame):
        raise KeyboardInterrupt

    # Like the cycle, an interruption or termination stops the gates that are running, even when SIGINT was
    # inherited as ignored, as a launch in the background leaves it.
    for kind in (signal.SIGINT, signal.SIGTERM):
        signal.signal(kind, interrupt)
    try:
        root = args.project_dir.resolve()
        paths = resolve_config(root)["paths"]
        if git(root, "rev-parse", "--show-prefix").strip():
            raise GateError("Informe a raiz do repositório Git em --project-dir.")
        base = git(root, "rev-parse", "--verify", "--end-of-options", f"{args.base}^{{commit}}").strip()
        if args.stage != "task" and any(not line.startswith("#") for line in snapshot(root)):
            raise GateError(f"A etapa {args.stage} exige um commit. Há alterações locais.")
        methodology = read_catalog((CHECKOUT / METHODOLOGY_CATALOG).read_text(encoding="utf-8"),
                                   METHODOLOGY_CATALOG, METHODOLOGY)
        path = inside_project(root, root / args.catalog, args.catalog)
        proposed = read_catalog(path.read_text(encoding="utf-8"), args.catalog, PROJECT)
        trusted = file_at(root, base, path.relative_to(root).as_posix())
        project = read_catalog(trusted, f"{base[:12]}:{args.catalog}", PROJECT) if trusted else Catalog()
        context = Context(root, base, profiles_since(root, base), paths["tasks"], paths["progress"])
        conclude(execute(context, args.stage, methodology.joined(project.revised(proposed))), args.stage)
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    print(f"Gates da etapa {args.stage} aprovados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
