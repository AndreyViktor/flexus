"""Findings that do not block the delivery go to docs/FINDINGS.md: the line written by the approval of the reviewer, with the
real Git and gates of the role flow and simulated sessions.

The new names are imported inside each test, so a missing name fails only the tests that need it.
"""
import unittest

from delivery_case import DEVELOPER, FULL, REVIEWER, DeliveryCase, finding

FINDINGS = "docs/FINDINGS.md"
HEADER = "| ID | Tarefa | Severidade | Categoria | Arquivo | Problema | Correção sugerida | Estado |"
LINE = "| T001/4#R1 | T001 | medium | implementation_defect | product.py | caso vazio | tratar | aberto |"


class FindingsTests(DeliveryCase):
    def test_approved_medium_finding_is_recorded_in_findings(self):
        # C3: an approval with a medium finding in the 0.4.0 handoff concludes the task and writes its line to FINDINGS.

        def approve_with_medium():
            self.write(FINDINGS, f"# Achados\n\n{HEADER}\n| --- | --- | --- | --- | --- | --- | --- | --- |\n{LINE}\n")
            self.review(version="0.4.0", findings=[finding("R1")])

        result, _ = self.run_task(reviewer=[approve_with_medium])
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertIn(LINE, self.read(FINDINGS))


if __name__ == "__main__":
    unittest.main()
