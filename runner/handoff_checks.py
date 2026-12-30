"""Rules that judge the handoff of a session. Each one receives the facts and never reads the state of the delivery.

The text of a refusal identifies a failure that repeats, so it is part of the contract.
"""
from __future__ import annotations

from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Iterable, Sequence

from flexus_config import workflows as profiles
from providers.contract import Metrics
from runner import findings as backlogged, refusals
from runner.gates import versionable
from runner.handoffs import PLAN_WITH_FILES
from runner.outcomes import DeliveryError, PermissionDenied, RecoverableError, ScopeViolation
from runner.prompt import listed
from runner.reading import git, marked_conflicts
from runner.resumption import CONFIG, concludes, project_config
from runner.roles import FINDINGS, SECOND_REVIEWER, changes, handoff_number

SEVERITY_ORDER = ("note", "low", "medium", "high")


def second_approved(role: str, review: dict) -> bool:
    return role == SECOND_REVIEWER and review.get("verdict") == "approved"


def approval_state(roles: Sequence[str], role: str, review: dict, first: dict | None) -> str:
    """Only the approval that concludes the round marks DONE. The second review marks DONE on every approval,
    because its prompt never depends on the first verdict."""
    if second_approved(role, review):
        return "DONE"
    return "DONE" if concludes(roles, role, review, first) else "IN_PROGRESS"


def check_state(task_id: str, role: str, state: str | None, expected: str) -> None:
    if state != expected:
        raise DeliveryError(f"{task_id}: {role} deixou o estado {state!r}; esperado {expected}. Parado.")


def check_denials(task_id: str, role: str, metrics: Metrics, failure: str | None = None) -> None:
    """A session that failed never resolves a refusal."""
    reason = refusals.unresolved(metrics)
    if metrics.denials and (reason or failure):
        raise PermissionDenied(f"{task_id}: {role} teve {metrics.denials} permissão(ões) recusada(s). "
                               f"Revise a recusa antes de continuar. Parado. {reason or failure}")


def check_minimum_profile(root: Path, task_id: str, base: str, measured: str, profile: str) -> None:
    """Stop before the review when a changed path needs a profile above the task's, by the rules of the base."""
    config = project_config(root, base)
    if config is None:
        raise ScopeViolation(f"{task_id}: {CONFIG} do commit inicial é inválido; o perfil mínimo por caminho "
                             "não pode ser conferido. Parado.")
    rules = config.get("minimum_profiles", ())
    if not rules:
        return
    level = profiles.level(profile)
    changed = changes(root, measured, git(root, "rev-parse", "HEAD"))
    above = sorted({rule["profile"] for rule in rules for path in changed
                    if profiles.level(rule["profile"]) > level and fnmatchcase(path, rule["path"])},
                   key=profiles.level)
    if above:
        raise ScopeViolation(f"{task_id}: a mudança exige o perfil {above[-1]} por minimum_profiles de "
                             f"{CONFIG}, acima de {profile}. Parado antes da revisão.")


def check_plan(root: Path, plan: dict, own: str, profile: str) -> None:
    """A planned file exists in the commit of the session, unless the plan marks it as new."""
    recommended = plan.get("profile_recommendation")
    if recommended and profiles.level(recommended["profile"]) <= profiles.level(profile):
        raise RecoverableError(f"{own}: profile_recommendation precisa ser maior que o perfil "
                               f"{profile} da tarefa.")
    if plan["version"] not in PLAN_WITH_FILES:
        return
    missing = [item["path"] for item in plan["files"]
               if not item.get("new") and not versionable(root, item["path"])]
    if missing:
        raise RecoverableError(f"{own}: arquivo do plano não encontrado, marque new se for novo: "
                               f"{', '.join(missing)}.")


def check_tests(tested: dict, own: str, criteria: Iterable[str]) -> None:
    """The tests cover criteria of the accepted plan."""
    unknown = sorted({criterion for item in tested.get("tests", ()) for criterion in item["criteria"]}
                     - set(criteria))
    if unknown:
        raise RecoverableError(f"{own}: critério fora do plano em tests: {', '.join(unknown)}.")


def check_declaration(role: str, handoff: dict, own: str, start: str, altered: set[str], justified: set[str]) -> None:
    """Git says which tests changed. The handoff only justifies them."""
    declared = {item["path"] for item in handoff.get("test_changes", ())}
    missing, surplus = altered - declared, declared - altered - justified
    if missing or surplus:
        # HEAD stays out of the reason, because it would hide a repeated failure.
        raise RecoverableError(f"{own}: test_changes de {role} difere dos testes existentes alterados desde "
                               f"{start}. Testes sem justificativa: {listed(missing)}. "
                               f"Declarações excedentes: {listed(surplus)}.")
    repeated = (declared & justified) - altered
    if repeated:
        print(f"Aviso: {own} declara de novo testes já justificados em etapa aceita e não alterados nesta: "
              f"{listed(repeated)}", flush=True)


