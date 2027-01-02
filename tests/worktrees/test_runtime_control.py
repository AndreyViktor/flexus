"""Pause, cancellation and status of an execution."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
import signal
import subprocess
import sys
import time
import unittest

from jsonschema import Draft202012Validator

from panel.source import Source
from runner import report
from runner.machine.state import process_identity
from runner.records import telemetry

from worktree_case import BACKLOG, HANG_SECONDS, ROLES, WorktreeCase

SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "status-0.5.0.schema.json"


def reap(process):
    """Stop an acompanhamento that a failed assertion left running."""
    if process.poll() is None:
        process.kill()
        process.wait(timeout=HANG_SECONDS)


class ControlTests(WorktreeCase):
    """Pause, cancellation and status of an execution."""

    def test_parallel_dry_run_shows_the_groups_without_writing_anything(self):
        self.init()
        root = self.consumer()
        (root / BACKLOG).write_text("| T001 | TODO | — | one | evidence |\n| T002 | TODO | T001 | two | evidence |\n"
                                    "| T003 | TODO | — | three | evidence |\n"
                                    "| T004 | TODO | — | four | [SEPARAR:T001] mesma tela. |\n", encoding="utf-8")
        self.git(root, "commit", "-qam", "tarefas")
        refs = self.git(root, "for-each-ref")
        output = self.cli(self.runtime, "run", "--project-dir", str(root), "--parallel", "2", "--max-tasks", "4",
                          "--dry-run")
        self.assertIn("Grupo 1: T001, T003", output)
        self.assertIn("Grupo 2: T002, T004", output)
        self.assertIn("T002 em série: depende de T001", output)
        self.assertIn("T004 em série: separada de T001 · mesma tela", output)
        self.assertEqual(self.git(root, "for-each-ref"), refs)
        # Only the lock of the checkout, as in any preview: no execution, state nor telemetry.
        self.assertEqual([path.name for path in (root / ".git").glob("flexus-*")], ["flexus-runtime.lock"])
        for options in (("--worktree", "--tasks", "T001"), ("--resume",)):
            with self.subTest(options=options):
                self.assertIn("--parallel vale só em run", self.cli(
                    self.runtime, "run", "--project-dir", str(root), "--parallel", "2", *options, code=1))

    def hold_at(self, role, partial=False):
        """Hold only the session of one role, which may leave a partial file first."""
        self.change_agent('if (fixture / "hold").exists():', 'if held() == role:'
                          + ('\n    Path("partial.txt").write_text("trabalho parcial\\n")' if partial else ""))
        (self.root / "hold").write_text(role)

    @contextmanager
    def held_at(self, role):
        """Run a cycle up to the held session of the role and never leave it behind."""
        with self.start_held_cycle() as controller:
            try:
                # The harness session ID arrives after the process, so a snapshot taken earlier would miss it.
                self.until(lambda: (self.root / "prompts.jsonl").exists() and self.prompts()
                           and self.prompts()[-1]["role"] == role and self.execution()["task"].get("process")
                           and self.execution()["task"].get("session"), "a sessão não foi aberta")
                yield controller, self.execution()["task"]["process"]
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")

    def release(self, controller):
        (self.root / "resume").touch()
        (self.root / "hold").unlink()
        code = controller.wait(timeout=HANG_SECONDS)
        (self.root / "resume").unlink()
        return code

    def assert_only_resumption_continues(self):
        before = self.footprint()
        for options in ((), ("--dry-run",)):
            self.assertIn("run --resume", self.cli(self.runtime, "run", "--harness", "codex", *options, code=1))
        self.assertEqual(self.footprint(), before)

    def test_commands_choose_between_two_executions_of_one_project(self):
        self.init()
        root = self.consumer()
        (root / BACKLOG).write_text("| T001 | TODO | — | one | evidence |\n| T003 | TODO | — | three | evidence |\n",
                                    encoding="utf-8")
        self.git(root, "commit", "-qam", "tarefas independentes")
        head = self.git(root, "rev-parse", "HEAD")
        records = {task: root / ".git/flexus-executions" / f"{task}-1" / "flexus-state/current.json"
                   for task in ("T001", "T003")}
        worktrees = {task: self.task_worktree(root, f"{task}-1") for task in records}

        def command(*args, code=0):
            return self.cli(self.runtime, args[0], "--project-dir", str(root), *args[1:], code=code)

        (self.root / "break-gate").touch()
        command("run", "--harness", "codex", "--tasks", "T001", "--worktree", code=1)
        # With a single open execution, no identifier is needed.
        self.assertIn("T001", command("status"))
        (self.root / "break-gate").unlink()
        (self.root / "crash").write_text("T003 developer")
        command("run", "--harness", "codex", "--tasks", "T003", "--worktree", code=1)
        (self.root / "crash").unlink()
        saved = {task: path.read_bytes() for task, path in records.items()}
        for args in (("status",), ("pause",), ("cancel", "--reason", "scope"), ("run", "--resume")):
            self.assertIn("T001-1, T003-1", command(*args, code=1))
        self.assertIn("desconhecida", command("pause", "--execution", "T009-1", code=1))
        self.assertEqual({task: path.read_bytes() for task, path in records.items()}, saved)

        # A stopped execution has nothing to pause, and only the chosen one is judged.
        self.assertIn("a execução de T001 está stopped", command("pause", "--execution", "T001-1", code=1))
        self.assertIn("T001", command("status", "--execution", "T001-1"))
        self.assertEqual(records["T003"].read_bytes(), saved["T003"])
        self.assertIn("T001: DONE", command("run", "--resume", "--execution", "T001-1"))
        self.assertEqual(records["T003"].read_bytes(), saved["T003"])
        self.assertTrue(worktrees["T001"].is_dir())
        # A merge frees the worktree, which the next command of the project removes.
        self.git(root, "merge", "-q", "--ff-only", "flexus/T001-1")
        self.assertIn("T003-1 preservada", command("cancel", "--reason", "scope"))
        self.assertEqual(json.loads(records["T003"].read_text())["state"], "cancelled")
        self.assertTrue(worktrees["T003"].is_dir())
        self.assertFalse(worktrees["T001"].exists())
        self.assertEqual(self.git(root, "branch", "--list", "flexus/*", "--format=%(refname:short)"), "flexus/T003-1")
        self.assertEqual(self.git(root, "status", "--porcelain"), "")
        self.assertNotEqual(self.git(root, "rev-parse", "HEAD"), head)

    def test_pause_waits_for_the_session_and_only_resumption_continues(self):
        self.hold_at("technical_planner")
        self.init()
        with self.held_at("technical_planner") as (controller, process):
            self.assertIn("antes da próxima sessão", self.cli(self.runtime, "pause"))
            self.assertEqual(process_identity(process["pid"]), process["identity"])
            self.assertIn("Pedido pendente: pause", self.cli(self.runtime, "status"))
            self.assertEqual(self.release(controller), 130)
        document = self.execution()
        self.assertEqual((document["state"], document["task"]["stage"]), ("paused", "tester"))
        self.assertIsNotNone(document["task"]["roles"][0]["commit"])
        self.assertNotIn("runner", document)
        self.assertFalse(self.request_file().exists())
        self.assertEqual(len(self.prompts()), 1)
        self.assert_only_resumption_continues()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual([record["role"] for record in self.prompts()], ROLES)

    def test_pause_during_the_last_session_leaves_no_request(self):
        self.hold_at("reviewer")
        self.init()
        with self.held_at("reviewer") as (controller, _):
            self.cli(self.runtime, "pause")
            self.assertEqual(self.release(controller), 0)
        self.assertEqual(self.execution()["state"], "finished")
        self.assertFalse(self.request_file().exists())
        self.assertIn("sem efeito", self.cli(self.runtime, "pause", code=1))

    def test_immediate_pause_ends_the_session_and_keeps_partial_work(self):
        self.hold_at("technical_planner", partial=True)
        self.init()
        with self.held_at("technical_planner") as (controller, process):
            self.until((self.dev / "partial.txt").exists, "o trabalho parcial não apareceu")
            time.sleep(1.1)  # The state keeps seconds, and work from the same second needs confirmation.
            self.assertIn("Execução paused: T001", self.cli(self.runtime, "pause", "--now"))
            self.ended(controller, 130)
            self.assertIsNone(process_identity(process["pid"]))
        self.assertEqual((self.dev / "partial.txt").read_text(), "trabalho parcial\n")
        self.assertEqual(self.execution()["state"], "paused")
        # The task is still TODO, so a new run would otherwise open another attempt.
        self.assertIn("T001 | TODO", (self.dev / BACKLOG).read_text())
        self.assert_only_resumption_continues()
        left = self.execution()["task"]["recoveries_left"]
        (self.root / "hold").unlink()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual(self.git(self.dev, "show", "refs/flexus/attempts/T001-1:partial.txt"), "trabalho parcial")
        self.assertEqual([record["role"] for record in self.prompts()], ["technical_planner", *ROLES])
        self.assertEqual(self.execution()["task"]["recoveries_left"], left)

    def kept(self):
        return (self.git(self.dev, "rev-parse", "HEAD"), self.git(self.dev, "for-each-ref", "refs/flexus"),
                (self.dev / BACKLOG).read_bytes(), self.git(self.dev, "status", "--porcelain"))

    def test_cancel_ends_an_active_session_and_lists_what_to_decide(self):
        self.hold_at("developer", partial=True)
        self.init()
        with self.held_at("developer") as (controller, process):
            self.until((self.dev / "partial.txt").exists, "o trabalho parcial não apareceu")
            before = self.kept()
            output = self.cli(self.runtime, "cancel", "--reason", "scope")
            self.ended(controller, 130)
            self.assertIsNone(process_identity(process["pid"]))
        self.assertEqual(self.kept(), before)
        self.assertEqual((self.execution()["state"], self.execution()["reason"]), ("cancelled", "scope"))
        for text in ("Execução cancelled: T001", "Estado no backlog: IN_PROGRESS", "feat(T001): simulated",
                     "?? partial.txt", "TODO"):
            self.assertIn(text, output)
        self.assert_cancelled_for_good()

    def assert_cancelled_for_good(self):
        before = self.footprint()
        self.assertIn("cancelled", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertIn("sem efeito", self.cli(self.runtime, "cancel", "--reason", "scope", code=1))
        self.assertIn("sem efeito", self.cli(self.runtime, "pause", code=1))
        self.assertEqual(self.footprint(), before)

    def test_cancel_closes_a_stopped_execution(self):
        self.init()
        self.assertIn("Não há execução", self.cli(self.runtime, "cancel", "--reason", "scope", code=1))
        self.stop_at_gate()
        self.assertEqual(self.execution()["cycle"]["purpose"], "implementation")
        before = self.kept()
        refused = self.footprint()
        for reason in ((), ("--reason", "outro")):
            self.assertIn("--reason", self.cli(self.runtime, "cancel", *reason, code=2))
        self.assertEqual(self.footprint(), refused)
        self.assertIn("Alterações locais: nenhum registro", self.cli(self.runtime, "cancel", "--reason", "configuration"))
        self.assertEqual(self.kept(), before)
        self.assertEqual((self.execution()["state"], self.execution()["cause"]), ("cancelled", "delivery"))
        self.assertEqual(self.execution()["reason"], "configuration")
        self.assert_cancelled_for_good()

    def test_purpose_is_recorded_and_kept_by_resumption(self):
        self.init()
        self.assertIn("--purpose", self.cli(self.runtime, "run", "--purpose", "outro", code=2))
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--purpose", "experiment", code=1)
        (self.root / "break-gate").unlink()
        self.assertEqual(self.execution()["cycle"]["purpose"], "experiment")
        before = self.footprint()
        self.assertIn("não aceita --purpose", self.cli(self.runtime, "run", "--resume", "--purpose", "preparation",
                                                      code=1))
        self.assertEqual(self.footprint(), before)
        self.cli(self.runtime, "run", "--resume")
        self.assertEqual(self.execution()["cycle"]["purpose"], "experiment")
        starts = [event for path in (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
                  for event in telemetry.load_events(path) if event["event"] == "task_start"]
        self.assertEqual([(event["purpose"], event["task_attempt"]) for event in starts],
                         [("experiment", 1), ("experiment", 1)])

    def test_status_describes_a_held_cycle_without_writing(self):
        self.init()
        output = self.cli(self.dev, "status")
        self.assertNotIn("Execução", output)
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        (self.root / "hold").write_text("")

        def files():
            return {str(path): path.read_bytes() if path.name in ("index", "current.json") or path.suffix == ".jsonl"
                    else None for path in (self.dev / ".git").rglob("*")}

        with self.held_at("technical_planner"):
            # A changed timestamp makes an ordinary git status rewrite the index.
            os.utime(self.runtime / "AGENTS.md")
            before = files()
            for checkout in (self.dev, self.runtime):
                output = self.cli(checkout, "status")
                self.assertIn("Execução: running · T001 · etapa technical_planner", output)
                self.assertNotIn("não está ativo", output)
            self.assertEqual(files(), before)
        self.assertIn("O Runner registrado não está ativo", self.cli(self.runtime, "status"))

    def test_status_lists_installed_versions_and_the_projects_that_use_them(self):
        self.init()
        old = self.consumer()
        second = self.promote_next()
        new = self.consumer(runtime=second)
        self.hold_in(old, new)
        uses = ((self.first, old, self.version_runtime(self.first)), (second, new, self.version_runtime(second)))
        with self.held_consumer(old) as first_cycle, self.held_consumer(new) as second_cycle:
            # The harness reports its session after the process starts, so the state still changes once.
            self.until(lambda: all(self.execution(root)["task"].get("session") for root in (old, new)),
                       "a sessão não foi identificada")
            before = (self.state_files(old), self.state_files(new), len(self.prompts()))
            output = self.cli(self.dev, "status")
            self.assertEqual((self.state_files(old), self.state_files(new), len(self.prompts())), before)
            for revision, root, version in uses:
                self.assertTrue(str(version) in output, "a versão instalada não aparece em status")
                projects = [line for line in output.splitlines() if str(root) in line]
                self.assertTrue(projects, "o projeto em execução não aparece em status")
                self.assertIn(revision[:12], projects[0])
            self.release_held(first_cycle, second_cycle)
        # Without running projects the versions stay installed, and no project is listed.
        output = self.cli(self.dev, "status")
        for _, root, version in uses:
            self.assertTrue(str(version) in output, "a versão deixou de aparecer depois do fim dos ciclos")
            self.assertFalse(str(root) in output, "um projeto encerrado continua em status")

    def validated_status(self, text):
        """Every JSON document of status follows the versioned schema."""
        document = json.loads(text)
        Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).validate(document)
        return document

    def test_follow_reprints_the_change_and_ends_with_the_cycle(self):
        self.hold_at("technical_planner")
        self.init()
        report = self.root / "follow.txt"
        with self.held_at("technical_planner") as (controller, _):
            with report.open("w", encoding="utf-8") as output:
                follower = subprocess.Popen(self.command(self.dev, "status", "--follow", "--interval", "1"),
                                            cwd=self.root, env=self.env, stdout=output, stderr=subprocess.STDOUT)
                self.addCleanup(reap, follower)
                self.until(lambda: "etapa technical_planner" in report.read_text(encoding="utf-8"),
                           "o acompanhamento não mostrou a etapa")
                self.validated_status(self.cli(self.dev, "status", "--json"))
                self.assertEqual(self.release(controller), 0)
                self.ended(follower, 0)
        states = [line for line in report.read_text(encoding="utf-8").splitlines() if line.startswith("Execução:")]
        self.assertIn("etapa technical_planner", states[0])
        self.assertNotIn("running", states[-1])
        # The simulated T001 replaces the modules of the development checkout, so later queries use the runtime.
        self.validated_status(self.cli(self.runtime, "status", "--json"))
        lines = self.cli(self.runtime, "status", "--follow", "--json", "--interval", "1").splitlines()
        self.assertTrue(lines)
        for line in lines:
            self.validated_status(line)

    def test_status_calls_no_harness_and_never_waits_for_the_lock(self):
        self.hold_at("technical_planner")
        self.init()
        spies = self.root / "spies"
        spies.mkdir()
        calls = self.root / "harness-calls"
        for name in ("codex", "claude"):
            spy = spies / name
            spy.write_text(f"#!/bin/sh\necho {name} >> {calls}\nexit 1\n", encoding="utf-8")
            spy.chmod(0o700)
        env = dict(self.env, PATH=f"{spies}{os.pathsep}{self.env['PATH']}")
        with self.held_at("technical_planner") as (controller, process):
            follower = subprocess.Popen(self.command(self.dev, "status", "--follow", "--interval", "1"),
                                        cwd=self.root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(reap, follower)
            time.sleep(1.5)
            self.assertIsNone(follower.poll())
            before = self.footprint()
            for checkout in (self.dev, self.runtime):
                for options in ((), ("--json",)):
                    result = subprocess.run(self.command(checkout, "status", *options), cwd=self.root, env=env,
                                            capture_output=True, text=True, timeout=HANG_SECONDS)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(self.footprint(), before)
            self.assertEqual(process_identity(process["pid"]), process["identity"])
            self.assertIsNone(follower.poll())
            self.release(controller)
            self.ended(follower, 0)
        self.assertFalse(calls.exists())

    def test_waiting_execution_is_shown_and_keeps_its_time_when_paused(self):
        self.init()
        root = self.consumer()
        (self.root / "quota").touch()
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "claude-code", "--tasks", "T001", code=3)
        (self.root / "quota").unlink()
        project = ("--project-dir", str(root))
        waiting = self.execution(root)
        output = self.cli(self.runtime, "status", *project)
        for text in ("Execução: waiting_quota", "Causa: quota", waiting["wait"]["resumes_at"]):
            self.assertIn(text, output)
        self.assertNotIn("Execução", self.cli(self.runtime, "status"))
        self.cli(self.runtime, "pause", *project)
        self.assertEqual(self.execution(root), {**waiting, "state": "paused"})
        self.assertIn("Use --now", self.cli(self.runtime, "run", *project, "--resume", code=1))
        self.assertIn("pausada", self.run_consumer(root))
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", *project, "--resume", "--now"))

        path = root / ".git/flexus-state/current.json"
        path.write_text("{")
        self.assertIn("recusado", self.cli(self.runtime, "status", *project, code=1))
        self.assertEqual(path.read_text(), "{")

    def test_request_to_another_project_is_applied_while_flexus_runs(self):
        self.init()
        root = self.interrupted_consumer()
        project = ("--project-dir", str(root))
        (self.root / "prompts.jsonl").unlink()
        self.hold_at("technical_planner")
        with self.held_at("technical_planner") as (controller, process):
            self.assertIn("cancelled", self.cli(self.runtime, "cancel", "--reason", "experiment", *project))
            self.assertEqual((self.execution(root)["state"], self.execution(root)["reason"]),
                             ("cancelled", "experiment"))
            self.assertFalse(self.request_file(root).exists())
            self.assertEqual(process_identity(process["pid"]), process["identity"])
            self.assertEqual(self.release(controller), 0)

    def test_live_group_of_a_dead_launcher_blocks_resumption_and_cancellation(self):
        launcher = self.root / "codex"
        launcher.rename(self.root / "codex-child")
        # The child does not inherit the lock from this launcher.
        launcher.write_text(f"#!{sys.executable}\n"
                            "import subprocess, sys\n"
                            "raise SystemExit(subprocess.call([sys.argv[0] + '-child', *sys.argv[1:]]))\n")
        launcher.chmod(0o700)
        self.hold_at("technical_planner")
        self.init()
        with self.held_at("technical_planner") as (controller, process):
            record = self.prompts()[-1]
            child = record["pid"]
            try:
                os.killpg(controller.pid, signal.SIGKILL)
                controller.wait(timeout=HANG_SECONDS)
                os.kill(process["pid"], signal.SIGKILL)
                self.gone(process["pid"])
                self.assertIsNotNone(process_identity(child))
                before = self.footprint()
                for command in (("run", "--resume"), ("pause", "--now"), ("cancel", "--reason", "infrastructure")):
                    self.assertIn(f"(PID {process['pid']}) continua ativo", self.cli(self.runtime, *command, code=1))
                self.assertEqual(self.footprint(), before)
            finally:
                os.kill(child, signal.SIGKILL)
            self.gone(child)
        (self.root / "hold").unlink()
        self.cli(self.runtime, "run", "--resume", "--dry-run")
        self.cli(self.runtime, "cancel", "--reason", "infrastructure")
        self.assertEqual(self.execution()["state"], "cancelled")


class SeenTests(WorktreeCase):
    """The command that marks the notices of a task as seen."""

    def test_seen_takes_an_effect_without_return_out_of_the_panel_and_of_the_report(self):
        # T127 C5
        self.init()
        for project, options in ((self.dev, ()), (self.consumer(), ("--project-dir",))):
            with self.subTest(project=project.name):
                options = (*options, str(project)) if options else ()
                runs = project / ".git/flexus-runs"
                runs.mkdir(mode=0o700, exist_ok=True)
                review = {**dict.fromkeys((*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS["review"])),
                          "version": telemetry.EVENT_VERSION, "event": "review", "at": "2026-12-20T00:00:00Z",
                          "cycle": "20261220T000000-1", "task": "T001", "round": 1, "verdict": "approved",
                          "irreversible": [{"refusal": "3.1", "action": "push"}]}
                path = runs / "20261220T000000-1.events.ndjson"
                path.write_text(json.dumps(review) + "\n")

                def shown(project=project):
                    source = Source(project, self.runtime)
                    source.refresh()
                    found = report.build(report.collect(project))
                    return ([item["command"] for item in source.status()["attention"] if item["kind"] == "irreversible"],
                            [row["refusal"] for row in found["irreversible"]],
                            "Efeitos sem volta a conferir" in report.markdown(found))

                [command], refusals, section = shown()
                self.assertRegex(command, r"flexus-worktree\.py seen .*--task T001|flexus seen .*--task T001")
                self.assertEqual((refusals, section), (["3.1"], True))
                self.assertIn("Nada foi gravado", self.cli(self.runtime, "seen", "--task", "T002", *options))
                self.assertFalse((runs / "seen.ndjson").exists())
                self.assertIn("Marcado como visto: T001 · recusa 3.1 · push",
                              self.cli(self.runtime, "seen", "--task", "T001", *options))
                self.assertEqual((runs / "seen.ndjson").stat().st_mode & 0o777, 0o600)
                self.assertEqual(shown(), ([], [], False))
                self.assertIn("Nada foi gravado", self.cli(self.runtime, "seen", "--task", "T001", *options))
                self.assertEqual(len((runs / "seen.ndjson").read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
