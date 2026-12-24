"""Rehearse the files that each role may change."""
import re
import unittest

from delivery_case import RED_TEST, PLANNER, TESTER, DEVELOPER, REVIEWER, FULL, DeliveryCase


class RoleScopeTests(DeliveryCase):
    """Files outside the scope of the role stop the flow."""

    def test_roles_cannot_change_files_outside_their_scope(self):
        def also(action, path):
            def session():
                action()
                self.write(path, "alterado = True\n")
            return session

        plan = "docs/handoffs/T001/1-technical_planner.json"
        for role, action, path in ((PLANNER, self.plan, "product.py"), (TESTER, self.red, "product.py"), (TESTER, self.red, "docs/history/progress/T001.md"),
                                   (DEVELOPER, self.implement, plan), (REVIEWER, self.review, "product.py"),
                                   (REVIEWER, self.review, RED_TEST),
                                   (PLANNER, self.plan, "docs/FINDINGS.md"), (TESTER, self.red, "docs/FINDINGS.md"),
                                   (DEVELOPER, self.implement, "docs/FINDINGS.md")):
            with self.subTest(role=role, path=path):
                self.assertStops(f"{role}.*{re.escape(path)}", FULL[:FULL.index(role) + 1], **{role: [also(action, path)]})

    def test_reviewer_archives_only_its_own_finished_section(self):
        self.write("docs/PROGRESS.md", "# Estado\n\n## T001\n\nfeito\n")
        self.commit("docs: progresso")

        def archive():
            self.write("docs/history/progress/T001.md", "## T001\n\nfeito\n")
            self.write("docs/PROGRESS.md", "# Estado\n")
            self.review()

        result, _ = self.run_task(reviewer=[archive])
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual(self.git("ls-files", "docs/history").splitlines(), ["docs/history/progress/T001.md"])

    def test_reviewer_cannot_archive_another_task_or_other_history(self):
        def archive(path):
            def session():
                self.review()
                self.write(path, "## T002\n")
            return session

        for path in ("docs/history/progress/T002.md", "docs/history/outro.md"):
            with self.subTest(path=path):
                self.assertStops(f"reviewer.*{re.escape(path)}", FULL, reviewer=[archive(path)])

    def test_developer_cannot_change_its_own_agents_in_flexus_yaml(self):
        def switch_own_model():
            self.implement()
            self.write("flexus.yaml", "agents:\n  developer:\n    model: efficient\n")

        self.assertStops(r"flexus\.yaml.*agents|agents.*flexus\.yaml", FULL[:FULL.index(DEVELOPER) + 1],
                         developer=[switch_own_model])


if __name__ == "__main__":
    unittest.main()
