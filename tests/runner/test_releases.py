"""Números de versão do Flexus e o que um projeto pode exigir deles."""
from pathlib import Path
from types import SimpleNamespace
import unittest

from runner.install import releases
from test_runtime_files import RepositoryCase


class RequirementTests(unittest.TestCase):
    def test_numbers_are_compared_and_not_texts(self):
        self.assertTrue(releases.satisfies(">=0.9", "0.12.0"))
        self.assertFalse(releases.satisfies(">=0.12", "0.9.0"))
        self.assertTrue(releases.satisfies(">=0.12.1", "1.0.0"))
        self.assertTrue(releases.satisfies("0.12.0", "0.12.0"))
        self.assertFalse(releases.satisfies("0.12.0", "0.12.1"))
        self.assertFalse(releases.satisfies(">=0.0", None))

    def test_other_forms_are_refused(self):
        for value in ("0.12", ">0.12", ">= 0.12", "v0.12.0", ">=1", "", 0.12, None):
            with self.subTest(value=value):
                with self.assertRaisesRegex(RuntimeError, "flexus.yaml.flexus"):
                    releases.parse(value)


class ChoiceTests(RepositoryCase):
    def versioned(self, number):
        self.write("VERSION", f"{number}\n")
        return self.commit(number)

    def worktrees(self, active, validated):
        return SimpleNamespace(development=self.root, active=lambda: active, approved=validated.__contains__)

    def test_minimum_takes_the_active_one_and_a_fixed_version_its_validated_tag(self):
        older, newer = self.versioned("0.12.0"), self.versioned("0.13.0")
        self.write("note")
        active = self.commit("promoção sem número novo")
        worktrees = self.worktrees(active, {older, newer, active})
        self.assertEqual(releases.choose(worktrees, ">=0.12"), active)
        # Without a tag, only the active one has a known number.
        self.assertIsNone(releases.choose(worktrees, "0.12.0"))
        self.assertEqual(releases.choose(worktrees, "0.13.0"), active)
        for value, commit in (("0.12.0", older), ("0.13.0", newer)):
            self.git_tag(value, commit)
        self.assertEqual(releases.choose(worktrees, "0.12.0"), older)
        self.assertEqual(releases.choose(worktrees, "0.13.0"), newer)
        self.assertIsNone(releases.choose(self.worktrees(active, {active}), "0.12.0"))
        # A rollback leaves a newer installed version unused by a minimum.
        self.assertIsNone(releases.choose(self.worktrees(older, {older, newer}), ">=0.13"))

    def test_commit_without_the_file_has_no_number(self):
        self.write("note")
        self.assertIsNone(releases.number(Path(self.root), self.commit("sem número")))

    def git_tag(self, value, commit):
        releases.git(self.root, "update-ref", f"refs/tags/v{value}", commit)


if __name__ == "__main__":
    unittest.main()
