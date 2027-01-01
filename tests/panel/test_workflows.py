"""Model, version and effort of each step: what can be chosen, what it did and how to change it."""
from __future__ import annotations

import json
import re
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from panel_case import DEVELOPER, PLANNER, REVIEWER, ROOT, SECOND, TESTER, at, inputs, record, repository, row

from flexus_config.configuration import ConfigError, resolve_config
from panel import proposal, records, runtime, workflows
from providers import resolve_agents
from providers.claude_code import EFFORTS, ClaudeCode
from providers.contract import CAUSES, HarnessError
from runner import report
from runner.delivery.resumption import config_commit

INLINE = """# Agentes do projeto.
project: p
agents:
  tester: { model: efficient, effort: medium }  # barato
  developer: { provider: claude-code, model: coding }

# fim
"""
BLOCK = """agents:
  tester:
    model: "efficient"  # barato
    effort: medium
  reviewer:
    effort: high
paths: { tasks: docs/T.md }
"""


def promoted(directory, versions=True, workflows=True, own=True, reviews=True, **models):
    """A runtime with the configuration schema of today, or older: own is the agent of a single workflow."""
    root = repository(directory, "runtime")
    (root / "providers").mkdir()
    (root / "schemas").mkdir()
    schema = json.loads((ROOT / "schemas/flexus-0.1.0.schema.json").read_text())
    if not versions:
        schema["$defs"]["agent"]["properties"]["model"] = {"enum": ["frontier", "reasoning", "coding", "efficient"]}
    if not own:
        del schema["$defs"]["workflow"]["properties"]["agents"]
    if not workflows:
        del schema["properties"]["workflows"], schema["$defs"]["agents"]["properties"][SECOND]
    (root / "schemas/flexus-0.1.0.schema.json").write_text(json.dumps(schema))
    found = {**ClaudeCode.models, **models}
    pattern = f"    reviews = {ClaudeCode.reviews!r}\n" if reviews else ""
    (root / "providers/claude_code.py").write_text(
        f"import ausente\nclass ClaudeCode(Harness):\n    models = {found!r}\n{pattern}")
    return root


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name).resolve()
        self.project = repository(self.directory)
        self.file = self.project / "flexus.yaml"

    def git(self, *arguments):
        who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
        return subprocess.run(["git", "-C", str(self.project), *who, *arguments], check=True, capture_output=True,
                              text=True).stdout

    def commit(self, text):
        """The file as the last commit has it, or no file."""
        if text is None:
            self.file.unlink(missing_ok=True)
        else:
            self.file.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "configurar")

    def propose(self, text, changes, **options):
        """A change of the agents of every workflow."""
        return self.propose_in(text, {"base": changes}, **options)

    def propose_in(self, text, changes, versions=True, workflows=True, own=True, **situation):
        if (self.file.read_text() if self.file.exists() else None) != text:
            self.commit(text)
        if not (self.directory / "runtime").exists():
            promoted(self.directory, versions, workflows, own)
        found = proposal.propose(self.project, changes, runtime.read(self.directory / "runtime"), **situation)
        self.assertEqual(self.file.read_text() if self.file.exists() else None, text, "a proposta gravou o arquivo")
        return found


    def run_script(self, found):
        """As a person who pastes it: the shell does not stop at the first error by itself."""
        return subprocess.run(["sh"], input=found["script"], text=True, capture_output=True, cwd=self.directory,
                              env={**os.environ, **{f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER")
                                                    for key, value in (("NAME", "t"), ("EMAIL", "t@example.invalid"))},
                                   "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "commit.gpgsign",
                                   "GIT_CONFIG_VALUE_0": "false"}).returncode


