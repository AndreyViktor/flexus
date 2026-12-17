"""Cycles that target a consumer checkout."""
import json
import unittest

from worktree_case import BACKLOG, GATE, ROLES, WorktreeCase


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
            self.assertIn("REGRAS DO CONSUMIDOR", record["prompt"])
            self.assertNotIn("REGRAS ALTERADAS", record["prompt"])
            self.assertIn(f"Regras locais: AGENTS.md, docs/ENGINEERING-STANDARDS.md do projeto em {base}", record["prompt"])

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

    def test_consumer_must_pin_the_active_runtime(self):
        self.init()
        for text, shown in ((None, "ausente"), (f'runtime: "{"0" * 40}"\n', "0" * 40)):
            with self.subTest(shown=shown):
                root = self.consumer(files={"flexus.yaml": text})
                for extra in ((), ("--dry-run",)):
                    output = self.run_consumer(root, *extra)
                    self.assertIn(shown, output)
                    self.assertIn(self.first, output)
                    self.assertFalse((self.root / "prompts.jsonl").exists())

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
            prompt = record["prompt"]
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
        self.assertIn(second, self.run_consumer(root))
        self.cli(self.runtime, "rollback", self.first)
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001", code=0)
        self.assertIn("| T001 | DONE |", (root / BACKLOG).read_text())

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


if __name__ == "__main__":
    unittest.main()
