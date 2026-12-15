"""Rebuild attempts, recoveries, corrections, gates and RED of a simulated cycle from its events alone."""
from pathlib import Path
import tempfile
import unittest

from runner import telemetry
from runner.telemetry import Telemetry
from test_delivery import DEVELOPER, PLANNER, REVIEWER, DeliveryCase


def rebuild(events):
    """Use only the events: sessions by role, recoveries, correction rounds, gates by commit and RED."""
    sessions, recoveries, corrections, gates, red = [], [], [], {}, []
    for event in events:
        kind = event["event"]
        if kind == "session":
            sessions.append((event["role"], event["attempt"]))
        elif kind == "recovery":
            recoveries.append((event["role"], event["attempt"], event["cause"], event["used"], event["limit"]))
        elif kind == "correction":
            corrections.append((event["round"], event["findings"], event["review"]))
        elif kind == "gate":
            gates.setdefault(event["commit"], {})[event["gate"]] = event["status"]
        elif kind == "red":
            red.append((event["commit"], event["gate"], event["status"], event["confirmed"]))
    return sessions, recoveries, corrections, gates, red


class EventTests(DeliveryCase):
    def test_a_cycle_is_rebuilt_from_its_events(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-events-")
        self.addCleanup(temporary.cleanup)
        self.records = Telemetry(Path(temporary.name))
        self.recoveries = 2

        def ungreen():
            self.implement()
            self.replace("product.py", "sum(values)", "0")

        def correct():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        code, _ = self.run_task(**{PLANNER: [lambda: self.state("IN_PROGRESS")],
                                   DEVELOPER: [ungreen, self.implement, correct],
                                   REVIEWER: [lambda: self.request_changes("R1")]})
        self.assertEqual(code, 0)
        path, = Path(temporary.name).glob("*.events.ndjson")
        events = telemetry.load_events(path)
        sessions, recoveries, corrections, gates, red = rebuild(events)
        self.assertEqual([role for role, _ in sessions], self.roles())
        self.assertEqual([attempt for role, attempt in sessions if role == PLANNER], [1, 2])
        self.assertEqual([attempt for role, attempt in sessions if role == DEVELOPER], [1, 2, 1])
        self.assertEqual(recoveries, [(PLANNER, 1, "delivery", 1, 2), (DEVELOPER, 1, "delivery", 2, 2)])
        review = self.sessions[5]["handoff"]
        self.assertEqual(corrections, [(1, 1, review)])
        commits = set(self.git("log", "--format=%H").split())
        self.assertLessEqual(set(gates), commits)
        self.assertIn("FAIL", [status for results in gates.values() for status in results.values()])
        self.assertEqual(gates[self.git("rev-parse", "HEAD")]["unit"], "PASS")
        (commit, gate, status, confirmed), = red
        self.assertEqual((gate, status, confirmed), ("unit", "FAIL", True))
        self.assertIn(commit, commits)
        self.assertEqual([(event["event"], event["result"]) for event in events[-2:]],
                         [("task_end", "done"), ("cycle_end", "finished")])
        self.assertEqual((events[-2]["commit"], events[-1]["code"]), (self.git("rev-parse", "HEAD"), 0))


if __name__ == "__main__":
    unittest.main()
