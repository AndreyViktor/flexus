"""The lines that each read command shows, by form of command. A read whose lines cannot be known is None, never all lines."""
import dataclasses
import subprocess
import tempfile
from pathlib import Path
import unittest

from providers.codex import CodexTranscript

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


if __name__ == "__main__":
    unittest.main()