def check_development(root: Path, developed: dict, own: str, findings: list[str], conflicts: Iterable[str]) -> None:
    """What the developer answers and leaves in the tree, before any gate runs."""
    answered = [item["finding"] for item in developed.get("resolutions", ())]
    if sorted(answered) != sorted(findings):
        raise RecoverableError(f"{own}: responda exatamente aos achados da revisão "
                               f"({', '.join(findings) or 'nenhum'}).")
    marked = marked_conflicts(root, conflicts)
    if marked:
        raise RecoverableError(f"{own}: restam marcadores de conflito em {', '.join(marked)}.")
    missing = [path for path in developed["evidence"] if not versionable(root, path)]
    if missing:
        raise RecoverableError(f"{own}: evidência não encontrada: {', '.join(missing)}.")


def check_findings(root: Path, task_id: str, role: str, review: dict, own: str, start: str,
                   stages: Sequence[dict]) -> None:
    """The lines of docs/FINDINGS.md that the review committed since the initial commit of the role."""
    def read(commit: str) -> str | None:
        if not git(root, "ls-tree", "--name-only", commit, "--", FINDINGS):
            return None
        try:
            return git(root, "show", f"{commit}:{FINDINGS}")
        except UnicodeDecodeError:
            raise DeliveryError(f"{own}: {FINDINGS} precisa estar em UTF-8.") from None

    written = sum((backlogged.added(read(stage["base"]), read(stage["commit"]))
                   for stage in stages if stage["role"] == role), Counter())
    new = backlogged.expected(review, task_id, handoff_number(task_id, role, own))
    backlogged.check(read(start), read("HEAD"), review, new, written, own)


def check_review(review: dict, own: str, exempt: bool, altered: set[str], previous: dict[str, str | None],
                 criteria: list[str] | None) -> None:
    if {item["path"] for item in review.get("test_changes", ())} != altered:
        raise DeliveryError(f"{own}: test_changes precisa avaliar exatamente os testes existentes alterados "
                            f"({listed(altered)}).")
    if ("exception" in review) != exempt:
        raise DeliveryError(f"{own}: avalie a exceção ao RED em exception somente quando ela existir.")
    _check_criteria(review, own, criteria)
    answered = {item["finding"]: item["status"] for item in review.get("previous_findings", ())}
    if sorted(answered) != sorted(previous):
        raise DeliveryError(f"{own}: previous_findings precisa avaliar exatamente os achados da revisão anterior "
                            f"({', '.join(previous) or 'nenhum'}).")
    current = {item["id"] for item in review.get("findings", ())}
    persisting = {finding for finding, status in answered.items() if status == "persists"}
    if persisting - current or (set(answered) - persisting) & current:
        raise DeliveryError(f"{own}: repita em findings somente os achados anteriores marcados persists "
                            f"({listed(persisting)}).")
    _check_severity(review, own, previous)


def _check_severity(review: dict, own: str, previous: dict[str, str | None]) -> None:
    """A persisting finding keeps or raises its severity, so none leaves the correction by being lowered."""
    lowered = [item["id"] for item in review.get("findings", ())
               if previous.get(item["id"]) and SEVERITY_ORDER.index(item["severity"])
               < SEVERITY_ORDER.index(previous[item["id"]])]
    if lowered:
        raise DeliveryError(f"{own}: achados que persistem não podem ter a severidade reduzida: "
                            f"{', '.join(lowered)}. Marque resolved e abra outro achado para o que resta.")


def _check_criteria(review: dict, own: str, criteria: list[str] | None) -> None:
    """The review judges each criterion of the plan once, and a finding names one of them or none."""
    judged = [item["criterion"] for item in review["criteria"]]
    expected = criteria if criteria is not None else [f"C{number}" for number in range(1, len(judged) + 1)]
    if sorted(judged) != sorted(expected):
        raise DeliveryError(f"{own}: criteria precisa avaliar exatamente os critérios do plano "
                            f"({', '.join(expected)}).")
    unknown = [item["id"] for item in review.get("findings", ()) if item["criterion"] not in (None, *expected)]
    if unknown:
        raise DeliveryError(f"{own}: achados com critério fora do plano: {', '.join(unknown)}.")
