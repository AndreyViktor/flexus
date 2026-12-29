# Flexus

Flexus turns an approved backlog into verified commits. A deterministic Runner picks the next task, opens one coding-agent session per role, checks every handoff, runs the quality gates and decides what happens next. Work only moves forward when the evidence and the gates pass. The LLM that talks to the developer supervises; it does not decide whether a task is done.

Flexus is developed with itself: its own backlog runs on a pinned, validated version of Flexus. It grew out of the AI-assisted methodology used to build LocalLoop and out of the task runner of Meeting Copilot, a real-time desktop meeting assistant, which is its first consumer project.

## What it does

- **Runs a backlog unattended.** Tasks, dependencies and acceptance criteria live in Markdown in the project's own repository. The Runner selects tasks in order, respects blocked dependencies and keeps going across sessions.
- **Separates the roles.** Each task goes through a technical planner, a test engineer, a developer and an independent reviewer, each in a fresh session with a structured JSON handoff.
- **Enforces test-driven development.** The Runner itself confirms that the new test fails for the expected reason (RED) before the implementation and passes after it (GREEN).
- **Gates every delivery.** Methodology and project gates run at task, feature and release stages and return PASS, FAIL, NOT_APPLICABLE or BLOCKED. A failed required gate sends the work back; it never reaches DONE.
- **Keeps human acceptance separate.** Technical completion and human acceptance are different states. Pending manual checks do not block independent work, and costs, pushes and deploys always need explicit authorization.
- **Recovers and resumes.** Authorized retries, loop detection, persistent execution state, resume from the last accepted stage, and automatic waiting when the provider's quota runs out, with an OS scheduler (launchd or cron) that resumes the cycle without a model in the loop.
- **Measures everything.** Every session records tokens by category, context size, tool usage, repeated reads, duration, estimated cost and review findings, and a report compares runs.

## How it works

```mermaid
flowchart TD
  S[Person and supervising LLM approve the backlog] --> R[Runner selects the next task]
  R --> P[Technical planner]
  P --> T[Test engineer: RED confirmed by the Runner]
  T --> D[Developer]
  D --> G[Runner: GREEN, regression and gates]
  G -->|recoverable failure| D
  G -->|gates pass| V[Independent reviewer]
  V -->|changes requested| D
  V -->|approved| C[Runner validates evidence and marks DONE]
  C --> R
```

- **Runner** (`runner/`): the state machine. It owns task selection, Git checks, role sessions, handoff validation, gates, recovery, execution state and telemetry. It is plain Python with no model calls in its decisions.
- **Harness adapters** (`providers/`): one contract for coding-agent CLIs, covering command, permissions, model aliases, event parsing, usage and a closed list of failure causes. Claude Code is the harness in use; a Codex CLI adapter also exists.
- **Methodology and roles** (`methodology/`, `agents/`): the engineering standards and the instructions for each role, shared by every project that uses Flexus.
- **Quality gates** (`quality-gates/`, `runner/gates.py`): a catalog per project, run in parallel, with results recorded per gate.
- **Configuration** (`flexus_config/`, `schemas/`): a declarative `flexus.yaml` validated against versioned JSON Schemas, with stack profiles and explicit overrides.

### Installing the `flexus` command

Once per machine, with no clone, after the version tag is published:

```sh
uv tool install 'git+https://github.com/AndreyViktor/flexus.git@v0.14.0'
cd your-project && flexus run --harness claude-code --dry-run
```

A project may require a version in `flexus.yaml` (`flexus: ">=0.12"`). See the [installation guide](docs/INSTALLATION.md) (in Portuguese).

### Dogfooding runtime

The main checkout receives tasks, commits and evidence. A Git worktree in the user's data folder, `~/.flexus/runtime`, holds a validated commit, and that commit is what runs the cycle. A new version only becomes active through `promote`, which requires a clean HEAD and passes the release gates; `rollback` reactivates any earlier validated commit. The same runtime can run the backlog of another repository with `run --project-dir`: each project runs the version it requires, or the active one, from its own worktree and under its own lock, so projects run at the same time and a promotion does not interrupt them.

