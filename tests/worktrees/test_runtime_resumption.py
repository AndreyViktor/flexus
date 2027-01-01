"""Resumption of an interrupted cycle and what it refuses."""
import json
from shlex import quote as shlex_quote
import shutil
import stat
import subprocess
import time
import unittest

from runner.delivery.delivery import completed_ref
from runner.records import telemetry

from worktree_case import BACKLOG, GATE, ROLES, WorktreeCase


class ResumptionTests(WorktreeCase):
    """Resumption of an interrupted cycle and what it refuses."""

    def test_resume_reopens_only_the_interrupted_developer_and_reviewer(self):
        self.init()
        self.stop_at_gate()
        output = self.cli(self.runtime, "run", "--resume")
        self.assertIn("T001: DONE", output)
        # The planner and the tester keep their accepted sessions, and the handoffs continue the numbering.
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ROLES[2:])
        self.assertIn("| T001 | DONE |", (self.dev / BACKLOG).read_text())
        self.assertTrue((self.dev / "docs/handoffs/T001/4-developer.json").exists())
        self.assertTrue((self.dev / "docs/handoffs/T001/5-reviewer.json").exists())

    def test_resume_preserves_untracked_work_in_an_attempt_ref(self):
        self.gates("stable", "from pathlib import Path\n"
                   "if Path('fail-gate').exists():\n"
                   "    Path('partial.txt').write_text('trabalho parcial\\n')\n"
                   "    import time; time.sleep(1.05)\n" + GATE)
        self.first = self.commit("gate com parada conhecida")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()

        output = self.cli(self.runtime, "run", "--resume")

        self.assertIn("T001: DONE", output)
        refs = self.git(self.dev, "for-each-ref", "--format=%(refname)", "refs/flexus/attempts")
        self.assertTrue(refs, "a retomada deve preservar o trabalho parcial em uma ref de tentativa")
        self.assertTrue(any(self.git(self.dev, "show", f"{ref}:partial.txt") == "trabalho parcial"
                            for ref in refs.splitlines()))

    def test_resume_preserves_each_tree_and_scopes_the_ref(self):
        self.write(".gitignore", "ignored.txt\n")
        self.write("removed.txt", "remover")
        self.write("edited.txt", "original")
        self.first = self.commit("arquivos da fixture")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()
        old = "refs/flexus/attempts/T001-1"
        self.git(self.dev, "update-ref", old, self.first)
        self.git(self.dev, "update-ref", "refs/flexus/attempts/T008-2", self.first)

        self.write("edited.txt", "somente no índice")
        self.git(self.dev, "add", "edited.txt")
        self.write("edited.txt", "na árvore")
        (self.dev / "removed.txt").unlink()
        self.write("ignored.txt", "ignorado")
        self.write("package.json", "{manifesto incompleto")
        self.write("flexus.yaml", "{configuração incompleta")
        binary = self.dev / "binário"
        binary.write_bytes(b"\x00\xff\n")
        binary.chmod(0o755)
        head = self.git(self.dev, "rev-parse", "HEAD")
        before = self.footprint()
        preview = self.cli(self.runtime, "run", "--resume", "--dry-run")
        self.assertIn("Confirmação exigida: sim", preview)
        self.assertEqual(self.footprint(), before)
        refused = self.cli(self.runtime, "run", "--resume", code=1)
        self.assertIn("--confirm-partial", refused)
        for name in ("edited.txt", "removed.txt", "binário", "package.json", "flexus.yaml"):
            self.assertIn(name, refused)
        self.assertEqual(self.footprint(), before)

        self.cli(self.runtime, "run", "--resume", "--confirm-partial")
        ref = old + "-2"
        self.assertEqual(self.git(self.dev, "rev-parse", f"{ref}^1"), head)
        self.assertEqual(self.git(self.dev, "show", f"{ref}:edited.txt"), "na árvore")
        self.assertEqual(self.git(self.dev, "show", f"{ref}^2:edited.txt"), "somente no índice")
        self.assertEqual(self.git(self.dev, "ls-tree", ref, "removed.txt", "ignored.txt"), "")
        self.assertIn("100755 blob", self.git(self.dev, "ls-tree", ref, "binário"))
        blob = subprocess.check_output(["git", "show", f"{ref}:binário"], cwd=self.dev)
        self.assertEqual(blob, b"\x00\xff\n")
        self.assertEqual((self.dev / "ignored.txt").read_text(), "ignorado")
        self.assertEqual(self.git(self.dev, "rev-parse", old, "refs/flexus/attempts/T008-2"),
                         f"{self.first}\n{self.first}")
        resumed, review = self.prompts()[-2:]
        self.assertIn(f"Trabalho parcial para consulta: {ref}", resumed["prompt"])
        self.assertFalse(resumed["dirty"])
        self.assertNotIn(ref, review["prompt"])
        self.git(self.dev, "update-ref", "-d", ref)
        self.assertEqual(self.git(self.dev, "rev-parse", old), self.first)

    def test_preservation_failure_leaves_index_files_and_sessions_intact(self):
        self.init()
        self.stop_at_gate()
        self.write("edited.txt", "índice")
        self.git(self.dev, "add", "edited.txt")
        self.write("edited.txt", "árvore")
        self.write("loose.txt", "novo")
        wrapper = self.root / "git"
        actual = shlex_quote(shutil.which("git"))
        for mode in ("write", "verify"):
            with self.subTest(mode=mode):
                body = ('if [ "$1" = update-ref ] && [ "${2#refs/flexus/attempts/}" != "$2" ]; then exit 23; fi'
                        if mode == "write" else
                        'if [ "$1" = rev-parse ] && [ "${3#refs/flexus/attempts/}" != "$3" ]; then echo divergence; exit 0; fi')
                wrapper.write_text(f'#!/bin/sh\n{body}\nexec {actual} "$@"\n')
                wrapper.chmod(0o700)
                before = self.footprint()
                index = (self.dev / ".git/index").read_bytes()
                output = self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1)
                self.assertIn("update-ref" if mode == "write" else "conteúdo divergente", output)
                self.assertEqual(self.footprint(), before)
                self.assertEqual((self.dev / ".git/index").read_bytes(), index)
                self.assertEqual((self.dev / "edited.txt").read_text(), "árvore")
                self.assertEqual((self.dev / "loose.txt").read_text(), "novo")

    def test_resume_refuses_to_expose_ignored_files_on_every_retry(self):
        self.init()
        self.stop_at_gate()
        self.write(".gitignore", "local.cache\n")
        self.write("local.cache", "conteúdo ignorado")
        index = (self.dev / ".git/index").read_bytes()
        before = self.footprint()
        for _ in range(2):
            output = self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1)
            self.assertIn("restaurar HEAD exporia arquivos ignorados: 'local.cache'", output)
            self.assertEqual(self.footprint(), before)
            self.assertEqual((self.dev / ".git/index").read_bytes(), index)
            self.assertEqual((self.dev / ".gitignore").read_text(), "local.cache\n")
            self.assertEqual((self.dev / "local.cache").read_text(), "conteúdo ignorado")
            self.assertEqual(self.git(self.dev, "for-each-ref", "refs/flexus/attempts"), "")

    def test_resume_reuses_complete_ref_after_failed_cleanup(self):
        self.assert_resume_after_failed_cleanup(later_edit=False)

    def test_resume_keeps_both_refs_after_failed_cleanup_and_later_edit(self):
        self.assert_resume_after_failed_cleanup(later_edit=True)

    def assert_resume_after_failed_cleanup(self, *, later_edit):
        self.write("edited.txt", "original")
        self.first = self.commit("arquivo rastreado da fixture")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()
        self.write("edited.txt", "alteração original")
        self.write("loose.txt", "arquivo novo")
        wrapper = self.root / "git"
        actual = shlex_quote(shutil.which("git"))
        wrapper.write_text(f'#!/bin/sh\n[ "$1" != restore ] || exit 23\nexec {actual} "$@"\n')
        wrapper.chmod(0o700)
        ref = "refs/flexus/attempts/T001-1"
        self.assertIn("git restore", self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1))
        self.assertFalse((self.dev / "loose.txt").exists())
        self.assertEqual(len(self.prompts()), 3)
        self.assertEqual(self.git(self.dev, "show", f"{ref}:loose.txt"), "arquivo novo")
        self.assertEqual(self.git(self.dev, "show", f"{ref}:edited.txt"), "alteração original")
        wrapper.unlink()
        if later_edit:
            self.write("edited.txt", "alteração posterior")

        self.cli(self.runtime, "run", "--resume", "--confirm-partial")

        resumed, review = self.prompts()[-2:]
        refs = [ref, ref + "-2"] if later_edit else [ref]
        self.assertEqual([line.removeprefix("Trabalho parcial para consulta: ")
                          for line in resumed["prompt"].splitlines()
                          if line.startswith("Trabalho parcial para consulta: ")], refs)
        self.assertEqual(self.git(self.dev, "for-each-ref", "--format=%(refname)",
                                  "refs/flexus/attempts").splitlines(), refs)
        if later_edit:
            self.assertEqual(self.git(self.dev, "show", f"{refs[-1]}:edited.txt"), "alteração posterior")
        self.assertFalse(resumed["dirty"])
        self.assertNotIn(ref, review["prompt"])

    def test_resume_gives_partial_review_to_reopened_reviewer(self):
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.git(self.dev, "update-ref", "-d", completed_ref("T001"))
        document = self.execution()
        self.assertEqual(document["task"]["stage"], "done")
        document.update(state="interrupted", cause="interrupted")
        self.keep(document)
        self.write("parecer.txt", "parecer parcial")

        output = self.cli(self.runtime, "run", "--resume", "--confirm-partial")

        self.assertIn("T001: DONE", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES + ["reviewer"])
        reviewer = self.prompts()[-1]
        ref = "refs/flexus/attempts/T001-1"
        self.assertIn(f"Trabalho parcial para consulta: {ref}\n", reviewer["prompt"])
        self.assertEqual(self.git(self.dev, "show", f"{ref}:parecer.txt"), "parecer parcial")
        self.assertFalse(reviewer["dirty"])
        self.assertFalse((self.dev / "parecer.txt").exists())

    def agents_yaml(self, provider, model, effort):
        return f"agents:\n  developer:\n    provider: {provider}\n    model: {model}\n    effort: {effort}\n"

    def configure_developer(self, provider, model, effort, message="chore(config): modelo do developer"):
        self.write("flexus.yaml", self.agents_yaml(provider, model, effort))
        return self.commit(message)

    def test_resume_accepts_a_config_commit_and_continues_with_the_new_developer(self):
        self.init()
        self.stop_at_gate()
        limits = [self.execution()["task"][name] for name in ("recoveries_left", "corrections_left")]
        change = self.configure_developer("claude-code", "efficient", "max")

        output = self.cli(self.runtime, "run", "--resume", "--accept-config")

        self.assertIn("T001: DONE", output)
        self.assertIn(change[:7], output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ROLES[2:])
        resumed = self.prompts()[-2]
        self.assertEqual((resumed["harness"], resumed["model"]), ("claude", "claude-haiku-5-5"))
        self.assertIn("max", resumed["args"])
        self.assertEqual([self.execution()["task"][name] for name in ("recoveries_left", "corrections_left")], limits)

    def test_resume_after_a_model_without_access_reopens_only_the_reviewer_with_the_new_model(self):
        self.init()
        (self.root / "no-credits").write_text("T001 reviewer")
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=1)
        (self.root / "no-credits").unlink()
        self.write("flexus.yaml", "agents:\n  reviewer: {model: claude-opus-5-5}\n")
        self.commit("chore(config): modelo do reviewer")

        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--accept-config"))

        self.assertEqual([record["role"] for record in self.prompts()], ROLES + ["reviewer"])
        self.assertEqual(self.prompts()[-1]["model"], "claude-opus-5-5")

    def test_resume_accepts_an_explicit_version_of_the_model(self):
        self.init()
        self.stop_at_gate()
        self.configure_developer("claude-code", "claude-opus-5-6", "medium")

        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--accept-config"))

        resumed = self.prompts()[-2]
        self.assertEqual((resumed["role"], resumed["model"]), ("developer", "claude-opus-5-6"))
        self.assertEqual(self.execution()["task"]["agents"]["developer"],
                         {"harness": "claude-code", "model": "claude-opus-5-6", "effort": "medium"})
        path = max((self.dev / ".git/flexus-runs").glob("[0-9]*[0-9].jsonl"))
        self.assertEqual({(item["model"], item["alias"]) for item in map(json.loads, path.read_text().splitlines())
                          if item["role"] == "developer"}, {("claude-opus-5-6", None)})

    def test_resume_dry_run_shows_the_config_change_and_writes_nothing(self):
        self.init()
        self.stop_at_gate()
        change = self.configure_developer("claude-code", "efficient", "max")
        before = self.footprint()

        output = self.cli(self.runtime, "run", "--resume", "--accept-config", "--dry-run")

        self.assertIn(change[:7], output)
        self.assertIn("max", output)
        self.assertEqual(self.footprint(), before)

    def test_resume_refuses_config_changes_without_the_authorization_before_any_session(self):
        self.init()
        self.stop_at_gate()
        path = self.dev / ".git/flexus-state/current.json"
        saved, head = path.read_bytes(), self.git(self.dev, "rev-parse", "HEAD")

        def other_field():
            self.write("flexus.yaml", "profiles: []\n")
            self.commit("chore(config): perfis")

        def other_file():
            self.write("notas.txt", "x\n")
            self.commit("chore(config): notas")

        def mixed():
            self.write("notas.txt", "x\n")
            self.configure_developer("claude-code", "efficient", "max")

        for name, change, args, message in (
            ("só agents sem a opção", lambda: self.configure_developer("claude-code", "efficient", "max"),
             ("--resume",), "--accept-config"),
            ("outro campo com a opção", other_field, ("--resume", "--accept-config"), None),
            ("outro arquivo com a opção", other_file, ("--resume", "--accept-config"), None),
            ("misto com a opção", mixed, ("--resume", "--accept-config"), None),
            ("opção sem --resume", lambda: None, ("--accept-config",), None),
        ):
            with self.subTest(name):
                self.git(self.dev, "switch", "-qf", "main")
                self.git(self.dev, "reset", "-q", "--hard", head)
                self.git(self.dev, "clean", "-fdq")
                path.write_bytes(saved)
                change()
                before = self.footprint()
                output = self.cli(self.runtime, "run", *args, code=1)
                if message:
                    self.assertIn(message, output)
                self.assertEqual(self.footprint(), before)

    def test_resume_refuses_agent_change_made_by_a_session_even_with_the_flag(self):
        self.init()
        self.stop_at_gate()
        self.write("flexus.yaml", self.agents_yaml("claude-code", "efficient", "max"))
        self.commit("feat(T001): troca o próprio modelo")
        before = self.footprint()

        output = self.cli(self.runtime, "run", "--resume", "--accept-config", code=1)

        self.assertIn("flexus.yaml", output)
        self.assertEqual(self.footprint(), before)

    def profile_yaml(self, model, *, project="", fields=""):
        return f"{project}workflows:\n  standard:\n{fields}    agents:\n      developer: {{model: {model}}}\n"

    def stop_with_profile_agents(self):
        """T001 stopped at the gate of a developer whose model comes from workflows.standard.agents."""
        self.write("flexus.yaml", self.profile_yaml("claude-haiku-5-5", project=(
            "agents:\n  developer: {provider: claude-code}\n")))
        self.first = self.commit("developer próprio do perfil")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()

    def test_resume_compares_the_record_with_the_agents_of_its_profile(self):
        self.stop_with_profile_agents()
        self.assertEqual(self.execution()["task"]["agents"]["developer"]["model"], "claude-haiku-5-5")
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual([record["model"] for record in self.prompts() if record["role"] == "developer"],
                         ["claude-haiku-5-5"] * 2)

    def test_record_without_a_profile_keeps_the_agents_of_the_project(self):
        # A record from before T038: agents was the only source when it was written.
        self.stop_with_profile_agents()
        document = self.execution()
        del document["task"]["workflow"]
        document["task"]["agents"]["developer"]["model"] = "claude-opus-5-6"
        self.keep(document)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual(self.prompts()[-2]["model"], "claude-opus-5-6")

    def test_resume_accepts_a_commit_that_changes_only_agents_of_a_profile(self):
        self.stop_with_profile_agents()
        project = "agents:\n  developer: {provider: claude-code}\n"
        path = self.dev / ".git/flexus-state/current.json"
        saved, head = path.read_bytes(), self.git(self.dev, "rev-parse", "HEAD")
        new = self.profile_yaml("claude-opus-5-6", project=project)
        for name, text, title, args in (
                ("sem a opção", new, "chore(config): modelo", ()),
                ("só corrections", self.profile_yaml("claude-haiku-5-5", project=project, fields="    corrections: 1\n"),
                 "chore(config): correções", ("--accept-config",)),
                ("corrections com agents", self.profile_yaml("claude-opus-5-6", project=project,
                                                             fields="    corrections: 1\n"),
                 "chore(config): os dois", ("--accept-config",)),
                ("commit de sessão", new, "feat(T001): modelo", ("--accept-config",))):
            with self.subTest(name):
                self.git(self.dev, "reset", "-q", "--hard", head)
                path.write_bytes(saved)
                self.write("flexus.yaml", text)
                self.commit(title)
                before = self.footprint()
                output = self.cli(self.runtime, "run", "--resume", *args, code=1)
                self.assertIn("retomada recusada", output.lower())
                self.assertEqual(self.footprint(), before)
                if not args:
                    self.assertIn("--accept-config", output)

        self.git(self.dev, "reset", "-q", "--hard", head)
        self.write("flexus.yaml", new)
        change = self.commit("chore(config): modelo")
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--accept-config"))
        self.assertEqual(self.prompts()[-2]["model"], "claude-opus-5-6")
        task = self.execution()["task"]
        self.assertEqual([(item["commits"], item["agents"]["developer"]["model"]) for item in task["configurations"]],
                         [([], "claude-haiku-5-5"), ([change], "claude-opus-5-6")])

    def test_resume_records_each_configuration_with_its_first_session(self):
        self.init()
        self.stop_at_gate()
        original = self.execution()["task"]["agents"]
        first = self.configure_developer("claude-code", "efficient", "max", "chore(config): primeira troca")
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--resume", "--accept-config", code=1)
        (self.root / "break-gate").unlink()
        second = self.configure_developer("codex", "reasoning", "low", "chore(config): segunda troca")

        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--accept-config"))

        task = self.execution()["task"]
        configurations = task["configurations"]
        self.assertEqual([(item["session"], item["commits"]) for item in configurations],
                         [(1, []), (4, [first]), (5, [second])])
        self.assertEqual(configurations[0]["agents"], original)
        self.assertEqual(task["agents"], configurations[2]["agents"])
        developers = [record for record in self.session_records() if record["role"] == "developer"]
        self.assertEqual([(record["harness"], record["effort"]) for record in developers],
                         [("codex", None), ("claude-code", "max"), ("codex", "low")])

    def test_each_command_writes_its_lifecycle_event_and_a_refusal_writes_none(self):
        # C2: the command that causes an event writes it to .git/flexus-runs with mode 0600.
        self.init()
        (self.root / "quota").write_text("T001 developer")
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=3)
        (self.root / "quota").unlink()
        self.cli(self.runtime, "pause")
        refused = self.footprint()
        self.cli(self.runtime, "run", "--resume", code=1)
        self.assertEqual(self.footprint(), refused)
        change = self.configure_developer("claude-code", "efficient", "max")
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--resume", "--accept-config", "--now", code=1)
        (self.root / "break-gate").unlink()
        before = self.footprint()
        self.cli(self.runtime, "cancel", "--reason", "outro", code=2)
        self.assertEqual(self.footprint(), before)
        self.cli(self.runtime, "cancel", "--reason", "scope")

        runs = sorted((self.dev / ".git/flexus-runs").glob("*.events.ndjson"))
        self.assertTrue(runs)
        for path in runs:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)
        by_kind = {}
        for path in runs:
            for event in telemetry.load_events(path):
                by_kind.setdefault(event["event"], []).append(event)
        self.assertLessEqual({"wait", "pause", "resume", "wait_end", "configuration", "cancel"}, set(by_kind))
        self.assertEqual((by_kind["wait"][0]["cause"], by_kind["pause"][0]["previous_state"]), ("quota", "waiting_quota"))
        self.assertEqual((by_kind["resume"][0]["previous_state"], by_kind["configuration"][0]["commits"],
                          by_kind["configuration"][0]["roles"]), ("paused", [change], ["developer"]))
        self.assertEqual(by_kind["cancel"][0]["reason"], "scope")

    def test_resume_reuses_the_developer_pass_before_the_session(self):
        # T049 R1: the gates repeated before the reopened reviewer reuse the PASS of the developer commit.
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.git(self.dev, "update-ref", "-d", completed_ref("T001"))
        document = self.execution()
        document.update(state="interrupted", cause="interrupted")
        self.keep(document)

        output = self.cli(self.runtime, "run", "--resume")

        self.assertIn("T001: DONE", output)
        self.assertEqual(output.count("Gate stable"), 0)
        before = output.split("T001: retomada em reviewer", 1)[1].split("Gate stable", 1)[0]
        self.assertRegex(before, r"(?m)^PASS +stable · .*PASS reaproveitado de [0-9a-f]{12}")
        self.assertNotIn("PASS reaproveitado", output.split("T001: retomada em reviewer", 1)[0])

    def test_a_second_resumption_at_the_same_commit_reuses_the_pass_of_the_first(self):
        # T103 C1, C3 and C5: stop at the reviewer twice; an unreadable record makes everything run.
        self.init()
        consumer = self.consumer()
        (self.root / "quota").write_text("T001 reviewer")
        self.cli(self.runtime, "run", "--project-dir", str(consumer), "--harness", "claude-code", "--tasks", "T001",
                 code=3)
        commit = self.git(consumer, "rev-parse", "HEAD")
        resume = ("run", "--project-dir", str(consumer), "--resume", "--now")
        for _ in range(2):
            output = self.cli(self.runtime, *resume, code=3)
            self.assertIn(f"PASS reaproveitado de {commit[:12]}", output)
        broken = consumer / ".git/flexus-runs/20000101T000000-1.events.ndjson"
        broken.write_text("{quebrado}\n")

        output = self.cli(self.runtime, *resume, code=3)

        self.assertIn(f"registro ilegível {broken.name}", output)
        self.assertNotIn("PASS reaproveitado", output)

    def test_resume_rebuilds_the_package_for_the_commit_made_during_the_stop(self):
        # T036 C3: a configuration commit during the stop; the resumed prompt cites only the new HEAD.
        self.init()
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--context-builder", code=1)
        (self.root / "break-gate").unlink()
        stopped = self.git(self.dev, "rev-parse", "HEAD")
        count = len(self.prompts())
        self.write("flexus.yaml", "profiles: []\n")
        head = self.commit("chore(T001): configurar durante a parada")

        self.cli(self.runtime, "run", "--resume")

        resumed = self.prompts()[count]
        package = resumed["prompt"].split("## Contexto inicial do Runner", 1)[1]
        self.assertIn(f"Commit: {head}.", package)
        self.assertRegex(package, rf"- projeto · .* · {head} · sha256 ")
        self.assertNotIn(stopped, package)

    def test_resume_resolves_agents_from_uniformly_indented_yaml(self):
        self.write("flexus.yaml", "  profiles: []\n  agents:\n    developer:\n      model: efficient\n")
        self.first = self.commit("configuração com indentação uniforme")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()
        before = self.prompts()[-1]
        self.assertEqual(before["role"], "developer")
        self.assertEqual(before["model"], "gpt-6-luna")

        output = self.cli(self.runtime, "run", "--resume")

        self.assertIn("T001: DONE", output)
        resumed = self.prompts()[-2]
        self.assertEqual((resumed["role"], resumed["harness"], resumed["model"]),
                         (before["role"], before["harness"], before["model"]))
        self.assertFalse(resumed["dirty"])

    def test_resume_uses_ignored_yaml_and_refuses_changed_agents(self):
        self.write(".gitignore", "flexus.yaml\n")
        self.first = self.commit("configuração local ignorada")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        config = "agents:\n  developer:\n    model: efficient\n"
        self.write("flexus.yaml", config)
        self.stop_at_gate()
        self.assertEqual(self.prompts()[-1]["model"], "gpt-6-luna")

        self.write("flexus.yaml", "{}\n")
        before = self.footprint()
        self.assertIn("diferem dos registrados", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertEqual(self.footprint(), before)

        self.write("flexus.yaml", config)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual(self.prompts()[-2]["model"], "gpt-6-luna")
        self.assertFalse(self.prompts()[-2]["dirty"])
        self.assertEqual((self.dev / "flexus.yaml").read_text(), config)

    def test_resume_restores_file_replaced_by_staged_directory(self):
        self.write("item", "original")
        self.first = self.commit("arquivo a substituir")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()
        (self.dev / "item").unlink()
        self.write("item/sub", "trabalho parcial")
        self.git(self.dev, "add", "-A", "--", "item")

        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--confirm-partial"))
        ref = "refs/flexus/attempts/T001-1"
        resumed = self.prompts()[-2]
        self.assertIn(ref, resumed["prompt"])
        self.assertFalse(resumed["dirty"])
        self.assertEqual((self.dev / "item").read_text(), "original")
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")
        for tree in (ref, ref + "^2"):
            self.assertEqual(self.git(self.dev, "show", f"{tree}:item/sub"), "trabalho parcial")

    def test_resume_refuses_each_divergence_without_writing(self):
        self.init()
        self.assertIn("não há execução registrada", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        self.stop_at_gate()
        path = self.dev / ".git/flexus-state/current.json"
        saved, head = path.read_bytes(), self.git(self.dev, "rev-parse", "HEAD")

        def forge(**facts):
            def change():
                document = self.execution()
                for name, value in facts.items():
                    (document["cycle"] if name in document["cycle"] else document)[name] = value
                self.keep(document)
            return change

        def other_model():
            self.write("flexus.yaml", "agents:\n  developer:\n    model: efficient\n")
            self.commit("outro modelo")

        for name, change, message, options in (
            ("estado ilegível", lambda: path.write_text("{"), "JSON inválido", ()),
            ("outra versão", forge(version="0.2.0"), "versão", ()),
            ("concluída", forge(state="finished"), "está finished", ()),
            ("cancelada", forge(state="cancelled"), "está cancelled", ()),
            ("outro projeto", forge(project=str(self.root / "outro")), "usa projeto", ()),
            ("outra branch", lambda: self.git(self.dev, "switch", "-qc", "outra"), "usa branch main", ()),
            ("HEAD destacado", lambda: self.git(self.dev, "switch", "--detach", head), "HEAD de uma branch", ()),
            ("outro runtime", forge(runtime="0" * 40), "usa runtime", ()),
            ("árvore suja", lambda: (self.dev / "loose.txt").write_text("x\n"), "alterações locais", ()),
            ("outros agentes", other_model, "os agentes de developer diferem", ()),
            *((f"opção {option[0]}", lambda: None, f"não aceita {option[0]}", option) for option in (
                ("--tasks", "T001"), ("--max-tasks", "2"), ("--recoveries", "1"), ("--harness", "codex"))),
        ):
            with self.subTest(name):
                self.git(self.dev, "switch", "-qf", "main")
                self.git(self.dev, "reset", "-q", "--hard", head)
                self.git(self.dev, "clean", "-fdq")
                path.write_bytes(saved)
                change()
                before = self.footprint()
                self.assertIn(message, self.cli(self.runtime, "run", "--resume", *options, code=1))
                self.assertEqual(self.footprint(), before)

    def test_resume_dry_run_writes_nothing_and_needs_no_harness(self):
        self.init()
        self.stop_at_gate()
        # A dry run that looked for the harness would now fail.
        (self.root / "codex").write_text("#!/bin/sh\nexit 77\n")
        before = self.footprint()
        output = self.cli(self.runtime, "run", "--resume", "--dry-run")
        for expected in ("Ciclo registrado: T001 · limite 1 · recuperações 0",
                         "T001: retomada da tentativa 1 · etapa developer · causa delivery",
                         "1-technical_planner.json", "2-tester.json", "Próxima sessão: developer"):
            self.assertIn(expected, output)
        self.assertEqual(self.footprint(), before)

    def test_resume_keeps_the_recorded_recoveries_and_ignores_the_project_setting(self):
        # C5: the cycle recorded 0; a later flexus.yaml with 3 changes neither the resumed session nor the state.
        self.write(".gitignore", "flexus.yaml\n")
        self.first = self.commit("configuração local ignorada")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "0", code=1)
        self.write("flexus.yaml", "recoveries: 3\n")
        output = self.cli(self.runtime, "run", "--resume", code=1)
        line = [item for item in output.splitlines() if item.startswith("Recuperações automáticas:")]
        self.assertEqual(len(line), 1, output)
        self.assertIn("desligadas", line[0])
        self.assertNotIn("flexus.yaml", line[0])
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ["developer"])
        document = self.execution()
        self.assertEqual((document["cause"], document["cycle"]["authorizations"]["recoveries"]), ("delivery", 0))

    def test_resume_finishes_the_cycle_with_its_original_selection_and_limit(self):
        self.init()
        for options in (("--tasks", "T001", "T002"), ("--max-tasks", "2")):
            with self.subTest(options=options):
                self.fresh()
                (self.root / "break-gate").touch()
                self.cli(self.runtime, "run", "--harness", "codex", *options, "--recoveries", "0", code=1)
                (self.root / "break-gate").unlink()
                output = self.cli(self.runtime, "run", "--resume")
                self.assertIn("T002: DONE", output)
                self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ROLES[2:] + ROLES)
                document = self.execution()
                self.assertEqual((document["state"], document["task"]["id"], document["cycle"]["limit"],
                                  document["cycle"]["started"]), ("finished", "T002", 2, 2))

    def test_resume_after_the_first_task_ended_opens_only_the_second(self):
        self.init()
        (self.root / "crash").write_text("T002 technical_planner")
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "T002", code=1)
        (self.root / "crash").unlink()
        head = self.git(self.dev, "rev-parse", "HEAD")
        interrupted = self.state_files()
        for name in ("sessão da segunda", "entre arquivar e gravar a segunda"):
            with self.subTest(name):
                self.git(self.dev, "reset", "-q", "--hard", head)
                for file, content in interrupted.items():
                    (self.dev / ".git/flexus-state" / file).write_bytes(content)
                if name != "sessão da segunda":
                    (self.dev / ".git/flexus-state/current.json").write_bytes(interrupted["T001-1.json"])
                (self.root / "prompts.jsonl").unlink()
                output = self.cli(self.runtime, "run", "--resume")
                self.assertIn("T002: DONE", output)
                self.assertEqual([record["role"] for record in self.prompts()], ROLES)
                self.assertTrue(all("Tarefa: T002\n" in record["prompt"] for record in self.prompts()))
                self.assertEqual(self.state_files()["T001-1.json"], interrupted["T001-1.json"])

    def test_killed_cycle_is_resumed_and_tells_the_role(self):
        self.init()
        (self.root / "hold").touch()
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"), cwd=self.root,
                              env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True) as running:
            try:
                path = self.dev / ".git/flexus-state/current.json"
                self.until(lambda: path.exists() and json.loads(path.read_text())["task"]["session"],
                           "a sessão não foi identificada")
            finally:
                self.kill_held_cycle(running, path)
        (self.root / "hold").unlink()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:1] + ROLES)
        self.assertIn("\nRetomada do ciclo: interrupted\n", self.prompts()[1]["prompt"])
        self.assertTrue((self.dev / "docs/handoffs/T001/2-technical_planner.json").exists())

    def test_resume_after_a_promotion_keeps_the_version_of_the_cycle(self):
        self.init()
        root = self.consumer()
        (self.root / "crash").write_text("T001 developer")
        self.run_consumer(root)
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", code=1)
        (self.root / "crash").unlink()
        # The developer stopped after the test of the tester: the gate of the promotion needs its counterpart.
        self.write("done/T001", "simulated\n")
        self.promote_next()
        for project in (("--project-dir", str(root)), ()):
            sessions = len(self.prompts())
            self.assertIn("T001: DONE", self.cli(self.runtime, "run", *project, "--resume"))
            for record in self.prompts()[sessions:]:
                self.assertIn(f"Runtime: {self.first}", record["prompt"])



if __name__ == "__main__":
    unittest.main()