class ProposalTest(Case):
    def added(self, text, changes, **options):
        return [line[1:] for line in self.propose(text, changes, **options)["diff"].splitlines()
                if line.startswith("+") and not line.startswith("+++")]

    def test_only_the_values_of_the_role_change(self):
        fable = {"model": "claude-fable-5-2", "effort": "high"}
        for text, role, choice, expected in (
                (INLINE, TESTER, fable, ["  tester: { model: claude-fable-5-2, effort: high }  # barato"]),
                (INLINE, DEVELOPER, fable,
                 ["  developer: { provider: claude-code, model: claude-fable-5-2, effort: high }"]),
                (INLINE, REVIEWER, fable, ["  reviewer: { model: claude-fable-5-2, effort: high }"]),
                (INLINE, TESTER, {"model": "coding", "effort": None}, ["  tester: { model: coding }  # barato"]),
                (BLOCK, TESTER, fable, ["    model: claude-fable-5-2  # barato", "    effort: high"]),
                (BLOCK, REVIEWER, fable, ["    model: claude-fable-5-2"]),
                (BLOCK, DEVELOPER, fable, ["  developer: { model: claude-fable-5-2, effort: high }"]),
                (BLOCK, TESTER, {"model": "coding", "effort": None}, ["    model: coding  # barato"]),
                ("project: p", TESTER, fable,
                 ["project: p", "agents:", "  tester: { model: claude-fable-5-2, effort: high }"]),
                ("agents: { tester: { model: coding } }\n", REVIEWER, {"model": "coding", "effort": None},
                 ["agents: { tester: { model: coding }, reviewer: { model: coding } }"]),
                (None, TESTER, fable, ["agents:", "  tester: { model: claude-fable-5-2, effort: high }"])):
            with self.subTest(role=role, text=text):
                self.assertEqual(self.added(text, {role: choice}), expected)

    def test_new_role_enters_after_the_others(self):
        found = self.propose(INLINE, {REVIEWER: {"model": "coding", "effort": "low"}})["diff"]
        self.assertIn("developer: { provider: claude-code, model: coding }\n"
                      "+  reviewer: { model: coding, effort: low }\n \n # fim", found)

    def test_script_makes_the_commit_that_the_runner_accepts(self):
        for text in (INLINE, BLOCK, "project: p", None):
            with self.subTest(text):
                shutil.rmtree(self.project)
                repository(self.directory)
                for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
                    subprocess.run(["git", "-C", str(self.project), "config", key, value], check=True)
                found = self.propose(text, {TESTER: {"model": "claude-opus-5-6", "effort": "low"},
                                            REVIEWER: {"model": "claude-fable-5-1", "effort": "max"}})
                self.assertEqual(self.run_script(found), 0)
                self.assertEqual(self.git("status", "--porcelain"), "")
                self.assertTrue(config_commit(self.project, "T001", "HEAD"))
                self.assertEqual({role: (agent["model"], agent["effort"]) for role, agent in
                                  workflows.agents(self.project)["agents"].items() if role in (TESTER, REVIEWER)},
                                 {TESTER: ("claude-opus-5-6", "low"), REVIEWER: ("claude-fable-5-1", "max")})

    def test_script_commits_only_what_the_page_shows(self):
        change = {DEVELOPER: {"model": "claude-opus-5-6", "effort": "low"}}
        found = self.propose(INLINE, change)
        (self.project / "outro.txt").write_text("x")
        self.git("add", "outro.txt")
        self.assertEqual(self.run_script(found), 0)
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD"), "flexus.yaml\n")
        self.assertEqual(self.git("status", "--porcelain"), "A  outro.txt\n")

    def test_script_of_a_file_that_changed_commits_nothing(self):
        change = {DEVELOPER: {"model": "claude-opus-5-6", "effort": "low"}}
        other = INLINE.replace("model: coding", "model: efficient")
        for committed in (True, False):
            with self.subTest(committed=committed):
                found = self.propose(INLINE, change)
                self.commit(other) if committed else self.file.write_text(other)
                (self.project / f"{committed}.txt").write_text("x")
                self.git("add", f"{committed}.txt")
                head = self.git("rev-parse", "HEAD")
                self.assertNotEqual(self.run_script(found), 0)
                self.assertEqual((self.git("rev-parse", "HEAD"), self.file.read_text()), (head, other))

    def test_script_never_reaches_another_place_of_the_file(self):
        """Git looks for the lines of a diff elsewhere when they are no longer where they were."""
        flow = "  {}:\n    agents:\n      developer:\n        model: coding\n        effort: medium\n"
        text = "workflows:\n" + flow.format("standard") + flow.format("critical")
        change = {"standard": {DEVELOPER: {"model": "coding", "effort": "high"}}}
        for other in (text.replace("medium", "low", 1), text + "project: p\n", "# nota\n" + text):
            with self.subTest(other):
                found = self.propose_in(text, change)
                self.commit(other)
                head = self.git("rev-parse", "HEAD")
                self.assertNotEqual(self.run_script(found), 0)
                self.assertEqual((self.git("rev-parse", "HEAD"), self.file.read_text()), (head, other))
        found = self.propose_in(text, change)
        self.assertEqual(self.run_script(found), 0)
        head = self.git("rev-parse", "HEAD")
        self.assertNotEqual(self.run_script(found), 0, "a segunda vez mudou outro workflow")
        self.assertEqual((self.git("rev-parse", "HEAD"), self.file.read_text()),
                         (head, text.replace("medium", "high", 1)))

    def test_change_without_a_commit_would_go_along_so_there_is_no_script(self):
        change = {DEVELOPER: {"model": "claude-opus-5-6", "effort": "low"}}
        self.commit(INLINE)
        edited = INLINE.replace("effort: medium", "effort: high")
        for staged in (False, True):
            self.file.write_text(edited)
            if staged:
                self.git("add", "flexus.yaml")
            found = self.propose(edited, change)
            self.assertEqual((found["applicable"], found["script"]), (False, None))
            self.assertRegex(found["notes"][0]["text"], "sem commit")
        self.git("rm", "-qf", "--cached", "flexus.yaml")
        self.git("commit", "-qm", "tirar")
        self.assertFalse(self.propose(edited, change)["applicable"])

    def test_line_endings_that_the_diff_would_lose_are_left_to_the_person(self):
        self.commit("project: p\n")
        self.file.write_bytes(INLINE.replace("\n", "\r\n").encode())
        self.git("commit", "-qam", "windows")
        with self.assertRaisesRegex(ValueError, "Mude o arquivo à mão"):
            proposal.propose(self.project, {"base": {DEVELOPER: {"model": "claude-opus-5-6", "effort": "low"}}}, None)

    def test_effort_is_checked_in_the_version_that_the_runtime_runs(self):
        promoted(self.directory, reasoning="claude-opus-4-6")
        with self.assertRaisesRegex(HarnessError, "claude-opus-4-6 .* não aplica o esforço xhigh"):
            self.propose(INLINE, {TESTER: {"model": "reasoning", "effort": "xhigh"}})
        self.assertTrue(self.propose(INLINE, {TESTER: {"model": "reasoning", "effort": "high"}})["applicable"])

    def test_runtime_without_versions_receives_the_alias_of_the_same_version(self):
        found = self.propose(INLINE, {TESTER: {"model": "claude-opus-5-6", "effort": "low"}}, versions=False)
        self.assertIn("+  tester: { model: coding, effort: low }", found["diff"].replace("reasoning", "coding"))
        self.assertTrue(found["applicable"])
        self.assertRegex(found["notes"][0]["text"], "só aceita alias")
        # The alias of the role already names that version there, so only the note about the promotion is left.
        kept = self.propose(INLINE, {DEVELOPER: {"model": "claude-opus-5-6", "effort": None}})
        self.assertEqual((kept["diff"], kept["changes"], kept["script"]), ("", [], None))
        self.assertRegex(kept["notes"][0]["text"], "coding é claude-opus-5-6")
        refused = self.propose(INLINE, {TESTER: {"model": "claude-opus-5-5", "effort": "low"}})
        self.assertFalse(refused["applicable"])
        self.assertIsNone(refused["script"])
        self.assertIn("claude-opus-5-5", refused["diff"])

    def test_version_of_an_alias_is_the_one_of_the_runtime(self):
        promoted(self.directory, reasoning="claude-opus-5", frontier="claude-opus-4-8")
        found = self.propose(INLINE, {TESTER: {"model": "reasoning", "effort": "low"}})
        self.assertEqual([item["version"] for item in found["changes"]], ["claude-opus-5"])
        # A runtime without the pattern of the reviews runs the alias of the second one, with its own version.
        shutil.rmtree(self.directory / "runtime")
        promoted(self.directory, reviews=False, frontier="claude-opus-4-8")
        both = self.propose(INLINE, {REVIEWER: {"model": "claude-opus-4-8", "effort": None}})
        self.assertRegex(both["notes"][0]["text"], "As duas revisões usariam claude-opus-4-8")

    def test_step_that_the_runtime_does_not_know_has_no_command(self):
        change = {SECOND: {"model": "efficient", "effort": "high"}}
        old = self.propose(INLINE, change, workflows=False)
        self.assertEqual((old["applicable"], old["script"]), (False, None))
        self.assertRegex(old["notes"][0]["text"], "não conhece a etapa second_reviewer")
        shutil.rmtree(self.directory / "runtime")
        found = self.propose(INLINE, change)
        self.assertEqual((found["applicable"], found["notes"]), (True, []))
        self.assertIn("+  second_reviewer: { model: efficient, effort: high }", found["diff"])

    def test_both_reviews_with_the_same_model_are_said(self):
        opus = {"model": "claude-opus-5-6", "effort": "high"}
        found = self.propose(INLINE, {REVIEWER: opus})
        self.assertRegex(found["notes"][0]["text"], "As duas revisões usariam claude-opus-5-6")
        # The Runner would refuse every task of that workflow, so there is nothing to apply.
        self.assertEqual((found["applicable"], found["script"]), (False, None))
        self.assertEqual(self.propose(INLINE, {REVIEWER: opus, SECOND: {"model": "efficient", "effort": None}})["notes"], [])
        self.assertEqual(self.propose(INLINE, {TESTER: opus})["notes"], [])
        # Two equal aliases are refused by the configuration itself, with its own words.
        with self.assertRaisesRegex(ConfigError, "second_reviewer precisa de provider e model diferentes"):
            self.propose(INLINE, {REVIEWER: {"model": "frontier", "effort": None}})
        # What the file already says about the second review counts, and not the default of Flexus.
        other = "agents: { second_reviewer: { model: efficient } }\n"
        self.assertTrue(self.propose(other, {REVIEWER: {"model": "frontier", "effort": None}})["applicable"])

    def test_same_configuration_has_nothing_to_apply(self):
        found = self.propose(INLINE, {TESTER: {"model": "efficient", "effort": "medium"}})
        self.assertEqual((found["diff"], found["script"], found["changes"]), ("", None, []))

    def test_choice_that_the_harness_would_not_follow_is_refused(self):
        for changes in ({TESTER: {"model": "claude-sonnet-4-6", "effort": "xhigh"}},
                        {TESTER: {"model": "claude-haiku-4-5", "effort": None}},
                        {TESTER: {"model": "gpt-6.2-sol", "effort": "low"}},
                        {TESTER: {"model": "coding", "effort": "enorme"}},
                        {TESTER: {"model": "nenhum", "effort": "low"}}, {"outro": {"model": "coding", "effort": "low"}},
                        {TESTER: {"model": "claude-x }\nproject: outro", "effort": "low"}},
                        {TESTER: {"model": "coding"}}, {TESTER: "coding"}, {}, None):
            with self.subTest(changes), self.assertRaises((ValueError, ConfigError, HarnessError)):
                self.propose(INLINE, changes)
        with self.assertRaises(ConfigError):
            self.propose("agents: 3\n", {TESTER: {"model": "coding", "effort": "low"}})

    def test_moment_that_makes_the_change_unsafe_is_said(self):
        change = {TESTER: {"model": "claude-opus-5-6", "effort": "low"}}
        self.assertEqual(self.propose(INLINE, change)["notes"], [])
        running = self.propose(INLINE, change, running="T001")
        self.assertEqual([note["level"] for note in running["notes"]], ["critical"])
        self.assertIn("T001", running["notes"][0]["text"])
        open_ = self.propose(INLINE, change, execution={"task": "T002", "state": "paused"})
        self.assertRegex(open_["notes"][0]["text"], "T002")
        self.assertEqual(open_["resume"], "python ../runtime/scripts/flexus-worktree.py run --project-dir "
                         f"{self.project} --resume --accept-config")
        self.assertRegex(self.propose(INLINE, change, trial=True)["notes"][0]["text"], "experimento")
        unknown = self.propose(INLINE, {TESTER: {"model": "claude-opus-9", "effort": "low"}})
        self.assertRegex(" ".join(note["text"] for note in unknown["notes"]), "preço")


