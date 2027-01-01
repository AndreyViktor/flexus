"""Merge of the tracking documents by task line and by section, without Git."""
import unittest

from runner.machine import tracking
from runner.machine.tracking import BACKLOG, FINDINGS, PROGRESS

TABLE = "# Backlog\n\n| ID | Estado |\n| --- | --- |\n"


def table(*rows):
    return TABLE + "".join(f"| {row} |\n" for row in rows)


def handoff(intro, **sections):
    return "\n\n".join([f"# Handoff\n\n{intro}", *(f"## {name}\n\n{text}" for name, text in sections.items())]) + "\n"


class TrackingTests(unittest.TestCase):
    def test_neighbour_lines_changed_on_both_sides_are_both_kept(self):
        base = table("T001 | TODO", "T002 | TODO")
        ours, theirs = table("T001 | DONE", "T002 | TODO"), table("T001 | TODO", "T002 | DONE")
        self.assertEqual(tracking.merge(BACKLOG, base, ours, theirs), table("T001 | DONE", "T002 | DONE"))

    def test_new_lines_of_both_sides_are_kept_the_origin_first(self):
        base = table("T001 | TODO")
        ours, theirs = table("T001 | DONE", "T003 | TODO"), table("T001 | TODO", "T002 | TODO")
        self.assertEqual(tracking.merge(BACKLOG, base, ours, theirs), table("T001 | DONE", "T002 | TODO", "T003 | TODO"))

    def test_the_text_between_the_tables_comes_from_the_side_that_changed_it(self):
        base = table("T001 | TODO")
        ours = table("T001 | DONE") + "\n## Fase B\n\n| T005 | TODO |\n"
        theirs = table("T001 | TODO", "T002 | TODO")
        self.assertEqual(tracking.merge(BACKLOG, base, ours, theirs),
                         table("T001 | DONE", "T002 | TODO") + "\n## Fase B\n\n| T005 | TODO |\n")

    def test_the_same_line_changed_on_both_sides_names_its_task(self):
        base = table("T001 | TODO")
        with self.assertRaisesRegex(tracking.RowConflict, "T001"):
            tracking.merge(BACKLOG, base, table("T001 | DONE"), table("T001 | BLOCKED"))

    def test_sections_created_and_removed_on_each_side(self):
        base = handoff("Base.", T001="um", T002="dois")
        ours = handoff("Base. T001 está concluída.", T002="dois")
        theirs = handoff("Base. T002 está concluída.", T001="um", T003="três")
        self.assertEqual(tracking.merge(PROGRESS, base, ours, theirs),
                         handoff("Base. T002 está concluída. T001 está concluída.", T003="três"))

    def test_the_same_section_or_sentence_rewritten_on_both_sides_is_left_to_git(self):
        base = handoff("Base.", T001="um")
        for ours, theirs in ((handoff("Base.", T001="nosso"), handoff("Base.", T001="deles")),
                             (handoff("Nosso.", T001="um"), handoff("Deles.", T001="um"))):
            self.assertIsNone(tracking.merge(PROGRESS, base, ours, theirs))

    def test_findings_of_both_sides_and_a_state_changed_by_a_person(self):
        old = "T001/4#R1 | aberto"
        base = table(old)
        ours = table(old, "T002/4#R1 | aberto")
        theirs = table("T001/4#R1 | descartado: motivo", "T003/4#R1 | aberto")
        self.assertEqual(tracking.merge(FINDINGS, base, ours, theirs),
                         table("T001/4#R1 | descartado: motivo", "T003/4#R1 | aberto", "T002/4#R1 | aberto"))


if __name__ == "__main__":
    unittest.main()