## Getting started

Requirements: macOS, Linux or Windows through WSL2 (native Windows is not supported), Python 3.9 or later, Git, and an authenticated Claude Code CLI. Linux also needs `bubblewrap` and `socat` for the sandbox. Windows users can follow the [WSL2 guide](docs/INSTALLATION.md#windows-pelo-wsl2) (in Portuguese).

```sh
python3 -m venv .venv
# requirements-dev.txt adds the pinned Ruff that the backlog of Flexus itself requires
.venv/bin/pip install -r requirements-dev.txt

# Install the first runtime from a clean HEAD (creates ~/.flexus/runtime)
.venv/bin/python scripts/flexus-worktree.py init HEAD

# Inspect and run the backlog
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py status
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py run --harness claude-code --dry-run
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py run --harness claude-code --tasks T001
```

Projects run at the same time, with no maximum number of executions by default and one round of gates at a time, and an exhausted quota stops only the execution that was refused. `limits --executions N|none --gates N --excess wait|refuse` shows or changes the limits.

Other commands: `pause`, `cancel`, `run --resume`, `tick` and `schedule` (unattended resume), `promote`, `rollback`, `migrate` (moves an earlier installation into `~/.flexus`) and `experiment`. See the [dogfooding guide](docs/DOGFOODING.md) for options, exit codes and authorizations.

## Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| A | Extract the runner from Meeting Copilot with proven parity | Done |
| B | Dogfooding runtime, declarative configuration, harness adapters | Done |
| C | Acceptance states, typed dependencies, gate executor | Done |
| D | Roles, handoffs, TDD and independent review | Done |
| E | Authorized recovery, loop detection, events and metrics | Done |
| F | Pilot on Meeting Copilot and portability check on a second project | Pilot configured; real run and second project pending human steps |
| G | Operational resilience: persistent state, resume, quota waits, OS scheduler | Done; two follow-ups planned |
| H1 | Telemetry baseline: tokens, context, tool usage, cost, findings, report | Done |
| I | Context engineering: per-role context package, validity, controlled A/B experiment | Built; the experiment and its evaluation are next |
| K | Cycle efficiency: lean handoff, gate reuse, parallel gates, module splits | Done; two measurement fixes planned |
| H2 | Advanced observability: CLI monitoring, notifications, supervision | Planned |
| J | Workflow profiles: declarative process levels with audited selection | Planned |

The [roadmap](docs/ROADMAP.md) has the execution order and the [backlog](docs/TASKS.md) has every task with its acceptance criteria.

## Repository layout

| Path | Contents |
| --- | --- |
| `runner/` | Cycle, delivery by roles, gates, state, telemetry, scheduler, reports |
| `providers/` | Harness contract and adapters |
| `flexus_config/`, `schemas/`, `defaults/` | Configuration loader and versioned contracts |
| `agents/`, `methodology/`, `templates/` | Role instructions, engineering standards, templates |
| `quality-gates/`, `prices/`, `experiments/` | Gate catalogs, price table, experiment protocol |
| `scripts/` | CLI entry points |
| `tests/` | Unit and integration tests |
| `docs/` | Product, architecture, specs, decisions, backlog, handoffs and evidence |

## Documentation

The working documentation is in Portuguese.

- [PRD](docs/PRD.md) and [architecture](docs/ARCHITECTURE.md)
- [Roadmap](docs/ROADMAP.md), [backlog](docs/TASKS.md), [specifications](docs/specs/README.md) and [current handoff](docs/PROGRESS.md)
- [Workflow](docs/WORKFLOW.md), [methodology](methodology/ENGINEERING-STANDARDS.md), [gates](docs/GATES.md), [configuration](docs/CONFIGURATION.md) and [pilot playbook](docs/PILOT.md)
- [Decisions](docs/DECISIONS.md), [extraction inventory](docs/history/EXTRACTION.md) and [evidence](docs/evidence/)
