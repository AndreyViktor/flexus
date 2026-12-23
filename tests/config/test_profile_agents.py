"""Agents of a workflow profile of flexus.yaml: each field comes from the profile, then from the agents of the project,
then from the defaults.

The configuration is written as JSON, which is valid YAML, as in test_workflow_profiles.py.
"""
import json
from pathlib import Path
import tempfile
import unittest

from flexus_config.configuration import resolve_config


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


if __name__ == "__main__":
    unittest.main()
