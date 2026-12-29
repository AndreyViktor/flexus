"""Gates of the cycle, recoveries, raw output and the evidence they require."""
import json
from datetime import date, timedelta
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
import unittest

from jsonschema import Draft202012Validator

from panel.source import Source
from runner import telemetry
from runner.status import open_round

from worktree_case import BACKLOG, CATALOG, GATE, ORPHAN_SECONDS, ROLES, WorktreeCase

STATUS_SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "status-0.5.0.schema.json"


# Added to the simulated agent: run the line of the prompt on the commit of the session and compare the project and the
# runtime before and after it.
CHECK = r"""
import shlex
import stat
import hashlib


def snapshot():
    common = Path(subprocess.check_output(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                          text=True).strip())
    found = {}
    for root in {Path.cwd(), common.parent, fixture / "usuario" / ".flexus" / "runtime"}:
        for path in [root, *root.rglob("*")]:
            info = path.lstat()
            content = hashlib.sha256(path.read_bytes()).hexdigest() if stat.S_ISREG(info.st_mode) else None
            found[str(path)] = (info.st_mode, info.st_mtime_ns, content)
    return common, found


line = re.search(r"^Conferência da entrega: (.+)$", prompt, re.M)[1]
common = snapshot()[0]
deadline = time.monotonic() + ORPHAN_SECONDS
# The Runner records the ID of the session when it reads the first event, and then only waits.
while not any(json.loads(state.read_text())["task"].get("session") == session
              for state in common.glob("**/flexus-state/current.json")):
    assert time.monotonic() < deadline
    time.sleep(0.05)
# A tracked file with a newer time makes git status rewrite the index, unless the command forbids it.
os.utime("docs/TASKS.md")
before = snapshot()[1]
done = subprocess.run(shlex.split(line), capture_output=True, text=True)
after = snapshot()[1]
with (fixture / "checks.jsonl").open("a") as log:
    print(json.dumps({"role": role, "code": done.returncode, "output": done.stdout + done.stderr,
                      "before": shlex.split(line)[-1],
                      "parent": subprocess.check_output(["git", "rev-parse", "HEAD^"], text=True).strip(),
                      "changed": sorted(path for path in {*before, *after} if before.get(path) != after.get(path))}),
          file=log)
"""


