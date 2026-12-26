"""Declarative workflow profiles of flexus.yaml: defaults, the floor fixed in code, and the description of the dry-run.

The new module is imported inside each test, so a missing module fails only the tests that need it.
"""
import json
from pathlib import Path
import tempfile
import unittest

from flexus_config.configuration import ConfigError, resolve_config

PLANNER, TESTER, DEVELOPER, REVIEWER = ("technical_planner", "tester", "developer", "reviewer")
FULL = [PLANNER, TESTER, DEVELOPER, REVIEWER]
SECOND = "second_reviewer"
LIGHT = [DEVELOPER, REVIEWER]
PROFILES = ("lightweight", "standard", "critical")


class WorkflowProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def flexus_yaml(self, **profile):
        """Project adjustment of the standard profile, written as JSON, which is valid YAML."""
        (self.root / "flexus.yaml").write_text(json.dumps({"workflows": {"standard": profile}}), encoding="utf-8")

    def test_defaults_are_the_three_profiles_with_the_planned_fields(self):
        settings = resolve_config(self.root)
        self.assertIn("workflows", settings)

        def profile(roles, red, gates=("task",)):
            return {"roles": roles, "red": red, "gates": list(gates), "corrections": 2, "recoveries": 3,
                    "human_acceptance": True, "agents": {role: settings["agents"][role] for role in roles}}

        critical = profile(FULL + [SECOND], True, ("task", "feature"))
        for role in ("reviewer", SECOND):
            critical["agents"][role] = {**critical["agents"][role], "review_pattern": True}

        self.assertEqual(settings["workflows"], {
            "lightweight": profile(LIGHT, False),
            "standard": profile(FULL, True),
            "critical": critical,
        })

    def test_critical_profile_requires_the_second_review_with_its_own_agent_and_the_feature_gates(self):
        # C1 and C3: the critical default adds the second reviewer, its agent and the feature gates.
        settings = resolve_config(self.root)
        critical = settings["workflows"]["critical"]
        self.assertEqual((critical["roles"], critical["gates"]), (FULL + [SECOND], ["task", "feature"]))
        self.assertEqual(settings["agents"][SECOND], {"provider": "default", "model": "frontier"})

    def test_second_reviewer_with_the_reviewer_agent_is_refused_naming_the_profile(self):
        # C1: the same provider and model for both reviews stop the configuration before any session.
        reviewer = resolve_config(self.root)["agents"]["reviewer"]
        (self.root / "flexus.yaml").write_text(json.dumps({"agents": {SECOND: {
            "provider": reviewer["provider"], "model": reviewer["model"]}}}), encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, r"workflows\.critical"):
            resolve_config(self.root)

    def test_project_adjusts_one_field_and_keeps_the_other_profiles(self):
        self.flexus_yaml(corrections=1, recoveries=1)
        settings = resolve_config(self.root)["workflows"]
        self.assertEqual((settings["standard"]["corrections"], settings["standard"]["recoveries"]), (1, 1))
        self.assertEqual(settings["standard"]["roles"], FULL)
        self.assertEqual(settings["lightweight"]["corrections"], 2)
        self.assertEqual((settings["critical"]["corrections"], settings["critical"]["recoveries"]), (2, 3))

    def test_configuration_below_the_floor_names_the_profile_and_field(self):
        cases = {
            "roles sem developer": ({"roles": [PLANNER, TESTER, REVIEWER]}, r"workflows\.standard\.roles"),
            "roles sem reviewer": ({"roles": [PLANNER, TESTER, DEVELOPER]}, r"workflows\.standard\.roles"),
            "sequência não suportada": ({"roles": [TESTER, DEVELOPER, REVIEWER]}, r"workflows\.standard\.roles"),
            "red incoerente com tester": ({"roles": LIGHT, "red": True}, r"workflows\.standard\.red"),
            "gates sem task": ({"gates": []}, r"workflows\.standard\.gates"),
            "etapa feature sem task": ({"gates": ["feature"]}, r"workflows\.standard\.gates"),
            "human_acceptance falso": ({"human_acceptance": False}, r"workflows\.standard\.human_acceptance"),
            "corrections acima do teto": ({"corrections": 3}, r"workflows\.standard\.corrections"),
            "recoveries acima do teto": ({"recoveries": 4}, r"workflows\.standard\.recoveries"),
            "agente de papel fora do perfil": ({"agents": {SECOND: {"model": "frontier"}}},
                                               r"workflows\.standard\.agents"),
            "campo desconhecido": ({"extra": 1}, r"workflows\.standard\.extra"),
        }
        for name, (fields, message) in cases.items():
            with self.subTest(case=name):
                self.flexus_yaml(**fields)
                with self.assertRaisesRegex(ConfigError, message):
                    resolve_config(self.root)

    def test_describe_gives_the_exact_dry_run_lines_for_each_profile(self):
        from flexus_config.workflows import describe

        settings = resolve_config(self.root)
        for name in PROFILES:
            with self.subTest(profile=name):
                profile = settings["workflows"][name]
                roles = profile["roles"]
                expected = [f"T001: perfil {name}", f"T001: sessões previstas: {' → '.join(roles)}",
                            *(f"T001: agente de {role}: {settings['agents'][role]['provider']} · "
                              f"{settings['agents'][role]['model']}" for role in roles)]
                self.assertEqual(describe("T001", name, profile), expected)


if __name__ == "__main__":
    unittest.main()
