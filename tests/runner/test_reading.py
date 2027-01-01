"""Hold the Git reads of the Runner to the answers that they can change: a query with full commit IDs is asked once,
and every other read follows the events of the flow (session, gate, commit and branch change)."""
from collections import Counter
import re
import subprocess
import unittest
from unittest.mock import patch

from delivery_case import DeliveryCase, DEVELOPER, REVIEWER, FULL, PLANNER
from runner.cycle import reading

FULL_ID = re.compile(r"\b[0-9a-f]{40}\b")
GATE_WRITES = {"id": "escreve", "python": ["-c", "from pathlib import Path; Path('gerado.txt').write_text('x')"]}


class ReadingTests(DeliveryCase):
    """Git queries of the Runner during a flow. The fixture's own calls never carry a full commit ID."""

    def counted_run(self, **overrides):
        """Run the cycle and return its result, output and every Git query with a full commit ID that it made."""
        queries = []
        real_run = subprocess.run

        def counting(*args, **kwargs):
            command = args[0] if args else kwargs["args"]
            # diff --check compares a commit with the working tree, so the gate has to run it every time.
            if command[0] == "git" and "--check" not in command and any(FULL_ID.search(part) for part in command):
                queries.append((str(kwargs.get("cwd")), tuple(command)))
            return real_run(*args, **kwargs)

        with patch("subprocess.run", counting):
            result, output = self.run_task(**overrides)
        return result, output, queries

    def test_flow_with_directed_correction_asks_each_full_id_query_once(self):
        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        result, output, queries = self.counted_run(reviewer=[lambda: self.request_changes("R1")],
                                                   developer=[self.implement, correct])
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, REVIEWER]))
        repeats = sum(count - 1 for count in Counter(queries).values())
        self.assertEqual(repeats, 0, "consultas com IDs completos repetidas")

    def test_only_questions_about_full_commit_ids_are_kept(self):
        def ask():
            return [reading.git(self.root, "show", f"{revision}:docs/notas.md") for revision in ("HEAD", "fixa")] + [
                reading.git(self.root, "diff", "--name-only", first, "--")]

        self.write("docs/notas.md", "antes\n")
        self.commit("docs: antes")
        self.git("checkout", "-qb", "fixa")
        first = self.git("rev-parse", "HEAD")
        kept = reading.git(self.root, "show", f"{first}:docs/notas.md")
        self.assertEqual(ask(), ["antes", "antes", ""])
        self.write("docs/notas.md", "depois\n")
        self.assertEqual(ask()[2], "docs/notas.md")  # A diff with one ID reads the working tree.
        self.commit("docs: depois")
        self.assertEqual(ask(), ["depois", "depois", "docs/notas.md"])
        with patch("subprocess.run", side_effect=AssertionError("consultou o Git de novo")):
            self.assertEqual(reading.git(self.root, "show", f"{first}:docs/notas.md"), kept)
            for revision in (first[:12], "HEAD"):
                with self.assertRaises(AssertionError):
                    reading.git(self.root, "show", f"{revision}:docs/notas.md")

    def test_external_commit_between_sessions_stops_the_cycle(self):
        def commit_outside_the_role():
            self.write("docs/notas.md", "externo\n")
            self.commit("docs: externo")

        self.after_commit = lambda: commit_outside_the_role() if self.sessions[-1]["role"] == PLANNER else None
        self.assertStops("fora do papel", [PLANNER])

    def test_branch_change_between_sessions_is_followed_by_the_cycle(self):
        self.after_commit = lambda: self.git("checkout", "-qb", "outra") if self.sessions[-1]["role"] == PLANNER else None
        result, output = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD"), "outra")

    def test_change_made_by_a_gate_stops_the_cycle(self):
        self.extra_gates = [GATE_WRITES]
        self.assertStops("alterou o projeto", FULL[:3])

    def test_loose_file_after_a_session_stops_the_cycle(self):
        self.after_commit = lambda: self.write("rascunho.txt", "x\n")
        self.assertStops("alterações não commitadas", [PLANNER])


if __name__ == "__main__":
    unittest.main()
