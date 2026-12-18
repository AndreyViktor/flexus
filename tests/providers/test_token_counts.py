"""Output tokens of each response come from the final count of its message, with the simulated Claude Code CLI.

The helpers of test_adapters are borrowed, without its tests, so that discover does not run that suite twice.
"""
import unittest

import test_adapters
from providers import HarnessError

OPUS = "claude-opus-5-5"
HAIKU = "claude-haiku-5-5"


def message_start(identity, parent=None, model=OPUS):
    return {"type": "stream_event", "parent_tool_use_id": parent,
            "event": {"type": "message_start", "message": {"id": identity, "model": model}}}


def message_delta(output, parent=None):
    return {"type": "stream_event", "parent_tool_use_id": parent,
            "event": {"type": "message_delta", "usage": {"output_tokens": output}}}


def assistant(identity, output, input_tokens=3, parent=None, model=OPUS):
    """One event of a response, with the usage that the start of the message reports."""
    return {"type": "assistant", "parent_tool_use_id": parent, "message": {
        "id": identity, "model": model, "content": [{"type": "text", "text": "resposta"}],
        "usage": {"input_tokens": input_tokens, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
                  "output_tokens": output}}}


def usage(model, uncached, output):
    return {model: {"inputTokens": uncached, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0,
                    "outputTokens": output}}


class FinalOutputTests(unittest.TestCase):
    setUp = test_adapters.AdapterTests.setUp
    scenario = test_adapters.AdapterTests.scenario
    launch = test_adapters.AdapterTests.launch
    launches = test_adapters.AdapterTests.launches

    def test_output_of_a_response_is_the_final_count_of_its_message(self):
        self.scenario("claude-code", [
            test_adapters.claude_init(), assistant("m1", 3), message_start("m1"), message_delta(1200),
            test_adapters.claude_result(modelUsage=usage(OPUS, 3, 1200))])
        metrics = self.launch("claude-code").metrics
        self.assertEqual(metrics.responses, [[OPUS, 3, 0, 0, 1200]])
        self.assertEqual(metrics.output_tokens, 1200)
        self.assertEqual(metrics.incremental_divergence, {})

    def test_claude_code_streams_partial_messages_to_get_the_final_count(self):
        self.scenario("claude-code")
        self.launch("claude-code")
        self.assertIn("--include-partial-messages", self.launches()[-1]["args"])

    def test_response_without_final_count_has_no_output_and_never_the_initial_one(self):
        self.scenario("claude-code", [
            test_adapters.claude_init(), assistant("m1", 3),
            test_adapters.claude_result(modelUsage=usage(OPUS, 3, 3))])
        metrics = self.launch("claude-code").metrics
        self.assertEqual(metrics.responses, [[OPUS, 3, 0, 0, None]])

    def test_repeated_assistant_event_of_a_message_keeps_its_final_count(self):
        # Each block of a message is one assistant event with the same ID and the initial usage.
        self.scenario("claude-code", [
            test_adapters.claude_init(), assistant("m1", 3), message_start("m1"), message_delta(1200),
            assistant("m1", 3), test_adapters.claude_result(modelUsage=usage(OPUS, 3, 1200))])
        metrics = self.launch("claude-code").metrics
        self.assertEqual(metrics.responses, [[OPUS, 3, 0, 0, 1200]])

    def test_subagent_final_count_stays_with_its_own_message(self):
        self.scenario("claude-code", [
            test_adapters.claude_init(), assistant("m1", 3), message_start("m1"),
            assistant("s1", 4, input_tokens=4, parent="sub", model=HAIKU), message_start("s1", parent="sub", model=HAIKU),
            message_delta(50, parent="sub"), message_delta(1200),
            test_adapters.claude_result(modelUsage={**usage(OPUS, 3, 1200), **usage(HAIKU, 4, 50)})])
        metrics = self.launch("claude-code").metrics
        self.assertEqual(metrics.responses, [[OPUS, 3, 0, 0, 1200], [HAIKU, 4, 0, 0, 50]])

    def test_malformed_final_counts_are_ignored_and_leave_the_response_without_output(self):
        cases = {
            "string output": [message_start("m1"), message_delta("1200")],
            "no usage": [message_start("m1"), {"type": "stream_event", "parent_tool_use_id": None,
                                               "event": {"type": "message_delta"}}],
            "no start of the message": [message_delta(999)],
        }
        for label, middle in cases.items():
            with self.subTest(case=label):
                self.scenario("claude-code", [
                    test_adapters.claude_init(), assistant("m1", 3), *middle,
                    test_adapters.claude_result(modelUsage=usage(OPUS, 3, 3))])
                metrics = self.launch("claude-code").metrics
                self.assertEqual(metrics.responses, [[OPUS, 3, 0, 0, None]])

    def test_interrupted_session_sums_final_counts_and_the_last_known_usage(self):
        # The harness ends without a result, as after a kill: the second response never got its final count.
        self.scenario("claude-code", [
            test_adapters.claude_init(), assistant("m1", 3), message_start("m1"), message_delta(1200),
            assistant("m2", 7, input_tokens=5)], code=1)
        with self.assertRaises(HarnessError) as raised:
            self.launch("claude-code")
        metrics = raised.exception.metrics
        self.assertTrue(metrics.partial)
        self.assertEqual(metrics.output_tokens, 1207)
        self.assertEqual(metrics.responses, [[OPUS, 3, 0, 0, 1200], [OPUS, 5, 0, 0, None]])


if __name__ == "__main__":
    unittest.main()
