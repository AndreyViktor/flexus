"""Reads one project and gives each section of the panel its data. Nothing is written and no model is called.

Consumption, cost, time and quality come from runner.report, so that the panel and the report never disagree.
"""
from __future__ import annotations

import copy
import datetime
from pathlib import Path
import subprocess
import threading
from typing import Callable

from flexus_config import workflows as declared
from flexus_config.configuration import ConfigError, resolve_config
from panel import board, catalog, costs, cycles as history, diagram, live, milestones, openings, package, parts
from panel import proposal, rounds, runtime, session, statistics, timeline, trials, workflows
from panel.records import EXPERIMENT, STEPS, middle, total
from runner import executions, ledger, report
from runner.cycle import backlog
from runner.delivery.roles import DEVELOPER, TESTER
from runner.machine import state
from runner.records import experiment, moments, prices, refusal_report, telemetry

BACKLOG = "docs/TASKS.md"
ROADMAP = "docs/ROADMAP.md"
# The alerts of the execution that the page shows in the card of its task.
STOPS = (live.LOST, "stopped", "waiting", "ready", "paused", "cancelled")


class Reader:
    """The inputs of runner.report.collect, reading again only the files that changed.

    A cycle writes its consumption at each answer, so reading the whole history each time would cost more every week.
    """

    def __init__(self, project: Path):
        self.project = project
        self.runs = telemetry.runs_directory(project)
        self._files: dict[Path, tuple] = {}
        self._commits: tuple[str, list[dict]] = ("", [])

    def paths(self) -> list[Path]:
        found = [*self.runs.glob("*.jsonl"), *self.runs.glob("*.ndjson")] if self.runs.is_dir() else []
        return sorted(path for path in found if path.is_file())

    def _load(self, path: Path, load) -> list[dict]:
        status = path.stat()
        key = (status.st_mtime_ns, status.st_size)
        if self._files.get(path, (None,))[0] != key:
            self._files[path] = (key, load(path))
        return self._files[path][1]

    def commits(self) -> list[dict]:
        head = subprocess.run(["git", "-C", str(self.project), "rev-parse", "HEAD"], capture_output=True,
                              text=True).stdout.strip()
        if not head or head != self._commits[0]:
            self._commits = (head, report.commits(self.project))
        return self._commits[1]

    def collect(self, sized: bool = True) -> dict:
        """Without the size, the commits stay out: they cost the most to read and give nothing else."""
        records, events = [], []
        for path in self.paths():
            if path.name.endswith("." + telemetry.CYCLE_EVENTS):
                events += self._load(path, telemetry.load_events)
            elif path.suffix == ".jsonl" and path.name != telemetry.EVENTS:
                records += self._load(path, _records)
        file = self.project / BACKLOG
        tasks = backlog.parse_tasks(file.read_text(encoding="utf-8")) if file.is_file() else []
        return {"records": records, "events": events, **({"commits": self.commits()} if sized else {}),
                "tasks": {task.id: [task.state, task.acceptance] for task in tasks},
                "corrections": {task.id: list(task.corrects) for task in tasks if task.corrects},
                "supervision": ledger.load_supervision(self.runs / ledger.SUPERVISION),
                "seen": ledger.load_seen(self.runs / ledger.SEEN),
                "prices": prices.load_table(), "paths": report.load_paths(),
                "profiles": {task.id: declared.selected(task)[0] for task in tasks}, "workflows": self._workflows()}

    def _workflows(self) -> dict | None:
        """The profiles of the project. With an invalid configuration, the report uses the ones of Flexus."""
        try:
            return report._workflows(resolve_config(self.project)["workflows"])
        except ConfigError:
            return None


def _records(path: Path) -> list[dict]:
    return [{**record, "cycle": record["cycle"] or path.stem} for record in telemetry.load(path)]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _stamp(nanoseconds: int) -> str:
    return datetime.datetime.fromtimestamp(nanoseconds / 1e9, datetime.timezone.utc).strftime(moments.MOMENT)


def _standing(common: Path, events: list[dict], at: str, known: dict | None) -> tuple[dict | None, list[dict]]:
    """The recorded execution and the checks. During a check, the record still says how the previous cycle ended."""
    recorded = live.recorded(common, at)
    checks = live.checks(events, at, known=known)
    return None if live.current_check(checks, recorded) else recorded, checks


