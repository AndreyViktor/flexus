"""Um só painel na máquina: abrir de novo devolve o endereço do painel já aberto."""
import http.client
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/worktrees"))

from runner.machine.state import process_identity  # noqa: E402
from worktree_case import WorktreeCase  # noqa: E402

ADDRESS = re.compile(r"http://127\.0\.0\.1:\d+")


class SinglePanelTests(WorktreeCase):
    """Abrir o painel pelo comando flexus, sem criar outro processo."""

    def setUp(self):
        super().setUp()
        self.init()
        # Registrada antes da primeira abertura: a limpeza encerra o painel mesmo que o teste falhe.
        self.addCleanup(self.stop_panel)

    def stop_panel(self):
        subprocess.run(self.command(self.runtime, "panel", "--stop"), cwd=self.root, env=self.env,
                       capture_output=True, text=True, timeout=25)

    def test_second_open_reuses_the_panel(self):
        first = self.cli(self.runtime, "panel", "--port", "0")
        second = self.cli(self.runtime, "panel", "--port", "0")
        self.assertEqual(ADDRESS.search(first)[0], ADDRESS.search(second)[0])

    def open(self, *options, code=0):
        return self.cli(self.runtime, "panel", "--port", "0", *options, code=code)

    def record(self, name="panel.json"):
        return json.loads((self.dev / ".git/flexus-panel" / name).read_text(encoding="utf-8"))

    def request(self, address, path, body=None, token=None):
        connection = http.client.HTTPConnection(address[len("http://"):], timeout=10)
        self.addCleanup(connection.close)
        headers = {} if body is None else {"Origin": address, "X-Flexus-Token": token,
                                           "Content-Type": "application/json"}
        connection.request("GET" if body is None else "POST", path,
                           None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        return response.status, response.read().decode()

    def overview(self, address):
        status, text = self.request(address, "/api/overview")
        self.assertEqual(status, 200, text)
        return json.loads(text)

    def projects(self, address):
        return {item["path"]: item["id"] for item in self.overview(address)["projects"]}

    def permissions(self, address):
        found = self.overview(address)
        return found["actions"], found["chat"]["enabled"]

    def gone(self, pid):
        self.until(lambda: process_identity(pid) is None, f"o processo {pid} continua vivo")

    def test_one_panel_at_a_time_with_the_active_version_and_what_a_person_allowed(self):
        command = self.command(self.runtime, "panel", "--port", "0")
        calls = [subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True) for _ in range(2)]
        outputs = [call.communicate(timeout=30)[0] for call in calls]
        self.assertEqual([call.returncode for call in calls], [0, 0], outputs)
        address, = {ADDRESS.search(output)[0] for output in outputs}
        self.assertEqual(sum("aberto agora" in output for output in outputs), 1, outputs)
        first = self.record()["pid"]
        self.assertEqual(self.permissions(address), (False, False))
        self.assertEqual(self.overview(address)["version"], self.first)

        self.assertIn(address, self.open("--allow-actions"))
        allowed = self.record()["pid"]
        self.gone(first)
        self.assertEqual(self.permissions(address), (True, False))
        self.open()
        self.assertEqual(self.record()["pid"], allowed)

        revision = self.promote_next()
        self.assertIn(address, self.open())
        self.gone(allowed)
        self.assertNotEqual(self.record()["pid"], allowed)
        self.assertEqual(self.overview(address)["version"], revision)
        self.assertEqual(self.permissions(address), (True, False))

    def sleeping_claude(self):
        program = self.root / "claude"
        program.write_text(f"#!/bin/sh\necho $$ > '{self.root}/session-pid'\nexec sleep 60\n")
        program.chmod(0o700)

    def converse(self):
        """Open the panel with the assistant and leave a session running. Return the PIDs of both."""
        address = ADDRESS.search(self.open("--enable-chat"))[0]
        written = self.root / "session-pid"
        written.unlink(missing_ok=True)
        token = re.search(r'content="([\w-]{43})"', self.request(address, "/")[1])[1]
        status, text = self.request(address, "/api/chat", {
            "project": self.projects(address)[str(self.dev)], "text": "oi", "skill": "explain",
            "model": "claude-haiku-5-5", "effort": "low"}, token)
        self.assertEqual(status, 200, text)
        self.until(lambda: written.exists() and written.read_text().strip(), "a sessão não começou")
        return self.record()["pid"], int(written.read_text())

    def test_stop_and_the_next_open_leave_no_process_behind(self):
        self.sleeping_claude()
        panel, session = self.converse()
        self.cli(self.runtime, "panel", "--stop")
        self.gone(panel)
        self.gone(session)

        panel, session = self.converse()
        os.kill(panel, signal.SIGKILL)
        self.gone(panel)
        self.assertIsNotNone(process_identity(session))
        self.assertIn("aberto agora", self.open())
        self.gone(session)

        self.cli(self.runtime, "panel", "--stop")
        self.assertIn("Não há painel aberto", self.cli(self.runtime, "panel", "--stop"))

    def test_a_process_with_another_identity_is_never_signaled(self):
        other = subprocess.Popen(["sleep", "60"], start_new_session=True)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        process = {"version": "0.1.0", "pid": other.pid, "identity": "outra"}

        def forge():
            folder = self.dev / ".git/flexus-panel"
            (folder / "panel.json").write_text(json.dumps(
                {**process, "port": 8790, "commit": self.first, "code": "x", "actions": True, "chat": True}))
            (folder / "session.json").write_text(json.dumps(process))

        forge()
        self.cli(self.runtime, "panel", "--stop")
        forge()
        address = ADDRESS.search(self.open())[0]
        self.assertIsNone(other.poll())
        self.assertEqual(self.permissions(address), (False, False))

    def test_projects_of_the_machine_appear_and_a_person_hides_them(self):
        address = ADDRESS.search(self.open())[0]
        self.assertEqual(list(self.projects(address)), [str(self.dev)])
        root = self.consumer()
        self.run_consumer(root, "--dry-run", code=0)
        self.assertNotIn(str(root), self.projects(address))
        self.run_consumer(root, code=0)
        name = self.projects(address)[str(root)]
        status, text = self.request(address, "/api/projects")
        self.assertIn(name, [item["id"] for item in json.loads(text)])

        self.cli(self.runtime, "panel", "--hide", str(root))
        self.assertNotIn(str(root), self.projects(address))
        self.assertEqual(self.request(address, f"/api/projects/{name}/status")[0], 404)
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T002")
        self.assertNotIn(str(root), self.projects(address))
        self.cli(self.runtime, "panel", "--show", str(root))
        self.assertEqual(self.projects(address)[str(root)], name)
        self.cli(self.runtime, "panel", "--hide", str(self.root), code=1)

        isolated = self.consumer()
        self.run_consumer(isolated, "--worktree", code=0)
        self.assertEqual(set(self.projects(address)), {str(self.dev), str(root), str(isolated)})
