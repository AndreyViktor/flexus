"""Which lines each test runs, and the run of the chosen tests (T118). Standard library only.

As a program, ``line_probe.py ROOT OUTPUT MODULE...`` runs the test modules with unittest and writes the ID, result and
duration of each test. With ``--ids FILE`` it runs only those tests, each module in a process of its own, and stops at
the first module that does not pass.
Copied as sitecustomize.py to the site-packages of the interpreter, it records in every Python process of those tests each
pair of test and line run in the watched files.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest

ROOT = "FLEXUS_PROBE_ROOT"
FILES = "FLEXUS_PROBE_FILES"
OUTPUT = "FLEXUS_PROBE_OUTPUT"
TEST = "FLEXUS_PROBE_TEST"
# Exit codes of a run of tests. Any other one, as of an uncaught error or of os._exit in the code, says nothing about them.
PASSED, FAILED, NO_RESULT = 10, 11, 12


def _originals(root: str, files: list[str]) -> dict[str, list[tuple[str, bytes]]]:
    """Path and bytes of each watched file, by its name."""
    found: dict[str, list[tuple[str, bytes]]] = {}
    for path in files:
        found.setdefault(os.path.basename(path), []).append((path, Path(root, path).read_bytes()))
    return found


def _watched(originals: dict, filename: str) -> str | None:
    """The watched file that filename is, or a copy of it with the same bytes."""
    real = os.path.realpath(filename)
    for path, data in originals.get(os.path.basename(real), ()):
        try:
            if real.endswith(os.sep + path) and Path(real).read_bytes() == data:
                return path
        except OSError:
            pass
    return None


def install() -> None:
    """Trace this process and its threads."""
    originals = _originals(os.environ[ROOT], json.loads(os.environ[FILES]))
    output = os.open(os.environ[OUTPUT], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    names: dict[str, str | None] = {}
    seen: set[tuple[str, str, int]] = set()

    def trace(frame, event, argument):
        filename = frame.f_code.co_filename
        if filename not in names:
            names[filename] = _watched(originals, filename)
        path = names[filename]
        if path is None:
            return None

        def line(frame, event, argument):
            if event == "line":
                key = os.environ.get(TEST, ""), path, frame.f_lineno
                if key not in seen:
                    seen.add(key)
                    os.write(output, (json.dumps(key) + "\n").encode("utf-8"))
            return line

        return line

    threading.settrace(trace)
    sys.settrace(trace)


class Recorder(unittest.TextTestResult):
    """Name the running test to the trace and write one line for each test that ends."""
    output: Path
    module = ""

    def startTest(self, test):
        os.environ[TEST] = test.id()
        self.begun, self.broken = time.monotonic(), False
        super().startTest(test)

    def addError(self, test, error):
        self.broken = True
        super().addError(test, error)

    def addFailure(self, test, error):
        self.broken = True
        super().addFailure(test, error)

    def addSubTest(self, test, subtest, error):
        self.broken = self.broken or error is not None
        super().addSubTest(test, subtest, error)

    def addUnexpectedSuccess(self, test):
        self.broken = True
        super().addUnexpectedSuccess(test)

    def stopTest(self, test):
        super().stopTest(test)
        os.environ[TEST] = ""
        record = {"module": self.module, "id": test.id(), "ok": not self.broken,
                  "seconds": time.monotonic() - self.begun}
        with self.output.open("a", encoding="utf-8") as output:
            output.write(json.dumps(record) + "\n")


def load(root: Path, module: str) -> unittest.TestSuite:
    """Import a test file as discovery does, from the first directory above it that is not a package."""
    directory = (root / module).parent
    top = directory
    while top != root and (top / "__init__.py").exists():
        top = top.parent
    return unittest.TestLoader().discover(str(directory), pattern=Path(module).name, top_level_dir=str(top))


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def chosen(root: Path, module: str, names: list[str]) -> unittest.TestSuite:
    """The named tests of the module, or its failure to import, which then fails the run."""
    loaded = {test.id(): test for test in flatten(load(root, module))}
    broken = [test for test in loaded.values() if type(test).__name__ == "_FailedTest"]
    return unittest.TestSuite(broken or [loaded[name] for name in names])


def isolated(root: str, output: str, ids: str) -> int:
    """Run each module of the chosen tests in its own process, as the round with the probe did: two modules of the same
    name cannot be imported together.
    """
    import subprocess

    grouped: dict[str, list[str]] = {}
    for module, name in json.loads(Path(ids).read_text(encoding="utf-8")):
        grouped.setdefault(module, []).append(name)
    for number, (module, names) in enumerate(grouped.items()):
        part = Path(f"{ids}.{number}")
        part.write_text(json.dumps(names), encoding="utf-8")
        code = subprocess.run([sys.executable, "-B", __file__, root, output, module, str(part)]).returncode
        if code != PASSED:
            return code if code == FAILED else NO_RESULT
    return PASSED


def main(arguments: list[str]) -> int:
    root, output, module, *names = arguments
    if module == "--ids":
        return isolated(root, output, *names)
    root = Path(root)
    # As `python -m unittest` does, with the root of the project on the path instead of the directory of this file.
    sys.path[0] = str(root)
    suite = chosen(root, module, json.loads(Path(names[0]).read_text(encoding="utf-8"))) if names else load(root, module)
    Recorder.output, Recorder.module = Path(output), module
    result = unittest.TextTestRunner(resultclass=Recorder, failfast=bool(names), verbosity=1).run(suite)
    if not result.wasSuccessful():
        return FAILED
    return PASSED if result.testsRun else NO_RESULT


if __name__ == "sitecustomize":
    if os.environ.get(OUTPUT):
        install()
elif __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
