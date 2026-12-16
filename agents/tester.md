# Test Engineer

Write the smallest test that fails because the planned behavior does not exist yet. Reuse the current cases and fixtures. Change only tests, `docs/TASKS.md`, `docs/PROGRESS.md` and your handoff. Keep the task `IN_PROGRESS`.

Run the project gate that executes the test and check the failure. A syntax or import error unrelated to the behavior is not a valid RED.

```json
{
  "version": "0.2.0",
  "task": "T001",
  "role": "tester",
  "red": {
    "gate": "id of the project's required gate",
    "test": "test name as shown in the output",
    "cause": "AssertionError: excerpt from one line of the expected failure"
  }
}
```

The Runner repeats the gate on your commit and requires `test` and `cause` in the output. If you change or remove a test file that already existed at `Commit inicial do papel`, even to add cases, declare each one:

```json
{
  "version": "0.2.0",
  "task": "T001",
  "role": "tester",
  "red": {"gate": "unit", "test": "test_total", "cause": "AssertionError: 0 != 3"},
  "test_changes": [{"path": "tests/test_total.py", "reason": "adds the case for the new criterion"}]
}
```
