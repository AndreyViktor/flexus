"""Run the cycle of a version validated before each version had its worktree and each project its lock.

Executed as a file, with only the standard library: the modules of the cycle come from that version. It replaces
the two places where those versions assume the stable worktree and the lock of Flexus.
"""
from dataclasses import replace
import importlib.util
from pathlib import Path
import sys


def main() -> int:
    version, lock, *arguments = sys.argv[1:]
    script = Path(version) / "scripts/flexus-worktree.py"
    spec = importlib.util.spec_from_file_location("flexus_version", script)
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look their module up while it is executed.
    sys.modules[spec.name] = module
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    original = module.Worktrees.locate

    def locate(cls, source: Path):
        listed = module.git(source, "worktree", "list", "--porcelain", "-z").split("\0")
        development = Path(listed[0].removeprefix("worktree ")).resolve()
        return replace(original(development), runtime=source)

    module.Worktrees.locate = classmethod(locate)
    module.Worktrees.lock_path = property(lambda self: Path(lock))
    sys.argv = [str(script), *arguments]
    return module.main()


if __name__ == "__main__":
    raise SystemExit(main())
