"""The diagram of a cycle: a correction repeats the developer and the gates, and the steps count each pass."""
from __future__ import annotations

import json
import tempfile
import unittest

from panel_case import CYCLE, DEVELOPER, REVIEWER, at, event, record, repository

from flexus_config import workflows as declared
from panel import source as panel_source
from runner import telemetry

COMMIT = "0" * 40


def write(path, items):
    path.write_text("".join(json.dumps(item) + "\n" for item in items))


def gate(name, start, end, status="PASS"):
    """A round of the task gate as the Runner writes it, with every key of the gate event 0.12.0."""
    return event("gate", end, commit=COMMIT, gate=name, gate_stage="task", scope="task", required=True,
                 status=status, duration_seconds=60.0 * (end - start), excused=False, waiver_expires=None,
                 same_as=None, definition=None, reused_from=None, started_at=at(start), finished_at=at(end))


def passes(steps):
    """The passes of the one step found, or None when the diagram has none."""
    return steps[0].get("passes") if steps else None


class CorrectionDiagramTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text("| T001 | DONE | — | Primeira entrega | Faz algo. |\n")
        self.runs = self.project / ".git/flexus-runs"
        self.runs.mkdir()

    def correction_cycle(self):
        """A cycle of T001 whose review asked for a correction: developer, gates, review, correction, developer again."""
        standard = declared.record(declared.STANDARD, declared.defaults()[declared.STANDARD], "default")
        common = {"version": telemetry.EVENT_VERSION, "stage": None, "attempt": None, "cycle": CYCLE}
        review = {"round": 1, "verdict": "changes_requested", "handoff_version": "0.4.0",
                  **dict.fromkeys(("criteria", "category", "origin", "basis", "previous"), {}),
                  "severity": {"high": 1, "medium": 0, "low": 0, "note": 0}}
        items = [
            event("task_start", 0, purpose="implementation", task_attempt=1, previous_attempt=None,
                  previous_state=None, reason=None, quality_failure=None, comparable=True, workflow=standard),
            event("session", 1, role=DEVELOPER, session=1),
            gate("task", 1, 2),
            event("session", 2, role=REVIEWER, session=2),
            event("review", 3, **review),
            event("correction", 3, round=1, findings=1, review="reviewer"),
            event("session", 4, role=DEVELOPER, session=3),
            gate("task", 5, 6),
            event("session", 6, role=REVIEWER, session=4),
            event("review", 7, round=2, verdict="approved", handoff_version="0.4.0",
                  **dict.fromkeys(("criteria", "category", "origin", "basis", "previous"), {}),
                  severity={"high": 0, "medium": 0, "low": 0, "note": 0}),
            event("cycle_end", 8, result="finished", code=0, cause=None),
        ]
        write(self.runs / f"{CYCLE}.events.ndjson", [{**item, **common} for item in items])
        sessions = [record(1, DEVELOPER, result="changes_requested"), record(2, REVIEWER, result="changes_requested"),
                    record(3, DEVELOPER, result="accepted"), record(4, REVIEWER, result="accepted")]
        write(self.runs / f"{CYCLE}.jsonl", [{**item, "version": telemetry.VERSION, "cycle": CYCLE}
                                             for item in sessions])

    def test_correction_repeats_the_developer_and_the_gates_as_passes(self):
        self.correction_cycle()
        found = panel_source.Source(self.project)
        found.refresh()
        diagram = found.status()["cycles"][0].get("diagram") or {}
        steps = diagram.get("steps", [])
        developer = [step for step in steps if step.get("kind") == "role" and step.get("id") == DEVELOPER]
        gates = [step for step in steps if step.get("kind") == "gates"]
        self.assertEqual(passes(developer), 2)
        self.assertEqual(passes(gates), 2)
        self.assertEqual(diagram.get("corrections"), {"used": 1, "limit": 2})


if __name__ == "__main__":
    unittest.main()
