"""Model, version and effort of each step: what can be chosen, what it did and how to change it."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from panel_case import DEVELOPER, REVIEWER, ROOT, TESTER, at, inputs, record, repository, row

from flexus_config.configuration import ConfigError
from panel import proposal, records, runtime, workflows
from providers.claude_code import EFFORTS, ClaudeCode
from providers.contract import HarnessError
from runner import report
from runner.resumption import config_commit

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


def promoted(directory, versions=True, **models):
    """A runtime with the configuration schema of today, or with the one that only has aliases."""
    root = repository(directory, "runtime")
    (root / "providers").mkdir()
    (root / "schemas").mkdir()
    schema = json.loads((ROOT / "schemas/flexus-0.1.0.schema.json").read_text())
    if not versions:
        schema["$defs"]["agent"]["properties"]["model"] = {"enum": ["frontier", "reasoning", "coding", "efficient"]}
    (root / "schemas/flexus-0.1.0.schema.json").write_text(json.dumps(schema))
    found = {**ClaudeCode.models, **models}
    (root / "providers/claude_code.py").write_text(f"import ausente\nclass ClaudeCode(Harness):\n    models = {found!r}\n")
    return root


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name).resolve()
        self.project = repository(self.directory)
        self.file = self.project / "flexus.yaml"

    def propose(self, text, changes, versions=True, **situation):
        if text is None:
            self.file.unlink(missing_ok=True)
        else:
            self.file.write_text(text)
        if not (self.directory / "runtime").exists():
            promoted(self.directory, versions)
        found = proposal.propose(self.project, changes, runtime.read(self.directory / "runtime"), **situation)
        self.assertEqual(self.file.read_text() if self.file.exists() else None, text, "a proposta gravou o arquivo")
        return found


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
                if text is not None:
                    self.file.write_text(text)
                    subprocess.run(["git", "-C", str(self.project), "add", "."], check=True)
                    subprocess.run(["git", "-C", str(self.project), "commit", "-qm", "configurar"], check=True)
                found = self.propose(text, {TESTER: {"model": "claude-opus-5-6", "effort": "low"},
                                            REVIEWER: {"model": "claude-fable-5-2", "effort": "max"}})
                subprocess.run(["sh", "-e"], input=found["script"], text=True, check=True, capture_output=True,
                               cwd=self.directory)
                status = subprocess.run(["git", "-C", str(self.project), "status", "--porcelain"], capture_output=True,
                                        text=True, check=True).stdout
                self.assertEqual(status, "")
                self.assertTrue(config_commit(self.project, "T001", "HEAD"))
                self.assertEqual({role: (agent["model"], agent["effort"]) for role, agent in
                                  workflows.agents(self.project)["agents"].items() if role in (TESTER, REVIEWER)},
                                 {TESTER: ("claude-opus-5-6", "low"), REVIEWER: ("claude-fable-5-2", "max")})

    def test_runtime_without_versions_receives_the_alias_of_the_same_version(self):
        found = self.propose(INLINE, {TESTER: {"model": "claude-opus-5-5", "effort": "low"}}, versions=False)
        self.assertIn("+  tester: { model: coding, effort: low }", found["diff"].replace("reasoning", "coding"))
        self.assertTrue(found["applicable"])
        self.assertRegex(found["notes"][0]["text"], "só aceita alias")
        # The alias of the role already names that version there, so only the note about the promotion is left.
        kept = self.propose(INLINE, {DEVELOPER: {"model": "claude-opus-5-5", "effort": None}})
        self.assertEqual((kept["diff"], kept["changes"], kept["script"]), ("", [], None))
        self.assertRegex(kept["notes"][0]["text"], "coding é claude-opus-5-5")
        refused = self.propose(INLINE, {TESTER: {"model": "claude-opus-5-6", "effort": "low"}})
        self.assertFalse(refused["applicable"])
        self.assertIsNone(refused["script"])
        self.assertIn("claude-opus-5-6", refused["diff"])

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


class ViewTest(Case):
    def view(self, items, text=INLINE):
        self.file.write_text(text)
        found = inputs(items)
        document = report.build(found)
        rows = records.sessions(document, found["records"], found["prices"])
        return document, workflows.workflows(self.project, document, rows, found["records"], found["prices"],
                                             runtime.read(promoted(self.directory, versions=False)))

    def test_every_step_shows_the_version_in_use_and_where_it_comes_from(self):
        _, found = self.view([])
        self.assertEqual({role: (agent["configured"], agent["model"], agent["effort"], agent["origin"])
                          for role, agent in found["agents"].items() if role in (TESTER, REVIEWER)},
                         {TESTER: ("efficient", ClaudeCode.models["efficient"], "medium", "project"),
                          REVIEWER: ("reasoning", ClaudeCode.models["reasoning"], None, "default")})
        self.assertEqual([(flow["id"], flow["roles"]) for flow in found["flows"]],
                         [("feature-delivery", ["technical_planner", "tester", "developer", "reviewer"]),
                          ("[TRIVIAL]", ["developer", "reviewer"])])

    def test_invalid_file_is_said_and_does_not_hide_the_history(self):
        _, found = self.view([record(1)], "agents: 3\n")
        self.assertRegex(found["error"], "flexus.yaml")
        self.assertEqual((found["agents"], len(found["history"])), ({}, 1))

    def test_only_versions_that_the_cycle_can_use_are_offered(self):
        models = {model["id"]: model for model in self.view([])[1]["models"]}
        self.assertNotIn("claude-haiku-4-5", models)
        self.assertEqual(models["claude-opus-5-6"]["efforts"], list(EFFORTS))
        self.assertNotIn("xhigh", models["claude-sonnet-4-6"]["efforts"])
        self.assertEqual((models["claude-opus-5-5"]["aliases"], models["claude-opus-5-5"]["promoted"]),
                         (["reasoning", "coding"], True))
        self.assertEqual((models["claude-opus-5-6"]["aliases"], models["claude-opus-5-6"]["promoted"]), ([], False))
        self.assertEqual(models["claude-opus-5-6"]["price"]["output"], 20)

    def test_history_equals_the_report(self):
        document, found = self.view([record(1), record(2, REVIEWER), record(3, started_at=at(30), cost_usd=2.5)])
        row = next(row for row in found["history"] if row["role"] == DEVELOPER)
        group = document["groups"]["configuration"]["developer/claude-opus-5-5/high"]
        self.assertEqual((row["sessions"], row["tasks"], row["cost"], row["first_review"], row["corrections"]),
                         (2, 1, 2.0, group["first_review"], group["corrections"]))

    def test_same_tokens_in_another_model(self):
        priced = self.view([record(number) for number in range(1, 7)])[1]["repriced"]
        self.assertEqual(priced[DEVELOPER]["claude-opus-5-5"], {"cost": 0.06804, "change": 0.0})
        # Sonnet costs half of Opus in every type of token.
        self.assertEqual(priced[DEVELOPER]["claude-sonnet-5-5"], {"cost": 0.03402, "change": -0.5})
        self.assertNotIn(REVIEWER, priced)


class ShareTest(unittest.TestCase):
    def test_part_of_each_role_in_the_latest_deliveries(self):
        rows = [row(DEVELOPER, task="T001", cost=3.0), row(REVIEWER, task="T001", cost=1.0),
                row(TESTER, task="T001", cost=None), row(DEVELOPER, task="T002", cost=90.0)]
        self.assertEqual(workflows.shares(rows, ["T001"]), {DEVELOPER: 0.75, REVIEWER: 0.25})
        self.assertEqual((workflows.shares(rows, []), workflows.shares([], ["T001"])), ({}, {}))


if __name__ == "__main__":
    unittest.main()
