"""Identity of the context items, what each change invalidates and the detection of abandoned attempts (T036)."""
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from runner.context import validity

BASE = validity.Identity("/projeto", "a" * 40, "0" * 64, "r" * 40)
CHANGES = {"project": "/outro", "commit": "b" * 40, "sha256": "1" * 64, "runtime": "s" * 40, "version": "9.9.9"}


class InvalidationTests(unittest.TestCase):
    def test_each_part_invalidates_only_the_kinds_that_depend_on_it(self):
        for kind, parts in validity.DEPENDS.items():
            for part, value in CHANGES.items():
                with self.subTest(kind=kind, part=part):
                    expected = (part,) if part in parts else ()
                    self.assertEqual(validity.invalidated(BASE, replace(BASE, **{part: value}), kind), expected)

    def test_same_identity_stays_valid(self):
        for kind in validity.DEPENDS:
            self.assertEqual(validity.invalidated(BASE, BASE, kind), ())


class AbandonedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-validity-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-qb", "main")
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
            self.git("config", key, value)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, files):
        for path, text in files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "c")
        return self.git("rev-parse", "HEAD")

    def test_old_unchanged_handoffs_are_abandoned_and_rewritten_or_new_are_not(self):
        old = "docs/handoffs/T001/1-technical_planner.json"
        rewritten = "docs/handoffs/T001/2-tester.json"
        base = self.commit({old: "{}", rewritten: "{}", "docs/handoffs/T002/1-technical_planner.json": "{}"})
        head = self.commit({rewritten: '{"novo": 1}', "docs/handoffs/T001/3-developer.json": "{}"})
        self.assertEqual(validity.abandoned(self.root, base, head, "T001"), {old})

    def test_first_attempt_without_handoffs_has_nothing_abandoned(self):
        base = self.commit({"a.txt": "a"})
        self.assertEqual(validity.abandoned(self.root, base, base, "T001"), frozenset())

    def test_omit_removes_citations_of_paths_and_other_attempt_refs_only(self):
        text = ("mantida\n"
                "ver handoffs/T001/3-developer.json\n"
                "ver docs/handoffs/T001/3-developer.json.bak\n"
                "ref refs/flexus/attempts/T001-1\n"
                "ref refs/flexus/attempts/T001-10\n"
                "ref refs/flexus/attempts/T001-2\n")
        kept, count = validity.omit(text, {"docs/handoffs/T001/3-developer.json"}, "T001", 2)
        self.assertEqual(kept, "mantida\nver docs/handoffs/T001/3-developer.json.bak\nref refs/flexus/attempts/T001-2\n")
        self.assertEqual(count, 3)
        kept, count = validity.omit(text, set(), "T001", 1)
        self.assertNotIn("T001-10", kept)
        self.assertIn("T001-1\n", kept)

    def test_previous_refs_lists_other_attempts_of_the_task(self):
        head = self.commit({"a.txt": "a"})
        for name in ("T001-1", "T001-2", "T0011-1"):
            self.git("update-ref", f"{validity.PREFIX}/{name}", head)
        self.assertEqual(validity.previous_refs(self.root, "T001", 2), [f"{validity.PREFIX}/T001-1"])


if __name__ == "__main__":
    unittest.main()
