"""Count the Git processes that a unittest run starts, and compare test files between two commits (T105 C1 and C4).

From the root of a clone of the commit to measure, with the Python of the project environment:
    python -B /caminho/count_processes.py processes discover -s tests/runner -p test_role_flow.py
    python -B /caminho/count_processes.py tests <commit inicial> <commit final>
Git itself reports each process through GIT_TRACE2_EVENT, so the calls of the fixtures and of child processes count
too. A Git process started by another one is left out.
"""
import ast
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def processes(arguments):
    with tempfile.TemporaryDirectory() as folder:
        trace = Path(folder, "trace")
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", *arguments], capture_output=True, text=True,
                             env={**os.environ, "GIT_TRACE2_EVENT": str(trace)})
        events = [json.loads(line) for line in trace.read_text(errors="replace").splitlines()]
    starts = [event for event in events if event["event"] == "start" and "/" not in event["sid"]]
    commands = Counter(next((part for part in event["argv"][1:] if not part.startswith("-")), "?") for event in starts)
    print(run.stderr.strip().splitlines()[-3:])
    print(f"processos do Git: {len(starts)}")
    print(", ".join(f"{name} {count}" for name, count in commands.most_common(8)))


def tests(commit):
    """Count the test functions and the skips of every test file of a commit."""
    def git(*args):
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout

    found, skips = 0, 0
    for path in git("ls-tree", "-r", "--name-only", commit, "--", "tests").splitlines():
        if path.endswith(".py"):
            for node in ast.walk(ast.parse(git("show", f"{commit}:{path}"))):
                found += isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
                skips += isinstance(node, ast.Attribute) and node.attr in ("skip", "skipIf", "skipUnless", "skipTest")
    print(f"{commit}: {found} testes, {skips} skips")


if __name__ == "__main__":
    if sys.argv[1] == "processes":
        processes(sys.argv[2:])
    else:
        for name in sys.argv[2:]:
            tests(name)
