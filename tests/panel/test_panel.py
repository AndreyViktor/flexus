from __future__ import annotations

import http.client
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from panel.__main__ import server  # noqa: E402
from panel.data import Source, cycles, runner_active, sessions  # noqa: E402

CYCLE = "20261222T232930-14700"


def event(name, second, **extra):
    return {"event": name, "at": f"2026-12-23T02:00:{second:02d}Z", "cycle": CYCLE, "task": "T001", "role": None, **extra}


OPEN = [event("task_start", 1, purpose="experiment"), event("gate", 2, gate="runner", status="FAIL"),
        event("gate", 3, gate="runner", status="PASS"), event("session", 4, role="tester")]


class CyclesTest(unittest.TestCase):
    def test_open_cycle_follows_the_process(self):
        for alive, expected in ((True, "running"), (False, "lost"), (None, "unknown")):
            with self.subTest(expected):
                found, = cycles(OPEN, [], lambda _: alive)
                self.assertEqual((found["state"], found["role"], found["task"]), (expected, "tester", "T001"))
                self.assertEqual(found["gates"], [{"gate": "runner", "status": "PASS"}])

    def test_ended_cycle_does_not_consult_the_process(self):
        ended = OPEN + [event("cycle_end", 5, result="stopped", cause="delivery")]
        found, = cycles(ended, [], lambda _: self.fail("processo consultado"))
        self.assertEqual((found["state"], found["cause"]), ("stopped", "delivery"))

    @unittest.skipUnless(sys.platform == "darwin", "compara o início do processo só no macOS")
    def test_reused_process_number_is_not_the_runner(self):
        import os
        self.assertIs(runner_active(f"20200101T000000-{os.getpid()}"), False)
        self.assertIs(runner_active(f"20990101T000000-{os.getpid()}"), True)

    def test_invalid_name_is_unknown(self):
        self.assertIsNone(runner_active("sem-processo"))


class CostTest(unittest.TestCase):
    def row(self, reported, estimated):
        from panel.data import PLAIN, VALUES
        value = {"value": None}
        return sessions({"sessions": [{**dict.fromkeys(PLAIN), **dict.fromkeys(VALUES, value),
                                       "cost_usd": {"value": reported}, "estimated_cost_usd": {"value": estimated}}]})[0]

    def test_reported_cost_wins_and_missing_stays_null(self):
        for reported, estimated, expected in ((0.0, 2.0, (0.0, "harness")), (None, 2.0, (2.0, "estimated")),
                                              (None, None, (None, None))):
            row = self.row(reported, estimated)
            self.assertEqual((row["cost"], row["cost_origin"]), expected)


class ServerTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        subprocess.run(["git", "-C", str(self.project), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "inicio"], check=True)
        self.server = server(Source(self.project), 0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def request(self, path, method="GET", **headers):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()

    def test_project_without_records(self):
        status, body = self.request("/api/data")
        self.assertEqual(status, 200, body)
        found = json.loads(body)
        self.assertEqual((found["sessions"], found["cycles"]), ([], []))
        self.assertFalse((self.project / ".git/flexus-runs").exists())

    def test_only_local_reading(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/api/data", Host="example.invalid")[0], 403)
        self.assertEqual(self.request("/../flexus.yaml")[0], 404)
        self.assertEqual(self.request("/api/data", "POST")[0], 501)


if __name__ == "__main__":
    unittest.main()
