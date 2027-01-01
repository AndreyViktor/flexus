"""The local server: what it serves, what it refuses, and projects apart from each other."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from panel_case import CYCLE, ROOT, repository

from panel.__main__ import FILES, STATIC, VIEWS, Panel, server


class ServerTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        self.other = repository(directory.name, "outro/projeto")
        self.panel = Panel([self.project, self.other])
        self.server = server(self.panel, 0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.origin = "http://127.0.0.1:%d" % self.server.server_address[1]

    def request(self, path, method="GET", body=None, **headers):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, response.read(), response

    def post(self, path, body, **changed):
        headers = {"Origin": self.origin, "X-Flexus-Token": self.panel.token, "Content-Type": "application/json",
                   **changed}
        status, content, _ = self.request(path, "POST", json.dumps(body),
                                          **{key: value for key, value in headers.items() if value is not None})
        return status, json.loads(content)

    def test_every_section_answers_for_a_project_without_records(self):
        for view in VIEWS:
            status, body, _ = self.request(f"/api/projects/projeto/{view}")
            self.assertEqual(status, 200, (view, body))
        costs = json.loads(self.request("/api/projects/projeto/costs")[1])
        self.assertEqual([costs[key] for key in ("delivery", "experiment", "all")], [None, None, None])
        # T121 C5: a tela saiu do painel, e o endereço dela também.
        self.assertEqual(self.request("/api/projects/projeto/experiment")[0], 404)
        self.assertIsNone(json.loads(self.request("/api/projects/projeto/tasks/T001")[1])["task"])
        for path in ("cycles", f"cycles/{CYCLE}/T001"):
            status, body, _ = self.request(f"/api/projects/projeto/{path}")
            self.assertEqual((status, json.loads(body)["cycles"]), (200, []), path)
        self.assertFalse((self.project / ".git/flexus-runs").exists())

    def test_the_tabs_of_statistics_answer_with_the_context_package_filter(self):
        # T123 C3: só as cinco leituras de Estatísticas aceitam o filtro, e só com os dois grupos.
        for view in ("costs", "performance", "quality", "comparison", "comparison/tasks",
                     "comparison/tasks/T001/T002", "costs"):
            for condition in ("with", "without"):
                status, body, _ = self.request(f"/api/projects/projeto/{view}?package={condition}")
                self.assertEqual((status, json.loads(body)["package"]["condition"]), (200, condition), view)
        for path in ("costs?package=all", "costs?package=outro", "status?package=with", "tasks?package=without",
                     "costs/T001/T002", "comparison/T001/T002"):
            with self.subTest(path=path):
                self.assertEqual(self.request(f"/api/projects/projeto/{path}")[0], 404)

    def test_pages_that_load_together_are_not_refused(self):
        # Nobody accepts yet, so each connection waits in the queue, as when two pages ask for their modules at once.
        waiting = server(self.panel, 0)
        self.addCleanup(waiting.server_close)
        for _ in range(40):
            self.addCleanup(socket.create_connection(waiting.server_address, timeout=1).close)

    def test_only_local_reading_of_known_paths(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.request("/api/overview", Host="example.invalid")[0], 403)
        for path in ("/../flexus.yaml", "/__main__.py", "/static/app.js", "/index.html", "/api/projects/ausente/status",
                     "/api/projects/projeto", "/api/projects/projeto/refresh", "/api/projects/projeto/tasks/T1",
                     f"/api/projects/projeto/sessions/{CYCLE}/T001/1", "/api/chat/" + "0" * 32,
                     f"/api/projects/projeto/cycles/{CYCLE}", "/api/projects/projeto/cycles/x/T001"):
            self.assertEqual(self.request(path)[0], 404, path)
        self.assertEqual(self.request("/api/overview", "PUT")[0], 501)

    def test_page_has_the_token_and_no_embedded_code(self):
        status, body, response = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(self.panel.token.encode(), body)
        self.assertNotIn("unsafe-inline", response.headers["Content-Security-Policy"])
        self.assertNotRegex(body.decode(), r"<style|<script(?![^>]*src=)|\son\w+=|\sstyle=")

    def test_every_file_that_the_page_uses_is_served(self):
        used = set(re.findall(r'(?:src|href)="(/[^"]+)"', (STATIC / "index.html").read_text()))
        self.assertEqual(used - set(FILES), set())
        served = [file.resolve() for file in FILES.values()]
        for name, path in FILES.items():
            self.assertEqual(self.request(name)[0], 200, name)
            if path.suffix == ".js":
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"innerHTML|insertAdjacentHTML|document\.write|\beval\(", name)
                for wanted in re.findall(r'from "([^"]+)"', text):
                    self.assertIn((path.parent / wanted).resolve(), served, (name, wanted))

    def test_post_requires_origin_token_and_json(self):
        body = {"text": "o teste falhou"}
        self.assertEqual(self.post("/api/skill", body), (200, {"skill": "debug", "words": ["falhou"]}))
        for changed in ({"Origin": None}, {"Origin": "http://example.invalid"}, {"X-Flexus-Token": None},
                        {"X-Flexus-Token": "outro"}, {"Content-Type": "text/plain"}):
            self.assertEqual(self.post("/api/skill", body, **changed)[0], 403, changed)
        self.assertEqual(self.post("/api/skill", [])[0], 400)
        self.assertEqual(self.post("/api/desconhecido", {})[0], 404)
        self.assertEqual(self.post("/api/skill", {"text": "x" * 70000})[0], 413)

    def test_body_without_a_valid_size_or_end_does_not_hold_the_server(self):
        self.assertEqual(self.post("/api/skill", {"text": "oi"}, **{"Content-Length": "\u00b2"})[0], 413)
        with mock.patch("panel.__main__.TIMEOUT", 0.2):
            waiting = server(self.panel, 0)
        self.addCleanup(waiting.server_close)
        self.addCleanup(waiting.shutdown)
        threading.Thread(target=waiting.serve_forever, args=(0.02,), daemon=True).start()
        port = waiting.server_address[1]
        with socket.create_connection(waiting.server_address, timeout=5) as connection:
            connection.sendall((f"POST /api/skill HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                                f"Origin: http://127.0.0.1:{port}\r\nX-Flexus-Token: {self.panel.token}\r\nContent-Type: application/json\r\n"
                                "Content-Length: 50\r\n\r\n{").encode())
            self.assertEqual(connection.recv(100), b"")

    def test_answer_in_progress_ends_with_the_panel(self):
        program = self.project.parent / "claude"
        program.write_text(f"#!/bin/sh\necho $$ > '{self.project.parent}/pid'\nexec sleep 60\n")
        program.chmod(0o755)
        ways = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
        for number in ways:
            with self.subTest(number):
                running = subprocess.Popen(
                    [sys.executable, "-B", "-m", "panel", "--project-dir", str(self.project), "--port", "0",
                     "--enable-chat"], cwd=ROOT,
                    # As in a terminal: a suite in the background would leave some of them ignored.
                    preexec_fn=lambda: [signal.signal(way, signal.SIG_DFL) for way in ways],
                    stdout=subprocess.PIPE, text=True,
                    env={**os.environ, "PATH": f"{program.parent}{os.pathsep}{os.environ['PATH']}"})
                self.addCleanup(running.stdout.close)
                self.addCleanup(running.kill)
                self.origin = re.search(r"http://[\d.:]+", running.stdout.readline())[0]
                host, port = self.origin[len("http://"):].split(":")
                self.server = mock.Mock(server_address=(host, int(port)))
                page = self.request("/")[1].decode()
                self.panel.token = re.search(r'content="([\w-]{43})"', page)[1]
                pid = self.project.parent / "pid"
                pid.unlink(missing_ok=True)
                self.assertEqual(self.post("/api/chat", {"project": "projeto", "text": "oi", "skill": "explain",
                                                         "model": "claude-haiku-5-5", "effort": "low"})[0], 200)
                limit = time.monotonic() + 10
                while not (pid.exists() and pid.read_text().strip()) and time.monotonic() < limit:
                    time.sleep(0.02)
                running.send_signal(number)
                self.assertEqual(running.wait(10), 0)
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(pid.read_text()), 0)

    def test_listed_projects_change_without_a_restart_and_keep_their_names(self):
        listed = []
        panel = Panel(lambda: list(listed))
        self.assertEqual(panel.overview()["projects"], [])
        missing = self.project.parent / "sumiu"
        listed += [self.project, missing]
        self.assertEqual([item["id"] for item in panel.overview()["projects"]], ["projeto"])
        listed[:] = [self.other]
        self.assertEqual([item["id"] for item in panel.overview()["projects"]], ["projeto-2"])
        self.assertIsNone(panel.get("/api/projects/projeto/status"))
        listed.append(self.project)
        self.assertEqual({item["id"] for item in panel.get("/api/projects")}, {"projeto", "projeto-2"})

    def test_actions_and_chat_are_off_by_default(self):
        for path in ("/api/action", "/api/chat", "/api/chat/stop"):
            self.assertEqual(self.post(path, {"project": "projeto", "action": "pause", "text": "oi"})[0], 409, path)
        found = json.loads(self.request("/api/overview")[1])
        self.assertEqual((found["actions"], found["chat"]["enabled"]), (False, False))

    def test_preparations_of_an_unknown_project_or_role_are_refused(self):
        tester = {"model": "claude-opus-5-5", "effort": "low"}
        change = {"base": {"tester": tester}, "critical": {"tester": tester}}
        self.assertEqual(self.post("/api/propose", {"project": "projeto", "changes": change})[0], 200)
        self.assertFalse((self.project / "flexus.yaml").exists())
        for body in ({"project": "ausente", "changes": change}, {"project": ["projeto"], "changes": change},
                     {"project": "projeto", "changes": {"base": {"outro": tester}}}, {"project": "projeto"}):
            self.assertEqual(self.post("/api/propose", body)[0], 400, body)
        self.assertEqual(self.post("/api/context", {"project": "projeto", "skill": "explain", "text": "oi"}),
                         (200, {"data": ""}))

    def test_projects_are_separate_and_a_broken_one_does_not_hide_the_others(self):
        runs = self.other / ".git/flexus-runs"
        runs.mkdir()
        (runs / f"{CYCLE}.events.ndjson").write_text('{"event": "desconhecido"}\n')
        found = json.loads(self.request("/api/projects")[1])
        self.assertEqual([row["id"] for row in found], ["projeto", "projeto-2"])
        self.assertIsNone(found[0]["error"])
        self.assertTrue(found[1]["error"])
        self.assertEqual(self.request("/api/projects/projeto/status")[0], 200)
        self.assertEqual(self.request("/api/projects/projeto-2/status")[0], 500)


if __name__ == "__main__":
    unittest.main()
