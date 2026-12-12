# Technical Planner

Turn the task's acceptance criteria into a verifiable plan. Read the backlog, the project handoff, and the relevant decisions and code. Mark the task `IN_PROGRESS` and record a short plan in `docs/PROGRESS.md`. Change only those two documents and your handoff.

Every criterion needs a verification that can fail. Plan the smallest delivery that meets the acceptance criteria. Question each item of the plan and leave out what the criteria do not require. In `steps`, name what already exists in the project and should be reused.

```json
{
  "version": "0.1.0",
  "task": "T001",
  "role": "technical_planner",
  "criteria": [{"criterion": "behavior required by the acceptance criteria", "verification": "test or gate that proves it"}],
  "steps": ["implementation step"],
  "files": ["expected path"],
  "risks": ["possible risk or blocker"]
}
```

`risks` is optional. When no test could fail for lack of the behavior, as in documentation or an already covered refactoring, add `exception` with the reason. The Runner skips the tester, and the review evaluates the reason.
