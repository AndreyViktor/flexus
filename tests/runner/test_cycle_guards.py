"""Guards of a cycle that a move must keep: the lock it receives, the active version checked at the start, in each gate
round and at the end, and the HEAD of a resumed cycle, which is checked before its work is preserved."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from runner.context.pinned_prompt import PinnedPrompt
from runner.cycle import attempts, cycle_gates, cycle_start, options
from runner.cycle.cycle_gates import CycleGates
from runner.cycle.cycle_resume import Preparation, Stop
from runner.machine import targets
from test_installation_guards import commit, load_script, repository

REVISION = "b" * 40


class Counted:
    """Worktrees whose version stops being the active one at the call `fail_at`, counting each check."""

    def __init__(self, fail_at=None):
        self.calls, self.fail_at = 0, fail_at

    def require_active(self, expected):
        self.calls += 1
        if self.calls == self.fail_at:
            raise RuntimeError("O commit do runtime mudou durante a operação.")


class FakeStart:
    """The steps of a cycle after its checks. Each run is counted, so a refusal can be told from a finished one."""
    runs = 0

    def __init__(self, worktrees, revision, args, target, *rest):
        self.target, self.document = target, {}

    def __getattr__(self, name):
        return lambda *arguments: None

    def reserved_files(self):
        return []

    def run(self, *arguments):
        FakeStart.runs += 1
        return 0


class CycleGuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-cycle-guards-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.development = repository(self.root / "flexus dev")
        self.common = self.development / ".git"
        self.common.joinpath("flexus-runtime.lock").touch()
        self.revision = commit(self.development, "1\n")
        self.target = SimpleNamespace(home=self.common, root=self.development, consumer=False, base=self.revision)
        patcher = mock.patch.object(targets, "cycle_target", return_value=self.target)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lease = os.open(self.common / "flexus-runtime.lock", os.O_RDONLY)
        self.addCleanup(os.close, self.lease)

    def cycle(self, worktrees, lease=None):
        script = load_script()
        arguments = SimpleNamespace(lease=self.lease if lease is None else lease)
        return script.run_cycle(worktrees, self.revision, arguments)

    def test_a_lease_that_is_not_the_lock_is_refused_before_any_version_check(self):
        other = os.open(self.root / "outro.lock", os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, other)
        worktrees = Counted()
        with self.assertRaisesRegex(RuntimeError, "lock do controlador"):
            self.cycle(worktrees, lease=other)
        self.assertEqual(worktrees.calls, 0)

    def test_a_version_changed_at_the_start_is_refused_before_the_cycle_begins(self):
        worktrees = Counted(fail_at=1)
        with mock.patch.object(cycle_start, "CycleStart") as start:
            with self.assertRaisesRegex(RuntimeError, "mudou"):
                self.cycle(worktrees)
        start.assert_not_called()
        self.assertEqual(worktrees.calls, 1)

    def test_a_version_changed_at_the_end_refuses_the_cycle_after_it_ran(self):
        FakeStart.runs = 0
        worktrees = Counted(fail_at=2)
        with mock.patch.object(cycle_start, "CycleStart", FakeStart), \
                mock.patch.object(options, "refuse"), mock.patch.object(options, "choose"), \
                mock.patch.object(load_script(), "catalog"), mock.patch.object(load_script(), "read_instructions"):
            with self.assertRaisesRegex(RuntimeError, "mudou"):
                self.cycle(worktrees)
        self.assertEqual((FakeStart.runs, worktrees.calls), (1, 2))

    def test_the_same_cycle_without_a_change_returns_its_result(self):
        FakeStart.runs = 0
        worktrees = Counted()
        with mock.patch.object(cycle_start, "CycleStart", FakeStart), \
                mock.patch.object(options, "refuse"), mock.patch.object(options, "choose"), \
                mock.patch.object(load_script(), "catalog"), mock.patch.object(load_script(), "read_instructions"):
            self.assertEqual(self.cycle(worktrees), 0)
        self.assertEqual((FakeStart.runs, worktrees.calls), (1, 2))


class GateAndPromptGuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-gate-guards-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repository = repository(self.root / "consumer")
        self.base = commit(self.repository, "1\n")
        self.head = commit(self.repository, "2\n")
        self.target = SimpleNamespace(root=self.repository, base=self.base, consumer=False)

    def gates(self, worktrees):
        return CycleGates(worktrees=worktrees, revision=REVISION, target=self.target, pinned=None, records=None,
                          execution=SimpleNamespace(document=None))

    def test_a_version_changed_during_the_gates_does_not_validate_the_commit(self):
        for fail_at, refused in ((None, False), (2, True)):
            with self.subTest(fail_at=fail_at):
                self.target.base = self.base
                gates = self.gates(Counted(fail_at=fail_at))
                with mock.patch.object(CycleGates, "_round", return_value=None), \
                        mock.patch.object(CycleGates, "_reuse_pass", return_value=None), \
                        mock.patch.object(CycleGates, "_reference", return_value=None), \
                        mock.patch.object(cycle_gates, "reuse"):
                    if refused:
                        with self.assertRaisesRegex(RuntimeError, "mudou"):
                            gates.check_with_gates(self.repository)
                        self.assertEqual(gates.verified_head, self.base)
                    else:
                        gates.check_with_gates(self.repository)
                        self.assertEqual(gates.verified_head, self.head)

    def test_a_version_changed_around_the_red_is_refused_before_and_after_its_confirmation(self):
        for fail_at in (1, 2):
            with self.subTest(fail_at=fail_at):
                gate_set = self.gates(Counted(fail_at=fail_at))
                gate_set.records = SimpleNamespace(log=None)
                with mock.patch.object(cycle_gates, "gate_context"), mock.patch("runner.gates.gates.confirm_failure") as confirm:
                    with self.assertRaisesRegex(RuntimeError, "mudou"):
                        gate_set.confirm_red({"gate": "unit", "test": "t", "cause": "c"})
                self.assertEqual(confirm.call_count, fail_at - 1)

    def test_a_version_changed_during_the_feature_stage_does_not_validate_it(self):
        for fail_at in (None, 2):
            with self.subTest(fail_at=fail_at):
                gate_set = self.gates(Counted(fail_at=fail_at))
                with mock.patch.object(CycleGates, "_round", return_value=None), \
                        mock.patch.object(CycleGates, "_reuse_pass", return_value=None):
                    if fail_at:
                        with self.assertRaisesRegex(RuntimeError, "mudou"):
                            gate_set.check_feature(self.repository)
                        self.assertIsNone(gate_set.verified_feature)
                    else:
                        gate_set.check_feature(self.repository)
                        self.assertEqual(gate_set.verified_feature, self.head)

    def test_a_version_changed_before_the_prompt_stops_the_session(self):
        prompt = PinnedPrompt(worktrees=Counted(fail_at=1), revision=REVISION, target=self.target,
                              entry=self.root / "flexus-worktree.py", required="task", instructions=None,
                              execution=SimpleNamespace(document=None))
        with self.assertRaisesRegex(RuntimeError, "mudou"):
            prompt(SimpleNamespace(id="T001"), "developer", [])

    def test_a_resumed_cycle_whose_head_moved_preserves_nothing(self):
        document = {"cycle": {"project": str(self.repository), "branch": "main", "runtime": REVISION,
                              "base": self.base}}
        target = SimpleNamespace(root=self.repository, consumer=False, base=self.base)
        for stop_head, moved in ((self.base, True), (self.head, False)):
            with self.subTest(moved=moved):
                preparation = Preparation(target=target, revision=REVISION,
                                          stop=Stop(document, stop_head, stop_head), execution=None, harness=None,
                                          profile=None, agents={}, confirmed=False, dry_run=True)
                with mock.patch.object(attempts, "preserve") as preserve:
                    if moved:
                        with self.assertRaisesRegex(RuntimeError, "HEAD mudou"):
                            preparation("developer")
                        preserve.assert_not_called()
                    else:
                        preparation("developer")
                        preserve.assert_called_once()


if __name__ == "__main__":
    unittest.main()
