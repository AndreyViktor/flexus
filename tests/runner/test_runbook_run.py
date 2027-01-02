"""O executor do roteiro não promove quando a promoção não tem um ciclo antes dela."""
import importlib
import json
import unittest

from test_runtime_files import RepositoryCase


def executor_module():
    try:
        return importlib.import_module("runner.machine.runbook_run")
    except ImportError as error:
        raise AssertionError(f"runbook_run ainda não existe: {error}") from None


class PromoteWithoutCycleTests(RepositoryCase):
    def test_promotion_without_a_cycle_before_is_not_called(self):
        executor = executor_module()
        state = self.root / ".git" / "flexus-runbook"
        state.mkdir()
        step = {"kind": "promote", "tasks": [], "state": "pending", "before": None, "commit": None}
        authorized = {"at": "2027-01-02T00:00:00Z", "harness": "codex", "state": "open", "waiting": None,
                      "stopped": None, "reason": None, "stop_after": False, "runner": None, "steps": [step]}
        (state / "current.json").write_text(json.dumps({"draft": None, "authorized": authorized}), encoding="utf-8")
        promoted, notices = [], []
        runner = executor.Executor(self.root, promote=lambda *args: promoted.append(args),
                                   launch=lambda *args: None, replace=lambda *args: None, notify=notices.append)
        runner.run()
        self.assertEqual(promoted, [])
        self.assertTrue(notices)


if __name__ == "__main__":
    unittest.main()