class OwnAgentTest(Case):
    """The agent of a step in a single workflow."""
    FABLE = {"model": "claude-fable-5-2", "effort": "high"}
    LINE = "developer: { model: claude-fable-5-2, effort: high }"
    OWN = "workflows:\n  lightweight:\n    corrections: 1\n    agents:\n      developer: { model: efficient }  # barato\n"

    STEPS = ("workflows:\n  critical:\n    escalation:\n      tester:\n        - failures: 1\n          model: reasoning\n"
             "project: >-\n  p\n")

    def applied(self, text, changes):
        """The file after the person runs the script, which the Runner accepts in a resumption."""
        found = self.propose_in(text, changes)
        self.assertEqual((self.run_script(found), self.git("status", "--porcelain")), (0, ""))
        self.assertTrue(config_commit(self.project, "T001", "HEAD"))
        return self.file.read_text()

    def test_own_agent_enters_in_the_form_of_the_file(self):
        for text, scope, expected in (
                (INLINE, "critical", f"{INLINE}workflows:\n  critical:\n    agents:\n      {self.LINE}\n"),
                (None, "standard", f"workflows:\n  standard:\n    agents:\n      {self.LINE}\n"),
                (self.OWN, "critical", f"{self.OWN}  critical:\n    agents:\n      {self.LINE}\n"),
                (self.OWN, "lightweight", self.OWN.replace("developer: { model: efficient }", self.LINE)),
                ("workflows:\n  critical:\n    corrections: 1  # uma\nproject: p\n", "critical",
                 f"workflows:\n  critical:\n    corrections: 1  # uma\n    agents:\n      {self.LINE}\nproject: p\n"),
                ("workflows: { critical: { corrections: 1 } }\n", "critical",
                 f"workflows: {{ critical: {{ corrections: 1, agents: {{ {self.LINE} }} }} }}\n"),
                ("workflows: {}\n", "critical", f"workflows: {{ critical: {{ agents: {{ {self.LINE} }} }} }}\n"),
                # A list ends, for the reader of YAML, only where the next key starts.
                ("workflows:\n  critical:\n    gates:\n      - task\n      - feature  # as duas\nproject: p\n", "critical",
                 "workflows:\n  critical:\n    gates:\n      - task\n      - feature  # as duas\n    agents:\n"
                 f"      {self.LINE}\nproject: p\n"),
                (self.STEPS, "critical", self.STEPS.replace("project", f"    agents:\n      {self.LINE}\nproject"))):
            with self.subTest(text=text, scope=scope):
                self.assertEqual(self.applied(text, {scope: {DEVELOPER: self.FABLE}}), expected)

    def test_going_back_to_the_agent_of_all_leaves_nothing_empty(self):
        back = {"lightweight": {DEVELOPER: None}}
        alone = "workflows:\n  lightweight:\n    agents:\n      developer: { model: efficient }\n"
        for text, expected in (
                (self.OWN, "workflows:\n  lightweight:\n    corrections: 1\n"),
                (INLINE + alone, INLINE), (alone + INLINE, INLINE), (alone, "workflows: {}\n"),
                (alone + "      reviewer: { effort: low }\n",
                 "workflows:\n  lightweight:\n    agents:\n      reviewer: { effort: low }\n"),
                (alone + "  critical:\n    corrections: 1\n", "workflows:\n  critical:\n    corrections: 1\n"),
                ("workflows: { lightweight: { agents: { developer: { model: efficient } }, corrections: 1 } }\n",
                 "workflows: { lightweight: { corrections: 1 } }\n")):
            with self.subTest(text):
                self.assertEqual(self.applied(text, back), expected)
        found = self.propose_in(INLINE, back)
        self.assertEqual((found["diff"], found["changes"], found["script"]), ("", [], None))

    def test_comment_of_what_stays_is_kept(self):
        text = "agents:\n  reviewer: { model: claude-opus-5-5,  # nosso revisor\n              effort: high }\n"
        found = self.propose(text, {REVIEWER: {"model": "claude-opus-5-5", "effort": None}})
        self.assertEqual(self.run_script(found), 0)
        self.assertIn("# nosso revisor", self.file.read_text())
        self.assertNotIn("effort", resolve_config(self.project)["agents"][REVIEWER])

    def test_field_that_the_workflow_inherits_stays_inherited(self):
        text = INLINE + "workflows: { critical: { agents: { reviewer: { effort: xhigh } } } }\n"
        reviewer = lambda: workflows.written(self.project)["workflows"]["critical"]["agents"][REVIEWER]
        # Without a declared model, the critical review inherits the pattern of the harness.
        self.applied(text, {"critical": {REVIEWER: {"model": "claude-opus-5-5", "effort": "max"}}})
        self.assertEqual(reviewer(), {"effort": "max"})
        # The page shows the agent after the choice made for all, and that is what the workflow would inherit.
        other = {"base": {REVIEWER: {"model": "claude-opus-5-5", "effort": "high"}}}
        self.applied(text, {**other, "critical": {REVIEWER: {"model": "claude-opus-5-5", "effort": "max"}}})
        self.assertEqual(reviewer(), {"effort": "max"})
        self.applied(text, {**other, "critical": {REVIEWER: {"model": "claude-sonnet-5-6", "effort": "xhigh"}}})
        self.assertEqual(reviewer(), {"model": "claude-sonnet-5-6", "effort": "xhigh"})

    def test_choice_that_changes_nothing_is_named(self):
        text = INLINE + "workflows: { critical: { agents: { reviewer: { effort: xhigh } } } }\n"
        used = {"model": "claude-opus-5-5", "effort": "xhigh"}
        found = self.propose_in(text, {"base": {TESTER: {"model": "efficient", "effort": "medium"}},
                                       "standard": {TESTER: {"model": "efficient", "effort": "medium"}, REVIEWER: None},
                                       "critical": {REVIEWER: used}})
        # Fixing in one workflow the agent that it inherits is a change: the agent of all no longer reaches it.
        self.assertEqual(found["idle"], [["base", TESTER], ["critical", REVIEWER], ["standard", REVIEWER]])
        found = self.propose_in(text, {"base": {REVIEWER: {"model": "coding", "effort": "low"}},
                                       "critical": {REVIEWER: used}})
        self.assertEqual(found["idle"], [])

    def test_agents_after_the_choices_are_the_ones_that_the_runner_would_resolve(self):
        text = INLINE + "workflows: { critical: { agents: { reviewer: { effort: xhigh } } } }\n"
        found = self.propose_in(text, {"base": {REVIEWER: {"model": "claude-sonnet-5-6", "effort": "high"}}})
        after = {flow["id"]: flow["agents"][REVIEWER] for flow in found["after"]["flows"]}
        self.assertEqual(found["after"]["agents"][REVIEWER]["model"], "claude-sonnet-5-6")
        self.assertEqual({name: (agent["model"], agent["effort"], agent["inherits"]) for name, agent in after.items()},
                         {"lightweight": ("claude-sonnet-5-6", "high", ["model", "effort"]),
                          "standard": ("claude-sonnet-5-6", "high", ["model", "effort"]),
                          "critical": ("claude-sonnet-5-6", "xhigh", ["model"])})

    def test_choices_of_several_workflows_are_one_commit(self):
        low = {"model": "claude-opus-5-6", "effort": "low"}
        self.applied(INLINE + self.OWN, {"base": {TESTER: low}, "critical": {REVIEWER: {"model": "claude-opus-5-5", "effort": "max"}},
                                         "lightweight": {DEVELOPER: None}})
        found = resolve_config(self.project)["workflows"]
        used = lambda name, role: (found[name]["agents"][role]["model"], found[name]["agents"][role].get("effort"))
        self.assertEqual([used("critical", TESTER), used("critical", REVIEWER), used("standard", REVIEWER),
                          used("lightweight", DEVELOPER)],
                         [("claude-opus-5-6", "low"), ("claude-opus-5-5", "max"), ("reasoning", None), ("coding", None)])

    def changes(self, text, changes):
        return [(item["role"], item["where"], item["from"], item["to"], item["version"])
                for item in self.propose_in(text, changes)["changes"]]

    def test_change_names_the_workflows_whose_agent_really_changes(self):
        text = INLINE + "workflows: { critical: { agents: { developer: { effort: high } } } }\n"
        used = lambda model, effort, own=False: {"model": model, "effort": effort, "own": own}
        low = {"model": "claude-opus-5-5", "effort": "low"}
        # The most careful one has its own effort, and still inherits the model.
        self.assertEqual(self.changes(text, {"base": {DEVELOPER: low}}), [
            (DEVELOPER, ["lightweight", "standard"], used("coding", None), used("claude-opus-5-5", "low"), "claude-opus-5-5"),
            (DEVELOPER, ["critical"], used("coding", "high", True), used("claude-opus-5-5", "high", True),
             "claude-opus-5-5")])
        self.assertEqual(self.changes(text, {"base": {SECOND: low}}),
                         [(SECOND, ["critical"], used("claude-opus-5-6", "max"), used("claude-opus-5-5", "low"), "claude-opus-5-5")])
        # Fixing the same agent changes nothing now, and later the agent of all no longer reaches it.
        self.assertEqual(self.changes(text, {"standard": {TESTER: {"model": "efficient", "effort": "medium"}}}),
                         [(TESTER, ["standard"], used("efficient", "medium"), used("efficient", "medium", True),
                           ClaudeCode.models["efficient"])])
        every = INLINE + "workflows:\n" + "".join(
            f"  {name}:\n    agents: {{ reviewer: {{ model: coding, effort: low }} }}\n"
            for name in ("lightweight", "standard", "critical"))
        self.assertEqual(self.changes(every, {"base": {REVIEWER: low}}),
                         [(REVIEWER, [], used("reasoning", None), used("claude-opus-5-5", "low"), "claude-opus-5-5")])

    def test_runtime_that_would_refuse_the_file_has_no_command(self):
        old = self.propose_in(INLINE, {"critical": {DEVELOPER: self.FABLE}}, own=False)
        self.assertEqual((old["applicable"], old["script"]), (False, None))
        self.assertRegex(old["notes"][0]["text"], "não aceita um agente só de um workflow")
        # The file already has one, so any other change would be refused too, unless it takes that one out.
        self.assertFalse(self.propose(self.OWN, {TESTER: self.FABLE})["applicable"])
        self.assertTrue(self.propose_in(self.OWN, {"lightweight": {DEVELOPER: None}})["applicable"])
        self.assertTrue(self.propose(INLINE, {TESTER: self.FABLE})["applicable"])
        self.assertEqual(runtime.read(self.directory / "runtime")["own_agents"], False)
        execution = {"task": "T001"}
        old = self.propose_in(INLINE, {"critical": {DEVELOPER: self.FABLE}}, execution=execution)
        self.assertNotIn("comando abaixo", old["notes"][-1]["text"])

    def test_runtime_checks_the_whole_file_and_not_only_the_agents(self):
        rules = INLINE + "workflows: { critical: { corrections: 1 } }\n"
        old = self.propose_in(rules, {"base": {TESTER: self.FABLE}}, workflows=False)
        self.assertEqual((old["applicable"], old["script"]), (False, None))
        self.assertRegex(old["notes"][0]["text"], r"recusaria o arquivo inteiro.*workflows: campo desconhecido")

    def test_choice_that_a_workflow_cannot_have_is_refused(self):
        for changes, reason in (({"lightweight": {PLANNER: self.FABLE}}, "não tem a etapa"),
                                ({"standard": {TESTER: {"model": "coding", "effort": None}}}, "herda o esforço medium"),
                                ({"critical": {TESTER: {"model": "claude-sonnet-4-6", "effort": "xhigh"}}}, "não aplica"),
                                ({"base": {TESTER: None}}, "Informe"), ({"outro": {TESTER: self.FABLE}}, "Informe"),
                                ({"critical": {}}, "Informe"), ({"critical": None}, "Informe")):
            with self.subTest(changes), self.assertRaisesRegex((ValueError, HarnessError), reason):
                self.propose_in(INLINE, changes)
        escalated = "workflows: { critical: { escalation: { developer: [{ failures: 1, model: reasoning }] } } }\n"
        with self.assertRaisesRegex(ConfigError, "workflows.critical.escalation.developer"):
            self.propose_in(escalated, {"critical": {DEVELOPER: self.FABLE}})

    def test_reviews_with_the_same_model_only_matter_where_both_exist(self):
        opus = {"model": "claude-opus-5-6", "effort": "high"}
        found = self.propose_in(INLINE, {"critical": {REVIEWER: opus}})
        self.assertRegex(found["notes"][0]["text"], "As duas revisões usariam claude-opus-5-6")
        self.assertFalse(found["applicable"])
        self.assertEqual(self.propose_in(INLINE, {"standard": {REVIEWER: opus}})["notes"], [])
        both = {"base": {REVIEWER: opus}, "critical": {REVIEWER: {"model": "claude-opus-5-5", "effort": "low"}}}
        self.assertEqual(self.propose_in(INLINE, both)["notes"], [])


