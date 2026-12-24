"""Agents of a workflow profile of flexus.yaml: each field comes from the profile, then from the agents of the project,
then from the defaults.

The configuration is written as JSON, which is valid YAML, as in test_workflow_profiles.py.
"""
import json
from pathlib import Path
import tempfile
import unittest

from flexus_config.configuration import ConfigError, resolve_config


class ProfileAgentsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def configure(self, config):
        (self.root / "flexus.yaml").write_text(json.dumps(config), encoding="utf-8")

    def test_each_field_of_a_profile_agent_comes_from_its_own_origin(self):
        # C1: in the same role, the effort comes from the profile, the model from the agents of the project and the
        # provider from the defaults.
        self.configure({"agents": {"developer": {"model": "reasoning"}},
                        "workflows": {"standard": {"agents": {"developer": {"effort": "high"}}}}})
        settings = resolve_config(self.root)
        self.assertEqual(settings["workflows"]["standard"]["agents"]["developer"],
                         {"provider": "default", "model": "reasoning", "effort": "high"})
        self.assertEqual(settings["agents"]["developer"], {"provider": "default", "model": "reasoning"})

    def profile_agents(self, name, agents, **fields):
        return {"workflows": {name: {"agents": agents, **fields}}}

    def test_every_profile_accepts_an_exact_version_and_leaves_the_others_alone(self):
        # C1: only the role of the declared profile changes.
        self.configure({})
        before = resolve_config(self.root)
        own = {"provider": "claude-code", "model": "claude-opus-5-6", "effort": "low"}
        for name in ("lightweight", "standard", "critical"):
            with self.subTest(name):
                self.configure(self.profile_agents(name, {"developer": own}))
                settings = resolve_config(self.root)
                self.assertEqual(settings["workflows"][name]["agents"],
                                 {**before["workflows"][name]["agents"], "developer": own})
                self.assertEqual(settings["agents"], before["agents"])
                for other in {"lightweight", "standard", "critical"} - {name}:
                    self.assertEqual(settings["workflows"][other], before["workflows"][other])

    def assertRefused(self, config, message):
        self.configure(config)
        with self.assertRaisesRegex(ConfigError, message):
            resolve_config(self.root)

    def test_agent_that_the_profile_cannot_use_is_refused_by_name(self):
        # C1: a role outside the effective profile, also when the project reduces its roles, and an unknown field.
        own = {"model": "coding"}
        reduced = {"roles": ["developer", "reviewer"], "red": False}
        for config, message in (
                (self.profile_agents("lightweight", {"tester": own}), r"workflows\.lightweight\.agents\.tester"),
                (self.profile_agents("standard", {"second_reviewer": own}),
                 r"workflows\.standard\.agents\.second_reviewer"),
                (self.profile_agents("standard", {"tester": own}, **reduced), r"workflows\.standard\.agents\.tester"),
                (self.profile_agents("standard", {"developer": {"alias": "coding"}}),
                 r"workflows\.standard\.agents\.developer\.alias")):
            with self.subTest(message):
                self.assertRefused(config, message)

    def test_independence_of_the_second_review_uses_the_agents_of_the_profile(self):
        # C4: equal only in the profile is refused, and equal only in agents is accepted.
        self.assertRefused(self.profile_agents("critical", {"second_reviewer": {"model": "reasoning"}}),
                           r"workflows\.critical\.roles")
        self.configure({"agents": {"second_reviewer": {"model": "reasoning"}},
                        **self.profile_agents("critical", {"second_reviewer": {"model": "frontier"}})})
        self.assertEqual(resolve_config(self.root)["workflows"]["critical"]["agents"]["second_reviewer"]["model"],
                         "frontier")

    def test_escalation_starts_from_the_agent_of_the_profile(self):
        # C4: a step to coding is below reasoning and above efficient, wherever each one was declared.
        step = {"escalation": {"developer": [{"failures": 1, "model": "coding"}]}}

        def config(project, profile):
            return {"agents": {"developer": {"model": project}},
                    **self.profile_agents("standard", {"developer": {"model": profile}}, **step)}

        self.assertRefused(config("efficient", "reasoning"), r"workflows\.standard\.escalation\.developer")
        self.configure(config("reasoning", "efficient"))
        resolve_config(self.root)


if __name__ == "__main__":
    unittest.main()
