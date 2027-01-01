"""The path of a task as boxes: the steps that its workflow plans, what each one took and where the delivery is.

Nothing is read here. The flow is a profile as the Runner records it, the events are the ones of the delivery, oldest
first, and the rows are its sessions.
"""
from __future__ import annotations

from panel import costs, rounds, timeline
from panel.records import HARMLESS, STEPS as ROLE_ORDER, total
from runner.delivery.roles import DEVELOPER, PLANNER, REVIEWERS, TESTER
from runner.records import opening
from runner.records.status import open_round
from runner.records.telemetry import ACCEPTED, CHANGES_REQUESTED

ROLE, RED, GATES, INTEGRATION, CHECK = "role", "red", "gates", "integration", "check"
DONE, NOW, RETURNED, HELD, PAUSED, CANCELLED, STOPPED, UNKNOWN, NEXT, SKIPPED = (
    "done", "now", "returned", "held", "paused", "cancelled", "stopped", "unknown", "next", "skipped")
# Only the diagram of one cycle has these: the step was done in an earlier cycle, or nothing says whether it ran.
EARLIER, UNRECORDED = "earlier", "unrecorded"
MEASURES = ("cost", "seconds", "share", "max_context_tokens", "missing")
# What the record of an execution says about its task, when it is not the end of the latest cycle.
RECORDED = {"waiting_quota": HELD, "waiting_provider": HELD, "paused": PAUSED, "cancelled": CANCELLED}
AGENT = ("harness", "model", "effort")


def _step(identifier: str, kind: str, agent: dict | None, usual: dict | None) -> dict:
    return {"id": identifier, "kind": kind, "state": NEXT, "agent": agent, "usual": usual, "passes": 0, "runs": [],
            **dict.fromkeys(MEASURES), "missing": {}}


def _order(roles: list[str], red: bool, integration: bool) -> list[tuple[str, str]]:
    found = []
    for role in roles:
        found.append((role, ROLE))
        if role == TESTER and red:
            found.append((RED, RED))
        if role == DEVELOPER:
            found.append((GATES, GATES))
    return [*found, (INTEGRATION, INTEGRATION)] if integration else found


def planned(flow: dict, agents: dict, usual: dict, integration: bool = False) -> list[dict]:
    """The steps that a workflow plans, in order, none of them started."""
    def agent(name: str) -> dict | None:
        found = agents.get(name)
        return found and {key: found.get(key) for key in AGENT}

    return [_step(name, kind, agent(name) if kind == ROLE else None, usual.get(name))
            for name, kind in _order(flow["roles"], flow.get("red", False), integration)]


def box(identifier: str, kind: str, state: str, rows: list[dict] = ()) -> dict:
    """A box that is not a step of a workflow, with what its sessions took."""
    step = _step(identifier, kind, None, None)
    if rows:
        _measured(step, rows, None, {})
    step.update(state=state, passes=len(rows), runs=[])
    return step


def checked(drawn: dict, found: dict) -> dict:
    """The diagram with the check of the project before its first step. Found comes from runner.records.opening."""
    usual = found["usual"]
    step = _step(CHECK, CHECK, None, usual and {"seconds": usual["median"], "cost": None, "of": usual["of"]})
    how = {opening.RUNNING: HELD if found["waiting_since"] else NOW, opening.UNKNOWN: UNKNOWN,
           opening.LOST: STOPPED, opening.STOPPED: STOPPED}.get(found["state"], DONE)
    failed = found["failed"]
    step.update(state=how, seconds=found["seconds"], passes=1, runs=[{
        "duration_seconds": found["seconds"], "failed": failed, "of": len(found["gates"]),
        "passed": sum(gate["status"] == "PASS" for gate in found["gates"]), "gates": found["results"]}])
    if how == DONE:
        return {**drawn, "steps": [step, *drawn["steps"]]}
    # The time of the box leaves out the wait for the turn, so it counts from a moment moved by it.
    since = found["since"] if how == NOW else None
    return {**drawn, "steps": [step, *drawn["steps"]], "at": CHECK, "since": since}


def future(flow: dict, agents: dict, usual: dict) -> dict:
    """The diagram of a task that did not start, or of a workflow."""
    return {"steps": planned(flow, agents, usual), "at": None, "since": None,
            "corrections": {"used": 0, "limit": flow.get("corrections")},
            "recoveries": {"used": 0, "limit": flow.get("recoveries")}}


