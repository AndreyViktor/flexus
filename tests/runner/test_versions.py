"""Read the events recorded in each version of the event format, as the cycle wrote them."""
from pathlib import Path
import unittest

from runner import telemetry

FIXTURES = Path(__file__).resolve().parent / "fixtures/events"


class EventFixtureTests(unittest.TestCase):
    def test_0_6_0_gate_and_task_start_are_read(self):
        # C5: the gate and the task_start that the 0.6.0 cycles wrote are refused by load_events today.
        events = telemetry.load_events(FIXTURES / "0.6.0.ndjson")
        self.assertEqual([event["event"] for event in events], ["gate", "task_start"])


if __name__ == "__main__":
    unittest.main()
