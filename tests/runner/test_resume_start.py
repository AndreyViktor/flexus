"""A resumed role is adopted before its evidence repeats: the state reads running at the first gate of the resumption."""
from runner.records.telemetry import Telemetry
from test_resume import ResumeCase


class ResumeStartTests(ResumeCase):
    def test_resumed_role_is_running_at_its_first_gate(self):
        # T136 C1: the reviewer is interrupted, and the gates of the developer commit repeat on resumption.
        self.interrupted((4, "before"))
        seen = []

        def observe(event):
            if not seen and event["event"].startswith("gate"):
                seen.append(self.load()["state"])

        self.records = Telemetry(observer=observe)
        result, _ = self.resume()
        self.assertEqual(result, 0)
        self.assertEqual(seen[:1], ["running"])
