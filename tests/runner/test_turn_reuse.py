"""What a round of gates reuses once its turn comes: the decision is made again, and results go out in the turn."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

from runner.cycle.cycle_gates import CycleGates
from runner.gates import gates, reuse
from runner.machine import limits
from runner.records import telemetry

REVISION = "a" * 40
# A wait ends with the event that it proves. This limit only detects a hang.
HANG_SECONDS = 60
# The command of a gate logs each run, then holds while the file of its second argument exists.
GATE = ("import sys, time\nfrom pathlib import Path\n"
        "with Path(sys.argv[1]).open('a') as log: log.write('run\\n')\n"
        "hold, end = Path(sys.argv[2]), time.monotonic() + 60\n"
        "while hold.exists() and time.monotonic() < end: time.sleep(0.02)\n")


class Round:
    """A round of gates of a cycle, run in its own thread so that the test acts while the round waits for its turn."""

    def __init__(self, cycle: CycleGates):
        self.cycle, self.error = cycle, None
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self) -> None:
        try:
            self.cycle.check_base()
        except BaseException as error:
            self.error = error

    def start(self) -> "Round":
        self.thread.start()
        return self


class TurnReuseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-turn-")
        self.addCleanup(temporary.cleanup)
        # The logs of the gates and the hold file stay outside the project, so the tree is not changed by a run.
        self.logs = Path(temporary.name).resolve()
        self.root = self.logs / "project"
        self.root.mkdir()
        self.git("init", "-qb", "main")
        for key, value in (("user.name", "Flexus Test"), ("user.email", "flexus@example.invalid"),
                           ("commit.gpgsign", "false"), ("maintenance.auto", "false")):
            self.git("config", key, value)
        (self.root / "code.py").write_text("x = 1\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "chore: fixture")
        self.base = self.git("rev-parse", "HEAD")
        self.common = self.root / ".git"
        self.hold = self.logs / "hold"
        self.hold.write_text("", encoding="utf-8")
        self.addCleanup(self.hold.unlink, missing_ok=True)
        self.environment = reuse.environment()
        # Every thread shares the standard output, so the rounds print into a buffer that the test never reads.
        redirect = contextlib.redirect_stdout(io.StringIO())
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def gate(self, name, hold=None):
        """A command gate that logs each run. Without a hold, it runs at once."""
        command = (sys.executable, "-c", GATE, str(self.logs / f"{name}.log"), str(hold or self.hold))
        return gates.Gate(name, gates.PROJECT, command)

    def runs(self, gate):
        log = self.logs / f"{gate.id}.log"
        return len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0

    def definition(self, gate, runtime=REVISION, environment=None):
        return reuse.definition(gate, runtime, self.environment if environment is None else environment)

    def cycle(self, name, selected):
        """A cycle of the Runner with its records on disk, as a cycle that started records them."""
        records = telemetry.Telemetry(self.common / telemetry.DIRECTORY, prices={})
        records.name = name
        self.addCleanup(records.__exit__, None, None, None)
        records.start("implementation", "execution", {}, None, None, 1)
        worktrees = SimpleNamespace(common=self.common, require_active=lambda revision: None)
        target = SimpleNamespace(root=self.root, base=self.base, common=self.common, consumer=False)
        return CycleGates(worktrees=worktrees, revision=REVISION, target=target, pinned=gates.Catalog(tuple(selected)),
                          records=records, execution=SimpleNamespace(document=None))

    def record(self, cycle, gate, status, commit, definition, at):
        """Write one gate event of another cycle, as the Runner records it, at the moment given."""
        event = dict.fromkeys((*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS["gate"]))
        event.update(version=telemetry.EVENT_VERSION, event="gate", at=at, cycle=cycle, gate=gate.id, status=status,
                     commit=commit, definition=definition)
        path = self.common / telemetry.DIRECTORY / f"{cycle}.{telemetry.CYCLE_EVENTS}"
        path.parent.mkdir(exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")

    def forget(self):
        """Drop the records and the runs of the previous case, so that each case starts from the same state."""
        shutil.rmtree(self.common / telemetry.DIRECTORY, ignore_errors=True)
        (self.logs / "unit.log").unlink(missing_ok=True)

    @staticmethod
    def waits(cycle):
        return any(event["event"] == "gates_waiting" for event in cycle.records.events)

    @staticmethod
    def reused(cycle):
        return [(event["reused_from"], event["duration_seconds"]) for event in cycle.records.events
                if event["event"] == "gate"]

    def until(self, condition, message):
        deadline = time.monotonic() + HANG_SECONDS
        while not condition():
            self.assertLess(time.monotonic(), deadline, message)
            time.sleep(0.02)

    def finish(self, *rounds):
        for item in rounds:
            item.thread.join(HANG_SECONDS)
            self.assertFalse(item.thread.is_alive(), "uma rodada não terminou")
            self.assertIsNone(item.error)

    def test_a_round_that_waited_decides_again_and_the_command_runs_once(self):
        # C1 e C4: the second round waits while the first runs the command. When its turn comes, it reuses the PASS.
        unit = self.gate("unit")
        running = Round(self.cycle("first", [unit])).start()
        self.until(lambda: self.runs(unit) == 1, "o comando não começou")
        waiter = Round(self.cycle("second", [unit])).start()
        self.until(lambda: self.waits(waiter.cycle), "a segunda rodada não esperou a vez")
        self.hold.unlink()
        self.finish(running, waiter)
        self.assertEqual(self.runs(unit), 1)
        self.assertEqual(self.reused(waiter.cycle), [(self.base, None)])
        self.assertNotIn("gate_start", [event["event"] for event in waiter.cycle.records.events])

    def test_every_round_that_waited_reuses_the_pass_and_the_command_runs_once(self):
        # C5: three rounds on the same commit, two of them waiting behind the first.
        unit = self.gate("unit")
        running = Round(self.cycle("first", [unit])).start()
        self.until(lambda: self.runs(unit) == 1, "o comando não começou")
        waiters = []
        for name in ("second", "third"):
            waiters.append(Round(self.cycle(name, [unit])).start())
            self.until(lambda item=waiters[-1]: self.waits(item.cycle), f"{name} não esperou a vez")
        self.hold.unlink()
        self.finish(running, *waiters)
        self.assertEqual(self.runs(unit), 1)
        for item in waiters:
            self.assertEqual(self.reused(item.cycle), [(self.base, None)])

    def test_a_failure_recorded_while_waiting_is_not_hidden_by_an_earlier_pass(self):
        # C2: the first gate has a PASS when the round starts. A FAIL recorded while the test holds the turn wins.
        first, second = self.gate("first", self.logs / "absent"), self.gate("second", self.logs / "absent")
        self.record("done", first, gates.PASS, self.base, self.definition(first), "2027-01-01T00:00:01Z")
        with limits.gate_turn(self.common, lambda *_: None):
            waiter = Round(self.cycle("waiter", [first, second])).start()
            self.until(lambda: self.waits(waiter.cycle), "a rodada não esperou a vez")
            self.record("failed", first, gates.FAIL, self.base, self.definition(first), "2027-01-01T00:00:02Z")
        self.finish(waiter)
        self.assertEqual(self.runs(first), 1)

    def test_a_pass_recorded_while_waiting_counts_only_when_it_matches_the_decision(self):
        # C3: a PASS that differs in commit, definition or environment, and an unreadable record, are never reused.
        unit = self.gate("unit", self.logs / "absent")
        other = self.git("commit-tree", self.git("rev-parse", "HEAD^{tree}"), "-m", "outro commit")
        variants = {"commit": {"commit": other},
                    "definition": {"definition": self.definition(unit, "b" * 40)},
                    "environment": {"definition": self.definition(unit, environment="outro ambiente")},
                    "unreadable": {}}
        for name, change in variants.items():
            with self.subTest(change=name):
                self.forget()
                with limits.gate_turn(self.common, lambda *_: None):
                    waiter = Round(self.cycle(f"waiter-{name}", [unit])).start()
                    self.until(lambda waiter=waiter: self.waits(waiter.cycle), "a rodada não esperou a vez")
                    self.record("pass", unit, gates.PASS, change.get("commit", self.base),
                                change.get("definition", self.definition(unit)), "2027-01-01T00:00:01Z")
                    if name == "unreadable":
                        (self.common / telemetry.DIRECTORY / "broken.events.ndjson").write_text("{\n", encoding="utf-8")
                self.finish(waiter)
                self.assertEqual(self.runs(unit), 1)

    def test_results_are_reported_inside_the_turn(self):
        # The results reach report before the turn is given back, so a round that waits reads them in time.
        order = []

        @contextlib.contextmanager
        def turn():
            order.append("in")
            yield
            order.append("out")

        unit = self.gate("unit", self.logs / "absent")
        context = gates.Context(self.root, self.base, frozenset())
        gates.execute(context, "task", gates.Catalog((unit,)), turn=turn,
                      report=lambda result: order.append(f"report {result.gate.id}"))
        self.assertEqual(order, ["in", "report unit", "out"])


if __name__ == "__main__":
    unittest.main()
