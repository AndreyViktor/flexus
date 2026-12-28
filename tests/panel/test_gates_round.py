"""The gates of an open round, as the panel shows them while they run."""
from __future__ import annotations

import unittest

from panel_case import DEVELOPER, event

from panel import live

COMMIT = "a" * 40
START = event("task_start", 0, purpose="implementation", task_attempt=1)
OPEN = [START, event("session", 1, role=DEVELOPER, session=1)]


def cycle(events):
    found, = live.cycles(events, [], lambda _: True, None)
    return found


class OpenRoundGatesTest(unittest.TestCase):
    def test_each_gate_of_an_open_round_has_its_situation(self):
        # T106 C2: one gate has passed, one runs since minute 6 and one still waits for its turn.
        events = [*OPEN,
                  event("gates_open", 3, gate_stage="task", commit=COMMIT, red=False,
                        gates=["stable", "lint", "unit"]),
                  event("gate_provisional", 5, gate_stage="task", commit=COMMIT, gate="stable", status="PASS",
                        seconds=120.0),
                  event("gate_start", 6, gate_stage="task", commit=COMMIT, gate="lint")]
        round_ = cycle(events)["round"] or {}
        self.assertEqual({item["gate"]: item["state"] for item in round_.get("gates", [])},
                         {"stable": "passed", "lint": "running", "unit": "waiting"})


if __name__ == "__main__":
    unittest.main()
