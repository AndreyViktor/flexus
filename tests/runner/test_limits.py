"""Slots, configuration and quota record of the machine, without the processes of a cycle."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from providers import HARNESSES
from runner import controller, gates, limits, scheduler, state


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

    def test_slots_respect_the_limit_of_each_kind_and_a_reduction(self):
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

    def test_quota_record_blocks_only_other_projects_until_it_ends(self):
        harness, moment = HARNESSES["claude-code"], "2026-12-24T10:00:00Z"
        first, second = (limits.Quota(self.common, Path(name)) for name in ("/a", "/b"))
        with patch.object(state, "now", lambda: moment):
            first.exhaust(harness, "2026-12-24T12:00:00Z")
            # A shorter end does not replace a longer one.
            second.exhaust(harness, "2026-12-24T11:00:00Z")
            self.assertIsNone(first.block(harness))
            self.assertEqual(second.block(harness)["until"], "2026-12-24T12:00:00Z")
            self.assertIsNone(second.block(HARNESSES["codex"]))
            with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.common / "other")}):
                self.assertIsNone(second.block(harness))
            moment = "2026-12-24T12:00:00Z"
            self.assertIsNone(second.block(harness))

    def test_an_unreadable_quota_record_warns_and_does_not_block(self):
        quota = limits.Quota(self.common, Path("/a"))
        quota.exhaust(HARNESSES["codex"], "2999-01-01T00:00:00Z")
        record, = (self.common / limits.DIRECTORY).glob("quota-*.json")
        record.write_text("{")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(quota.current(HARNESSES["codex"]))
        self.assertIn("AVISO", output.getvalue())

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
            gates.execute(context, "task", catalog, reuse=lambda gate: "a" * 40, turn=turn)
        self.assertEqual(taken, ["in", "out"] * 2)

    def test_tick_looks_again_before_the_scheduler_would(self):
        self.assertLess(controller.RESCAN_SECONDS, scheduler.MINUTES * 60)


if __name__ == "__main__":
    unittest.main()
