import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from flexus_config.configuration import ConfigError, resolve_config


CHECKOUT = Path(__file__).resolve().parents[2]


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def manifest(self, dependencies):
        self.write("package.json", json.dumps({"devDependencies": dependencies}))

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "flexus_config", "--project-dir", str(self.root), *args],
            cwd=CHECKOUT, text=True, encoding="utf-8", capture_output=True, check=False,
        )

    def symlink(self, link, target, *, directory=False):
        try:
            (self.root / link).symlink_to(target, target_is_directory=directory)
        except (NotImplementedError, OSError):
            self.skipTest("symlinks indisponíveis no ambiente")

    def test_defaults_preserve_legacy_document_paths(self):
        settings = resolve_config(self.root)
        self.assertEqual(settings["flexus_version"], "0.1.0")
        self.assertEqual(settings["paths"]["tasks"], "docs/TASKS.md")
        self.assertEqual(settings["paths"]["progress"], "docs/PROGRESS.md")
        self.assertEqual(settings["profiles"], [])
        self.assertEqual(settings["agents"]["developer"], {"provider": "default", "model": "coding"})

    def test_auto_resume_is_five_by_default_and_accepts_zero_to_twenty(self):
        self.assertEqual(resolve_config(self.root)["auto_resume"], 5)
        for value in (0, 20):
            self.write("flexus.yaml", f"auto_resume: {value}\n")
            self.assertEqual(resolve_config(self.root)["auto_resume"], value)
        for value in ("-1", "21", '"5"', "true", "1.5", "null"):
            with self.subTest(value):
                self.write("flexus.yaml", f"auto_resume: {value}\n")
                with self.assertRaisesRegex(ConfigError, "auto_resume"):
                    resolve_config(self.root)

    def test_recoveries_is_two_by_default_and_accepts_zero_to_three(self):
        self.assertEqual(resolve_config(self.root)["recoveries"], 2)
        for value in (0, 3):
            self.write("flexus.yaml", f"recoveries: {value}\n")
            self.assertEqual(resolve_config(self.root)["recoveries"], value)
        for value in ("-1", "4", '"2"', "true", "1.5", "null"):
            with self.subTest(value):
                self.write("flexus.yaml", f"recoveries: {value}\n")
                with self.assertRaisesRegex(ConfigError, "recoveries"):
                    resolve_config(self.root)

    def test_context_builder_is_true_by_default_and_accepts_booleans_only(self):
        self.assertIs(resolve_config(self.root)["context_builder"], True)
        for value in ("true", "false"):
            self.write("flexus.yaml", f"context_builder: {value}\n")
            self.assertIs(resolve_config(self.root)["context_builder"], value == "true")
        for value in ('"true"', "1", "null", '"yes"'):
            with self.subTest(value):
                self.write("flexus.yaml", f"context_builder: {value}\n")
                with self.assertRaisesRegex(ConfigError, "context_builder"):
                    resolve_config(self.root)

    def test_profiles_use_known_markers_in_fixed_order(self):
        self.manifest({"electron": "1", "react": "1"})
        self.write("tsconfig.renderer.json", "{}")
        self.write("native/macos/Package.swift", "// fixture")
        self.assertEqual(resolve_config(self.root)["profiles"], ["typescript", "react", "electron", "swift"])

    def test_direct_lockfile_metadata_is_a_fallback_without_transitive_inference(self):
        self.write("package-lock.json", json.dumps({"lockfileVersion": 3, "packages": {
            "": {"devDependencies": {"electron": "1"}},
            "node_modules/typescript": {"version": "1"},
        }}))
        self.assertEqual(resolve_config(self.root)["profiles"], ["electron"])
        self.manifest({"react": "1"})
        self.assertEqual(resolve_config(self.root)["profiles"], ["react"])

    def test_does_not_detect_profiles_from_dependency_subtrees(self):
        self.write("node_modules/sample/Package.swift", "// fixture")
        self.write("node_modules/sample/tsconfig.json", "{}")
        self.write("package-lock.json", '{"lockfileVersion": 1, "dependencies": {"react": {}}}')
        self.assertEqual(resolve_config(self.root)["profiles"], [])

    def test_project_overrides_are_partial_and_runtime_override_has_priority(self):
        self.manifest({"electron": "1"})
        self.write("flexus.yaml", """
project: meeting-copilot
profiles: [react, typescript]
paths: {tasks: planning/backlog.md}
agents:
  developer: {provider: claude-code}
""")
        settings = resolve_config(self.root)
        self.assertEqual(settings["project"], "meeting-copilot")
        self.assertEqual(settings["profiles"], ["react", "typescript"])
        self.assertEqual(settings["paths"]["tasks"], "planning/backlog.md")
        self.assertEqual(settings["paths"]["progress"], "docs/PROGRESS.md")
        self.assertEqual(settings["agents"]["developer"], {"provider": "claude-code", "model": "coding"})
        self.assertEqual(resolve_config(self.root, profile_override=["swift"])["profiles"], ["swift"])

    def test_explicit_profiles_do_not_require_an_intact_manifest(self):
        self.write("package.json", '{"broken"')
        with self.assertRaisesRegex(ConfigError, "package.json"):
            resolve_config(self.root)
        self.write("flexus.yaml", "profiles: []\n")
        self.assertEqual(resolve_config(self.root)["profiles"], [])
        self.assertEqual(resolve_config(self.root, profile_override=["swift"])["profiles"], ["swift"])

    def test_malformed_detection_source_reports_context(self):
        self.write("package-lock.json", '{"lockfileVersion": 3, "packages": []}')
        with self.assertRaisesRegex(ConfigError, "package-lock.json"):
            resolve_config(self.root)
        self.write("package-lock.json", '{"lockfileVersion": 4}')
        with self.assertRaisesRegex(ConfigError, "versão de lockfile"):
            resolve_config(self.root)
        self.write("package.json", '{"dependencies": [], "name": "test"}')
        with self.assertRaisesRegex(ConfigError, "package.json"):
            resolve_config(self.root)
        self.write("package.json", '{"dependencies": {}, "dependencies": {"react": "1"}}')
        with self.assertRaisesRegex(ConfigError, "package.json"):
            resolve_config(self.root)

    def test_invalid_project_cannot_be_hidden_by_runtime_override(self):
        self.write("flexus.yaml", "profiles: [unknown]\n")
        with self.assertRaisesRegex(ConfigError, "flexus.yaml.*profiles"):
            resolve_config(self.root, profile_override=["swift"])

    def test_rejects_unknown_fields_invalid_values_and_unapproved_overrides(self):
        for value, context in [
            ("flexus_version: '9.0.0'", "flexus_version"),
            ("workflow: unsupported", "workflow"),
            ("profiles: [swift, swift]", "profiles"),
            ("agents: {developer: {model: arbitrary}}", "agents.developer.model"),
            ("agents: {developer: {effort: ultra}}", "agents.developer.effort"),
            ("agents: {developer: {provider: other}}", "agents.developer.provider"),
            ("agents: {developer: {token: private}}", "agents.developer"),
            ("gates: {required: false}", "campo desconhecido"),
            ("sandbox: full-access", "campo desconhecido"),
            ("paths: {unknown: docs/foo.md}", "paths"),
            ("paths: {tasks: 7}", "paths.tasks"),
            ('project: "test\\n"', "project"),
            ('paths: {tasks: "docs/tasks.md\\n"}', "paths.tasks"),
            ("profiles: null", "profiles"),
            ("null", "objeto"),
        ]:
            with self.subTest(value=value):
                self.write("flexus.yaml", value)
                with self.assertRaisesRegex(ConfigError, context):
                    resolve_config(self.root)
        self.write("flexus.yaml", "{}")
        with self.assertRaisesRegex(ConfigError, "override.*profiles"):
            resolve_config(self.root, profile_override=["swift", "swift"])

    def test_model_accepts_an_alias_or_an_explicit_version(self):
        for value in ("frontier", "efficient", "claude-opus-5-6", "claude-haiku-5-5", "gpt-6.2-astra"):
            with self.subTest(value=value):
                self.write("flexus.yaml", f"agents: {{developer: {{model: {value}}}}}")
                self.assertEqual(resolve_config(self.root)["agents"]["developer"]["model"], value)
        for value in ("opus", "claude-", "claude", "Claude-Opus-5-6", "claude-opus-5-5[1m]", "claude-opus 5",
                      "claude--opus", "gemini-3", "--model", "claude-opus-5-6\\n", "claude-" + "9" * 80):
            with self.subTest(value=value):
                self.write("flexus.yaml", f'agents: {{developer: {{model: "{value}"}}}}')
                with self.assertRaisesRegex(ConfigError, "agents.developer.model"):
                    resolve_config(self.root)

    def test_runtime_is_an_optional_full_commit_hash(self):
        self.assertNotIn("runtime", resolve_config(self.root))
        commit = "0123456789abcdef" * 2 + "01234567"
        self.write("flexus.yaml", f'runtime: "{commit}"')
        self.assertEqual(resolve_config(self.root)["runtime"], commit)
        for value in (commit[:12], commit.upper(), f"{commit}0", "v0.1.0", "HEAD", "7", "[x]", "null", f'"{commit}\\n"'):
            with self.subTest(value=value):
                self.write("flexus.yaml", f"runtime: {value}")
                with self.assertRaisesRegex(ConfigError, "flexus.yaml.runtime"):
                    resolve_config(self.root)

    def test_flexus_is_an_optional_minimum_or_fixed_version(self):
        self.assertNotIn("flexus", resolve_config(self.root))
        for value in (">=0.12", ">=0.12.1", "0.12.0"):
            with self.subTest(value=value):
                self.write("flexus.yaml", f'flexus: "{value}"')
                self.assertEqual(resolve_config(self.root)["flexus"], value)
        for value in ("0.12", '"0.12"', '">= 0.12"', '"v0.12.0"', '">=1"', '"0.12.0\\n"', "null", "[x]"):
            with self.subTest(value=value):
                self.write("flexus.yaml", f"flexus: {value}")
                with self.assertRaisesRegex(ConfigError, "flexus.yaml.flexus"):
                    resolve_config(self.root)

    def test_conflicting_or_invalid_yaml_is_rejected(self):
        for value in (
            "profiles: auto\nprofiles: [swift]\n",
            "agents:\n  developer: {provider: codex, provider: claude-code}",
            "profiles: &x [swift]\npaths: *x",
            "profiles: [swift\n",
            "---\n{}\n---\n{}\n",
            "true: swift",
            "agents: !!python/object:example {}",
        ):
            with self.subTest(value=value):
                self.write("flexus.yaml", value)
                with self.assertRaisesRegex(ConfigError, "YAML"):
                    resolve_config(self.root)

    def test_document_paths_must_be_distinct_and_within_project(self):
        for value in ('../tasks.md', '/tmp/tasks.md', 'docs/NUL.md', 'docs/./tasks.md', 'docs//tasks.md', 'C:/tasks.md', 'docs/PROGRESS.md'):
            with self.subTest(value=value):
                self.write("flexus.yaml", f"paths: {{tasks: '{value}'}}\n")
                with self.assertRaisesRegex(ConfigError, "paths"):
                    resolve_config(self.root)
        self.write("flexus.yaml", "paths: {tasks: docs/directory.md}\n")
        (self.root / "docs/directory.md").mkdir(parents=True)
        with self.assertRaisesRegex(ConfigError, "paths.tasks"):
            resolve_config(self.root)

    def test_document_path_link_must_remain_within_project(self):
        self.write("flexus.yaml", "paths: {tasks: external/tasks.md}\n")
        self.symlink("external", self.root.parent, directory=True)
        with self.assertRaisesRegex(ConfigError, "paths.tasks"):
            resolve_config(self.root)

    def test_reader_rejects_configuration_link_outside_project(self):
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory) / "flexus.yaml"
            outside.write_text("profiles: [swift]", encoding="utf-8")
            self.symlink("flexus.yaml", outside)
            with self.assertRaisesRegex(ConfigError, "flexus.yaml"):
                resolve_config(self.root)

    def test_cli_returns_resolved_json_from_read_only_inspection(self):
        self.write("flexus.yaml", "project: test-project")
        result = self.cli("--profiles", "swift", "react")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout)["profiles"], ["swift", "react"])
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["flexus.yaml"])

    def test_cli_errors_do_not_echo_supplied_values(self):
        self.write("flexus.yaml", "agents: {developer: {token: do-not-log-value}}")
        result = self.cli()
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("agents.developer", result.stderr)
        self.assertNotIn("do-not-log-value", result.stderr)

    def test_unknown_execution_option_and_missing_project_are_explicit(self):
        result = self.cli("--allow-costs")
        self.assertEqual(result.returncode, 2)
        with self.assertRaisesRegex(ConfigError, "diretório"):
            resolve_config(self.root / "missing")
