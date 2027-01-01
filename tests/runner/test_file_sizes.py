"""The planner and the reviews are told the size of files and classes and how much they grew (T129)."""
import unittest
from unittest.mock import patch

from runner.gates import file_sizes

from delivery_case import DEVELOPER, FULL, PLANNER, REVIEWER, TESTER, DeliveryCase


class FileSizeTests(DeliveryCase):
    def task(self, task, path, text):
        self.write(path, text)
        self.commit(f"feat({task}): {path}")

    def grow(self):
        """Six tasks add one line each to a class, after a commit without task."""
        body = "class Total:\n    x = 0\n"
        self.write("grown.py", body)
        self.commit("chore: base")
        for number in range(1, 7):
            body += f"    x{number} = {number}\n"
            self.task(f"T90{number}", "grown.py", body)

    def sizes(self, *paths):
        return file_sizes.lines(self.root, lambda: paths)

    def test_growth_is_measured_from_before_the_last_five_tasks(self):
        self.grow()
        tasks = "T902, T903, T904, T905, T906"
        self.assertEqual(self.sizes("grown.py"), [
            f"Tamanho: grown.py · 8 linhas · +5 linhas em {tasks}",
            f"Tamanho: grown.py · classe Total · 8 linhas · +5 linhas em {tasks}"])

    def test_short_history_new_file_and_new_class(self):
        self.task("T900", "fresh.py", "A = 1\n")
        self.task("T901", "fresh.py", "A = 1\n\n\nclass Later:\n    pass")
        self.assertEqual(self.sizes("fresh.py"), [
            "Tamanho: fresh.py · 5 linhas · novo em T900, T901",
            "Tamanho: fresh.py · classe Later · 2 linhas · novo em T900, T901"])
        self.write("loose.js", "a\n")
        self.commit("chore: sem tarefa")
        self.assertEqual(self.sizes("loose.js", "docs/PROGRESS.md", "ausente.py"),
                         ["Tamanho: loose.js · 1 linhas · sem tarefa no histórico"])

    def test_file_of_the_first_commit_and_syntax_error(self):
        self.git("checkout", "-q", "--orphan", "raiz")
        self.task("T950", "broken.py", "class (\n")
        self.assertEqual(self.sizes("broken.py"), ["Tamanho: broken.py · 1 linhas · novo em T950"])

    def test_only_the_largest_files_and_classes_are_named(self):
        for number in range(31):
            self.write(f"f{number:02}.py", "a = 1\n" * (number + 1))
        self.write("many.py", "".join(f"class C{number}:\n    pass\n" for number in range(7)))
        found = self.sizes("many.py", *(f"f{number:02}.py" for number in range(31)))
        self.assertEqual(found[-1], "Tamanho: mais 2 arquivo(s) menores sem linha")
        self.assertNotIn("f00.py", "\n".join(found))
        self.assertIn("Tamanho: many.py · mais 2 classe(s) menores sem linha", found)

    def test_cited_names_point_to_one_code_file(self):
        for path in ("a/dup.py", "b/dup.py", "a/one.py", "b/two.js", "a/three.py", "notes.md"):
            self.write(path, "x\n")
        text = "`dup` `a/one.py` `two.js` `a.three` `notes.md` `ausente` `dup.py`"
        self.assertEqual(file_sizes.cited(self.root, text), {"a/one.py", "b/two.js", "a/three.py"})

    def test_failed_measurement_is_a_line(self):
        with patch.object(file_sizes, "current", side_effect=OSError("disco")):
            self.assertEqual(self.sizes("product.py"), ["Tamanho: a medição falhou · OSError: disco"])

    def test_only_the_planner_and_the_review_are_told(self):
        self.grow()
        self.backlog("T001 | TODO | — | somar valores | usa `grown`. total soma a lista")
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        told = {session["role"]: self.fields("Tamanho", number) for number, session in enumerate(self.sessions)}
        self.assertEqual((told[TESTER], told[DEVELOPER]), ([], []))
        self.assertEqual([line.split(" · ")[0] for line in told[PLANNER]], ["grown.py", "grown.py"])
        self.assertEqual(told[REVIEWER], ["tests/test_total.py · 7 linhas · novo em T001",
                                          "tests/test_total.py · classe Total · 3 linhas · novo em T001",
                                          "product.py · 5 linhas · +0 linhas em T001"])


if __name__ == "__main__":
    unittest.main()
