"""Scripts that the gate cases add to the simulated agent of worktree_case. It holds no test."""

# Added to the simulated agent: run the line of the prompt on the commit of the session and compare the project and the
# runtime before and after it.
CHECK = r"""
import shlex
import stat
import hashlib


def snapshot():
    common = Path(subprocess.check_output(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                          text=True).strip())
    found = {}
    for root in {Path.cwd(), common.parent, fixture / "usuario" / ".flexus" / "runtime"}:
        for path in [root, *root.rglob("*")]:
            info = path.lstat()
            content = hashlib.sha256(path.read_bytes()).hexdigest() if stat.S_ISREG(info.st_mode) else None
            found[str(path)] = (info.st_mode, info.st_mtime_ns, content)
    return common, found


line = re.search(r"^Conferência da entrega: (.+)$", prompt, re.M)[1]
common = snapshot()[0]
deadline = time.monotonic() + ORPHAN_SECONDS
# The Runner records the ID of the session when it reads the first event, and then only waits.
while not any(json.loads(state.read_text())["task"].get("session") == session
              for state in common.glob("**/flexus-state/current.json")):
    assert time.monotonic() < deadline
    time.sleep(0.05)
# A tracked file with a newer time makes git status rewrite the index, unless the command forbids it.
os.utime("docs/TASKS.md")
before = snapshot()[1]
done = subprocess.run(shlex.split(line), capture_output=True, text=True)
after = snapshot()[1]
with (fixture / "checks.jsonl").open("a") as log:
    print(json.dumps({"role": role, "code": done.returncode, "output": done.stdout + done.stderr,
                      "before": shlex.split(line)[-1],
                      "parent": subprocess.check_output(["git", "rev-parse", "HEAD^"], text=True).strip(),
                      "changed": sorted(path for path in {*before, *after} if before.get(path) != after.get(path))}),
          file=log)
"""


# Added to the simulated agent: the developer changes a function that was already too complex, and the first review asks
# for a correction.
LIMITS = r"""
opened = [json.loads(line)["role"] for line in (fixture / "prompts.jsonl").read_text().splitlines()].count(role)
if role == "developer":
    complexity = 14 if opened == 1 else 12
    branches = "".join(f"    if value == {number}:\n        return {number}\n" for number in range(complexity - 1))
    Path("limits.py").write_text(f"def measured(value):\n{branches}    return {opened}\n")
    # The stubs that stand for the candidate would leave the functions that they imported without a use.
    subprocess.run(["git", "checkout", "-q", "--", "runner", "providers", "scripts"], check=True)
    if opened == 3:
        handoff["resolutions"] = [{"finding": "R1", "action": "simulated"}]
if role == "reviewer" and opened == 1:
    content = content.replace(f"| {task} | DONE |", f"| {task} | IN_PROGRESS |")
    handoff.update(verdict="changes_requested", findings=[{
        "id": "R1", "severity": "high", "category": "implementation_defect", "origin": "implementation",
        "criterion": "C1", "file": "limits.py", "problem": "simulated", "correction": "simulated",
        "consequence": "simulated", "cause": {"description": "simulated", "basis": "confirmed"}}])
elif role == "reviewer":
    handoff["previous_findings"] = [{"finding": "R1", "status": "resolved", "reason": "simulated"}]
"""
