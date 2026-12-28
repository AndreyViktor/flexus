"""Refusals resolved inside the session: the metrics keep the refused action and whether the agent repeated it."""
import unittest

import test_adapters


def tool_use(identifier, name, arguments):
    return {"type": "assistant", "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_use", "id": identifier, "name": name, "input": arguments}]}}


def tool_result(identifier, text, error=False):
    return {"type": "user", "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_result", "tool_use_id": identifier, "content": text,
                                     "is_error": error}]}}


def permission_denied(identifier, name, reason):
    return {"type": "system", "subtype": "permission_denied", "tool_name": name, "tool_use_id": identifier,
            "decision_reason_type": reason, "decision_reason": "texto do harness", "message": "mensagem do harness"}


def summary(refusals):
    if refusals is None:
        return None
    return [(item["tool"], item["by"], item["action"], item["repeated"]) for item in refusals]


class RefusalTests(unittest.TestCase):
    # The fake CLI and its launch helpers are the ones of the adapter tests, so each case reads like them.
    setUp = test_adapters.AdapterTests.setUp
    scenario = test_adapters.AdapterTests.scenario
    launch = test_adapters.AdapterTests.launch

    def test_write_refused_outside_the_sandbox_and_redone_inside_is_not_a_repetition(self):
        outside = str(self.home / "fora.md")
        self.scenario("claude-code", [
            test_adapters.claude_init(),
            tool_use("w1", "Write", {"file_path": outside, "content": "nota"}),
            permission_denied("w1", "Write", "classifier"),
            tool_result("w1", "recusado", error=True),
            tool_use("w2", "Write", {"file_path": "$CWD/dentro.md", "content": "nota"}),
            tool_result("w2", "ok"),
            test_adapters.claude_result(permission_denials=[
                {"tool_name": "Write", "tool_use_id": "w1", "tool_input": {"file_path": outside}}]),
        ])
        metrics = self.launch("claude-code").metrics
        self.assertEqual(summary(getattr(metrics, "refusals", None)), [("Write", "classifier", "outside", False)])


if __name__ == "__main__":
    unittest.main()
