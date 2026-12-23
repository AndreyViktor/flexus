"""Escalation policy of a workflow profile of flexus.yaml: the declared steps are read as written, the steps that do not grow
or that break the floor are refused naming the field, and the dry-run lists each step.

The policy is written as JSON, which is valid YAML, as in test_workflow_profiles.py.
"""
import json
from pathlib import Path
import tempfile
import unittest

from flexus_config.configuration import ConfigError, resolve_config


class EscalationPolicyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def escalation(self, policy):
        """Project policy of the standard profile."""
        (self.root / "flexus.yaml").write_text(json.dumps({"workflows": {"standard": {"escalation": policy}}}),
                                               encoding="utf-8")

    def test_declared_steps_are_read_as_written_and_other_profiles_do_not_change(self):
        # C1: the steps keep their declared order; the base developer is coding, below reasoning and frontier.
        steps = [{"failures": 1, "model": "reasoning"}, {"corrections": 1, "model": "frontier"}]
        self.escalation({"developer": steps})
        settings = resolve_config(self.root)["workflows"]
        self.assertEqual(settings["standard"]["escalation"], {"developer": steps})
        self.assertNotIn("escalation", settings["lightweight"])

    def test_policy_that_does_not_grow_or_breaks_the_floor_is_refused_naming_the_field(self):
        # C3: each case is refused by resolve_config, before any session, naming workflows.standard.escalation.<papel>.
        cases = {
            "failures em reviewer": ({"reviewer": [{"failures": 1, "model": "frontier"}]}, r"escalation\.reviewer"),
            "provider no passo": ({"developer": [{"failures": 1, "provider": "codex"}]}, r"escalation\.developer"),
            "alias abaixo do base": ({"developer": [{"failures": 1, "model": "efficient"}]},
                                     r"escalation\.developer"),
            "passo sem gatilho": ({"developer": [{"model": "reasoning"}]}, r"escalation\.developer"),
            "gatilhos fora de ordem": ({"developer": [{"failures": 2, "model": "reasoning"},
                                                      {"failures": 1, "model": "frontier"}]},
                                       r"escalation\.developer"),
            "effort sem effort no base": ({"developer": [{"failures": 1, "effort": "high"}]},
                                          r"escalation\.developer"),
            "papel desconhecido": ({"unknown": [{"failures": 1, "model": "reasoning"}]}, r"escalation\.unknown"),
        }
        for name, (policy, message) in cases.items():
            with self.subTest(case=name):
                self.escalation(policy)
                with self.assertRaisesRegex(ConfigError, message):
                    resolve_config(self.root)

    def test_dry_run_lists_the_trigger_and_the_agent_of_each_step(self):
        # C6: a profile with a policy gets one line per role with the trigger and the alias of each step; without
        # a policy, no escalation line appears.
        from flexus_config.workflows import describe

        settings = resolve_config(self.root)["workflows"]
        policy = {"developer": [{"failures": 1, "model": "reasoning"}]}
        lines = describe("T001", "standard", {**settings["standard"], "escalation": policy})
        escalation = [line for line in lines if line.startswith("T001: escalonamento de developer: ")]
        self.assertEqual(len(escalation), 1, lines)
        self.assertIn("failures", escalation[0])
        self.assertIn("reasoning", escalation[0])
        self.assertFalse([line for line in describe("T001", "standard", settings["standard"]) if "escalonamento" in line])


if __name__ == "__main__":
    unittest.main()
