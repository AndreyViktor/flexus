"""Slots and configuration of the machine, without the processes of a cycle."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest

from runner.gates import gates
from runner.machine import controller, limits, scheduler


class LimitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.common = Path(temporary.name)

    def take(self, kind=limits.EXECUTIONS):
        descriptor, _ = limits.occupy(self.common, kind, wait=False)
        self.addCleanup(lambda: self.close(descriptor))
        return descriptor

    @staticmethod
    def close(descriptor):
        with contextlib.suppress(OSError):
            os.close(descriptor)

    def test_executions_have_no_maximum_until_one_is_set(self):
        """C2: without a maximum, every slot opens. A maximum set later counts the slots already taken."""
        for _ in range(3):
            self.take()
        limits.configure(self.common, executions=2)
        with self.assertRaises(limits.Full):
            self.take()
        limits.configure(self.common, executions=None)
        self.take()

    def test_slots_respect_the_limit_of_each_kind_and_a_reduction(self):
        limits.configure(self.common, executions=2)
        first, second = self.take(), self.take()
        self.take(limits.GATES)
        for kind in (limits.EXECUTIONS, limits.GATES):
            with self.assertRaises(limits.Full):
                self.take(kind)
        limits.configure(self.common, executions=1)
        os.close(first)
        with self.assertRaises(limits.Full):
            self.take()
        os.close(second)
        self.take()

    def test_an_invalid_value_or_file_is_refused_and_nothing_is_written(self):
        self.assertEqual(limits.settings(self.common), limits.DEFAULTS)
        for changes in ({"executions": 0}, {"gates": True}, {"excess": "drop"}):
            with self.subTest(changes=changes), self.assertRaises(limits.LimitError):
                limits.configure(self.common, **changes)
        path = self.common / limits.DIRECTORY / limits.CONFIG
        self.assertFalse(path.exists())
        for text in ("{", "[]", '{"version": "9.0.0"}', '{"version": "0.1.0", "other": 1}'):
            path.write_text(text)
            with self.subTest(text=text), self.assertRaises(limits.LimitError):
                limits.settings(self.common)

    def test_commands_take_the_turn_and_a_round_without_them_does_not(self):
        taken = []

        @contextlib.contextmanager
        def turn():
            taken.append("in")
            yield
            taken.append("out")

        root = self.common / "project"
        root.mkdir()
        gates.git(root, "init", "-q")
        context = gates.Context(root, gates.git(root, "hash-object", "-t", "tree", "/dev/null").strip(), frozenset())
        catalog = gates.Catalog((gates.Gate("fails", gates.PROJECT, ("false",)),))
        with contextlib.redirect_stdout(io.StringIO()):
            gates.execute(context, "task", catalog, turn=turn)
            gates.confirm_failure(context, "task", catalog, "fails", (), turn=turn)
            gates.execute(context, "task", catalog, reuse=lambda: lambda gate: "a" * 40, turn=turn)
        self.assertEqual(taken, ["in", "out"] * 2)

    def test_tick_looks_again_before_the_scheduler_would(self):
        self.assertLess(controller.RESCAN_SECONDS, scheduler.MINUTES * 60)


if __name__ == "__main__":
    unittest.main()