class CycleGateTests(WorktreeCase):
    """Gates of the cycle, recoveries, raw output and the evidence they require."""

    def test_failed_pinned_gate_stops_before_next_session(self):
        self.init()
        (self.root / "break-gate").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", "--recoveries", "0", code=1)
        self.assertIn("Gate stable falhou", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3])
        self.assertIn("T002 | TODO", (self.dev / BACKLOG).read_text())
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        retry = self.cli(self.runtime, "run", "--harness", "codex", code=1)
        self.assertIn("IN_PROGRESS", retry)
        self.assertEqual(len(self.prompts()), 3)

    def test_recoverable_developer_gate_failure_uses_authorized_session(self):
        self.init()
        (self.root / "flaky-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "1")
        self.assertEqual([record["role"] for record in self.prompts()],
                         ["technical_planner", "tester", "developer", "developer", "reviewer"])
        self.assertIn("| T001 | DONE |", (self.dev / BACKLOG).read_text())

    def recoveries_line(self, output):
        lines = [line for line in output.splitlines() if line.startswith("Recuperações automáticas:")]
        self.assertEqual(len(lines), 1, output)
        return lines[0]

    def test_default_recoveries_correct_an_incomplete_declaration_and_a_failed_gate(self):
        # C1: without --recoveries, the first developer session alters an existing test without declaring it,
        # the second declares it and fails the gate, and the third passes.
        self.init()
        (self.root / "undeclared-test").touch()
        (self.root / "flaky-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.assertEqual([record["role"] for record in self.prompts()],
                         ["technical_planner", "tester", "developer", "developer", "developer", "reviewer"])
        self.assertIn("| T001 | DONE |", (self.dev / BACKLOG).read_text())
        self.assertEqual(self.execution()["cycle"]["authorizations"]["recoveries"], 2)

    def test_default_stops_a_repeated_failure_with_one_recovery_left(self):
        # C4: the same gate failure in two developer sessions stops the cycle with one recovery left.
        self.init()
        (self.root / "break-gate").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", code=1)
        self.assertIn("sem progresso", output)
        self.assertIn("T001 · developer · sessões 2 · recuperações 1", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ["developer"])
        self.assertIn("T001 | IN_PROGRESS", (self.dev / BACKLOG).read_text())

    def test_recoveries_source_count_and_profile_cap_are_shown_and_recorded(self):
        # C2 and C3: each origin of the number, in the preview and in the start, and the profile cap.
        self.init()
        cases = (
            (None, (), 2, "padrão"),
            (3, (), 3, "flexus.yaml"),
            (0, (), 0, "flexus.yaml"),
            (None, ("--recoveries", "0"), 0, "--recoveries"),
            (None, ("--recoveries", "3"), 3, "--recoveries"),
            (3, ("--recoveries", "0"), 0, "--recoveries"),
            (0, ("--recoveries", "1"), 1, "--recoveries"),
        )
        for setting, options, expected, origin in cases:
            with self.subTest(setting=setting, options=options):
                text = f'runtime: "{self.first}"\n' + ("" if setting is None else f"recoveries: {setting}\n")
                root = self.consumer(files={"flexus.yaml": text})
                count = f"até {expected} por tarefa" if expected else "desligadas"
                for extra in (("--dry-run",), ()):
                    line = self.recoveries_line(self.run_consumer(root, *options, *extra, code=0))
                    self.assertIn(count, line)
                    self.assertIn(f"({origin})", line)
                self.assertEqual(self.execution(root)["cycle"]["authorizations"]["recoveries"], expected)
        root = self.consumer(files={"flexus.yaml": f'runtime: "{self.first}"\nworkflows:\n  standard:\n'
                                                   '    recoveries: 1\n'})
        self.assertIn("até 1", self.recoveries_line(self.run_consumer(root, "--recoveries", "3", "--dry-run", code=0)))

    def test_repeated_gate_failure_stops_with_recoveries_left(self):
        self.init()
        (self.root / "break-gate").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", "--recoveries", "3", code=1)
        self.assertIn("sem progresso", output)
        self.assertIn("T001 · developer · sessões 2 · recuperações 1", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ["developer"])
        self.assertIn("T001 | IN_PROGRESS", (self.dev / BACKLOG).read_text())
        self.assertIn("T002 | TODO", (self.dev / BACKLOG).read_text())
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")

    def test_recoveries_outside_the_limit_are_refused_before_any_session(self):
        self.init()
        for value in ("-1", "4"):
            output = self.cli(self.runtime, "run", "--harness", "codex", "--recoveries", value, code=1)
            self.assertIn("--recoveries deve estar entre 0 e 3", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_raw_output_needs_a_request_and_secrets_are_always_masked(self):
        secret = self.env["FLEXUS_FAKE_TOKEN"] = "segredo-ficticio-123"
        speaking = "import os; print('SAIDA-DO-GATE', os.environ.get('FLEXUS_FAKE_TOKEN')); "
        self.gates("stable", speaking + GATE)
        self.first = self.commit("gate com saída")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        (self.root / "speak").touch()
        (self.root / "flaky-gate").touch()
        records = self.dev / ".git/flexus-runs"
        markers = ("MENSAGEM-DO-AGENTE", "STDERR-DO-AGENTE", "SAIDA-DO-GATE")

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "1")
        metrics, = records.glob("*.jsonl")
        for marker in (*markers, secret):
            self.assertNotIn(marker, output + metrics.read_text())
        self.assertEqual(len(metrics.read_text().splitlines()), 5)
        events, = records.glob("*.events.ndjson")
        self.assertLessEqual({"gate", "red", "recovery", "task_end", "cycle_end"},
                             {event["event"] for event in telemetry.load_events(events)})

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T002", "--logs")
        log, = records.glob("*.log")
        self.assertIn(str(log), output)
        for marker in markers:
            self.assertNotIn(marker, output)
            self.assertIn(f"{marker} [MASCARADO]", log.read_text())
        self.assertNotIn(secret, output + log.read_text())

        self.write(BACKLOG, (self.dev / BACKLOG).read_text() + "| T003 | TODO | — | third | evidence |\n")
        self.commit("nova tarefa")
        (self.root / "api-error").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T003", "--logs", code=1)
        self.assertIn("401 [MASCARADO]", output)
        self.assertIn("T003 · technical_planner · sessões 1", output)
        for path in records.iterdir():
            self.assertNotIn(secret, path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for path in records.glob("*.events.ndjson"):
            for absent in ("SAIDA-DO-GATE", "ERRO-DA-API", "MASCARADO"):
                self.assertNotIn(absent, path.read_text())
            self.assertEqual(telemetry.load_events(path)[-1]["event"], "cycle_end")
        self.assertEqual(records.stat().st_mode & 0o777, 0o700)
        self.assertNotIn(secret, (self.root / "prompts.jsonl").read_text())
        for checkout in (self.dev, self.runtime):
            self.assertEqual(self.git(checkout, "status", "--porcelain", "--ignored"), "")

    def test_gate_events_record_the_waiver_and_the_diagnostic_mode(self):
        expires = (date.today() + timedelta(days=30)).isoformat()
        failing = ["-c", "raise SystemExit(5)"]
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", GATE]},
            {"id": "flaky", "python": failing, "exceptions": "allowed"},
            {"id": "advisory", "python": failing + ["# diagnóstico"], "mode": "diagnostic"}],
            "exceptions": [{"gate": "flaky", "reason": "fornecedor fora do ar", "expires": expires}]}))
        self.first = self.commit("gates com exceção e diagnóstico")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        events, = (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
        gate_events = [event for event in telemetry.load_events(events)
                       if event["event"] == "gate" and event["gate"] in ("flaky", "advisory")]
        self.assertTrue(gate_events)
        for event in gate_events:
            expected = ((True, expires, True) if event["gate"] == "flaky" else (False, None, False))
            self.assertEqual((event["excused"], event["waiver_expires"], event["required"]), expected)
        self.assertEqual({event["gate"] for event in gate_events}, {"flaky", "advisory"})

    def test_missing_evidence_stops_before_next_session(self):
        self.init()
        (self.root / "omit-evidence").touch()
        for _ in range(2):
            output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", code=1)
            self.assertIn("Gate task-evidence não encontrou", output)
            self.assertIn("T001", output)
            self.assertNotIn("T001: DONE", output)
            self.assertEqual(len(self.prompts()), 4)

    def test_prompt_lists_only_required_task_gates(self):
        passing = {"python": ["-c", "pass"]}
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", GATE]}, {"id": "hint", "mode": "diagnostic", **passing},
            {"id": "package", "stages": ["release"], **passing}]}))
        self.first = self.commit("catálogo completo")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "codex")
        self.assertIn("Gates obrigatórios do runtime: diff-check, task-evidence, stable\n", self.prompts()[0]["prompt"])
        self.assertIn("fora da etapa task", output)

    def test_each_session_checks_its_delivery_without_writing(self):
        self.init()
        self.change_agent("print(json.dumps(events[1]), flush=True)",
                          CHECK.replace("ORPHAN_SECONDS", str(ORPHAN_SECONDS)) + "print(json.dumps(events[1]), flush=True)")
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T002", "--worktree")
        checks = [json.loads(line) for line in (self.root / "checks.jsonl").read_text().splitlines()]
        prompts = self.prompts()
        self.assertEqual([check["role"] for check in checks], ROLES * 2)
        self.assertEqual({record["harness"] for record in prompts}, {"codex", "claude"})
        for check, record in zip(checks, prompts):
            self.assertEqual((check["code"], check["changed"]), (0, []), check["output"])
            self.assertEqual(check["before"], check["parent"])
            self.assertIn("`Conferência da entrega`, run that command as your last step", record["prompt"])
            self.assertFalse([arg for arg in record["args"] if "_check" in arg])

    def test_context_builder_is_off_by_default_and_recorded_when_chosen(self):
        self.init()
        self.stop_at_gate()
        plain = self.prompts()
        self.assertNotIn("context_builder", self.execution()["cycle"])
        self.assertTrue(all("## Contexto inicial do Runner" not in record["prompt"] for record in plain))
        self.assertIn("--context-builder", self.cli(self.runtime, "run", "--resume", "--context-builder", code=1))
        self.cli(self.runtime, "cancel", "--reason", "scope")
        (self.root / "prompts.jsonl").unlink()
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--context-builder", "--recoveries", "0",
                 code=1)
        (self.root / "break-gate").unlink()
        self.assertIs(self.execution()["cycle"]["context_builder"], True)
        packaged = self.prompts()
        self.assertEqual([record["role"] for record in packaged], [record["role"] for record in plain])
        # The planner starts from the same commit in both cycles, so its prompt only gains the package at the end.
        self.assertTrue(packaged[0]["prompt"].startswith(plain[0]["prompt"] + "\n\n## Contexto inicial do Runner\n"))
        for record in packaged:
            self.assertIn("## Contexto inicial do Runner", record["prompt"])
            self.assertIn("· regra obrigatória", record["prompt"])
    def test_previous_attempts_need_context_builder_and_mark_the_task_not_comparable(self):
        self.init()
        self.assertIn("--context-builder", self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001",
                                                    "--previous-attempts", code=1))
        self.stop_at_gate()
        self.assertIn("--previous-attempts", self.cli(self.runtime, "run", "--resume", "--previous-attempts", code=1))
        self.cli(self.runtime, "cancel", "--reason", "scope")
        (self.root / "prompts.jsonl").unlink()
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        # The ref that a stop with partial work keeps for the first attempt.
        self.git(self.dev, "update-ref", "refs/flexus/attempts/T001-1", self.first)
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--context-builder",
                 "--previous-attempts", code=1)
        (self.root / "break-gate").unlink()
        self.assertIs(self.execution()["cycle"]["previous_attempts"], True)
        for record in self.prompts():
            self.assertIn("refs/flexus/attempts/T001-1: tentativa anterior, consulta autorizada", record["prompt"])
        starts = [json.loads(line) for path in (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
                  for line in path.read_text(encoding="utf-8").splitlines() if '"task_start"' in line]
        self.assertIn(False, [start["comparable"] for start in starts])

    def test_planning_document_commit_reuses_the_promoted_pass(self):
        # T101 C1 and C3: a commit that only changes a planning document reuses the PASS of the promoted commit.
        self.init()
        self.write("docs/ROADMAP.md", "roteiro\n")
        self.commit("docs(T101): planejar")

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")

        before = output.split("] T001", 1)[0]
        self.assertEqual(re.findall(r"PASS reaproveitado de ([0-9a-f]{12})", before), [self.first[:12]])

    def reused_before(self, output, task="T001"):
        """Commits of the passes reused before the first task of the cycle opens."""
        self.assertIn(f"] {task}", output)
        return re.findall(r"PASS reaproveitado de ([0-9a-f]{12})", output.split(f"] {task}", 1)[0])

    def initial_round(self):
        """A cycle that stops at its first session, so only the gates of the initial commit ran."""
        (self.root / "api-error").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", code=1)
        (self.root / "api-error").unlink()
        return output

    def restart(self):
        """Drop the cycle and its records, keeping those of the promotion."""
        self.fresh()
        shutil.rmtree(self.dev / ".git/flexus-runs", ignore_errors=True)

    def test_commits_outside_the_planning_documents_run_the_gate_again(self):
        # T101 C1: code, test, configuration and catalog.
        self.init()
        cases = {"code": {"codigo.py": "x = 1\n"}, "test": {"tests/x": "x\n", "done/x": "x\n"},
                 "configuration": {"flexus.yaml": "{}\n"}, "catalog": {CATALOG: (self.dev / CATALOG).read_text() + "\n"}}
        for name, files in cases.items():
            with self.subTest(name=name):
                self.restart()
                for path, text in files.items():
                    self.write(path, text)
                self.commit(f"chore(T101): {name}")
                output = self.initial_round()
                self.assertIn("] T001", output)
                self.assertNotIn("PASS reaproveitado", output)

    def test_the_record_the_terminal_and_status_name_the_reused_commit(self):
        # T101 C5 and C6: verifiers always run.
        self.init()
        self.write("docs/ROADMAP.md", "roteiro\n")
        self.commit("docs(T101): planejar")

        output = self.initial_round()

        self.assertEqual(self.reused_before(output), [self.first[:12]])
        reused, = [event for event in self.rounds_of(self.dev) if event["event"] == "gate" and event["reused_from"]]
        self.assertEqual((reused["gate"], reused["reused_from"], reused["duration_seconds"], reused["task"]),
                         ("stable", self.first, None, None))
        ran = {event["gate"] for event in self.rounds_of(self.dev)
               if event["event"] == "gate" and event["duration_seconds"] is not None}
        self.assertEqual(ran, {"diff-check", "task-evidence"})
        self.assertIn(f"stable PASS reaproveitado de {self.first[:12]}", self.cli(self.runtime, "status"))
        status = json.loads(self.cli(self.runtime, "status", "--json"))
        Draft202012Validator(json.loads(STATUS_SCHEMA.read_text(encoding="utf-8"))).validate(status)
        self.assertIn(("stable", self.first),
                      [(gate["gate"], gate["reused_from"]) for gate in status["execution"]["gates"]])

    def test_the_pass_of_another_task_and_cycle_is_reused(self):
        # T101 C3
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        finished = self.git(self.dev, "rev-parse", "HEAD")

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T002")

        self.assertEqual(self.reused_before(output, "T002"), [finished[:12]])

    def test_missing_or_unreadable_records_and_another_node_run_everything(self):
        # T101 C4
        version = self.root / "node-version"
        version.write_text("v1")
        self.scheduler("node", f"cat '{version}'")
        self.init()
        self.write("docs/ROADMAP.md", "roteiro\n")
        self.commit("docs(T101): planejar")
        head = self.git(self.dev, "rev-parse", "HEAD")
        self.assertEqual(self.reused_before(self.initial_round()), [self.first[:12]])

        def again():
            self.restart()
            self.git(self.dev, "reset", "-q", "--hard", head)

        again()
        version.write_text("v2")
        self.assertEqual(self.reused_before(self.initial_round()), [])
        version.write_text("v1")
        again()
        broken = self.dev / ".git/flexus-runs/20000101T000000-1.events.ndjson"
        broken.parent.mkdir(exist_ok=True)
        broken.write_text("{quebrado}\n")
        output = self.initial_round()
        self.assertEqual(self.reused_before(output), [])
        self.assertIn(f"registro ilegível {broken.name}", output)
        again()
        shutil.rmtree(self.dev / ".git/flexus-promotions")
        self.assertEqual(self.reused_before(self.initial_round()), [])

    def test_a_promotion_records_its_failures_and_never_reuses(self):
        # T101 C6
        self.init()
        self.write("docs/ROADMAP.md", "roteiro\n")
        self.commit("docs(T101): planejar")
        self.assertNotIn("PASS reaproveitado", self.cli(self.runtime, "promote"))
        self.write("fail-gate", "x\n")
        failing = self.commit("chore(T101): reprovar")
        self.assertNotIn("PASS reaproveitado", self.cli(self.runtime, "promote", code=1))
        results = [(event["commit"], event["status"])
                   for path in sorted((self.dev / ".git/flexus-promotions").glob("*.events.ndjson"))
                   for event in telemetry.load_events(path) if event["gate"] == "stable"]
        self.assertIn((failing, "FAIL"), results)
        self.assertEqual(len(results), 3)

    def test_a_consumer_never_reuses_at_the_start(self):
        # T101 C6
        self.init()
        consumer = self.consumer()
        for title in ("primeiro", "segundo"):
            (consumer / "docs/ROADMAP.md").write_text(f"{title}\n")
            self.git(consumer, "add", ".")
            self.git(consumer, "commit", "-qm", f"docs(T101): {title}")
            output = self.cli(self.runtime, "run", "--project-dir", str(consumer), "--harness", "codex",
                              "--tasks", "T001" if title == "primeiro" else "T002")
            self.assertNotIn("PASS reaproveitado", output.split("] T00", 1)[0])

    def test_a_consumer_reuses_the_pass_of_the_same_commit_at_the_start(self):
        # T103 C1: a consumer that starts another cycle at the commit whose gates already passed reuses them.
        self.init()
        consumer = self.consumer()
        (self.root / "api-error").touch()
        self.run_consumer(consumer)
        (self.root / "api-error").unlink()
        commit = self.git(consumer, "rev-parse", "HEAD")

        output = self.run_consumer(consumer, code=0)

        self.assertEqual(self.reused_before(output), [commit[:12]])
        reused, = [event for event in self.rounds_of(consumer) if event["event"] == "gate"
                   and event["gate"] == "stable" and event["task"] is None and event["reused_from"]]
        self.assertEqual((reused["reused_from"], reused["repeated"]), (commit, False))

        # The commit on which the first task ended is where the next one starts.
        finished = self.git(consumer, "rev-parse", "HEAD")
        output = self.cli(self.runtime, "run", "--project-dir", str(consumer), "--harness", "codex",
                          "--tasks", "T002")
        self.assertEqual(self.reused_before(output, "T002"), [finished[:12]])

    def timed_consumers(self, count):
        """Consumers whose gate records its rounds and holds those of the projects listed in gate-hold."""
        self.rounds, hold = self.root / "rounds", self.root / "gate-hold"
        hold.write_text("")
        code = (f"import os, time; from pathlib import Path; hold = Path({str(hold)!r}); "
                f"log = Path({str(self.rounds)!r}); log.open('a').write(f'start {{os.getcwd()}}\\n'); "
                f"end = time.monotonic() + {ORPHAN_SECONDS}\n"
                "while os.getcwd() in hold.read_text().splitlines() and time.monotonic() < end: time.sleep(0.05)\n"
                f"log.open('a').write(f'end {{os.getcwd()}}\\n'); {GATE}")
        self.init()
        return [self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]}])) for _ in range(count)]

    def hold_gates(self, *roots):
        """Replace the list in one step: a gate that read a half written file would leave its wait."""
        new = self.root / "gate-hold.new"
        new.write_text("\n".join(map(str, roots)))
        new.replace(self.root / "gate-hold")

    def started(self):
        return self.rounds.read_text().splitlines() if self.rounds.exists() else []

    def waits(self, root):
        return [event for path in (root / ".git/flexus-runs").glob("*.events.ndjson")
                for event in telemetry.load_events(path) if event["event"] == "gate_wait"]

    def test_rounds_of_gates_of_different_executions_take_turns(self):
        first, second = self.timed_consumers(2)
        (self.root / "gate-hold").write_text(str(first))
        with self.background(first) as (holder, _):
            self.until(lambda: f"start {first}" in self.started(), "o gate do primeiro não começou")
            with self.background(second) as (waiter, log):
                self.until(lambda: "Aguardando vez" in log.read_text(), "o segundo não esperou a vez")
                self.assertNotIn(f"start {second}", self.started())
                # Held long enough to exceed the gate of the second execution, even when Python starts slowly.
                time.sleep(5)
                self.hold_gates()
                self.ended(holder, 0, log)
                self.ended(waiter, 0, log)
        lines = self.started()
        for start, end in zip(lines[::2], lines[1::2]):
            self.assertEqual(start.replace("start", "end", 1), end, lines)
        waited = self.waits(second)[0]
        self.assertGreaterEqual(waited["duration_seconds"], 1)
        events, = (second / ".git/flexus-runs").glob("*.events.ndjson")
        first_gate = next(event for event in telemetry.load_events(events)
                          if event["event"] == "gate" and event["gate"] == "stable")
        self.assertLess(first_gate["duration_seconds"], waited["duration_seconds"])

    def test_a_higher_limit_runs_rounds_together_and_a_lone_execution_records_no_wait(self):
        first, second = self.timed_consumers(2)
        self.cli(self.runtime, "limits", "--gates", "2")
        (self.root / "gate-hold").write_text(f"{first}\n{second}")
        with self.background(first) as (one, _), self.background(second) as (two, _):
            self.until(lambda: {f"start {first}", f"start {second}"} <= set(self.started()),
                       "as rodadas não se cruzaram")
            self.assertFalse([line for line in self.started() if line.startswith("end")])
            self.hold_gates()
            self.ended(one, 0)
            self.ended(two, 0)
        self.assertEqual(self.waits(first) + self.waits(second), [])

    def test_an_abrupt_end_frees_the_turn_of_gates(self):
        first, second, third = self.timed_consumers(3)
        hold = self.root / "gate-hold"
        hold.write_text(str(first))
        try:
            with self.background(first) as (holder, _):
                self.until(lambda: f"start {first}" in self.started(), "o gate do primeiro não começou")
                with self.background(second) as (waiter, log):
                    self.until(lambda: "Aguardando vez" in log.read_text(), "o segundo não esperou a vez")
                    os.killpg(waiter.pid, signal.SIGKILL)
                    waiter.wait()
                # The process of the gate has its own session and outlives the Runner that held the turn.
                os.killpg(holder.pid, signal.SIGKILL)
                holder.wait()
                self.assertNotIn(f"end {first}", self.started())
                self.run_consumer(third, code=0)
                self.assertNotIn(f"end {first}", self.started())
        finally:
            self.hold_gates()
        # The orphan gate still runs in the folder of the fixture until it sees the release.
        self.until(lambda: f"end {first}" in self.started(), "o gate órfão não terminou")

    def test_an_open_round_is_recorded_while_its_gate_is_held(self):
        # C1: the opening of the round is in the cycle file while its gate is still held after the planner.
        self.init()
        hold, started = self.root / "gate-hold", self.root / "gate-started"
        hold.write_text("")
        code = (f"import time; from pathlib import Path; hold = Path({str(hold)!r}); "
                f"handoff = Path('docs/handoffs/T001/1-technical_planner.json'); "
                f"handoff.exists() and Path({str(started)!r}).touch()\n"
                "while hold.exists() and handoff.exists(): time.sleep(0.05)\n" + GATE)
        consumer = self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]}]))
        with self.background(consumer) as (controller, log):
            self.until(started.exists, "o gate não começou")
            commit = self.git(consumer, "rev-parse", "HEAD")
            records = [json.loads(line) for path in (consumer / ".git/flexus-runs").glob("*.events.ndjson")
                       for line in path.read_text(encoding="utf-8").splitlines()]
            opened = [(record["gate_stage"], record["commit"], record["gates"])
                      for record in records if record["event"] == "gates_open"]
            if not opened:
                self.fail("a abertura da rodada não foi gravada enquanto o gate estava preso")
            # The round of the initial commit also recorded its opening, flushed when the task opened.
            self.assertEqual(opened[-1], ("task", commit, ["stable"]))
            # The first round held after the planner is the confirmation of RED, whose gate has already started (T106 C1).
            self.assertEqual([(record["event"], record.get("red"), record.get("gate")) for record in records[-2:]],
                             [("gates_open", True, None), ("gate_start", None, "stable")])
            hold.unlink()
            self.ended(controller, 0, log)


    def test_the_opening_of_a_cycle_is_recorded_while_its_first_gates_are_held(self):
        # T100 C1: cycle_start and the provisional result of a quick gate reach the file before any task opens.
        self.init()
        hold = self.root / "gate-hold"
        hold.write_text("")
        code = (f"import time; from pathlib import Path; hold = Path({str(hold)!r})\n"
                "while hold.exists(): time.sleep(0.05)\n" + GATE)
        consumer = self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]},
                                                      {"id": "quick", "python": ["-c", "pass"]}]))

        def recorded():
            return [json.loads(line) for path in (consumer / ".git/flexus-runs").glob("*.events.ndjson")
                    for line in path.read_text(encoding="utf-8").splitlines()]

        def quick_recorded():
            return any(event.get("event") == "gate_provisional" and event.get("gate") == "quick"
                       for event in recorded())

        with self.background(consumer) as (controller, log):
            self.until(quick_recorded, "o gate rápido não foi gravado enquanto o inicial estava preso")
            self.assertTrue(quick_recorded(), "o gate rápido não foi gravado enquanto o inicial estava preso")
            names = [event["event"] for event in recorded()]
            self.assertEqual(names[0], "cycle_start")
            self.assertLessEqual({"queue", "next", "limit"}, set(recorded()[0]))
            self.assertIn("gates_open", names)
            self.assertNotIn("task_start", names)
            hold.unlink()
            self.ended(controller, 0, log)

    def shown_check(self, root):
        """The check as status, its JSON and the panel show it, which have to agree."""
        text = self.cli(self.runtime, "status", "--project-dir", str(root))
        document = json.loads(self.cli(self.runtime, "status", "--json", "--project-dir", str(root)))
        Draft202012Validator(json.loads(STATUS_SCHEMA.read_text(encoding="utf-8"))).validate(document)
        source = Source(root)
        source.refresh()
        panel = source.status()
        check, = panel["checks"]
        self.assertEqual((document["execution"], document["check"]["state"], document["check"]["next"]),
                         (None, check["state"], check["task"]))
        self.assertIsNone(panel["execution"])
        self.assertIn("Conferência do projeto", text)
        return text, document["check"]

    def held_opening(self):
        """A consumer whose initial gates are held while the hold file exists."""
        self.init()
        self.hold = self.root / "gate-hold"
        self.hold.write_text("")
        code = (f"import time; from pathlib import Path; hold = Path({str(self.hold)!r}); "
                "started = any(Path('docs/handoffs').glob('*/*.json'))\n"
                "while hold.exists() and not started: time.sleep(0.05)\n" + GATE)
        return self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]},
                                                  {"id": "quick", "python": ["-c", "pass"]}]))

    def quick_done(self, root):
        # The name of a cycle starts with its moment, and the order of a glob is not that of the cycles.
        paths = sorted((root / ".git/flexus-runs").glob("*.events.ndjson"))
        last = telemetry.load_events(paths[-1])[-1:] if paths else []
        return any(event["event"] == "gate_provisional" and event["gate"] == "quick" for event in last)

    def test_status_and_panel_show_the_check_and_not_the_previous_cycle(self):
        # T100 C2 and C7
        consumer = self.held_opening()
        self.cli(self.runtime, "run", "--project-dir", str(consumer), "--harness", "codex", "--dry-run")
        self.assertFalse((consumer / ".git/flexus-runs").exists())
        for task, usual in (("T001", False), ("T002", True)):
            with self.subTest(task=task):
                self.hold.write_text("")
                for path in (consumer / "docs/handoffs").glob("*/*.json"):
                    self.git(consumer, "rm", "-q", str(path.relative_to(consumer)))
                if usual:
                    self.git(consumer, "commit", "-qm", "chore(T001): retirar handoffs do consumidor")
                log = self.root / "opening.log"
                command = self.command(self.runtime, "run", "--project-dir", str(consumer), "--harness", "codex",
                                       "--tasks", task)
                with log.open("w") as output, subprocess.Popen(command, cwd=self.root, env=self.env, stdout=output,
                                                              stderr=subprocess.STDOUT,
                                                              start_new_session=True) as controller:
                    try:
                        try:
                            self.until(lambda: self.quick_done(consumer), "o gate rápido não terminou")
                            text, check = self.shown_check(consumer)
                            self.assertEqual((check["state"], check["next"], check["pending"]),
                                             ("running", task, ["stable"]))
                            self.assertIn(f"Próxima tarefa: {task}", text)
                            self.assertIn("Faltam: stable", text)
                            self.assertEqual(check["usual"] is not None, usual)
                        finally:
                            self.hold.unlink()
                        self.ended(controller, 0, log)
                    finally:
                        if controller.poll() is None:
                            self.kill_held_cycle(controller, consumer / ".git/flexus-state/current.json")

    def test_a_refused_initial_gate_says_that_no_task_started(self):
        # T100 C4
        self.init()
        consumer = self.consumer(files={"fail-gate": "x\n"})
        self.run_consumer(consumer)
        text, check = self.shown_check(consumer)
        self.assertEqual((check["state"], check["failed"]), ("stopped", ["stable"]))
        self.assertIn("nenhuma tarefa começou", text)
        self.assertIn("Gates reprovados: stable", text)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_a_failing_initial_gate_names_its_tests_masked_on_the_terminal(self):
        # T104 C3: the cycle's terminal names the failed tests of an initial gate, masked, before any session.
        secret = "segredoficticio789"
        code = (f"import sys; sys.stderr.write('FAIL: test_{secret} (suite.Case)\\nAssertionError: {secret}\\n'); "
                "raise SystemExit(1)")
        self.init()
        consumer = self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]}]))
        # The cycle receives the environment of the fixture, copied before this test started.
        self.env["FLEXUS_TEST_TOKEN"] = secret
        output = self.run_consumer(consumer)
        self.assertRegex(output, rf"(?m)^Testes que falharam: test_{re.escape(telemetry.MASK)} \(suite\.Case\)$")
        self.assertNotIn(secret, output)
        self.assertNotIn("Traceback", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_waiting_for_the_turn_is_not_shown_as_checking(self):
        # T100 C3
        first, second = self.timed_consumers(2)
        (self.root / "gate-hold").write_text(f"{first}\n{second}")
        with self.background(first) as (holder, _):
            self.until(lambda: f"start {first}" in self.started(), "o gate do primeiro não começou")
            with self.background(second) as (waiter, log):
                self.until(lambda: "Aguardando vez" in log.read_text(), "o segundo não esperou a vez")
                self.until(lambda: any(event["event"] == "gates_waiting" for event in self.rounds_of(second)),
                           "a espera não foi gravada")
                text, check = self.shown_check(second)
                self.assertEqual((bool(check["waiting_since"]), check["pending"], check["gates"]), (True, [], []))
                self.assertIn(f"Esperando a vez dos gates desde {check['waiting_since']}", text)
                time.sleep(1)
                self.hold_gates(second)
                self.until(lambda: f"start {second}" in self.started(), "o segundo não recebeu a vez")
                _, check = self.shown_check(second)
                self.assertEqual((check["waiting_since"], check["pending"]), (None, ["stable"]))
                self.hold_gates()
                self.ended(holder, 0, log)
                self.ended(waiter, 0, log)

    def rounds_of(self, root):
        return [event for path in (root / ".git/flexus-runs").glob("*.events.ndjson")
                for event in telemetry.load_events(path)]

    def panel_cycles(self, root):
        source = Source(root)
        source.refresh()
        return source.status()["cycles"]

    def held_consumer_gates(self, extra=""):
        """A consumer with a quick gate and the one of RED held while the developer handoff exists and the hold remains."""
        self.init()
        self.hold = self.root / "gate-hold"
        self.hold.write_text("")
        code = (f"import time; from pathlib import Path; hold = Path({str(self.hold)!r}); "
                "developed = any(Path('docs/handoffs/T001').glob('*-developer.json'))\n"
                "while hold.exists() and developed: time.sleep(0.05)\n" + extra + GATE)
        return self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]},
                                                  {"id": "quick", "python": ["-c", "pass"]}]))

    def test_status_and_panel_show_what_is_missing_in_a_held_round(self):
        # T072 C2 and C3
        consumer = self.held_consumer_gates()

        def held():
            # The round of the initial commit is also on disk while it runs, before the task opens.
            events = self.rounds_of(consumer)
            found = open_round(events)
            return (any(event["event"] == "task_start" for event in events)
                    and found and not found["red"] and found["pending"] == ["stable"])

        with self.background(consumer) as (controller, log):
            self.until(held, "o gate rápido não terminou com o outro preso")
            events = self.rounds_of(consumer)
            opening = max(i for i, event in enumerate(events) if event["event"] == "gates_open")
            self.assertEqual({event["event"] for event in events[opening + 1:]}, {"gate_start", "gate_provisional"})
            # T106 C1: the held gate already says that it started, and has no result.
            self.assertEqual([[event["event"] for event in events[opening + 1:] if event["gate"] == name]
                              for name in ("stable", "quick")], [["gate_start"], ["gate_start", "gate_provisional"]])
            line = "faltam: stable · provisórios: diff-check PASS · task-evidence PASS · quick PASS"
            self.assertIn(line, self.cli(self.runtime, "status", "--project-dir", str(consumer)))
            follow = self.root / "follow.log"
            with follow.open("w") as output, subprocess.Popen(
                    self.command(self.runtime, "status", "--follow", "--project-dir", str(consumer)), cwd=self.root,
                    env=self.env, stdout=output, stderr=subprocess.STDOUT) as watcher:
                try:
                    self.until(lambda: line in follow.read_text(), "o acompanhamento não mostrou a rodada")
                finally:
                    watcher.kill()
            status = json.loads(self.cli(self.runtime, "status", "--json", "--project-dir", str(consumer)))
            shown, = self.panel_cycles(consumer)
            for found in (status["execution"]["round"], shown["round"]):
                self.assertEqual((found["pending"], found["opened_at"]), (["stable"], events[opening]["at"]))
            self.hold.unlink()
            self.ended(controller, 0, log)
        self.assertNotIn("faltam:", self.cli(self.runtime, "status", "--project-dir", str(consumer)))

    def test_a_round_that_changes_the_project_leaves_no_result(self):
        # T072 C2
        consumer = self.held_consumer_gates(
            "developed and Path('docs/TASKS.md').open('a').write('x')\n")
        self.hold.unlink()
        self.run_consumer(consumer)
        events = self.rounds_of(consumer)
        opening = max(i for i, event in enumerate(events) if event["event"] == "gates_open")
        after = [event["event"] for event in events[opening + 1:]]
        self.assertEqual(after.count("gate_provisional"), 4, after)
        self.assertNotIn("gate", after)
        self.assertNotIn("faltam:", self.cli(self.runtime, "status", "--project-dir", str(consumer)))
        shown, = self.panel_cycles(consumer)
        self.assertIsNone(shown["round"])

if __name__ == "__main__":
    unittest.main()
