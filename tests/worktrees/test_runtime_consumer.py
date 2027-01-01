"""Cycles that target a consumer checkout."""
from contextlib import ExitStack
import datetime
import json
import re
import signal
import subprocess
import unittest

from worktree_case import BACKLOG, GATE, ROLES, RULES, WorktreeCase
from runner.context.context import HEADER


class ConsumerTests(WorktreeCase):
    """Cycles that target a consumer checkout."""

    def test_resumed_consumer_keeps_the_rules_and_gates_of_the_initial_commit(self):
        self.init()
        self.change_agent('        if (fixture / "break-gate").exists():',
                          '        overwrite("AGENTS.md", "REGRAS ALTERADAS\\n")\n        if (fixture / "break-gate").exists():')
        root = self.interrupted_consumer(files={"AGENTS.md": "REGRAS DO CONSUMIDOR\n"})
        base = self.execution(root)["cycle"]["base"]
        output = self.resume_consumer(root)
        self.assertIn("T001: DONE", output)
        # The initial commit passed before the first session of the cycle.
        self.assertNotIn(f"Gates da etapa task em {base[:12]}", output)
        for record in self.prompts()[3:]:
            self.assertIn("REGRAS DO CONSUMIDOR", record["prompt"].split(HEADER)[0])
            self.assertNotIn("REGRAS ALTERADAS", record["prompt"].split(HEADER)[0])
            self.assertIn(f"Regras locais: AGENTS.md, docs/ENGINEERING-STANDARDS.md do projeto em {base}", record["prompt"].split(HEADER)[0])

    def test_resumed_consumer_cannot_weaken_its_gates(self):
        self.init()
        root = self.interrupted_consumer()
        weaker = json.dumps([{"id": "weak", "python": ["-c", "pass"]}])
        self.change_agent('    Path("fail-gate").unlink(missing_ok=True)',
                          f'    Path("quality-gates/project.json").write_text({weaker!r})\n    Path("fail-gate").touch()')
        self.assertIn("Gate stable falhou", self.resume_consumer(root, code=1))
        self.assertNotIn("| T001 | DONE", (root / BACKLOG).read_text())

    def test_initial_commit_with_another_catalog_is_refused(self):
        self.init()
        root = self.consumer()
        earlier = self.git(root, "rev-parse", "HEAD")
        (root / "quality-gates/project.json").write_text(json.dumps([{"id": "stricter", "python": ["-c", GATE]}]))
        self.git(root, "commit", "-qam", "outro catálogo")
        (self.root / "break-gate").touch()
        self.run_consumer(root)
        (self.root / "break-gate").unlink()
        document = self.execution(root)
        document["cycle"]["base"] = earlier
        self.keep(document, root)
        saved, sessions = self.state_files(root), len(self.prompts())
        self.assertIn("difere do que o Runner guardou", self.resume_consumer(root, code=1))
        self.assertEqual((self.state_files(root), len(self.prompts())), (saved, sessions))

    def test_resumed_consumer_keeps_the_catalog_of_the_cycle_after_an_earlier_task_changed_it(self):
        self.init()
        root = self.consumer()
        candidate = json.dumps([{"id": "candidate", "python": ["-c", "raise SystemExit(17)"]}])
        self.change_agent('    Path("fail-gate").unlink(missing_ok=True)',
                          f'    if task == "T001":\n'
                          f'        Path("quality-gates/project.json").write_text({candidate!r})\n'
                          '    Path("fail-gate").unlink(missing_ok=True)')
        (self.root / "crash").write_text("T002 technical_planner")
        output = self.run_consumer(root, "T002")
        (self.root / "crash").unlink()
        self.assertIn("T001: DONE", output)
        self.assertNotIn("Gate candidate", output)
        record = self.execution(root)
        self.assertEqual((record["task"]["id"], record["cycle"]["started"]), ("T002", 2))
        self.assertNotEqual(record["task"]["base"], record["cycle"]["base"])
        # The live cycle would have judged T002 with the catalog of its initial commit, so the resumed one does too.
        output = self.resume_consumer(root)
        self.assertIn("T002: DONE", output)
        self.assertNotIn("Gate candidate", output)
        self.assertEqual((root / "quality-gates/project.json").read_text(), candidate)

    def test_run_project_dir_targets_consumer_and_keeps_dev_and_runtime(self):
        self.init()
        consumer = self.root / "consumer"
        consumer.mkdir()
        self.git(consumer, "init", "-b", "main")
        self.git(consumer, "config", "user.name", "Consumer Test")
        self.git(consumer, "config", "user.email", "consumer@example.invalid")
        self.git(consumer, "config", "commit.gpgsign", "false")
        self.git(consumer, "config", "maintenance.auto", "false")
        (consumer / "docs").mkdir()
        (consumer / BACKLOG).write_text("| T001 | TODO | — | consumer first | evidence |\n", encoding="utf-8")
        (consumer / "flexus.yaml").write_text(f'runtime: "{self.first}"\n', encoding="utf-8")
        (consumer / "quality-gates").mkdir()
        (consumer / "quality-gates/project.json").write_text(
            json.dumps([{"id": "stable", "python": ["-c", GATE]}]), encoding="utf-8")
        self.git(consumer, "add", ".")
        self.git(consumer, "commit", "-qm", "base do consumidor")
        base = self.git(consumer, "rev-parse", "HEAD")
        dev_backlog = (self.dev / BACKLOG).read_text()

        output = self.cli(self.runtime, "run", "--project-dir", str(consumer), "--harness", "codex", "--tasks", "T001")

        self.assertIn("T001: DONE", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES)
        for record in self.prompts():
            self.assertEqual(record["cwd"], str(consumer))
        for number, role in enumerate(ROLES, 1):
            self.assertTrue((consumer / f"docs/handoffs/T001/{number}-{role}.json").is_file())
        titles = self.git(consumer, "log", "--format=%s", f"{base}..HEAD").splitlines()
        self.assertEqual(len(titles), len(ROLES))
        self.assertTrue(all("T001" in title for title in titles))
        metrics = [json.loads(line) for path in (consumer / ".git/flexus-runs").glob("*.jsonl")
                   for line in path.read_text().splitlines()]
        self.assertEqual([record["role"] for record in metrics], ROLES)
        self.assertIn("| T001 | DONE |", (consumer / BACKLOG).read_text())
        self.assertEqual(self.git(consumer, "status", "--porcelain"), "")
        self.assertEqual((self.dev / BACKLOG).read_text(), dev_backlog)
        self.assertEqual(self.git(self.dev, "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(self.runtime, "status", "--porcelain", "--ignored"), "")

    def test_consumer_with_an_unknown_runtime_is_refused(self):
        self.init()
        root = self.consumer(files={"flexus.yaml": f'runtime: "{"0" * 40}"\n'})
        for extra in ((), ("--dry-run",)):
            output = self.run_consumer(root, *extra)
            self.assertIn("0" * 40, output)
            self.assertIn(self.first, output)
            self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_old_runtime_field_still_runs_with_a_warning_and_not_beside_the_new_one(self):
        self.init()
        root = self.consumer()
        self.assertIn("AVISO: o campo runtime", self.run_consumer(root, code=0))
        both = self.consumer(files={"flexus.yaml": f'runtime: "{self.first}"\nflexus: ">=0.12"\n'})
        self.assertIn("runtime e flexus", self.run_consumer(both))

    def runtimes_of_sessions(self, root):
        """Versions named in the prompts of the sessions of one project."""
        return {re.search(r"^Runtime: (\w+)$", record["prompt"], re.M)[1]
                for record in self.prompts() if record["cwd"] == str(root)}

    def test_minimum_and_absent_versions_run_on_the_active_one_and_a_fixed_one_on_its_tag(self):
        self.init()
        self.git(self.dev, "update-ref", "refs/tags/v0.12.0", self.first)
        self.write("VERSION", "0.13.0\n")
        second = self.commit("chore(T001): próxima versão")
        self.cli(self.runtime, "promote")
        for text, expected in (('flexus: ">=0.12"\n', second), ('flexus: "0.13.0"\n', second),
                               ('flexus: "0.12.0"\n', self.first), (None, second)):
            with self.subTest(text=text):
                root = self.consumer(files={"flexus.yaml": text})
                self.assertIn("T001: DONE", self.run_consumer(root, code=0))
                self.assertEqual(self.runtimes_of_sessions(root), {expected})

    def test_version_that_is_not_installed_is_refused_with_the_update_command(self):
        self.init()
        for required in (">=99.0", "0.11.0"):
            root = self.consumer(files={"flexus.yaml": f'flexus: "{required}"\n'})
            tag = "v99.0.0" if required == ">=99.0" else "v0.11.0"
            for extra in ((), ("--dry-run",)):
                with self.subTest(required=required, extra=extra):
                    output = self.run_consumer(root, *extra)
                    for text in (required, "0.12.0", "uv tool install --force", f"@{tag}'", "promote"):
                        self.assertIn(text, output)
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertEqual(list(self.home.glob("runtime-*")), [])

    def test_consumer_declares_a_minimum_flexus_version_and_runs_on_the_active_runtime(self):
        self.init()
        root = self.consumer(files={"flexus.yaml": 'flexus: ">=0.12"\n'})
        output = self.run_consumer(root, code=0)
        self.assertIn("T001: DONE", output)

    def test_invalid_targets_are_refused_before_any_session(self):
        self.init()
        clean = self.consumer()
        dirty = self.root / "dirty"
        clean.rename(dirty)  # the helper numbers its checkouts, so the name is free
        (dirty / "loose.txt").write_text("x\n")
        detached = self.consumer()
        self.git(detached, "checkout", "-q", "--detach")
        nested = self.consumer()
        (nested / "sub").mkdir()
        custom = self.consumer(files={"flexus.yaml": f'runtime: "{self.first}"\npaths:\n  tasks: docs/BACKLOG.md\n'})
        handoff = self.consumer(files={"flexus.yaml": f'runtime: "{self.first}"\npaths:\n  progress: docs/HANDOFF.md\n'})
        for root, cause in ((self.dev, "próprio Flexus"), (self.runtime, "próprio Flexus"), (dirty, "alterações locais"),
                            (detached, "branch"), (nested / "sub", "raiz do repositório"), (self.root / "missing", "diretório"),
                            (custom, "paths.tasks"), (handoff, "paths.progress")):
            with self.subTest(root=root.name):
                self.assertIn(cause, self.run_consumer(root))
                self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_consumer_gate_failing_at_the_base_stops_without_a_prompt(self):
        self.init()
        root = self.consumer(files={"fail-gate": "x\n"})
        self.assertIn("Gate stable", self.run_consumer(root))
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_consumer_catalog_is_pinned_at_the_base_commit(self):
        self.init()
        root = self.consumer()
        weaker = json.dumps([{"id": "weak", "python": ["-c", "pass"]}])
        agent = (self.root / "agent.py").read_text().replace(
            'if task == "T001":', f'if task == "T001" and role == "developer":\n'
            f'        Path("quality-gates/project.json").write_text({weaker!r})\n        Path("fail-gate").touch()\n'
            f'    if False:')
        (self.root / "agent.py").write_text(agent)
        output = self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001",
                          "T002", code=1)
        self.assertIn("Gate stable", output)
        self.assertEqual([record["task"] if "task" in record else record["role"] for record in self.prompts()][-1],
                         "developer")
        self.assertNotIn("| T002 | DONE", (root / BACKLOG).read_text())

    def test_profile_gates_follow_the_profiles_of_the_base_commit(self):
        self.init()
        typed = "from pathlib import Path; assert not Path('fail-typed').exists()"
        catalog = json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", GATE]},
            {"id": "typed", "python": ["-c", typed], "profiles": ["typescript"]},
            {"id": "native", "python": ["-c", "raise SystemExit(5)"], "profiles": ["swift"]}]})
        pin = f'runtime: "{self.first}"\n'
        root = self.consumer(catalog=catalog, files={"flexus.yaml": pin + "profiles: [typescript]\n"})
        agent = (self.root / "agent.py").read_text().replace(
            'if task == "T001":', f'if task == "T001" and role == "developer":\n'
            f'        Path("flexus.yaml").write_text({pin + "profiles: []" + chr(10)!r})\n        Path("fail-typed").touch()\n'
            f'    if False:')
        (self.root / "agent.py").write_text(agent)
        output = self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001",
                          "T002", code=1)
        self.assertIn("Gate typed", output)
        self.assertIn("native", output)  # swift gate of a project without swift stays NOT_APPLICABLE
        self.assertEqual(self.prompts()[-1]["role"], "developer")
        self.assertNotIn("| T002 | DONE", (root / BACKLOG).read_text())

    def test_catalog_without_a_required_task_gate_is_refused(self):
        self.init()
        for catalog in (None, "[]", json.dumps([{"id": "late", "python": ["-c", "pass"], "stages": ["release"]}])):
            with self.subTest(catalog=catalog):
                root = self.consumer(catalog=catalog or "[]")
                if catalog is None:
                    (root / "quality-gates/project.json").unlink()
                    self.git(root, "add", "-A")
                    self.git(root, "commit", "-qm", "sem catálogo")
                self.assertIn("project.json", self.run_consumer(root))
                self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_consumer_prompt_uses_its_own_local_rules_and_not_the_flexus_ones(self):
        self.write("AGENTS.md", "REGRAS DO FLEXUS\n")
        self.write("docs/ENGINEERING-STANDARDS.md", "PADROES DO FLEXUS\n## Commits assinados\nAUTORIZACAO DO FLEXUS\n")
        self.first = self.commit("regras do flexus")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        root = self.consumer(files={"AGENTS.md": "REGRAS DO CONSUMIDOR\n",
                                    "docs/ENGINEERING-STANDARDS.md": "PADROES DO CONSUMIDOR\n"})
        agent = (self.root / "agent.py").read_text().replace(
            'if task == "T001":', 'if task == "T001":\n        overwrite("AGENTS.md", "REGRAS ALTERADAS\\n")\n    if False:')
        (self.root / "agent.py").write_text(agent)
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001", code=0)
        self.assertEqual(len(self.prompts()), 4)
        for record in self.prompts():
            prompt = record["prompt"].split(HEADER)[0]
            for kept in ("REGRAS DO CONSUMIDOR", "PADROES DO CONSUMIDOR", "# Flexus executor", "METODOLOGIA ESTÁVEL"):
                self.assertIn(kept, prompt)
            for absent in ("REGRAS DO FLEXUS", "PADROES DO FLEXUS", "AUTORIZACAO DO FLEXUS", "REGRAS ALTERADAS",
                           "## Commits assinados"):
                self.assertNotIn(absent, prompt)

    def test_rollback_makes_a_consumer_pinned_to_the_previous_runtime_run_again(self):
        self.init()
        root = self.consumer()
        self.write("docs/note.md", "next\n")
        second = self.commit("segunda versão")
        self.cli(self.runtime, "promote")
        self.assertIn(second, self.cli(self.runtime, "status"))
        # A validated runtime that is no longer the active one still runs the consumer that declares it.
        self.assertIn("T001: DONE", self.run_consumer(root, code=0))
        self.assertIn(f"Runtime: {self.first}", self.prompts()[-1]["prompt"])
        self.cli(self.runtime, "rollback", self.first)
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T002", code=0)
        self.assertIn("| T002 | DONE |", (root / BACKLOG).read_text())

    def test_two_consumers_run_their_own_versions_at_the_same_time(self):
        self.init()
        old = self.consumer()
        self.write(RULES, "METODOLOGIA NOVA\n")
        second = self.promote_next()
        new = self.consumer(runtime=second)
        self.hold_in(old, new)
        with self.held_consumer(old) as first_cycle, self.held_consumer(new) as second_cycle:
            for root, revision, rules in ((old, self.first, "METODOLOGIA ESTÁVEL"), (new, second, "METODOLOGIA NOVA")):
                prompt = next(record["prompt"] for record in self.prompts() if record["cwd"] == str(root))
                self.assertIn(f"Runtime: {revision}", prompt)
                self.assertIn(rules, prompt)
                self.assertEqual(self.git(self.version_runtime(revision), "rev-parse", "HEAD"), revision)
            self.release_held(first_cycle, second_cycle)
        for root, revision in ((old, self.first), (new, second)):
            self.assertIn("| T001 | DONE |", (root / BACKLOG).read_text())
            path = self.version_runtime(revision)
            self.assertEqual(self.git(path, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
            self.assertEqual(self.git(path, "rev-parse", "HEAD"), revision)
            self.assertEqual(self.git(path, "status", "--porcelain", "--ignored"), "")
        (self.version_runtime(self.first) / "loose.txt").write_text("x\n")
        sessions = len(self.prompts())
        output = self.cli(self.runtime, "run", "--project-dir", str(old), "--harness", "codex", "--tasks", "T002", code=1)
        self.assertIn(str(self.version_runtime(self.first)), output)
        self.assertEqual(len(self.prompts()), sessions)

    def test_two_tasks_of_one_consumer_run_at_the_same_time_in_their_own_worktrees(self):
        self.init()
        root = self.consumer()
        (root / BACKLOG).write_text("| T001 | TODO | — | one | evidence |\n| T003 | TODO | — | three | evidence |\n",
                                    encoding="utf-8")
        self.git(root, "commit", "-qam", "tarefas independentes")
        head = self.git(root, "rev-parse", "HEAD")
        tasks = ("T001", "T003")
        worktrees = {task: self.task_worktree(root, f"{task}-1") for task in tasks}
        records = {task: root / ".git/flexus-executions" / f"{task}-1" for task in tasks}
        self.hold_in(*worktrees.values())
        def stop(controller, state_path):
            # A controller that already exited is not signalled: macOS refuses a signal to a zombie group.
            if controller.poll() is None:
                self.kill_held_cycle(controller, state_path)

        with ExitStack() as stack:
            controllers = {}
            for task in tasks:
                log = stack.enter_context((self.root / f"{root.name}-{task}.log").open("w"))
                command = self.command(self.runtime, "run", "--project-dir", str(root), "--harness", "codex",
                                       "--tasks", task, "--worktree")
                controllers[task] = subprocess.Popen(command, cwd=self.root, env=self.env, stdout=log,
                                                     stderr=subprocess.STDOUT, start_new_session=True)
                stack.callback(stop, controllers[task], records[task] / "flexus-state/current.json")

            def opened():
                for task, controller in controllers.items():
                    self.assertIsNone(controller.poll(), (self.root / f"{root.name}-{task}.log").read_text())
                return ((self.root / "prompts.jsonl").exists()
                        and {record["cwd"] for record in self.prompts()} >= {str(path) for path in worktrees.values()})

            self.until(opened, "as duas sessões não abriram")
            # The principal checkout stays as it was while both sessions are held.
            self.assertEqual(self.git(root, "rev-parse", "HEAD"), head)
            self.assertEqual(self.git(root, "status", "--porcelain"), "")
            self.assertEqual(sorted(path.name for path in (root / ".git/flexus-executions").iterdir()),
                             [f"{task}-1" for task in tasks])
            for task in tasks:
                document = json.loads((records[task] / "flexus-state/current.json").read_text(encoding="utf-8"))
                self.assertEqual(document["task"]["id"], task)
                self.assertEqual(self.git(root, "rev-parse", f"flexus/{task}-1"), head)
            refs = self.git(root, "for-each-ref", "--format=%(refname)", "refs/flexus/").split()
            self.assertTrue(refs)
            for ref in refs:
                self.assertTrue(any(ref.startswith(f"refs/flexus/executions/{task}-1/") for task in tasks), ref)
            self.release_held(*controllers.values())
        for task in tasks:
            self.assertIn(f"| {task} | DONE |", (root / BACKLOG).read_text(encoding="utf-8"))
            cwds = {record["cwd"] for record in self.prompts() if re.search(rf"^Tarefa: {task}$", record["prompt"], re.M)}
            self.assertEqual(cwds, {str(worktrees[task])})
        self.assertEqual(self.git(root, "status", "--porcelain"), "")
        self.assertFalse(any(path.exists() for path in worktrees.values()))

    def test_parallel_option_runs_two_independent_tasks_of_one_consumer_at_the_same_time(self):
        self.init()
        root = self.consumer()
        (root / BACKLOG).write_text("| T001 | TODO | — | one | evidence |\n| T003 | TODO | — | three | evidence |\n",
                                    encoding="utf-8")
        self.git(root, "commit", "-qam", "tarefas independentes")
        head = self.git(root, "rev-parse", "HEAD")
        tasks = ("T001", "T003")
        worktrees = {task: self.task_worktree(root, f"{task}-1") for task in tasks}
        records = {task: root / ".git/flexus-executions" / f"{task}-1" for task in tasks}
        self.hold_in(*worktrees.values())
        command = self.command(self.runtime, "run", "--project-dir", str(root), "--harness", "codex",
                               "--parallel", "2")
        log = self.root / f"{root.name}-parallel.log"
        with ExitStack() as stack:
            output = stack.enter_context(log.open("w"))
            controller = subprocess.Popen(command, cwd=self.root, env=self.env, stdout=output,
                                          stderr=subprocess.STDOUT, start_new_session=True)
            for task in tasks:
                stack.callback(lambda task=task: controller.poll() is None
                               and self.kill_held_cycle(controller, records[task] / "flexus-state/current.json"))

            def opened():
                self.assertIsNone(controller.poll(), log.read_text(encoding="utf-8"))
                return ((self.root / "prompts.jsonl").exists()
                        and {record["cwd"] for record in self.prompts()} >= {str(path) for path in worktrees.values()})

            self.until(opened, "as duas sessões não abriram ao mesmo tempo")
            # Both sessions are open together, and the principal checkout stays as it was.
            self.assertEqual(self.git(root, "rev-parse", "HEAD"), head)
            self.release_held(controller)
        self.assertEqual(self.git(root, "status", "--porcelain"), "")
        for task in tasks:
            self.assertIn(f"| {task} | DONE |", (root / BACKLOG).read_text(encoding="utf-8"))
            cwds = {record["cwd"] for record in self.prompts() if re.search(rf"^Tarefa: {task}$", record["prompt"], re.M)}
            self.assertEqual(cwds, {str(worktrees[task])})

    def independent_tasks(self, *tasks):
        root = self.consumer()
        (root / BACKLOG).write_text("".join(f"| {task} | TODO | — | one | evidence |\n" for task in tasks),
                                    encoding="utf-8")
        self.git(root, "commit", "-qam", "tarefas independentes")
        return root

    def parallel_controller(self, stack, root, limit, held):
        """Start run --parallel with the sessions of the held executions waiting."""
        worktrees = [self.task_worktree(root, f"{task}-1") for task in held]
        self.hold_in(*worktrees)
        log = self.root / f"{root.name}-parallel.log"
        output = stack.enter_context(log.open("w"))
        controller = subprocess.Popen(self.command(self.runtime, "run", "--project-dir", str(root), "--harness",
                                                   "codex", "--parallel", str(limit)),
                                      cwd=self.root, env=self.env, stdout=output, stderr=subprocess.STDOUT,
                                      start_new_session=True)
        for task in held:
            state = root / ".git/flexus-executions" / f"{task}-1" / "flexus-state/current.json"
            stack.callback(lambda state=state: controller.poll() is None and self.kill_held_cycle(controller, state))

        def opened():
            self.assertIsNone(controller.poll(), log.read_text(encoding="utf-8"))
            return ((self.root / "prompts.jsonl").exists()
                    and {record["cwd"] for record in self.prompts()} >= set(map(str, worktrees)))

        self.until(opened, "as sessões não abriram")
        return controller, log

    def test_parallel_task_that_fails_lets_the_others_end_and_opens_no_new_one(self):
        self.init()
        root = self.independent_tasks("T001", "T003", "T004")
        (self.root / "crash").write_text("T001 technical_planner")
        with ExitStack() as stack:
            controller, log = self.parallel_controller(stack, root, 2, ["T003"])
            self.until(lambda: "Tarefa encerrada: T001" in log.read_text(encoding="utf-8"), "T001 não encerrou")
            (self.root / "resume").touch()
            self.ended(controller, 1, log)
        backlog = (root / BACKLOG).read_text(encoding="utf-8")
        self.assertIn("| T003 | DONE |", backlog)
        self.assertIn("| T004 | TODO |", backlog)
        self.assertFalse((root / ".git/flexus-executions/T004-1").exists())

    def test_signal_ends_every_parallel_execution_and_keeps_them_resumable(self):
        self.init()
        root = self.independent_tasks("T001", "T003")
        with ExitStack() as stack:
            controller, log = self.parallel_controller(stack, root, 2, ["T001", "T003"])
            controller.send_signal(signal.SIGTERM)
            self.ended(controller, 130, log)
        for task in ("T001", "T003"):
            path = root / ".git/flexus-executions" / f"{task}-1" / "flexus-state/current.json"
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["state"], "interrupted")

    def test_one_slot_of_the_machine_runs_parallel_tasks_in_series(self):
        self.init()
        for options, slots in ((("--parallel", "1"), "none"), (("--parallel", "2"), "1")):
            with self.subTest(options=options, slots=slots):
                (self.root / "prompts.jsonl").unlink(missing_ok=True)
                self.cli(self.runtime, "limits", "--executions", slots)
                root = self.independent_tasks("T001", "T003")
                self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--max-tasks", "2",
                         *options)
                order = [re.search(r"^Tarefa: (T\d+)$", record["prompt"], re.M)[1] for record in self.prompts()]
                self.assertEqual(order, ["T001"] * 4 + ["T003"] * 4)

    def test_a_run_of_the_principal_checkout_that_waits_for_a_slot_does_not_block_the_integration(self):
        self.init()
        self.cli(self.runtime, "limits", "--executions", "1")
        root = self.consumer()
        (root / BACKLOG).write_text("| T001 | TODO | — | one | evidence |\n| T003 | TODO | — | three | evidence |\n",
                                    encoding="utf-8")
        self.git(root, "commit", "-qam", "tarefas independentes")
        worktree = self.task_worktree(root, "T001-1")
        record = root / ".git/flexus-executions/T001-1/flexus-state/current.json"
        self.hold_in(worktree)
        command = self.command(self.runtime, "run", "--project-dir", str(root), "--harness", "codex")
        logs = [self.root / "worktree.log", self.root / "principal.log"]
        with ExitStack() as stack:
            def start(log, *extra):
                output = stack.enter_context(log.open("w"))
                controller = subprocess.Popen([*command, *extra], cwd=self.root, env=self.env, stdout=output,
                                              stderr=subprocess.STDOUT, start_new_session=True)
                stack.callback(lambda: controller.poll() is None and self.kill_held_cycle(controller, record))
                return controller

            isolated = start(logs[0], "--tasks", "T001", "--worktree")
            self.until(lambda: (self.root / "prompts.jsonl").exists(), "a sessão do worktree não abriu")
            principal = start(logs[1], "--tasks", "T003")
            self.until(lambda: "Aguardando vez" in logs[1].read_text(), "o principal não esperou a vaga")
            # A second cycle of the checkout is refused while the first one still waits.
            self.assertIn(f"projeto {root}.",
                          self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex",
                                   "--tasks", "T003", code=1))
            self.release_held(isolated, principal)
        backlog = (root / BACKLOG).read_text(encoding="utf-8")
        for task in ("T001", "T003"):
            self.assertIn(f"| {task} | DONE |", backlog)
        self.assertEqual(self.git(root, "status", "--porcelain"), "")

    def test_a_commit_that_was_never_validated_is_refused_without_a_worktree(self):
        self.init()
        self.write("docs/note.md", "next\n")
        unvalidated = self.commit("sem promoção")
        root = self.consumer(runtime=unvalidated)
        output = self.run_consumer(root)
        self.assertIn(unvalidated, output)
        self.assertIn(self.first, output)
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertFalse(self.version_runtime(unvalidated).exists())

    def test_experiment_without_cost_authorization_only_shows_the_plan(self):
        self.write("experiments/contexto.json", json.dumps({
            "version": "0.1.0", "tasks": [{"id": "T001", "base": self.first}],
            "order": ["A", "B", "B", "A"], "interval_hours": 2, "additional_review": True}))
        self.first = self.commit("protocolo do experimento")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        head = self.git(self.dev, "rev-parse", "HEAD")
        status = self.git(self.dev, "status", "--porcelain")

        output = self.cli(self.runtime, "experiment", "--task", "T001", "--condition", "A")

        self.assertIn("T001", output)
        self.assertEqual(self.git(self.dev, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), status)
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertFalse((self.dev / ".git/flexus-experiment").exists())

    def accepted_task(self):
        """T001 accepted in the backlog, with the protocol pointing at the commit where it was still to do."""
        base = self.first
        self.write("experiments/contexto.json", json.dumps({
            "version": "0.1.0", "tasks": [{"id": "T001", "base": base}],
            "order": ["A", "B", "B", "A"], "interval_hours": 2, "additional_review": True}))
        self.write(BACKLOG, (self.dev / BACKLOG).read_text().replace(
            "| T001 | TODO | — | first | evidence |", "| T001 | DONE | — | first | [Evidências](evidence/T001.md) |"))
        self.first = self.commit("T001 aceita")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        return base

    def experiment(self, condition, *extra, code=0):
        return self.cli(self.runtime, "experiment", "--task", "T001", "--condition", condition, "--authorize-cost",
                        "--harness", "codex", *extra, code=code)

    def experiment_records(self):
        path = self.dev / ".git/flexus-experiment/executions.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def backdate(self, hours=3):
        """Move the recorded executions back, as a simulated clock would."""
        path = self.dev / ".git/flexus-experiment/executions.jsonl"
        records = self.experiment_records()
        for record in records:
            for key in ("started_at", "ended_at"):
                moment = datetime.datetime.strptime(record[key], "%Y-%m-%dT%H:%M:%SZ")
                record[key] = (moment - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        path.write_text("".join(json.dumps(record) + "\n" for record in records))

    def project_snapshot(self):
        return (self.git(self.dev, "for-each-ref"), self.git(self.dev, "status", "--porcelain"),
                self.git(self.dev, "rev-parse", "HEAD"),
                {str(path): path.read_bytes() for path in (self.dev / "docs").rglob("*") if path.is_file()},
                (self.dev / ".git/flexus-state").exists())

    def test_experiment_runs_isolated_and_discards_its_repository(self):
        base = self.accepted_task()
        before = self.project_snapshot()
        output = self.experiment("A")
        self.assertIn("T001: DONE", output)
        self.assertEqual(self.project_snapshot(), before)
        self.assertFalse(self.dev.with_name(f"{self.dev.name}-experiment").exists())
        starts = [event for path in (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
                  for event in map(json.loads, path.read_text().splitlines()) if event["event"] == "task_start"]
        self.assertEqual([event["purpose"] for event in starts], ["experiment"])
        [record] = self.experiment_records()
        self.assertEqual((record["task"], record["base"], record["condition"], record["repetition"],
                          record["state"], record["task_state"], record["cycle"]),
                         ("T001", base, "A", 1, "finished", "DONE", starts[0]["cycle"]))
        self.assertNotEqual(record["commit"], base)
        self.assertEqual(record["review"]["approved"], True)
        self.assertEqual(record["review"]["findings"], {"high": 0, "medium": 0, "low": 0})
        self.assertEqual(record["differences"], [])
        self.assertEqual(record["effective"]["base"], base)
        self.assertEqual(oct((self.dev / ".git/flexus-experiment/executions.jsonl").stat().st_mode & 0o777), "0o600")
        roles = [prompt["role"] for prompt in self.prompts()]
        self.assertEqual(roles, [*ROLES, "reviewer"])
        self.assertIn("T001: DONE", self.git(self.dev, "show", "HEAD:docs/TASKS.md").replace("| T001 | DONE |", "T001: DONE"))

    def test_experiment_ignores_the_automatic_resumption_of_the_project(self):
        self.write("flexus.yaml", "auto_resume: 7\ncontext_builder: true\n")
        self.accepted_task()
        output = self.experiment("A")
        self.assertIn("Retomadas automáticas: desligadas.", output)
        self.assertFalse(any(HEADER in record["prompt"] for record in self.prompts()))
        self.assertNotIn("agendador", output)
        # The directory exists since init, as a link to the data folder. Nothing is registered in it.
        self.assertEqual(list((self.dev / ".git/flexus-projects").glob("*.json")), [])

    def test_second_execution_respects_interval_and_sees_nothing_of_the_first(self):
        self.accepted_task()
        self.experiment("A")
        first = self.experiment_records()[0]
        sessions = len(self.prompts())
        self.assertFalse(any(HEADER in prompt["prompt"] for prompt in self.prompts()[:sessions]))
        self.assertIn("Intervalo do protocolo", self.experiment("B", code=1))
        self.assertEqual((len(self.prompts()), len(self.experiment_records())), (sessions, 1))
        for _ in range(2):
            self.backdate()
            self.experiment("B")
        records = self.experiment_records()
        self.assertEqual([(record["condition"], record["repetition"]) for record in records],
                         [("A", 1), ("B", 1), ("B", 2)])
        later = self.prompts()[sessions:]
        for prompt in later:
            # Only the branch of the execution and the refs that its own cycle writes.
            self.assertEqual([ref for ref in prompt["refs"] if not ref.startswith("refs/flexus/")],
                             ["refs/heads/experiment"])
            self.assertNotIn(first["commit"], prompt["prompt"])
            self.assertNotIn(first["cycle"], prompt["prompt"])
            self.assertFalse([name for name in prompt["records"] if name in ("flexus-runs", "flexus-experiment")])
        self.assertEqual(later[0]["handoffs"], [])
        self.assertEqual(later[0]["refs"], ["refs/flexus/cycle-base", "refs/flexus/task-base/T001", "refs/heads/experiment"])
        # The package goes only to the sessions of B, and never to the additional review.
        self.assertTrue(all(HEADER in prompt["prompt"] for prompt in later if prompt["role"] != "reviewer"))
        reviews = [prompt for prompt in self.prompts() if "Revisão adicional" in prompt["prompt"]]
        self.assertEqual(len(reviews), 3)

        def normalized(prompt):
            text = prompt["prompt"].replace(prompt["cwd"], "RAIZ")
            return re.sub(r"\b[0-9a-f]{40}\b", "COMMIT", text)

        self.assertEqual(len({normalized(prompt) for prompt in reviews}), 1)
        for prompt in reviews:
            self.assertNotIn(HEADER, prompt["prompt"])
            # Nothing of the cycle state, which holds the condition, is left in the repository it sees.
            self.assertEqual(prompt["records"], [])
            self.assertNotIn("condição", prompt["prompt"].lower().replace("condição de", ""))

    def test_divergent_configuration_is_refused_unless_accepted(self):
        self.accepted_task()
        self.experiment("A")
        self.backdate()
        sessions = len(self.prompts())
        self.write("flexus.yaml", "agents:\n  developer:\n    effort: max\n")
        output = self.experiment("B", code=1)
        self.assertIn("agents.developer", output)
        self.assertEqual((len(self.prompts()), len(self.experiment_records())), (sessions, 1))
        self.experiment("B", "--accept-difference")
        [difference] = self.experiment_records()[1]["differences"]
        self.assertEqual((difference["field"], difference["expected"]["effort"], difference["actual"]["effort"]),
                         ("agents.developer", None, "max"))

    def two_profiles(self, agents, second="[FLUXO:lightweight] pequena. evidence"):
        """T001 standard and T002 of another profile, with the agents of workflows and a simulated lightweight flow."""
        self.write("flexus.yaml", json.dumps({"workflows": agents}))
        self.write(BACKLOG, f"| T001 | TODO | — | first | evidence |\n| T002 | TODO | T001 | second | {second} |\n")
        self.first = self.commit("agentes por perfil")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        # Without a planner, the developer opens the task and the reviewer judges the RED exemption.
        self.change_agent('    Path("done").mkdir(exist_ok=True)',
                          '    content = content.replace(f"| {task} | TODO |", f"| {task} | IN_PROGRESS |")\n'
                          '    Path("done").mkdir(exist_ok=True)')
        self.change_agent('    handoff.update(verdict="approved", summary="simulated",',
                          '    if task == "T002":\n'
                          '        handoff["exception"] = {"approved": True, "reason": "simulated"}\n'
                          '    handoff.update(verdict="approved", summary="simulated",')

    def test_each_task_of_a_cycle_uses_the_agents_of_its_profile(self):
        developer = {"provider": "claude-code", "model": "claude-haiku-5-5"}
        self.two_profiles({"standard": {"agents": {"developer": {"model": "gpt-6-luna"}}},
                           "lightweight": {"agents": {"developer": developer}}})
        run = ("run", "--harness", "codex", "--tasks", "T001", "T002")
        preview = self.cli(self.runtime, *run, "--dry-run")
        for line in ("T001: agente resolvido de technical_planner: Codex · gpt-6.2-astra",
                     "T001: agente resolvido de developer: Codex · gpt-6-luna",
                     "T002: agente resolvido de developer: Claude Code · claude-haiku-5-5",
                     "T002: agente resolvido de reviewer: Codex · gpt-6.2-astra"):
            self.assertIn(line, preview)
        self.assertFalse((self.root / "prompts.jsonl").exists())

        self.assertIn("T002: DONE", self.cli(self.runtime, *run))

        self.assertEqual([(item["role"], item["harness"], item["model"]) for item in self.prompts()
                          if item["role"] in ("developer", "reviewer")],
                         [("developer", "codex", "gpt-6-luna"), ("reviewer", "codex", "gpt-6.2-astra"),
                          ("developer", "claude", "claude-haiku-5-5"), ("reviewer", "codex", "gpt-6.2-astra")])
        [archived] = (self.dev / ".git/flexus-state").rglob("T001-1.json")
        first = json.loads(archived.read_text())["task"]["agents"]["developer"]
        second = self.execution()["task"]["agents"]["developer"]
        self.assertEqual((first["harness"], first["model"]), ("codex", "gpt-6-luna"))
        self.assertEqual((second["harness"], second["model"]), ("claude-code", "claude-haiku-5-5"))

    def test_task_after_a_resumed_one_uses_the_agents_of_its_own_profile(self):
        self.two_profiles({"lightweight": {"agents": {"developer": {"model": "gpt-6-luna"}}}})
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "T002", "--recoveries", "0", code=1)
        (self.root / "break-gate").unlink()
        self.assertIn("T002: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual([item["model"] for item in self.prompts() if item["role"] == "developer"],
                         ["gpt-6.2-sol", "gpt-6.2-sol", "gpt-6-luna"])
        self.assertEqual(self.execution()["task"]["agents"]["developer"]["model"], "gpt-6-luna")

    def test_invalid_agent_of_a_profile_blocks_only_the_cycles_that_use_it(self):
        self.two_profiles({"lightweight": {"agents": {"developer": {"provider": "claude-code",
                                                                    "model": "claude-haiku-4-5"}}}})
        for extra in (("--tasks", "T001", "T002"), ()):
            with self.subTest(extra):
                output = self.cli(self.runtime, "run", "--harness", "codex", *extra, code=1)
                self.assertIn("workflows.lightweight.agents.developer", output)
                self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001"))

    def test_critical_task_that_codex_cannot_review_twice_is_refused_before_the_first_session(self):
        self.two_profiles({}, second="[FLUXO:critical] risco. evidence")
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "T002", code=1)
        self.assertIn("workflows.critical", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001"))

    def test_experiment_uses_the_agents_of_the_profile_of_the_task(self):
        self.accepted_task()
        self.write("flexus.yaml", json.dumps({"workflows": {"standard": {"agents": {
            "developer": {"model": "gpt-6-luna"}, "reviewer": {"model": "gpt-6.2-sol"}}}}}))
        self.experiment("A")
        self.assertEqual([(item["role"], item["model"]) for item in self.prompts()][2:],
                         [("developer", "gpt-6-luna"), ("reviewer", "gpt-6.2-sol"), ("reviewer", "gpt-6.2-sol")])
        [record] = self.experiment_records()
        agents = record["effective"]["agents"]
        self.assertEqual(sorted(agents), sorted(ROLES))
        self.assertEqual((agents["developer"]["model"], agents["reviewer"]["model"]), ("gpt-6-luna", "gpt-6.2-sol"))

    def test_experiment_plan_lists_order_and_estimate_without_writing(self):
        self.accepted_task()
        self.experiment("A")

        def written():
            private = [self.dev / ".git/flexus-runs", self.dev / ".git/flexus-experiment"]
            return (self.project_snapshot(), len(self.prompts()),
                    {str(path): path.read_bytes() for directory in private for path in directory.glob("*")})

        before = written()
        output = self.cli(self.runtime, "experiment", "--task", "T001", "--condition", "B")
        self.assertIn("A, B, B, A", output)
        self.assertIn("execuções registradas 1 (A) · próxima B", output)
        self.assertIn("estimativa", output)
        self.assertEqual(written(), before)

    def test_experiment_refuses_a_task_outside_the_protocol(self):
        self.accepted_task()
        self.assertIn("não está no protocolo", self.cli(
            self.runtime, "experiment", "--task", "T002", "--condition", "A", "--authorize-cost", code=1))
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertFalse(self.dev.with_name(f"{self.dev.name}-experiment").exists())


if __name__ == "__main__":
    unittest.main()