class ViewTest(Case):
    def setUp(self):
        super().setUp()
        self.runtime = promoted(self.directory, versions=False)

    def view(self, items, text=INLINE):
        self.file.write_text(text)
        found = inputs(items)
        document = report.build(found)
        rows = records.sessions(document, found["records"], found["prices"])
        return document, workflows.workflows(self.project, document, rows, found["records"], found["prices"],
                                             runtime.read(self.runtime))

    def test_every_step_shows_the_version_in_use_and_where_it_comes_from(self):
        _, found = self.view([])
        self.assertEqual({role: (agent["configured"], agent["model"], agent["effort"], agent["origin"])
                          for role, agent in found["agents"].items() if role in (TESTER, REVIEWER)},
                         {TESTER: ("efficient", ClaudeCode.models["efficient"], "medium", "project"),
                          REVIEWER: ("reasoning", ClaudeCode.models["reasoning"], None, "default")})
        self.assertEqual(found["agents"][SECOND]["model"], ClaudeCode.models["frontier"])

    def test_agents_of_each_workflow_are_the_ones_that_the_runner_resolves(self):
        text = INLINE + ("workflows: { lightweight: { agents: { developer: { effort: high } } },"
                         " critical: { agents: { reviewer: { model: claude-opus-5-5, effort: max } } } }\n")
        for file in (text, INLINE, "{}\n"):
            _, found = self.view([], file)
            settings = resolve_config(self.project)
            for flow in found["flows"]:
                resolved = resolve_agents(settings, "claude-code", flow["id"])
                self.assertEqual({role: (agent["model"], agent["effort"]) for role, agent in flow["agents"].items()},
                                 {role: (resolved[role].model, resolved[role].effort) for role in flow["roles"]})
        light, usual, careful = self.view([], text)[1]["flows"]
        self.assertEqual([flow["agents"][DEVELOPER]["origin"] for flow in (light, usual, careful)],
                         ["workflow", "project", "project"])
        self.assertEqual((light["agents"][DEVELOPER]["configured"], careful["agents"][REVIEWER]["origin"],
                          usual["agents"][REVIEWER]["origin"]), ("coding", "workflow", "default"))
        # The runtime gives the version of an alias here too.
        promoted(self.directory / "outro", coding="claude-opus-4-8")
        found = workflows.agents(self.project, runtime.read(self.directory / "outro/runtime"))
        self.assertEqual(found["flows"][0]["agents"][DEVELOPER]["model"], "claude-opus-4-8")

    def test_workflows_are_the_ones_that_the_runner_resolves(self):
        steps = [PLANNER, TESTER, DEVELOPER, REVIEWER]
        usual = {"red": True, "gates": ["task"], "corrections": 2, "recoveries": 3, "escalation": None, "adjusted": []}
        rules = lambda found: [{key: flow[key] for key in ("id", *usual, "roles")} for flow in found[1]["flows"]]
        self.assertEqual(rules(self.view([])), [
            {**usual, "id": "lightweight", "roles": [DEVELOPER, REVIEWER], "red": False},
            {**usual, "id": "standard", "roles": steps},
            {**usual, "id": "critical", "roles": [*steps, SECOND], "gates": ["task", "feature"]}])
        adjusted = "workflows: { critical: { corrections: 1, escalation: { developer: [{ failures: 1, model: frontier }] } } }\n"
        self.assertEqual(rules(self.view([], adjusted))[2], {
            **usual, "id": "critical", "roles": [*steps, SECOND], "gates": ["task", "feature"], "corrections": 1,
            "escalation": {DEVELOPER: [{"failures": 1, "model": "frontier"}]}, "adjusted": ["corrections", "escalation"]})

    def test_runtime_says_whether_it_knows_the_workflows(self):
        _, found = self.view([])
        self.assertTrue(found["runtime"]["workflows"])
        old = promoted(self.directory / "antigo", workflows=False)
        self.assertEqual((runtime.reads_marks(old), runtime.reads_marks(None)), (False, True))

    def test_adjusted_workflows_and_minimum_ones_belong_to_the_project(self):
        self.file.write_text("minimum_profiles: [{ path: 'runner/*', profile: critical }]\n"
                             "workflows: { standard: { corrections: 1 } }\n")
        found = {item["name"]: (item["value"], item["origin"]) for item in workflows.settings(self.project)["values"]}
        self.assertEqual(found["workflows.standard"], (["corrections"], "project"))
        self.assertEqual(found["minimum_profiles"], (["runner/*: critical"], "project"))
        self.file.unlink()
        self.assertEqual({item["name"] for item in workflows.settings(self.project)["values"]},
                         {"workflow", "profiles", "paths.tasks", "paths.progress", "paths.architecture"})

    def test_proposal_of_the_calibration_is_the_one_of_the_report(self):
        document, found = self.view([record(1)])
        rows = document["calibration"]["proposal"]
        self.assertEqual((found["calibration"]["of"], found["calibration"]["without_sample"]), (len(rows), len(rows)))
        self.assertEqual(found["calibration"]["proposed"], [])
        other = {**rows[0], "decision": "propor", "reason": "x"}
        self.assertEqual(workflows.calibrated({"calibration": {"proposal": [other, *rows[1:]]}})["proposed"], [other])

    def test_invalid_file_is_said_and_does_not_hide_the_history(self):
        _, found = self.view([record(1)], "agents: 3\n")
        self.assertRegex(found["error"], "flexus.yaml")
        self.assertEqual((found["agents"], len(found["history"])), ({}, 1))

    def test_only_versions_that_the_cycle_can_use_are_offered(self):
        models = {model["id"]: model for model in self.view([])[1]["models"]}
        self.assertNotIn("claude-haiku-4-5", models)
        self.assertEqual(models["claude-opus-5-6"]["efforts"], list(EFFORTS))
        self.assertNotIn("xhigh", models["claude-sonnet-4-6"]["efforts"])
        self.assertEqual((models["claude-opus-5-6"]["aliases"], models["claude-opus-5-6"]["promoted"]),
                         (["reasoning", "coding", "frontier"], True))
        self.assertEqual((models["claude-opus-5-5"]["aliases"], models["claude-opus-5-5"]["promoted"]), ([], False))
        self.assertEqual(models["claude-opus-5-6"]["price"]["output"], 20)

    def test_every_cause_has_a_name_in_the_page(self):
        source = (Path(workflows.__file__).parent / "static/format.js").read_text(encoding="utf-8")
        named = source.split("export const CAUSES = {", 1)[1].split("};", 1)[0]
        self.assertEqual(set(re.findall(r"^  (\w+): \[", named, re.M)), set(CAUSES))

    def test_history_equals_the_report(self):
        document, found = self.view([record(1), record(2, REVIEWER), record(3, started_at=at(30), cost_usd=2.5)])
        row = next(row for row in found["history"] if row["role"] == DEVELOPER)
        group = document["groups"]["configuration"]["developer/claude-opus-5-5/high"]
        self.assertEqual((row["sessions"], row["tasks"], row["cost"], row["first_review"], row["corrections"]),
                         (2, 1, 2.0, group["first_review"], group["corrections"]))

    def test_same_tokens_in_another_model(self):
        priced = self.view([record(number) for number in range(1, 7)])[1]["repriced"]
        self.assertEqual(priced[DEVELOPER]["claude-opus-5-5"], 0.06804)
        # Sonnet costs half of Opus in every type of token.
        self.assertEqual(priced[DEVELOPER]["claude-sonnet-5-5"], 0.03402)
        self.assertNotIn(REVIEWER, priced)


