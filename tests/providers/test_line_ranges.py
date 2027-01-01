"""The lines that each read command shows, by form of command. A read whose lines cannot be known is None, never all lines."""
import dataclasses
import subprocess
import tempfile
from pathlib import Path
import unittest

from providers.claude_code import ClaudeTranscript
from providers.codex import CodexTranscript
from runner.records import rereads

MODEL = "gpt-6.2-sol"
TWENTY = "".join(f"linha {number}\n" for number in range(1, 21))
# Command and the lines that it shows of each file: one list of [first, last] pairs per read, or None.
FORMS = {
    "sed -n 2,4p a.md": {"a.md": [[[2, 4]]]},
    "sed -n 3p a.md": {"a.md": [[[3, 3]]]},
    'sed -n "1,2p;5,6p" a.md': {"a.md": [[[1, 2], [5, 6]]]},
    "sed -n 18,$p a.md": {"a.md": [[[18, 20]]]},
    "head -3 a.md": {"a.md": [[[1, 3]]]},
    "head -n 3 a.md": {"a.md": [[[1, 3]]]},
    "tail -n +18 a.md": {"a.md": [[[18, 20]]]},
    "tail -2 a.md": {"a.md": [[[19, 20]]]},
    "cat a.md": {"a.md": [[[1, 20]]]},
    "nl a.md": {"a.md": [[[1, 20]]]},
    "sed -n /linha 2/p a.md": {"a.md": [None]},
    'sed -n "$A,2p" a.md': {"a.md": [None]},
    "head -c 10 a.md": {"a.md": [None]},
    "cat a.md | head -3": {"a.md": [None]},
    "head -3 a.md > saida.md": {"a.md": [None]},
    "sed -n 1,2p a.md b.md": {"a.md": [None], "b.md": [None]},
    "sed -i -n 1p a.md": {"a.md": [None]},
    "sed 1p a.md": {"a.md": [None]},
    "sed -n 30,40p a.md": {"a.md": [[]]},
    "sed -n 5,3p a.md": {"a.md": [[[5, 5]]]},
    "head -2 a.md b.md": {"a.md": [[[1, 2]]], "b.md": [[[1, 2]]]},
    "cat a.md 2>/dev/null": {"a.md": [[[1, 20]]]},
    "cat a.md 2>&1": {"a.md": [[[1, 20]]]},
    "cat a.md >/dev/null": {"a.md": [None]},
    "cat a.md || true": {"a.md": [[[1, 20]]]},
    "(cat a.md; true) | head -1": {"a.md": [None]},
    "(cat a.md) > saida.md": {"a.md": [None]},
    "echo $(sed -n 1,3p a.md)": {"a.md": [None]},
    "cat b.md\nsed -n 5,6p a.md": {"b.md": [[[1, 20]]], "a.md": [[[5, 6]]]},
    "bash -c 'head -1 a.md' | cat": {"a.md": [None]},
    "cat a.md <<EOF\nx\nEOF": {"a.md": [None]},
}


class LineRangeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        for name in ("a.md", "b.md"):
            (self.project / name).write_text(TWENTY, encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "a.md", "b.md")
        self.git("commit", "-q", "-m", "inicial")

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=teste", "-c", "user.email=teste@example.invalid",
                        "-c", "commit.gpgsign=false", *arguments], cwd=self.project, check=True, capture_output=True)

    def test_each_form_of_read_command_gives_its_lines_or_none(self):
        for command, expected in FORMS.items():
            with self.subTest(command=command):
                transcript = CodexTranscript(self.project, MODEL, lambda kind, text: None)
                transcript.read({"type": "thread.started", "thread_id": "sessao"})
                transcript.read({"type": "item.completed", "item": {"type": "command_execution", "command": command,
                                                                    "aggregated_output": "", "status": "completed"}})
                self.assertEqual(dataclasses.asdict(transcript.measure(1.0)).get("read_lines"), expected)

    def test_claude_code_lines_come_from_the_numbered_result_and_from_the_command(self):
        transcript = ClaudeTranscript(self.project, "claude-opus-5-5", lambda kind, text: None)
        path = str(self.project / "a.md")

        def call(identity, name, arguments, content, **result):
            transcript.read({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": identity, "name": name, "input": arguments}]}})
            transcript.read({"type": "user", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_result", "tool_use_id": identity, "content": content, **result}]}})

        call("1", "Read", {"file_path": path}, "     2\tlinha 2\n     3\tlinha 3\n\n<system-reminder>9</system-reminder>")
        call("2", "Read", {"file_path": path}, [{"type": "text", "text": "4→linha 4"}])
        call("3", "Read", {"file_path": path}, "Arquivo sem mudanças.")
        call("4", "Read", {"file_path": path}, "1\tlinha 1", is_error=True)
        call("5", "Bash", {"command": "sed -n 1,2p a.md"}, "linha 1\nlinha 2\n")
        call("6", "Bash", {"command": "cat a.md"}, "<persisted-output>\nlinha 1\n")
        metrics = transcript.measure(1.0)
        self.assertEqual(metrics.read_lines, {"a.md": [[[2, 3]], [[4, 4]], None, None, [[1, 2]], None]})
        self.assertEqual(len(metrics.reads["a.md"]), 6)

    def test_a_call_without_success_has_no_lines_and_does_not_make_the_next_read_repeated(self):
        command = "sed -n 1,5p a.md"
        claude = ClaudeTranscript(self.project, "claude-opus-5-5", lambda kind, text: None)
        for identity, failed in (("1", True), ("2", False)):
            claude.read({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": identity, "name": "Bash", "input": {"command": command}}]}})
            claude.read({"type": "user", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_result", "tool_use_id": identity, "is_error": failed,
                 "content": "<tool_use_error>Cancelled: parallel tool call errored</tool_use_error>" if failed
                 else "linha 1\n"}]}})
        codex = CodexTranscript(self.project, MODEL, lambda kind, text: None)
        for status in ("declined", "completed"):
            codex.read({"type": "item.completed", "item": {"type": "command_execution", "command": command,
                                                           "aggregated_output": "", "status": status}})
        for harness, transcript in (("claude-code", claude), ("codex", codex)):
            with self.subTest(harness=harness):
                metrics = transcript.measure(1.0)
                self.assertEqual(metrics.read_lines, {"a.md": [None, [[1, 5]]]})
                self.assertEqual(len(metrics.reads["a.md"]), 2)
                [found] = rereads.count([{"session": 1, **dataclasses.asdict(metrics)}], ["T001"])
                self.assertEqual((found["repeated_reads"], found["unmeasured_reads"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
