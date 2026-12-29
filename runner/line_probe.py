"""Which lines each test runs, and the run of the chosen tests (T118). Standard library only.

As a program, ``line_probe.py ROOT OUTPUT MODULE...`` runs the test modules with unittest and writes the ID, result and
duration of each test. With ``--ids FILE`` it runs only those tests, in that order, and stops at the first failure.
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


def chosen(root: Path, ids: list[list[str]]) -> unittest.TestSuite:
    loaded = {module: {test.id(): test for test in flatten(load(root, module))}
              for module in dict.fromkeys(module for module, _ in ids)}
    return unittest.TestSuite(loaded[module][name] for module, name in ids)


def main(arguments: list[str]) -> int:
    root, output, *modules = arguments
    root = Path(root)
    # As `python -m unittest` does, with the root of the project on the path instead of the directory of this file.
    sys.path[0] = str(root)
    selected = modules[:1] == ["--ids"]
    if selected:
        suite = chosen(root, json.loads(Path(modules[1]).read_text(encoding="utf-8")))
    else:
        suite = unittest.TestSuite(load(root, module) for module in modules)
    Recorder.output, Recorder.module = Path(output), "" if selected else modules[0]
    result = unittest.TextTestRunner(resultclass=Recorder, failfast=selected, verbosity=1).run(suite)
    return 0 if result.wasSuccessful() and result.testsRun else 1


if __name__ == "sitecustomize":
    if os.environ.get(OUTPUT):
        install()
elif __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
