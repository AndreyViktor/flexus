"""Promotion, activation and rollback of the runtime and the files that it pins."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import time
import unittest

from runner.install.runtime_files import runtime_files
from worktree_case import (BACKLOG, CATALOG, ENTRY, GATE, HANG_SECONDS, LEGACY, ON_DEMAND_DOCS, ORPHAN_SECONDS,
                           ROLES, ROOT, RULES, WorktreeCase)


class PromotionTests(WorktreeCase):
    """Promotion, activation and rollback of the runtime and the files that it pins."""

    def test_migrate_apply_moves_the_previous_runtime_to_the_user_folder(self):
        # The layout of the previous version is built by hand, so that the case does not depend on init.
        self.install_previous(self.first)
        self.cli(self.dev, "migrate", "--apply")
        self.assertTrue(self.runtime.is_dir())
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.assertEqual(stat.S_IMODE(self.home.stat().st_mode), 0o700)

    def folders(self):
        """Directories beside the development and the consumers."""
        return sorted(path.name for path in self.root.iterdir() if path.is_dir() and path.name != "__pycache__")

    def shared(self):
        """Limits, records of projects and of uses, by their content."""
        return {str(path.relative_to(self.dev / ".git")): path.read_bytes()
                for name in ("flexus-limits", "flexus-projects", "flexus-uses")
                for path in (self.dev / ".git" / name).rglob("*.json")}

    def test_nothing_new_appears_beside_the_projects(self):
        root = self.consumer()
        before = self.folders()
        self.init()
        second = self.promote_next()
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001")
        # The consumer declares the first version, which now has a worktree of its own.
        self.assertTrue(self.version_runtime(self.first).is_dir())
        other = self.consumer(runtime=second)
        before = sorted([*before, other.name])
        worktree = self.task_worktree(other, "T001-1")
        self.hold_in(worktree)
        command = self.command(self.runtime, "run", "--project-dir", str(other), "--harness", "codex", "--tasks",
                               "T001", "--worktree")
        with (self.root / "worktree.log").open("w") as output, subprocess.Popen(
                command, cwd=self.root, env=self.env, stdout=output, stderr=subprocess.STDOUT,
                start_new_session=True) as controller:
            try:
                self.until(lambda: (self.root / "prompts.jsonl").exists()
                           and self.prompts()[-1]["cwd"] == str(worktree), "a sessão não abriu no worktree")
                self.assertEqual(self.folders(), sorted({*before, "usuario"}))
                self.release_held(controller)
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, other / ".git/flexus-executions/T001-1/flexus-state/current.json")
        for path in (self.home, self.home / "worktrees", self.home / "flexus-limits", self.home / "flexus-projects",
                     self.home / "flexus-uses"):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700, path)

    def packaged(self, revision, name):
        """Release a promoted commit of the fixture and return its package."""
        output = self.cli(self.runtime, "release", revision, "--output", str(self.root / name))
        self.assertIn("git push origin v", output)
        return Path(re.search(r"^Pacote: (.+)$", output, re.M)[1])

    def machine(self):
        """Another user, with a venv that has the dependencies of this one and no Flexus yet."""
        user = self.root / "outra"
        user.mkdir()
        subprocess.run([sys.executable, "-m", "venv", str(self.root / "venv")], check=True, capture_output=True)
        site = next((self.root / "venv/lib").glob("python*/site-packages"))
        # The cycle runs with -I, which ignores PYTHONPATH.
        (site / "dependencies.pth").write_text("".join(f"{path}\n" for path in sys.path
                                                       if path.endswith("site-packages")))
        self.env = dict(self.env, HOME=str(user))
        return user / ".flexus"

    def install_package(self, package):
        subprocess.run([str(self.root / "venv/bin/python"), "-m", "pip", "install", "--no-index", "--no-deps",
                        "--force-reinstall", str(package)], check=True, capture_output=True)

    def flexus(self, folder, *args, code=0):
        result = subprocess.run([str(self.root / "venv/bin/flexus"), *args], cwd=folder, env=self.env,
                                capture_output=True, text=True, timeout=HANG_SECONDS)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    @contextmanager
    def background_flexus(self, root):
        """Run the cycle of a project by the installed command up to its held session."""
        command = [str(self.root / "venv/bin/flexus"), "run", "--harness", "codex", "--tasks", "T001"]
        log = self.root / f"{root.name}.log"
        with log.open("w") as output, subprocess.Popen(command, cwd=root, env=self.env, stdout=output,
                                                      stderr=subprocess.STDOUT, start_new_session=True) as controller:
            try:
                self.until(lambda: (self.root / "prompts.jsonl").exists()
                           and any(record["cwd"] == str(root) for record in self.prompts()), "a sessão não abriu")
                yield controller, log
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, root / ".git/flexus-state/current.json")

    def test_package_installs_the_command_that_works_inside_any_project(self):
        self.init()
        package = self.packaged(self.first, "pacote")
        self.assertEqual(self.git(self.dev, "rev-parse", "v0.12.0"), self.first)
        data = self.machine()
        self.install_package(package)
        root = self.consumer(files={"flexus.yaml": 'flexus: ">=0.12"\n', "sub/keep": "x\n"})
        beside = sorted(path.name for path in self.root.iterdir())
        self.assertIn("flexus 0.12.0", self.flexus(root / "sub", "--version"))
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), beside)
        self.assertEqual(stat.S_IMODE(data.stat().st_mode), 0o700)
        self.assertEqual(self.git(data / "runtime", "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(data / "source", "status", "--porcelain"), "")
        # An installation stopped before its end is concluded by the next call.
        record = data / "source/.git/flexus-home.json"
        record.write_text(json.dumps({**json.loads(record.read_text()), "complete": False}))
        self.git(data / "source", "tag", "-d", "v0.12.0")
        self.flexus(root, "--version")
        self.assertTrue(json.loads(record.read_text())["complete"])
        self.assertEqual(self.git(data / "source", "rev-parse", "v0.12.0"), self.first)

        (self.root / "crash").write_text("T001 developer")
        self.flexus(root / "sub", "run", "--harness", "codex", "--tasks", "T001", code=1)
        (self.root / "crash").unlink()
        self.assertIn("T001", self.flexus(root / "sub", "status"))
        self.assertIn("T001: DONE", self.flexus(root / "sub", "run", "--resume"))
        stopped = self.consumer()
        self.hold_in(stopped)
        with self.background_flexus(stopped) as (controller, log):
            self.flexus(stopped, "pause")
            (self.root / "resume").touch()
            (self.root / "hold").unlink()
            self.ended(controller, 130, log)
        (self.root / "resume").unlink()
        self.assertIn("T001: DONE", self.flexus(stopped, "run", "--resume"))
        self.assertIn("flexus-worktree.py", self.flexus(root, "schedule", "cron", "--harness", "codex"))
        self.flexus(root, "tick")
        self.flexus(root, "limits")
        self.assertIn("é a versão ativa", self.flexus(root, "remove", self.first, code=1))
        other = self.consumer(files={"flexus.yaml": 'flexus: "0.12.0"\n'})
        (self.root / "crash").write_text("T001 developer")
        self.flexus(other, "run", "--harness", "codex", "--tasks", "T001", code=1)
        self.flexus(other, "cancel", "--reason", "quality")
        self.flexus(self.root, "run", code=1)

    def test_update_by_package_keeps_open_and_paused_cycles_on_their_version(self):
        self.init()
        first = self.packaged(self.first, "primeiro")
        self.write("VERSION", "0.13.0\n")
        second = self.commit("chore(T001): próxima versão")
        self.cli(self.runtime, "promote")
        newer = self.packaged(second, "segundo")
        data = self.machine()
        self.install_package(first)
        held, paused, later = (self.consumer(files={"flexus.yaml": None}) for _ in range(3))
        (self.root / "crash").write_text("T001 developer")
        self.flexus(paused, "run", "--harness", "codex", "--tasks", "T001", code=1)
        (self.root / "crash").unlink()
        self.hold_in(held)
        with self.background_flexus(held) as (controller, log):
            self.install_package(newer)
            self.flexus(later, "status")
            self.assertEqual(self.git(data / "runtime", "rev-parse", "HEAD"), second)
            self.release_held(controller)
        self.assertIn("T001: DONE", log.read_text())
        self.assertIn("T001: DONE", self.flexus(paused, "run", "--resume"))
        self.assertIn("T001: DONE", self.flexus(later, "run", "--harness", "codex", "--tasks", "T001"))
        for root, expected in ((held, self.first), (paused, self.first), (later, second)):
            self.assertEqual({re.search(r"^Runtime: (\w+)$", record["prompt"], re.M)[1]
                              for record in self.prompts() if record["cwd"] == str(root)}, {expected})
        # An older package only validates its version, and a rollback holds on the next call.
        self.install_package(first)
        self.flexus(later, "status")
        self.assertEqual(self.git(data / "runtime", "rev-parse", "HEAD"), second)
        self.flexus(later, "rollback", self.first)
        self.install_package(newer)
        self.flexus(later, "status")
        self.assertEqual(self.git(data / "runtime", "rev-parse", "HEAD"), self.first)

    def test_only_a_promoted_commit_becomes_a_version_and_a_number_names_one_commit(self):
        self.init()
        self.write("fail", "x\n")
        self.gates("candidate", "raise SystemExit(1)")
        refused = self.commit("candidato reprovado")
        self.cli(self.runtime, "promote", code=1)
        output = str(self.root / "pacote")
        self.assertIn("não passou nos gates", self.cli(self.runtime, "release", refused, "--output", output, code=1))
        self.assertEqual(self.git(self.dev, "tag", "--list", "v*"), "")
        self.assertFalse((self.root / "pacote").exists())
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        self.packaged(self.first, "pacote")
        second = self.promote_next()
        message = self.cli(self.runtime, "release", second, "--output", str(self.root / "outro"), code=1)
        self.assertIn(self.first, message)
        self.assertFalse((self.root / "outro").exists())

    def test_init_accepts_another_folder_and_refuses_a_foreign_one(self):
        foreign = self.root / "outra pasta"
        foreign.mkdir()
        (foreign / "nota").write_text("de outra origem")
        output = self.cli(self.dev, "init", "stable-1", "--home", str(foreign), code=1)
        self.assertIn("não está vazia", output)
        self.assertFalse((self.dev / ".git/flexus-home.json").exists())
        chosen = self.root / "dados"
        self.cli(self.dev, "init", "stable-1", "--home", str(chosen))
        self.assertEqual(self.git(chosen / "runtime", "rev-parse", "HEAD"), self.first)
        self.assertFalse(self.home.exists())
        self.assertIn(str(chosen / "runtime"), self.cli(chosen / "runtime", "status"))

    def test_migrate_shows_the_plan_moves_once_and_resumes_paused_executions(self):
        self.install_previous(self.first)
        self.cli(self.previous, "limits", "--executions", "3")
        root, other = self.consumer(), self.consumer()
        (self.root / "crash").write_text("T001 developer")
        self.cli(self.previous, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001", code=1)
        self.cli(self.previous, "run", "--project-dir", str(other), "--harness", "codex", "--tasks", "T001",
                 "--worktree", code=1)
        (self.root / "crash").unlink()
        # The second version gives the first one a worktree of its own, which has to move too.
        self.write("docs/note.md", "segunda versão\n")
        second = self.commit("docs(T001): segunda versão")
        self.cli(self.previous, "promote")
        self.cli(self.previous, "run", "--project-dir", str(root), "--resume", "--dry-run")
        version = self.root / f"{self.previous.name}-{self.first[:12]}"
        self.assertTrue(version.is_dir())

        def snapshot():
            return (self.folders(), self.worktrees(), self.shared(),
                    self.git(self.dev, "for-each-ref", "--format=%(refname) %(objectname)"))

        before = snapshot()
        output = self.cli(self.dev, "migrate")
        for path in (self.previous, self.runtime, version, self.version_runtime(self.first), self.dev / ".git/flexus-limits",
                     self.home / "flexus-limits"):
            self.assertIn(str(path), output)
        self.assertEqual(snapshot(), before)
        self.assertFalse(self.home.exists())
        limits = self.shared()
        self.cli(self.dev, "migrate", "--apply")
        self.assertEqual(self.shared(), limits)
        self.assertTrue(self.previous.is_symlink())
        self.assertFalse(version.exists())
        self.assertEqual(self.git(self.version_runtime(self.first), "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(self.dev, "for-each-ref", "--format=%(refname) %(objectname)"), before[3])
        migrated = snapshot()
        self.assertIn("Nada a mover", self.cli(self.dev, "migrate", "--apply"))
        self.assertEqual(snapshot(), migrated)
        sessions = len(self.prompts())
        for project in (root, other):
            # The old path keeps working until the person changes the command of the project.
            self.assertIn("T001: DONE", self.cli(self.previous, "run", "--project-dir", str(project), "--resume"))
        for record in self.prompts()[sessions:]:
            self.assertIn(f"Runtime: {self.first}", record["prompt"])
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), second)

    def test_migrate_refuses_an_active_cycle_and_an_interrupted_one_closes_the_cli(self):
        self.install_previous(self.first)
        root = self.consumer()
        self.hold_in(root)
        command = self.command(self.previous, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001")
        with (self.root / "held.log").open("w") as output, subprocess.Popen(
                command, cwd=self.root, env=self.env, stdout=output, stderr=subprocess.STDOUT,
                start_new_session=True) as controller:
            try:
                self.until(lambda: (self.root / "prompts.jsonl").exists() and self.prompts(), "a sessão não abriu")
                # The consumer installed the worktree of its version.
                before = self.worktrees()
                output = self.cli(self.dev, "migrate", "--apply", code=1)
                self.assertIn(str(root), output)
                self.assertEqual(self.worktrees(), before)
                self.assertFalse((self.dev / ".git/flexus-home.json").exists())
                self.release_held(controller)
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, root / ".git/flexus-state/current.json")
        with self.held_cycle_of_flexus():
            self.assertIn(str(self.dev), self.cli(self.dev, "migrate", "--apply", code=1))
            self.assertEqual(self.worktrees(), before)
        # The simulated T001 breaks the runner of the development, which runs the migration.
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        (self.dev / ".git/flexus-home.json").write_text(json.dumps(
            {"version": "0.1.0", "home": str(self.home), "complete": False, "migrated": True}))
        for arguments in (["status"], ["run", "--dry-run"], ["tick"], ["promote"]):
            self.assertIn("migrate --apply", self.cli(self.previous, *arguments, code=1))
        self.cli(self.dev, "migrate", "--apply")
        self.cli(self.previous, "status")

    @contextmanager
    def held_cycle_of_flexus(self):
        (self.root / "hold").write_text(str(self.dev))
        command = self.command(self.previous, "run", "--harness", "codex", "--tasks", "T001")
        sessions = len(self.prompts())
        with (self.root / "flexus.log").open("w") as output, subprocess.Popen(
                command, cwd=self.root, env=self.env, stdout=output, stderr=subprocess.STDOUT,
                start_new_session=True) as controller:
            try:
                self.until(lambda: len(self.prompts()) > sessions, "a sessão não abriu")
                yield
                self.release_held(controller)
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")

    def test_version_from_before_the_use_records_needs_confirmation_to_be_removed(self):
        self.init()
        self.git(self.dev, "rm", "-q", "runner/installations.py")
        earlier = self.commit("versão anterior ao registro de uso")
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        version = self.version_runtime(earlier)
        self.git(self.dev, "update-ref", f"refs/flexus/validated/{earlier}", earlier)
        self.git(self.dev, "worktree", "add", "--detach", str(version), earlier)
        self.assertIn(f"{earlier[:12]} · {version} · uso desconhecido", self.cli(self.runtime, "status"))
        self.assertIn("--confirm-unknown", self.cli(self.runtime, "remove", earlier, code=1))
        self.assertTrue(version.is_dir())
        self.cli(self.runtime, "remove", earlier, "--confirm-unknown")
        self.assertFalse(version.exists())
        output = self.cli(self.runtime, "rollback", earlier)
        self.assertIn(earlier, output)

    def test_rollback_to_a_version_without_the_data_folder_is_refused(self):
        self.init()
        self.git(self.dev, "rm", "-q", "runner/home.py")
        earlier = self.commit("versão anterior à pasta de dados")
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        self.git(self.dev, "update-ref", f"refs/flexus/validated/{earlier}", earlier)
        self.assertIn("não conhece a pasta de dados", self.cli(self.runtime, "rollback", earlier, code=1))
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_runtime_is_detached_and_dry_run_uses_live_backlog(self):
        self.init()
        self.assertEqual(self.git(self.runtime, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
        self.assertEqual(self.git(self.runtime, "rev-parse", "--git-common-dir"), str(self.dev / ".git"))
        self.assertTrue((self.runtime / ".git").is_file())
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.write(BACKLOG, "| T010 | TODO | — | only in dev | evidence |\n")
        output = self.cli(self.runtime, "run", "--tasks", "T010", "--dry-run")
        self.assertIn("Sequência selecionada: T010", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_cycle_keeps_runner_instructions_and_gates_at_the_original_pin(self):
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "T002")
        # Each delivery runs the gate after the developer. The concluded commit only changes tracking files
        # of the task, so it reuses that PASS (T049).
        self.assertEqual(output.count("Gate stable"), 2)
        self.assertEqual(len(re.findall(r"(?m)^PASS +stable · .*PASS reaproveitado de [0-9a-f]{12}", output)), 2)
        self.assertEqual(output.count("RED confirmado · stable"), 2)
        self.assertIn("T002: DONE", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES * 2)
        for record in self.prompts():
            for role in ROLES:
                self.assertEqual(f"## agents/{role}.md" in record["prompt"].split("## Contexto inicial do Runner")[0], role == record["role"])
            self.assertEqual(record["cwd"], str(self.dev))
            self.assertIn("METODOLOGIA ESTÁVEL", record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertNotIn("METODOLOGIA CANDIDATA", record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertIn(self.first, record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertIn("# Flexus executor", record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertNotIn("PAPEL CANDIDATO", record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertNotIn("EXCLUSIVAMENTE na tarefa", record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertIn("## Condução da tarefa", record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertIn("## docs/ENGINEERING-STANDARDS.md", record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertIn("## Commits assinados", record["prompt"].split("## Contexto inicial do Runner")[0])
            self.assertNotIn("promote HEAD", record["prompt"].split("## Contexto inicial do Runner")[0])
            for path in ON_DEMAND_DOCS:
                self.assertNotIn(f"Conteúdo sob demanda de {path}", record["prompt"].split("## Contexto inicial do Runner")[0])
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.assertIn("T002 | TODO", (self.runtime / BACKLOG).read_text())
        self.assertEqual(self.git(self.runtime, "status", "--porcelain", "--ignored"), "")

    def test_harness_switch_keeps_adapters_pinned_and_yaml_unchanged(self):
        self.write("flexus.yaml", "agents:\n  developer:\n    model: efficient\n    effort: max\n  reviewer:\n    provider: codex\n")
        self.first = self.commit("configuração do projeto")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001")
        self.assertIn("Nova sessão Claude Code para T001", output)
        # T001 left broken adapters in development. The pinned ones keep running.
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T002")
        self.assertIn("Nova sessão Codex para T002", output)
        self.assertEqual([(record["harness"], record["model"], record["cwd"]) for record in self.prompts()
                          if record["role"] == "developer"],
                         [("claude", "claude-haiku-5-5", str(self.dev)), ("codex", "gpt-6-luna", str(self.dev))])
        self.assertEqual([record["harness"] for record in self.prompts()], ["claude"] * 3 + ["codex"] * 5)
        self.assertEqual([[item for item in record["args"] if item in ("max", "model_reasoning_effort=max")]
                          for record in self.prompts()],
                         [[], [], ["max"], [], [], [], ["model_reasoning_effort=max"], []])
        records = [json.loads(line) for path in sorted((self.dev / ".git/flexus-runs").glob("*.jsonl"))
                   for line in path.read_text().splitlines()]
        self.assertEqual({(record["role"], record["effort"]) for record in records},
                         {("technical_planner", None), ("tester", None), ("developer", "max"), ("reviewer", None)})
        self.assertEqual({(record["harness"], record["alias"], record["model"], record["observed_model"],
                           record["effort"], record["applied_effort"]) for record in records if record["role"] in (
                               "developer", "reviewer")},
                         {("claude-code", "efficient", "claude-haiku-5-5", "claude-haiku-5-5", "max", None),
                          ("codex", "efficient", "gpt-6-luna", None, "max", None),
                          ("codex", "reasoning", "gpt-6.2-astra", None, None, None)})
        self.assertEqual({record["version"] for record in records}, {"0.7.0"})
        self.assertEqual(self.git(self.dev, "diff", self.first, "HEAD", "--", "flexus.yaml"), "")
        self.assertEqual(self.git(self.runtime, "status", "--porcelain", "--ignored"), "")

    def test_execution_requires_an_explicit_known_harness(self):
        self.init()
        self.assertIn("informe --harness", self.cli(self.runtime, "run", code=1))
        self.assertIn("Harness desconhecido", self.cli(self.runtime, "run", "--harness", "outro", code=1))
        output = self.cli(self.runtime, "run", "--harness", "claude-code", "--dry-run")
        self.assertIn("claude-opus-5-6", output)
        self.assertIn("Próxima tarefa elegível: T001", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_candidate_without_the_execution_state_is_refused(self):
        self.init()
        for path in ("runner/__init__.py", "schemas"):
            with self.subTest(path=path):
                self.git(self.dev, "rm", "-rq", path)
                self.commit("candidato incompleto")
                output = self.cli(self.runtime, "promote", code=1)
                self.assertIn("não contém os arquivos do runtime", output)
                self.assertIn(path, output)
                self.git(self.dev, "reset", "-q", "--hard", self.first)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_without_a_package_init_is_refused_with_its_path(self):
        self.init()
        self.git(self.dev, "rm", "-q", "providers/__init__.py")
        self.commit("candidato sem __init__ do pacote")
        output = self.cli(self.runtime, "promote", code=1)
        self.assertIn("não contém os arquivos do runtime", output)
        self.assertIn("providers/__init__.py", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_without_a_module_of_a_subfolder_is_refused_with_its_path(self):
        self.init()
        self.write("runner/extra/__init__.py", "")
        self.write("runner/extra/main.py", "from runner.extra import part\n")
        self.commit("candidato com import de módulo ausente da subpasta")
        output = self.cli(self.runtime, "promote", code=1)
        self.assertIn("não contém os arquivos do runtime", output)
        self.assertRegex(output, r"runner[./]extra[./]part")
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_subfolder_without_its_init_is_refused_with_its_path(self):
        self.init()
        self.write("runner/extra/part.py", "")
        self.commit("candidato com subpasta sem __init__")
        output = self.cli(self.runtime, "promote", code=1)
        self.assertIn("não contém os arquivos do runtime", output)
        self.assertIn("runner/extra/__init__.py", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_with_a_linked_package_file_is_refused_with_its_path(self):
        self.init()
        self.git(self.dev, "rm", "-q", "runner/records/telemetry.py")
        os.symlink("state.py", self.dev / "runner/records/telemetry.py")
        self.commit("candidato com link simbólico no pacote")
        output = self.cli(self.runtime, "promote", code=1)
        self.assertIn("não contém os arquivos do runtime", output)
        self.assertIn("runner/records/telemetry.py", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_mounted_project_follows_the_declaration_and_the_instructions(self):
        self.init()
        mounted = set(self.git(self.dev, "ls-tree", "-r", "--name-only", self.first).splitlines())
        self.assertEqual(set(runtime_files(self.dev, self.first)), set(runtime_files(ROOT, "HEAD")))
        script = runpy.run_path(str(ROOT / ENTRY))
        for path in (*script["INSTRUCTIONS"], *script["ROLE_INSTRUCTIONS"].values()):
            self.assertIn(path, mounted)

    def test_promotion_during_an_execution_in_a_worktree_does_not_change_its_version(self):
        self.init()
        worktree = self.task_worktree(self.dev, "T001-1")
        self.hold_in(worktree)
        log = self.root / "worktree.log"
        command = self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--worktree")
        with log.open("w") as output, subprocess.Popen(command, cwd=self.root, env=self.env, stdout=output,
                                                      stderr=subprocess.STDOUT, start_new_session=True) as controller:
            try:
                self.until(lambda: (self.root / "prompts.jsonl").exists() and self.prompts(), "a sessão não abriu")
                promoted = self.promote_next()
                self.release_held(controller)
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, self.dev / ".git/flexus-executions/T001-1/flexus-state/current.json")
        self.assertIn("T001: DONE", log.read_text())
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), promoted)
        self.assertTrue(all(f"Runtime: {self.first}" in record["prompt"] for record in self.prompts()))
        # The commit made during the session stays in the source branch, under the update that brought the task.
        self.git(self.dev, "merge-base", "--is-ancestor", promoted, "HEAD")
        self.assertIn("| T001 | DONE |", (self.dev / BACKLOG).read_text(encoding="utf-8"))
        self.assertEqual((self.dev / "docs/note.md").read_text(), "segunda versão\n")
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")

    def test_promotion_uses_release_stage_and_keeps_stricter_definition(self):
        self.init()
        failing = {"id": "stable", "python": ["-c", "raise SystemExit(9)"], "mode": "diagnostic"}
        unit = {"id": "unit", "python": ["-c", "pass"]}
        package = {"id": "package", "python": ["-c", "raise SystemExit(8)"], "stages": ["release"]}
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [failing, package, unit]}))
        self.commit("gate de release falha")
        self.assertIn("Gate package falhou com código 8", self.cli(self.runtime, "promote", code=1))
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [failing]}))
        self.commit("sem gate obrigatório no candidato")
        output = self.cli(self.runtime, "promote", code=1)
        self.assertIn("não tem gate obrigatório", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_without_the_session_records_module_is_refused(self):
        self.init()
        self.git(self.dev, "rm", "-q", "runner/__init__.py")
        self.commit("candidato incompleto")
        output = self.cli(self.runtime, "promote", code=1)
        self.assertIn("não contém os arquivos do runtime", output)
        self.assertIn("runner/__init__.py", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_without_the_price_table_is_refused(self):
        self.init()
        self.git(self.dev, "rm", "-q", "prices/api.json")
        self.commit("candidato sem tabela de preços")
        self.assertIn("não contém os arquivos do runtime", self.cli(self.runtime, "promote", code=1))
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_without_the_handoff_schema_is_refused(self):
        self.init()
        self.git(self.dev, "rm", "-rq", "schemas")
        self.commit("candidato sem schema do handoff")
        output = self.cli(self.runtime, "promote", code=1)
        self.assertIn("não contém os arquivos do runtime", output)
        self.assertIn("schemas", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_operations_leave_runtime_without_bytecode(self):
        self.init()
        self.gates("candidate")
        self.commit("candidato")
        environment = {key: value for key, value in self.env.items() if key != "PYTHONDONTWRITEBYTECODE"}
        for arguments in (["promote"], ["run", "--dry-run"], ["status"]):
            result = subprocess.run([sys.executable, str(self.runtime / ENTRY), *arguments], cwd=self.root,
                                    env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.runtime, "status", "--porcelain", "--ignored"), "")

    def test_promotion_runs_old_and_new_gates_and_rollback_does_not_move_dev(self):
        self.init()
        self.gates("candidate", "pass")
        second = self.commit("candidato")
        self.git(self.dev, "tag", "stable-2", second)
        output = self.cli(self.runtime, "promote", "stable-2")
        self.assertIn("Gate stable", output)
        self.assertIn("Gate candidate", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), second)
        self.cli(self.runtime, "rollback", "stable-1")
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(self.dev, "rev-parse", "HEAD"), second)

    def test_dirty_or_failed_candidate_never_activates(self):
        self.init()
        self.write("fail-gate", "")
        self.gates("weaker", "pass")
        self.assertIn("alterações locais", self.cli(self.runtime, "promote", code=1))
        second = self.commit("não pode desativar o gate estável")
        self.assertIn("Gate stable falhou", self.cli(self.runtime, "promote", code=1))
        output = self.cli(self.runtime, "rollback", second, code=1)
        self.assertIn("anteriormente validado", output)
        (self.dev / "fail-gate").unlink()
        self.gates("broken", "raise SystemExit(3)")
        self.commit("gate candidato falha")
        self.assertIn("Gate broken falhou", self.cli(self.runtime, "promote", code=1))
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_unmanaged_runtime_changes_are_refused(self):
        self.init()
        (self.runtime / RULES).write_text("dirty")
        output = self.cli(self.runtime, "run", "--dry-run", code=1)
        self.assertIn("alterações locais", output)
        self.git(self.runtime, "restore", str(RULES))
        self.write(RULES, "outro commit")
        second = self.commit("candidato não validado")
        self.git(self.runtime, "switch", "--detach", second)
        output = self.cli(self.runtime, "run", "--dry-run", code=1)
        self.assertIn("commit validado", output)

    def test_a_second_promotion_is_refused_while_the_first_runs_its_gates(self):
        self.init()
        marker, release = self.root / "held-started", self.root / "held-release"
        held = (f"import pathlib, time; pathlib.Path({str(marker)!r}).touch(); end = time.monotonic() + {ORPHAN_SECONDS}\n"
                f"while not pathlib.Path({str(release)!r}).exists() and time.monotonic() < end: time.sleep(0.02)")
        self.write(CATALOG, json.dumps([{"id": "stable", "python": ["-c", GATE]},
                                        {"id": "held", "python": ["-c", held]}]))
        second = self.commit("candidato com gate que espera")
        with subprocess.Popen(self.command(self.runtime, "promote"), cwd=self.root, env=self.env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True) as first:
            try:
                self.until(marker.exists, "o gate do candidato não iniciou")
                self.assertTrue(marker.exists(), "o gate do candidato não iniciou")
                self.assertIn("runtime está ocupado", self.cli(self.runtime, "promote", code=1))
                self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
            finally:
                release.touch()
                try:
                    output, _ = first.communicate(timeout=HANG_SECONDS)
                finally:
                    if first.poll() is None:
                        self.kill_held_cycle(first, self.dev / ".git/flexus-state/current.json")
        self.assertEqual(first.returncode, 0, output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), second)

    def test_promotion_and_rollback_do_not_wait_for_a_consumer_on_the_active_version(self):
        self.init()
        root = self.consumer()
        self.hold_in(root)
        version = self.version_runtime(self.first)
        with self.held_consumer(root) as controller:
            second = self.promote_next()
            self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), second)
            self.assertEqual(self.git(version, "rev-parse", "HEAD"), self.first)
            self.cli(self.runtime, "rollback", self.first)
            self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
            self.release_held(controller)
        self.assertIn("| T001 | DONE |", (root / BACKLOG).read_text())
        self.assertIn(f"Runtime: {self.first}", self.prompts()[-1]["prompt"])

    def test_version_from_before_the_project_locks_runs_and_resumes_with_its_own_code(self):
        earlier = "2d5c1be97d742edf7993d3bc441860b1ab3f1134"

        def show(path):
            return subprocess.run(["git", "show", f"{earlier}:{path}"], cwd=ROOT, check=True, capture_output=True,
                                  text=True, encoding="utf-8").stdout

        current = runtime_files(ROOT, "HEAD")
        # That version declared less than the current one, so its files come from its own commit.
        declared = subprocess.run(["git", "ls-tree", "-r", "--name-only", earlier, "--", "runner", "providers",
                                   "flexus_config", "schemas", "defaults", "prices", "quality-gates/methodology.json"],
                                  cwd=ROOT, check=True, capture_output=True, text=True).stdout.splitlines()
        instructions = runpy.run_path(str(ROOT / ENTRY))
        files = (str(ENTRY), str(LEGACY), *instructions["INSTRUCTIONS"],
                 *instructions["ROLE_INSTRUCTIONS"].values(), *declared)
        for path in set(current) - set(files):
            (self.dev / path).unlink()
        for path in set(files) - {str(RULES)}:
            self.write(path, show(path))
        self.first = self.commit("versão anterior aos locks por projeto")
        self.git(self.dev, "tag", "-f", "stable-1")
        # That version installs beside the development, and the current init refuses it.
        self.install_previous(self.first)
        root = self.consumer()
        (self.root / "crash").write_text("T001 developer")
        self.cli(self.previous, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001", code=1)
        self.cli(self.previous, "run", "--harness", "codex", "--tasks", "T001", code=1)
        (self.root / "crash").unlink()
        for path in set(files) | set(current):
            if path != str(RULES) and (ROOT / path).is_file():
                self.write(path, (ROOT / path).read_text(encoding="utf-8"))
        # The developer stopped after the test of the tester: the gate of the promotion needs its counterpart.
        self.write("done/T001", "simulated\n")
        second = self.commit("docs(T001): versão atual")
        self.cli(self.previous, "promote")
        self.cli(self.dev, "migrate", "--apply")
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), second)

        for project in (("--project-dir", str(root)), ()):
            sessions = len(self.prompts())
            self.assertIn("T001: DONE", self.cli(self.runtime, "run", *project, "--resume"))
            for record in self.prompts()[sessions:]:
                self.assertIn(f"Runtime: {self.first}", record["prompt"])
        self.cli(self.runtime, "run", "--project-dir", str(self.consumer()), "--harness", "codex", "--tasks", "T001")

    def worktrees(self):
        return self.git(self.dev, "worktree", "list", "--porcelain")

    def test_remove_takes_an_unused_version_and_its_consumer_recreates_it(self):
        self.init()
        root = self.consumer()
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001")
        self.promote_next()
        version = self.version_runtime(self.first)
        self.assertTrue(version.exists())
        self.assertIn(str(version), self.worktrees())
        self.cli(self.runtime, "remove", self.first)
        self.assertFalse(version.exists())
        self.assertNotIn(str(version), self.worktrees())
        # Removal leaves the validated ref, so the version can be installed again.
        self.assertIn(self.first, self.git(self.dev, "for-each-ref", "--format=%(objectname)", "refs/flexus/validated"))
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T002")
        self.assertTrue(version.exists())
        self.assertIn(f"Runtime: {self.first}", self.prompts()[-1]["prompt"])

    def test_remove_refuses_the_active_version_and_keeps_both_worktrees(self):
        self.init()
        second = self.promote_next()
        root = self.consumer(runtime=second)
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001")
        own = self.version_runtime(second)
        self.assertTrue(own.exists())
        before = self.worktrees()
        self.cli(self.runtime, "remove", second, code=1)
        self.assertTrue(self.runtime.exists())
        self.assertTrue(own.exists())
        self.assertEqual(self.worktrees(), before)

    def test_remove_refuses_a_version_in_use_by_a_running_project_and_names_its_path(self):
        self.init()
        root = self.consumer()
        self.hold_in(root)
        version = self.version_runtime(self.first)
        with self.held_consumer(root) as controller:
            self.promote_next()
            output = self.cli(self.runtime, "remove", self.first, code=1)
            self.assertIn(str(root), output)
            self.assertTrue(version.exists())
            self.assertIn(str(version), self.worktrees())
            self.release_held(controller)
        self.assertIn("| T001 | DONE |", (root / BACKLOG).read_text())

    def test_remove_refuses_a_paused_version_until_its_execution_is_cancelled(self):
        self.init()
        root = self.consumer()
        project = ("--project-dir", str(root))
        self.hold_in(root)
        version = self.version_runtime(self.first)
        with self.held_consumer(root) as controller:
            self.assertIn("antes da próxima sessão", self.cli(self.runtime, "pause", *project))
            (self.root / "resume").touch()
            (self.root / "hold").unlink()
            self.ended(controller, 130)
            (self.root / "resume").unlink()
        self.assertEqual(self.execution(root)["state"], "paused")
        # The paused execution stays on the previous version.
        self.promote_next()
        output = self.cli(self.runtime, "remove", self.first, code=1)
        self.assertIn(str(root), output)
        self.assertTrue(version.exists())
        self.assertIn(str(version), self.worktrees())
        self.cli(self.runtime, "cancel", "--reason", "scope", *project)
        self.cli(self.runtime, "remove", self.first)
        self.assertFalse(version.exists())
        self.assertNotIn(str(version), self.worktrees())



if __name__ == "__main__":
    unittest.main()
