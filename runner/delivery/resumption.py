"""Check the record of an interrupted delivery against Git and choose what runs again."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator

from flexus_config.configuration import SCHEMA, ConfigError, read_project_config
from flexus_config.workflows import MAX_CORRECTIONS
from providers.contract import INTERRUPTED
from runner.context.prompt import listed
from runner.cycle.reading import content, git
from runner.cycle.refs import (accepted_ref, ancestor, confirmations, cycle_ref, integration_ref, plan_update, ref_at,
                               task_base_ref, update_commits)
from runner.delivery.handoffs import read_handoff
from runner.delivery.outcomes import refused
from runner.delivery.roles import (DEVELOPER, PLANNER, REVIEWER, ROLES, SECOND_REVIEWER, TESTER, changes,
                                   handoff_number, handoff_path, outside_role)
from runner.machine.state import DONE, VERIFICATION

# The project configuration. Only a person, by a commit of its own, changes the agents of a task in progress.
CONFIG = "flexus.yaml"


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))


def project_config(root: Path, commit: str) -> dict | None:
    """Return the configuration committed at a commit, {} when absent, or None when it is not a valid regular file."""
    entry = git(root, "ls-tree", commit, "--", CONFIG)
    if not entry:
        return {}
    if not entry.startswith("100"):
        return None
    try:
        # Read without stripping, so a uniformly indented YAML keeps its first line.
        text = content(root, commit, CONFIG).decode("utf-8")
        return read_project_config(root, _validator(), text)
    except (ConfigError, UnicodeDecodeError):
        return None


def _split_agents(config: dict) -> tuple[dict, dict]:
    """Separate the agents, of the project and of each profile, from the rest of a configuration.

    A profile or a workflows field that holds only agents leaves nothing in the rest.
    """
    workflows = config.get("workflows", {})
    agents = {"agents": config.get("agents"),
              "workflows": {name: profile["agents"] for name, profile in workflows.items() if "agents" in profile}}
    rest = {name: {key: value for key, value in profile.items() if key != "agents"}
            for name, profile in workflows.items()}
    rest = {name: profile for name, profile in rest.items() if profile}
    others = {key: value for key, value in config.items() if key not in ("agents", "workflows")}
    return agents, {**others, **({"workflows": rest} if rest else {})}


def agents_changed(root: Path, before: str, after: str) -> bool:
    """Say whether the agents of the configuration differ. An invalid configuration on either side counts as changed."""
    if not git(root, "diff", "--name-only", before, after, "--", CONFIG):
        return False
    old, new = project_config(root, before), project_config(root, after)
    return old is None or new is None or _split_agents(old)[0] != _split_agents(new)[0]


def _touched(root: Path, commit: str) -> list[str]:
    return [path for path in git(root, "log", "-1", "--no-show-signature", "--diff-merges=first-parent", "--name-only",
                                 "--no-renames", "--format=", "-z", commit).split("\0") if path]


def config_commit(root: Path, task_id: str, commit: str) -> bool:
    """A configuration commit has one parent, changes only the agents of flexus.yaml and has no task scope."""
    parents, _, title = git(root, "log", "-1", "--no-show-signature", "--format=%P%x00%s", commit).partition("\0")
    if len(parents.split()) != 1 or f"({task_id})" in title or _touched(root, commit) != [CONFIG]:
        return False
    old, new = project_config(root, parents), project_config(root, commit)
    if old is None or new is None:
        return False
    (old_agents, old_rest), (new_agents, new_rest) = _split_agents(old), _split_agents(new)
    return old_agents != new_agents and old_rest == new_rest


def recorded_configurations(document: dict) -> set[str]:
    return {commit for item in document["task"].get("configurations", []) for commit in item["commits"]}


def configuration_commits(root: Path, task_id: str, document: dict, refs: str | None = None) -> tuple[str, ...]:
    """Return the configuration commits made after the stop that the record does not hold yet.

    Git proves each one again: a recorded commit that is not a configuration commit, a session commit that changes the
    agents and a new configuration commit followed by a session commit are refused.
    """
    recorded = recorded_configurations(document)
    # An update brings the commits of the source branch, which belong to no session of this task.
    updates = update_commits(root, task_id, refs)
    commits = [commit for commit in git(root, "log", "--no-show-signature", "--reverse", "--format=%H",
                                        *(["--first-parent"] if updates else []),
                                        f"{document['task']['base']}..HEAD").split() if commit not in updates]
    missing = recorded.difference(commits)
    if missing:
        raise refused(task_id, f"commits de configuração registrados fora da tarefa: {', '.join(sorted(missing))}")
    new = []
    for commit in commits:
        pure = config_commit(root, task_id, commit)
        if commit in recorded:
            if not pure:
                raise refused(task_id, f"o commit de configuração registrado {commit[:12]} não altera só os agentes "
                                       f"de {CONFIG}")
        elif pure:
            new.append(commit)
        elif CONFIG in _touched(root, commit) and agents_changed(root, f"{commit}^", commit):
            raise refused(task_id, f"o commit {commit[:12]} altera os agentes de {CONFIG} junto com outra mudança "
                                   "ou como commit de sessão")
        elif new:
            raise refused(task_id, f"o commit de configuração {new[-1][:12]} precisa vir depois dos commits de sessão")
    return tuple(new)


@dataclass(frozen=True)
class Resumption:
    """What the record and Git agree about an interrupted delivery."""

    document: dict
    # Each accepted stage with its handoff, as committed.
    accepted: tuple[tuple[dict, dict], ...]
    # Commit of the last accepted stage, or the initial one of the task.
    last: str
    # Commits of the open role, made by sessions that the Runner did not accept.
    commits: tuple[str, ...] = ()
    # The approval whose final verification did not end, reviewed again.
    reopened: dict | None = None

    @property
    def cause(self) -> str:
        """A killed Runner records no cause."""
        return self.document["cause"] or INTERRUPTED

    @property
    def pending(self) -> dict | None:
        roles = self.document["task"]["roles"]
        return roles[-1] if roles and roles[-1]["commit"] is None else None

    @property
    def rejected(self) -> bool:
        """The last accepted stage is an approval that could not be integrated, so a correction follows."""
        return bool(self.accepted) and self.accepted[-1][0]["handoff"] in rejections(self.document)

    @property
    def approved_review(self) -> bool:
        """The last accepted stage is the approval that concludes the round."""
        if not self.accepted or self.rejected:
            return False
        stage, handoff = self.accepted[-1]
        return concludes(recorded_roles(self.document), stage["role"], handoff, round_first(self.accepted[:-1]))


def rejections(document: dict) -> dict[str, dict]:
    """Each recorded rejection of an integration, by the handoff of the approval that it rejected."""
    return {item["review"]: item for item in document["task"].get("integrations", ())}


def recorded_roles(document: dict) -> tuple[str, ...]:
    """The roles of the recorded profile. A record from before T038 has none and ran the four roles."""
    return tuple(document["task"].get("workflow", {}).get("roles", ROLES))


def round_first(accepted) -> dict | None:
    """The first review of the round that the next accepted stage would conclude, when it was the last one accepted."""
    return accepted[-1][1] if accepted and accepted[-1][0]["role"] == REVIEWER else None


def concludes(roles, role: str, handoff: dict, first: dict | None) -> bool:
    """The one rule of conclusion: the approval of the reviewer without a second review in the profile, or the one of
    the second reviewer after the approval of the first review of the same round."""
    if handoff.get("verdict") != "approved":
        return False
    if SECOND_REVIEWER not in roles:
        return role == REVIEWER
    return role == SECOND_REVIEWER and first is not None and first.get("verdict") == "approved"


def requests_correction(roles, role: str, handoff: dict, first: dict | None) -> bool:
    """The review that decides the round asks for a correction for both reviews, which counts once."""
    if role != (SECOND_REVIEWER if SECOND_REVIEWER in roles else REVIEWER):
        return False
    return not concludes(roles, role, handoff, first)


def transition(role: str, handoff: dict, own: str, head: str, corrections_left: int, roles=ROLES,
               first: dict | None = None) -> tuple[str, dict]:
    """Return the stage that an accepted handoff makes pending and what the state records with it.

    With a second review in the profile, the first review always passes to it, and the second one decides the round
    with first, the handoff of the first review of the same round."""
    if role == PLANNER:
        return (DEVELOPER if "exception" in handoff else TESTER), {}
    if role == TESTER:
        # The gate was found in the pinned catalog, so its ID is not free text.
        return DEVELOPER, {"red": {"gate": handoff["red"]["gate"], "commit": head, "handoff": own}}
    if role == DEVELOPER:
        return REVIEWER, {"approved_commit": head}
    if role == REVIEWER and SECOND_REVIEWER in roles:
        return SECOND_REVIEWER, {}
    if concludes(roles, role, handoff, first):
        return VERIFICATION, {}
    # Without corrections left, the refused review stays as the last stage.
    return (DEVELOPER if corrections_left else role), {
        "correction": own, "corrections_left": max(corrections_left - 1, 0)}


def check_record(root: Path, task_id: str, document: dict, refs: str | None = None) -> Resumption:
    """Compare the recorded stages with Git. Nothing is written, and the record never replaces what Git shows.

    Refs is the prefix of the execution, chosen by the caller and never read from the record.
    """
    record = document["task"]
    head = git(root, "rev-parse", "HEAD")
    if not ancestor(root, document["cycle"]["base"], record["base"]):
        raise refused(task_id, "o commit inicial da tarefa não descende do commit inicial do ciclo")
    if not ancestor(root, record["base"], head):
        raise refused(task_id, "o HEAD não descende do commit inicial da tarefa")
    # The record cannot choose these commits. A consumer takes its gates and local rules from the first one, and no
    # role scope applies to what comes before the second one.
    for name, ref, commit in (("do ciclo", cycle_ref(refs), document["cycle"]["base"]),
                              ("da tarefa", task_base_ref(task_id, refs), record["base"])):
        if not ref_at(root, ref, commit):
            raise refused(task_id, f"o commit inicial {name} no estado difere do que o Runner guardou em {ref}")
    stages = record["roles"]
    pending = stages[-1] if stages and stages[-1]["commit"] is None else None
    confirmed = confirmations(root, task_id, refs)
    # The ref of an acceptance is written before the state. A Runner stopped between both leaves the record one write
    # behind, with the last session accepted at HEAD, and the ref completes it.
    completed = None
    if pending:
        path = handoff_path(task_id, record["sessions"], pending["role"])
        if confirmed.get(accepted_ref(task_id, path, refs)) == head:
            completed = {**pending, "handoff": path, "commit": head}
            stages, pending = [*stages[:-1], completed], None
    last, number, accepted, corrections = record["base"], 0, [], 0
    recorded = recorded_configurations(document)
    roles = recorded_roles(document)
    rejected = rejections(document)
    for stage in stages[:-1] if pending else stages:
        role, commit, path = stage["role"], stage["commit"], stage["handoff"]
        if commit is None or path is None:
            raise refused(task_id, f"etapa de {role} sem commit ou handoff entre as aceitas")
        if stage["base"] != last or not ancestor(root, last, commit):
            raise refused(task_id, f"os intervalos das etapas não se encadeiam em {role}")
        if not ancestor(root, commit, head):
            raise refused(task_id, f"o HEAD não descende do commit aceito de {role}")
        found = handoff_number(task_id, role, path)
        if not number < found <= record["sessions"]:
            raise refused(task_id, f"{path} não segue a numeração das sessões registradas")
        entry = git(root, "ls-tree", commit, "--", path)
        if not entry:
            raise refused(task_id, f"{path} não está no commit aceito de {role}")
        if git(root, "ls-tree", head, "--", path) != entry:
            raise refused(task_id, f"{path} foi removido ou alterado depois do aceite")
        try:
            handoff = read_handoff(git(root, "show", f"{head}:{path}"), role, task_id, path)
        except (ConfigError, UnicodeDecodeError) as exc:
            raise refused(task_id, f"handoff aceito inválido: {str(exc).rstrip('.')}") from exc
        first = round_first(accepted)
        concluding = concludes(roles, role, handoff, first)
        corrections += requests_correction(roles, role, handoff, first)
        rejection = rejected.pop(path, None)
        if rejection:
            if not concluding:
                raise refused(task_id, f"integração recusada registrada para {path}, que não aprovou a tarefa")
            corrections += 1
        elif concluding and (stage is not stages[-1] or record["stage"] not in (VERIFICATION, DONE)):
            raise refused(task_id, "parecer aprovado fora da etapa de verificação ou conclusão")
        changed = changes(root, last, commit)
        if CONFIG in changed and _only_configurations(root, last, commit, recorded):
            del changed[CONFIG]
        outside = outside_role(task_id, role, changed, number, found)
        if outside:
            raise refused(task_id, f"a etapa aceita de {role} alterou arquivos fora do papel: {listed(outside)}")
        # The record alone accepts nothing. The approval that concludes needs no ref of its own, because it counts only
        # with the one of the final verification and is otherwise reviewed again.
        if not concluding and confirmed.pop(accepted_ref(task_id, path, refs), None) != commit:
            raise refused(task_id, f"o Runner não confirma o aceite de {role} em {commit[:12]}")
        accepted.append((stage, handoff))
        last, number = commit, found
        # The source branch may have entered after the plan, and the next stage starts from that update.
        if role == PLANNER and (updated := plan_update(root, task_id, path, refs)) and ancestor(root, commit, updated[0]):
            last = updated[0]
        if rejection:
            # The record alone rejects nothing, and the next stage starts from the update.
            update = rejection["commit"]
            if not (ref_at(root, integration_ref(task_id, path, refs), update) and ancestor(root, commit, update)):
                raise refused(task_id, f"o Runner não confirma a integração recusada em {update[:12]}")
            if not ancestor(root, update, head):
                raise refused(task_id, f"a atualização {update[:12]} não está na branch; run --resume sem --dry-run "
                                       "a aplica")
            last = update
    if rejected:
        raise refused(task_id, f"integração recusada sem a aprovação aceita: {', '.join(rejected)}")
    if pending and pending["base"] != last:
        raise refused(task_id, f"os intervalos das etapas não se encadeiam em {pending['role']}")
    if corrections > MAX_CORRECTIONS:
        raise refused(task_id, f"a revisão pediu correção mais de {MAX_CORRECTIONS} vezes, e as correções se esgotaram")
    # Nor can the record drop an acceptance, which would hide what the stage changed.
    if confirmed:
        raise refused(task_id, f"o Runner confirmou um aceite que o estado não traz: {', '.join(confirmed)}")
    if completed:
        following, fields = transition(completed["role"], accepted[-1][1], completed["handoff"], head,
                                       record["corrections_left"], roles, round_first(accepted[:-1]))
        document = {**document, "task": {**record, **fields, "stage": following, "roles": stages}}
    return Resumption(document, tuple(accepted), last)


def _only_configurations(root: Path, start: str, end: str, recorded: set[str]) -> bool:
    """Say whether every commit of the range that touched the configuration is a recorded configuration commit."""
    return set(git(root, "log", "--format=%H", f"{start}..{end}", "--", CONFIG).split()) <= recorded


def open_commits(root: Path, task_id: str, resumption: Resumption, refs: str | None = None) -> tuple[str, ...]:
    """Return the commits that no session got accepted, when the open role can start from them."""
    recorded = recorded_configurations(resumption.document)
    # A recorded configuration commit belongs to no role. configuration_commits proved it before.
    updates = update_commits(root, task_id, refs)
    lines = [line for line in git(root, "log", "--no-show-signature", "--reverse", "--format=%H %s",
                                  f"{resumption.last}..HEAD", *(f"^{source}" for source in updates.values())
                                  ).splitlines() if line.partition(" ")[0] not in recorded | updates.keys()]
    if not lines:
        return ()
    pending = resumption.pending
    if not pending:
        raise refused(task_id, f"há commits sem papel aberto desde {resumption.last[:12]}")
    commits = tuple(line.partition(" ")[0] for line in lines)
    untitled = [commit[:12] for commit, line in zip(commits, lines)
                if not re.search(rf"\b{task_id}\b", line.partition(" ")[2])]
    if untitled:
        raise refused(task_id, f"commits sem {task_id} no título: {', '.join(untitled)}")
    number = max((handoff_number(task_id, stage["role"], stage["handoff"]) for stage, _ in resumption.accepted), default=0)
    # A change that a later commit undoes is not in the total diff, so each commit is checked on its own.
    for commit in commits:
        # A merge counts what it brings to its first parent. The commits that it brings are in the list too.
        touched = git(root, "log", "-1", "--no-show-signature", "--diff-merges=first-parent", "--name-only",
                      "--no-renames", "--format=", "-z", commit)
        outside = outside_role(task_id, pending["role"], filter(None, touched.split("\0")), number,
                               resumption.document["task"]["sessions"])
        if outside:
            raise refused(task_id, f"os commits não aceitos de {pending['role']} alteram arquivos fora do papel em "
                                   f"{commit[:12]}: {listed(outside)}")
    return commits


# What runs again before the first session of a resumed delivery, as the preview shows it.
RED_EVIDENCE, GATE_EVIDENCE = "o RED do tester", "os gates da etapa task"


def repeated_evidence(role: str, resumption: Resumption) -> str | None:
    """Choose what runs again before the session. The approved commit of the record never waives it."""
    if role == DEVELOPER and resumption.rejected:
        return None  # The gates or the conflicts of the update are what the developer corrects.
    if resumption.commits and role in (TESTER, DEVELOPER):
        return None  # RED or the gates still judge what these commits deliver.
    if not resumption.commits and resumption.accepted and resumption.accepted[-1][0]["role"] == TESTER:
        return RED_EVIDENCE
    return GATE_EVIDENCE