class _Walk:
    """The facts of a delivery in the order in which they happened: what ran and in which step it is."""

    def __init__(self, roles: list[str], rows: list[dict], worktree: bool):
        self.roles, self.worktree = roles, worktree
        self.rows = {(row["cycle"], row["number"]): row for row in rows if row["number"] is not None}
        self.reds: list[dict] = []
        self.gates: list[dict] = []
        self.integrations: list[dict] = []
        # Sessions that have their event and no record yet.
        self.unrecorded: list[dict] = []
        self.session: dict | None = None
        self.together: list[dict] = []
        self.failed: str | None = None
        self.passed = False
        # A correction or a recovery after the latest session says which one comes next.
        self.again: str | None = None
        self.rejected = False
        self.ended: str | None = None
        self.since: str | None = None

    def row(self) -> dict | None:
        return self.session and self.rows.get((self.session["cycle"], self.session["session"]))

    def approved(self) -> bool:
        """Whether the latest session is the review that concludes the delivery."""
        row = self.row()
        return bool(self.session and self.session["role"] in REVIEWERS and self.session["role"] == self.roles[-1]
                    and row and row["result"] == ACCEPTED and not self.rejected)

    def checking(self) -> str:
        """The step of a round of gates opened now. After the approval, only a worktree integrates."""
        return INTEGRATION if self.worktree and self.approved() else GATES

    def advance(self, cycle: str) -> None:
        """Evidence that passed concludes the latest session only in its own cycle: a resumption repeats it before
        opening the pending role."""
        if self.session and self.session["cycle"] == cycle:
            self.passed = True

    def opened(self, event: dict) -> None:
        row = self.rows.get((event["cycle"], event["session"]))
        if event["role"] == DEVELOPER:
            self.rejected = False
        self.session, self.failed, self.again, self.passed = event, None, None, False
        if row is None:
            self.unrecorded.append(event)
        elif event["role"] in REVIEWERS and row["result"] == CHANGES_REQUESTED:
            self.rejected = True

    def red(self, event: dict) -> None:
        self.reds.append({key: event.get(key) for key in ("cycle", "at", "status", "confirmed", "duration_seconds")})
        if event["confirmed"]:
            self.failed = None
            self.advance(event["cycle"])
        else:
            self.failed, self.passed = RED, False

    def close(self) -> None:
        """End a round. After a session of the developer it is a pass of the gates, and of the integration after the
        approval. The check that concludes a delivery without worktree only counts when it fails."""
        if not self.together:
            return
        events = self.together
        found = {**timeline.gates_round(events), "gates": rounds.finished(events), "cycle": events[0]["cycle"]}
        self.together = []
        role = self.session and self.session["role"]
        step = self.checking()
        if found["failed"]:
            self.failed = step
        else:
            self.advance(found["cycle"])
        if step == INTEGRATION:
            self.integrations.append({**found, "rejected": False, "events": events})
        elif role == DEVELOPER or found["failed"]:
            self.gates.append(found)

    def event(self, event: dict) -> None:
        name = event["event"]
        if name == "gate":
            self.together.append(event)
            self.since = event["at"]
            return
        if name in ("gates_open", "gate_start", "gate_provisional", "gate_wait"):
            return
        self.close()
        if name == "session":
            self.opened(event)
        elif name == "red":
            self.red(event)
        elif name == "correction":
            # A rejected integration has no findings: it may also have no round of gates, as in a conflict.
            if self.worktree and not event["findings"]:
                if self.failed == INTEGRATION:
                    self.integrations[-1]["rejected"] = True
                else:
                    self.integrations.append({"cycle": event["cycle"], "at": event["at"], "rejected": True,
                                              "duration_seconds": None,
                                              "passed": 0, "of": 0, "failed": [], "gates": []})
            self.failed, self.again = None, DEVELOPER
        elif name == "recovery":
            self.failed, self.again = None, self.session and self.session["role"]
        elif name == "task_end":
            self.ended = event["result"]
        elif name == "task_start":
            self.ended = None
        else:
            return
        self.since = event["at"]

    def position(self) -> str | None:
        """The step in which the delivery is, or None when nothing is left."""
        if self.failed:
            return self.failed
        if self.again:
            return self.again
        if not self.session:
            return self.roles[0]
        role, row = self.session["role"], self.row()
        ended = bool(row and row["ended_at"] and not row["partial"])
        accepted = ended and row["result"] in (ACCEPTED, CHANGES_REQUESTED)
        if not accepted and (ended or not self.passed):
            return role
        following = self.roles[self.roles.index(role) + 1:] if role in self.roles else []
        if following:
            return following[0]
        if role in REVIEWERS:
            if self.rejected:
                return DEVELOPER
            return INTEGRATION if self.worktree else None
        return role


def stand(standing: str, cause: str | None, recorded: str | None, concluded: bool) -> str:
    """How the step of the delivery looks. Only a failure and a Runner that died are a stop."""
    if recorded in RECORDED:
        return RECORDED[recorded]
    if standing == "running":
        return NOW
    if standing in (PAUSED, CANCELLED, UNKNOWN):
        return standing
    held = concluded or standing == "finished" or (standing != "lost" and cause in (*HARMLESS, "human"))
    return HELD if held else STOPPED


def _measured(step: dict, rows: list[dict], spent: float | None, reviews: dict) -> None:
    found = costs.measures(rows, spent)
    step.update({key: found[key] for key in MEASURES if rows})
    step["runs"] = [{**costs.run(row, reviews.get((row["cycle"], row["number"]), {})), "partial": row["partial"]}
                    for row in rows]