class ShareTest(unittest.TestCase):
    def test_part_of_each_role_in_the_latest_deliveries(self):
        rows = [row(DEVELOPER, task="T001", cost=3.0), row(REVIEWER, task="T001", cost=1.0),
                row(TESTER, task="T001", cost=None), row(DEVELOPER, task="T002", cost=90.0)]
        self.assertEqual(workflows.shares(rows, ["T001"]), {DEVELOPER: 0.75, REVIEWER: 0.25})
        self.assertEqual((workflows.shares(rows, []), workflows.shares([], ["T001"])), ({}, {}))

    def test_delivery_of_each_workflow_has_its_own_parts(self):
        done = [{"id": name, "workflow": {"name": flow}, "cost": cost, "seconds": 1, "first_review_approved": True,
                 "corrections": 0} for name, flow, cost in (("T001", "standard", 4.0), ("T002", "lightweight", 2.0))]
        rows = [row(DEVELOPER, task="T001", cost=3.0), row(REVIEWER, task="T001", cost=1.0),
                row(DEVELOPER, task="T002", cost=2.0)]
        self.assertEqual(workflows.deliveries(rows, done), {
            "lightweight": {"cost": 2.0, "of": 1, "shares": {DEVELOPER: 1.0}},
            "standard": {"cost": 4.0, "of": 1, "shares": {DEVELOPER: 0.75, REVIEWER: 0.25}}})