def _irreversible(source: Source) -> list[dict]:
    """One alert for each task with effects without return that no person has marked as seen, and the command for it."""
    found: dict[str, list[dict]] = {}
    for row in refusal_report.unseen(source.events, source.seen):
        found.setdefault(row["task"], []).append({key: row[key] for key in ("refusal", "action")})
    script = source.promoted is not None and (source.promoted / runtime.SCRIPT).is_file()
    return [{"kind": "irreversible", "level": "critical", "task": task, "effects": effects,
             "command": runtime.text(source.promoted, source.project, "seen", "--task", task) if script else None}
            for task, effects in sorted(found.items())]


def _workflow(cycle: dict, task: dict) -> dict:
    """The workflow of a cycle, with its steps. A runtime older than the workflows records none.

    That one only knows the simple tasks, whatever else the backlog says.
    """
    if cycle["workflow"]:
        return {key: cycle["workflow"][key] for key in ("name", "roles")}
    name = declared.select(task.get("workflow", {}).get("origin") == "trivial")
    return {"name": name, "roles": declared.defaults()[name]["roles"]}


class Source:
    """One project. Only what changed in its records, backlog or experiment is calculated again."""

    def __init__(self, project: Path, promoted: Path | None = None):
        self.project = Path(project).resolve()
        self.promoted = promoted
        self.reader = Reader(self.project)
        self.common = self.reader.runs.parent
        self._signature: tuple | None = None
        self._parts = parts.Parts()
        self._refreshing = threading.Lock()

    def _current(self) -> tuple:
        paths = [*self.reader.paths(), self.project / BACKLOG, self.project / "flexus.yaml",
                 self.common / experiment.DIRECTORY / experiment.EXECUTIONS]
        found = [(path, path.stat()) for path in paths if path.is_file()]
        return tuple((path.name, status.st_mtime_ns, status.st_size) for path, status in found)

    def reading(self) -> Source:
        """The project with the records of this moment, which the next readings do not change."""
        with self._refreshing:
            self.refresh()
            return copy.copy(self)

    def refresh(self) -> None:
        signature = self._current()
        if signature == self._signature:
            return
        inputs = self.reader.collect(sized=False)
        self.events, self.records, self.prices, self.seen = (inputs[key] for key in ("events", "records", "prices", "seen"))
        # The experiment repeats the same tasks, so their first review and time would mix its executions.
        self.trials = {event["cycle"] for event in self.events
                       if event["event"] in ("cycle_start", "task_start") and event.get("purpose") == EXPERIMENT}
        found = self._parts.update(inputs, self.trials)
        self.rows, self.qualities = found.rows, found.quality
        self.usual = live.usual_times(self.events, self.rows)
        self.openings = openings.Openings(self.events)
        kept = {**inputs, **{key: self._delivered(inputs[key]) for key in ("records", "events")}}

        def whole() -> dict:
            return {**kept, "commits": self.reader.commits()}
        self.document = parts.Document({"time": found.time, "workflows": found.workflows}, lambda: report.build(whole()))
        self.delivered = self._delivered(self.rows)
        self.usual["gates"] = rounds.usual(kept["events"])
        # The latest attempt of each task says which workflow really ran.
        self.ran = {row["task"]: {key: row.get(key) for key in ("name", "origin", "reason")}
                    for row in self.document["workflows"]}
        trial = [row for row in self.rows if row["cycle"] in self.trials]
        self.cuts = statistics.Cuts(self.common, whole, statistics.Cut(
            self.delivered, kept["events"], self.document, trial, self.rows, self.events))
        self._signature = signature

    def _delivered(self, items: list[dict]) -> list[dict]:
        return [item for item in items if item["cycle"] not in self.trials]

    def _board(self, cut: statistics.Cut | None = None) -> dict:
        rows, quality = (cut.rows, cut.quality()) if cut else (self.delivered, self.qualities)
        return board.board(_read(self.project / BACKLOG), rows, quality, self.ran,
                           runtime.reads_marks(self.promoted), self._held())

    def progress(self) -> dict:
        """Only the backlog and the roadmap, without the records."""
        texts = [_read(self.project / name) for name in (BACKLOG, ROADMAP)]
        return milestones.progress(board.board(texts[0])["tasks"], texts[1])

    def _held(self) -> set[str]:
        return {record.task for record in executions.records(self.common) if executions._holds(record, record.task)}

    def _cycles(self, keep: set = frozenset()) -> list[dict]:
        written = {Path(name).stem: _stamp(changed) for name, changed, _ in self._signature if name.endswith(".jsonl")}
        return live.cycles(self.events, self.rows, written=written, known=self.usual, keep=keep)

    def _runtime(self) -> dict | None:
        return runtime.read(self.promoted)

    def _open(self, cycles: list[dict]) -> dict | None:
        return next((cycle for cycle in cycles if cycle["state"] == live.RUNNING), None)

    def experimenting(self) -> bool:
        """Whether the cycle that runs now belongs to the experiment, whose protocol nobody may interrupt."""
        running = [cycle for cycle in self._cycles() if cycle["state"] == live.RUNNING]
        return any(item["purpose"] == EXPERIMENT for item in [*running, *live.checks(self.events, moments.now())])

    def _commands(self, following: str | None, execution: str | None = None) -> dict:
        """What a person writes in the terminal, or nothing without the promoted runtime."""
        if self.promoted is None or not (self.promoted / runtime.SCRIPT).is_file():
            return {}
        harness = workflows.harness_in_use(self.delivered)
        named = ("--execution", execution) if execution else ()
        options = {"status": ("status", *named), "pause": ("pause", *named), "resume": ("run", "--resume", *named),
                   **({"run": ("run", "--harness", harness, "--tasks", following)} if following else {})}
        return {name: runtime.text(self.promoted, self.project, *words) for name, words in options.items()}

    def _typical(self, done: list[dict]) -> dict:
        """What a finished delivery of each workflow took, for who decides whether to start another one now."""
        names = {task["id"]: task["workflow"]["name"] for task in done}
        times = [{"workflow": names.get(task), "seconds": seconds}
                 for task, seconds in package.lasted(self.document["time"]).items()]
        return {name: {"cost": found["cost"], "of": found["of"],
                       "seconds": middle([row for row in times if row["workflow"] == name], "seconds")}
                for name, found in costs.by_workflow(done).items()}

    def _step_usual(self, found: dict) -> Callable[[str], dict]:
        """What each step of a workflow usually takes. Gates and RED have only the time of the checks after a session."""
        names = {task["id"]: task["workflow"]["name"] for task in found["tasks"]}
        roles = costs.usual_steps(self.delivered, found["done"], names)
        checks = {step: {"seconds": usual["median"], "cost": None, "of": usual["of"]}
                  for step, role in ((diagram.GATES, DEVELOPER), (diagram.RED, TESTER))
                  if (usual := self.usual["checks"].get(role))}
        return lambda workflow: {**checks, **{role: roles[(workflow, role)] for role in STEPS
                                              if (workflow, role) in roles}}

    def _drawer(self, found: dict) -> tuple:
        """How the delivery of a task is described and drawn, the same in every section that shows one."""
        tasks = {task["id"]: task for task in found["tasks"]}
        configured = workflows.agents(self.project, self._runtime(), workflows.harness_in_use(self.delivered))
        flows, usual = {flow["id"]: flow for flow in configured["flows"]}, self._step_usual(found)
        defaults = declared.defaults()

        def described(entry: dict) -> None:
            task = tasks.get(entry["task"], {})
            entry.update(title=task.get("title"), workflow=_workflow(entry, task))

        def drawn(entry: dict, kept: dict | None, integrated: set, **options) -> dict | None:
            """The diagram of a described entry, which loses its events. None without the start of its task."""
            events, name = entry.pop("events"), entry["task"]
            start = next((event for event in reversed(events) if event["event"] == "task_start"), None)
            if not start:
                return None
            workflow = entry["workflow"]["name"]
            flow = {**defaults[workflow], **(start.get("workflow") or {}), "roles": entry["workflow"]["roles"]}
            return diagram.steps(
                flow, events, entry["sessions"], entry["state"], entry["cause"],
                recorded=kept["state"] if kept else None,
                worktree=(name, start.get("task_attempt")) in integrated,
                agents=kept["agents"] if kept else flows.get(workflow, {}).get("agents"), usual=usual(workflow),
                wait=(entry.get("wait") or {}).get("kind"), **options)

        return configured, flows, usual, described, drawn

    def cycles(self, cycle: str | None = None, task: str | None = None) -> list[dict] | dict | None:
        """The cycles of the project, newest first, without the diagrams. With a cycle and a task, only that diagram."""
        found = self._board()
        tasks = {item["id"]: item for item in found["tasks"]}
        _, flows, _, described, drawn = self._drawer(found)
        integrated = live.worktrees(self.common, {row["task"] for row in self.delivered})

        def draw(entry: dict) -> dict:
            described(entry)
            made = drawn(entry, None, integrated, only=entry["cycle"])
            if made:
                return made
            # Without the start of the task, only its sessions say which steps ran.
            flow = {**declared.defaults()[entry["workflow"]["name"]], "roles": entry["workflow"]["roles"]}
            return diagram.steps(flow, [], entry["sessions"], "finished")

        records = history.Records(self.events, self.rows, self.trials, moments.now(), draw,
                                  {name: item["title"] for name, item in tasks.items()})
        return records.listed() if cycle is None else records.opened(cycle, task)

    def status(self) -> dict:
        found, at = self._board(), moments.now()
        tasks = {task["id"]: task for task in found["tasks"]}
        recorded, checks = _standing(self.common, self.events, at, self.usual)
        opened = live.opened_executions(self.common, recorded, at)
        cycles = self._cycles({(item["task"], item["attempt"]) for item in opened})
        live.link(cycles, opened)
        linked = {item["id"]: item for item in opened}
        trial = trials.recorded(self.project, self.common)
        configured, flows, usual, described, drawn = self._drawer(found)
        about = milestones.describer(_read(self.project / ROADMAP))
        for cycle in cycles:
            described(cycle)
            cycle["about"] = about(tasks.get(cycle["task"]))
        attention = [*_irreversible(self), *live.attention(found, cycles, at, opened, not trial or trial["done"] < trial["of"])]
        shown = {cycle["task"] for cycle in cycles if cycle["state"] in (live.RUNNING, live.UNKNOWN)}
        shown |= {item["task"] for item in attention if item["kind"] in STOPS and not item.get("trial", True)}
        previous = live.deliveries(self.events, self.rows, shown)
        for entry in previous:
            described(entry)
        integrated = live.worktrees(self.common, {entry["task"] for entry in [*cycles, *previous]})

        def checked(entry: dict, diagrammed: dict) -> dict:
            found = self.openings.of(entry, at, known=self.usual)
            return diagram.checked(diagrammed, found) if found else diagrammed

        def delivered(entry: dict, kept: dict | None) -> dict | None:
            made = drawn(entry, kept, integrated, concluded=tasks.get(entry["task"], {}).get("state") == "DONE")
            return made and checked(entry, made)

        for cycle in cycles:
            cycle["diagram"] = delivered(cycle, linked.get(cycle["execution"]))
        brief = ("cycle", "task", "title", "purpose", "workflow", "state", "cause", "started_at", "ended_at",
                 "counted_from")
        previous = [{**{key: entry[key] for key in brief}, "cost": total(entry["sessions"], "cost"),
                     "diagram": delivered(entry, recorded if recorded and recorded["task"] == entry["task"]
                                      and entry["purpose"] != EXPERIMENT else None)} for entry in previous]

        def ahead(task: dict) -> dict:
            """A task that did not start, with the steps that are only planned."""
            mark = task.get("workflow") or {"name": declared.STANDARD}
            name = declared.STANDARD if mark.get("ignored") else mark["name"]
            flow = flows.get(name)
            return {**task, "diagram": flow and diagram.future(flow, flow["agents"], usual(name)),
                    "diagram_error": configured["error"], "about": about(task)}

        # The queue keeps its short form, and what each of its tasks has ahead goes beside it.
        queued = []
        if recorded:
            queued = [ahead(tasks.get(name) or {"id": name, "title": None}) for name in recorded["queue"]]
            recorded["queue"] = [{"id": task["id"], "title": task["title"]} for task in queued]
        def expected(check: dict) -> dict:
            """The task that an opening expects to start, with the box of the check before its steps."""
            name = check["next"]
            task = ahead(tasks.get(name) or {"id": name, "title": None}) if name else None
            drawn = task and task["diagram"] and diagram.checked(task["diagram"], check)
            return {**check, "task": name, "title": task and task["title"], "diagram": drawn,
                    "about": task and task["about"]}

        unfinished = [item for item in opened if item["state"] not in state.ENDED]
        elsewhere = any(item["id"] != executions.PRINCIPAL for item in unfinished)

        def commanded(item: dict) -> dict:
            """An execution with its commands, which name it unless it is the only one, in the principal checkout."""
            name = item["id"] if item["id"] != executions.PRINCIPAL or elsewhere else None
            shown = {key: value for key, value in item.items() if key not in ("agents", "queue")}
            return {**shown, "commands": self._commands(None, name)}

        states = [task["state"] for task in found["tasks"]]
        following = tasks.get(found["next"])
        return {"at": at, "checks": [expected(check) for check in checks], "cycles": cycles, "previous": previous,
                "gates": self.described_gates(), "attention": attention,
                "next": following and ahead(following), "blocking": found["blocking"],
                "states": {name: states.count(name) for name in dict.fromkeys(states)},
                "execution": live.open_execution(recorded), "queued": queued if live.open_execution(recorded) else [],
                "commands": self._commands(None if found["blocking"] else found["next"],
                                           executions.PRINCIPAL if elsewhere else None),
                "executions": [commanded(item) for item in unfinished],
                "typical": self._typical(found["done"])}

    def _queue(self) -> list[str]:
        """Tasks that the open execution still starts by itself."""
        return (live.open_execution(live.recorded(self.common)) or {"queue": []})["queue"]

    def tasks(self) -> dict:
        return {**self._board(), "queue": self._queue()}

    def task(self, name: str) -> dict:
        found = self._board()
        task = next((task for task in found["tasks"] if task["id"] == name), None)
        history = [{**cycle, "state": cycle["result"] or (live.standing(cycle["cycle"]) if cycle["recorded"] else None)}
                   for cycle in timeline.history(self.events, self.rows, name)]
        ready = (task and task["state"] == "TODO" and not (task["missing"] or task["human_wait"] or found["blocking"])
                 and name not in self._held())
        return {"task": task, "run": self._commands(name).get("run") if ready else None,
                "done": next((task for task in found["done"] if task["id"] == name), None),
                "dependents": [task["id"] for task in found["tasks"] if name in task["dependencies"]],
                "history": history,
                "findings": [item for item in self.quality()["findings"] if item["task"] == name]}

    def session(self, cycle: str, task: str, number: int) -> dict | None:
        for record, row in zip(self.records, self.rows):
            if (row["cycle"], row["task"], row["number"]) == (cycle, task, number):
                phase = next((item["phase"] for item in self._cycles() if item["cycle"] == cycle), None)
                return {**session.detail(record, row, self.usual, self.project), "phase": phase}
        return None

    def costs(self, cut: statistics.Cut | None = None) -> dict:
        cut = cut or self.cuts.whole
        return statistics.costs(cut, self._board(cut))

    def performance(self, cut: statistics.Cut | None = None) -> dict:
        return statistics.performance(cut or self.cuts.whole, self.project, self.promoted)

    def quality(self, cut: statistics.Cut | None = None) -> dict:
        return statistics.quality(cut or self.cuts.whole, self.project)

    def comparison(self, cut: statistics.Cut | None = None) -> dict:
        cut = cut or self.cuts.whole
        return statistics.comparison(cut, self._board(cut))

    def compared_tasks(self, asked: list[str] = (), cut: statistics.Cut | None = None) -> dict:
        cut = cut or self.cuts.whole
        return statistics.compared_tasks(cut, self._board(cut), asked)

    def statistics(self, view: str, condition: str = package.ALL, asked: list[str] = ()) -> dict:
        """A tab of Statistics over the tasks of the condition, with what the context package says about them.

        The two groups are always compared, whatever the condition.
        """
        cut = self.cuts.cut(condition)
        found = (self.compared_tasks(asked, cut) if view == "comparison/tasks"
                 else {"costs": self.costs, "performance": self.performance, "quality": self.quality,
                       "comparison": self.comparison}[view](cut))
        done = [task["id"] for task in self._board()["done"]]
        return {**found, "package": {
            "condition": condition, "unknown": self.cuts.named(package.UNKNOWN), "mixed": self.cuts.named(package.MIXED),
            "compared": package.compared(self.cuts.conditions, done, self.delivered, self.document["time"])}}

    def workflows(self) -> dict:
        return workflows.workflows(self.project, self.document, self.delivered, self._delivered(self.records),
                                   self.prices, self._runtime(), self._step_usual(self._board()))

    def described_gates(self) -> dict[str, dict]:
        return catalog.described(self.project, self.promoted, self.usual["gates"])

    def configuration(self) -> dict:
        """What the project decides: its values, its gates and where it is."""
        head = subprocess.run(["git", "-C", str(self.project), "log", "-1", "--format=%h %s"], capture_output=True,
                              text=True).stdout.strip()
        found, promoted = workflows.settings(self.project), self._runtime()
        wanted = next((item["value"] for item in found["values"] if item["name"] == "runtime"), None)
        return {"project": str(self.project), "head": head or None, "file": (self.project / "flexus.yaml").is_file(),
                "pin": runtime.pin(promoted["path"], self.project, wanted) if promoted and wanted else None,
                "gates": catalog.gates(self.project), **found}

    def flexus(self) -> dict:
        """What Flexus decides for every project: the version that runs the cycles, its aliases, prices and limits."""
        promoted, ahead = self._runtime(), None
        if promoted:
            found = runtime.details(promoted["path"], self.project, BACKLOG)
            promoted = {"commit": promoted["commit"], "path": str(promoted["path"]), "models": promoted["models"],
                        "workflows": promoted["workflows"],
                        "promoted_at": found["promoted_at"]}
            if ahead := found["ahead"]:
                titles = {task["id"]: task["title"] for task in self._board()["tasks"]}
                ahead["tasks"] = [{"id": name, "title": titles.get(name)} for name in ahead["tasks"]]
        return {"runtime": promoted, "ahead": ahead, "gates": runtime.gates(self.promoted),
                "limits": {"corrections": declared.MAX_CORRECTIONS, "recoveries": declared.MAX_RECOVERIES},
                "flows": workflows.flows(declared.defaults()),
                "aliases": {name: dict(harness.models) for name, harness in workflows.HARNESSES.items()},
                "prices": {"version": self.prices["version"], "entries": self.prices["entries"]}}

    def propose(self, changes: object) -> dict:
        cycles = self._cycles()
        running, found = self._open(cycles), trials.recorded(self.project, self.common)
        promoted, harness = self._runtime(), workflows.harness_in_use(self.delivered)
        made = proposal.propose(self.project, changes, promoted, harness=harness,
                                running=running["task"] if running and running["cycle"] not in self.trials else None,
                                execution=live.open_execution(live.recorded(self.common)),
                                trial=bool(found and found["done"] < found["of"]))
        before = workflows.agents(self.project, promoted, harness)
        priced = workflows.repriced(self._delivered(self.records), workflows.models(self.prices, promoted),
                                    workflows.by_role(before, made["after"]), self.prices)
        parts = workflows.deliveries(self.delivered, self._board()["done"])
        return {**made, "effects": workflows.effects(before, made["after"], parts, priced)}

    def summary(self) -> dict:
        """Short view of the project for the list of projects."""
        found, queue = self.status(), self._queue()
        running = [cycle["task"] for cycle in found["cycles"] if cycle["state"] == live.RUNNING]
        return {"tasks": sum(found["states"].values()), "done": found["states"].get("DONE", 0),
                "next": queue[0] if queue else found["next"] and found["next"]["id"],
                "sessions": len(self.rows), "cost": total(self.rows, "cost"),
                "attention": len(found["attention"]), "running": ", ".join(running) or None,
                "checking": any(check["state"] == live.RUNNING for check in found["checks"])}