def _checked(step: dict, runs: list[dict]) -> None:
    step["runs"] = [{key: value for key, value in run.items() if key not in ("cycle", "events", "kind", "last")}
                    for run in runs]
    # Only the latest pass lists every gate. The earlier ones keep what needs reading: the refusals.
    for run in step["runs"][:-1]:
        if "gates" in run:
            run["gates"] = [gate for gate in run["gates"] if gate["state"] in (rounds.FAILED, rounds.BLOCKED)]
    step["seconds"] = total(step["runs"], "duration_seconds")


def steps(flow: dict, events: list[dict], rows: list[dict], standing: str, cause: str | None = None,
          recorded: str | None = None, worktree: bool = False, concluded: bool = False, agents: dict | None = None,
          usual: dict | None = None, wait: str | None = None, only: str | None = None) -> dict:
    """The diagram of a delivery. Standing is the state of its latest cycle and recorded the one of its execution.

    Wait is the kind of the wait that goes on, which holds the delivery before a box. Only is the cycle whose passes and
    measures count: the position and the limits used still come from the whole delivery.
    """
    agents, usual = agents or {}, usual or {}
    present = {row["role"] for row in rows} | {event["role"] for event in events if event["event"] == "session"}
    roles = [role for role in ROLE_ORDER if role in flow["roles"] or role in present]
    if set(roles) == set(flow["roles"]):
        roles = list(flow["roles"])
    walk = _Walk(roles, rows, worktree)
    for event in events:
        walk.event(event)
    opened = open_round(events)
    walk.close()
    if opened:
        at, walk.since = RED if opened["red"] else walk.checking(), opened["opened_at"]
    elif walk.ended == "done" or (standing == "finished" and walk.ended != "human_wait"):
        at = None
    else:
        at = walk.position()
    how = stand(standing, cause, recorded, concluded) if at else None
    held = None
    if wait == "gates":
        held = RED if walk.session and walk.session["role"] == TESTER else walk.checking()
    elif wait == "integration" and worktree:
        held = INTEGRATION
    elif wait == "files" and PLANNER in roles[:-1]:
        held = roles[roles.index(PLANNER) + 1]
    if held:
        at, how = held, HELD
    red = flow.get("red", False) or bool(walk.reds) or at == RED
    found = planned({**flow, "roles": roles, "red": red}, agents, usual, worktree)

    def counted(items: list[dict]) -> list[dict]:
        return [item for item in items if only is None or item["cycle"] == only]

    before = {row["role"] for row in rows if row["cycle"] != only} if only else set()
    before |= {kind for kind, runs in ((RED, walk.reds), (GATES, walk.gates), (INTEGRATION, walk.integrations))
               if only and any(run["cycle"] != only for run in runs)}
    rows = counted(rows)
    spent = total(rows, "cost")
    reviews = {(event["cycle"], event["session"]): event for event in events if event["event"] == "review"}
    for step in found:
        if step["kind"] == ROLE:
            own = [row for row in rows if row["role"] == step["id"]]
            _measured(step, own, spent, reviews)
            step["runs"] += [{**dict.fromkeys(("number", "result", "cause", "verdict", "cost", "duration_seconds")),
                              **{key: (step["agent"] or {}).get(key) for key in AGENT}, "cycle": event["cycle"],
                              "partial": True}
                             for event in counted(walk.unrecorded) if event["role"] == step["id"]]
            if step["runs"] and step["runs"][-1]["model"]:
                step["agent"] = {key: step["runs"][-1][key] for key in AGENT}
        else:
            _checked(step, counted({RED: walk.reds, GATES: walk.gates, INTEGRATION: walk.integrations}[step["kind"]]))
        step["passes"] = len(step["runs"])
    place = next((index for index, step in enumerate(found) if step["id"] == at), None)
    for index, step in enumerate(found):
        later = place is not None and index > place
        if index == place:
            step["state"] = how
        elif step["passes"]:
            returned = later and step["runs"][-1].get("result") == CHANGES_REQUESTED
            step["state"] = RETURNED if returned else DONE
        elif later:
            step["state"] = NEXT
        elif step["id"] in before:
            step["state"] = EARLIER
        else:
            # Old records have no round of gates, but a review only opens after them.
            passed = step["kind"] == GATES and any(other["passes"] for other in found[index + 1:])
            step["state"] = DONE if passed else SKIPPED
    used = lambda name: sum(event["event"] == name for event in events)
    recovery = next((event["limit"] for event in reversed(events) if event["event"] == "recovery"), None)
    return {"steps": found, "at": at, "since": walk.since if how == NOW else None,
            "corrections": {"used": used("correction"), "limit": flow.get("corrections")},
            "recoveries": {"used": used("recovery"), "limit": recovery or flow.get("recoveries")}}