class EffectTest(Case):
    def test_effect_reaches_the_workflow_that_inherits_a_part_of_its_agent(self):
        own = "workflows: { critical: { agents: { reviewer: { effort: xhigh }, tester: { model: coding } } } }\n"
        chosen = ("agents: { reviewer: { model: claude-sonnet-5-6 }, "
                  "tester: { model: claude-novo-9, effort: medium } }\n")
        before, after = (workflows.agents(self.project, text=text + own) for text in (INLINE, chosen))
        parts = {"standard": {"cost": 8.0, "of": 3, "shares": {REVIEWER: 0.5, TESTER: 0.1}},
                 "critical": {"cost": 10.0, "of": 1, "shares": {REVIEWER: 0.4}}}
        # The critical review without a declared model runs the pattern of the harness.
        priced = {REVIEWER: {"claude-opus-5-6": 2.0, "claude-opus-5-5": 2.0, "claude-sonnet-5-6": 1.0}, TESTER: {"claude-haiku-5-5": 1.0}}
        self.assertEqual(workflows.effects(before, after, parts, priced), [
            {"workflow": "lightweight", "cost": None, "change": None, "unknown": [REVIEWER]},
            {"workflow": "standard", "cost": 8.0, "change": -0.25, "unknown": [TESTER]},
            {"workflow": "critical", "cost": 10.0, "change": -0.2, "unknown": []}])
        self.assertEqual(workflows.effects(before, before, parts, priced), [])


if __name__ == "__main__":
    unittest.main()
