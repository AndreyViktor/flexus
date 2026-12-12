"""The consumer configuration published in docs/PILOT.md must stay valid for the contracts it uses."""
from pathlib import Path
import re
import tempfile
import unittest

from flexus_config.configuration import resolve_config
from runner import gates


CHECKOUT = Path(__file__).resolve().parents[2]
SECTION = "## Configuração proposta"
PLACEHOLDER = "0" * 40
FULL = ["typescript", "react", "electron", "swift"]


class PilotProposalTests(unittest.TestCase):
    def setUp(self):
        section = (CHECKOUT / "docs/PILOT.md").read_text(encoding="utf-8").split(SECTION, 1)[1]
        self.yaml = re.search(r"```yaml\n(.*?)```", section, re.S)[1]
        self.catalog = re.search(r"```json\n(.*?)```", section, re.S)[1]

    def resolve(self, text):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "flexus.yaml").write_text(text, encoding="utf-8")
            return resolve_config(Path(directory))

    def test_both_profile_variants_resolve_with_the_pinned_runtime(self):
        self.assertEqual(self.resolve(self.yaml)["profiles"], FULL)
        trimmed = self.yaml.replace(", swift]", "]")
        self.assertNotEqual(trimmed, self.yaml)
        self.assertEqual(self.resolve(trimmed)["profiles"], FULL[:3])
        self.assertEqual(self.resolve(trimmed)["runtime"], PLACEHOLDER)

    def test_catalog_reads_and_swift_gates_leave_the_trimmed_variant(self):
        parsed = gates.read_catalog(self.catalog, "PILOT.md", gates.PROJECT)
        task = {gate.id: gate for gate in parsed.gates if "task" in gate.stages}
        self.assertEqual(sorted(task), ["build", "format", "lint", "test", "test-python", "typecheck", "verify-swift"])
        self.assertEqual(task["verify-swift"].profiles, ("swift",))
        self.assertTrue(all(gate.required for gate in parsed.gates))
        verify = next(gate for gate in parsed.gates if gate.id == "verify")
        self.assertEqual(verify.stages, ("feature", "release"))


if __name__ == "__main__":
    unittest.main()
