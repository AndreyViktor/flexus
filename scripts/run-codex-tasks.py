#!/usr/bin/env python3
"""Execute até N tarefas com uma nova sessão de Codex por tarefa.

Run inside the project root, or pass --project-dir. Requires Git + Codex CLI.
No secrets, internet calls or Git mutation are performed by this runner itself.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
import sys

TASK_ROW = re.compile(r"^\|\s*(T\d{3})\s*\|\s*(TODO|IN_PROGRESS|BLOCKED|DONE|DEFERRED)\s*\|\s*([^|]*)\|([^\n]*)", re.M)
TASK_ID = re.compile(r"T\d{3}")
HUMAN_WAIT = re.compile(r"\[AGUARDA_HUMANO\]\s+[^|\s]")
SPLIT = re.compile(r"\[CONTINUA:(T\d{3})\]")


@dataclass(frozen=True)
class Task:
    id: str
    state: str
    dependencies: tuple[str, ...]
    human_wait: bool = False
    continuation: str | None = None


def parse_tasks(markdown: str) -> list[Task]:
    return [Task(match.group(1), match.group(2), tuple(TASK_ID.findall(match.group(3))),
                 bool(HUMAN_WAIT.search(match.group(4))),
                 split.group(1) if (split := SPLIT.search(match.group(4))) else None)
            for match in TASK_ROW.finditer(markdown)]


def eligible_task(tasks: list[Task]) -> Task | None:
    status = {item.id: item.state for item in tasks}
    for task in tasks:
        if task.state == "TODO" and not task.human_wait and all(status.get(dep) == "DONE" for dep in task.dependencies):
            return task
    return None


def validate_selection(tasks: list[Task], selected: list[str]) -> None:
    if not selected:
        raise RuntimeError("A lista de tarefas não pode estar vazia.")
    if len(selected) > 35:
        raise RuntimeError("A lista aceita no máximo 35 tarefas.")
    if len(set(selected)) != len(selected):
        raise RuntimeError("A lista contém tarefas duplicadas.")
    by_id = {task.id: task for task in tasks}
    if len(by_id) != len(tasks):
        raise RuntimeError("O backlog contém IDs duplicados.")
    completed = {task.id for task in tasks if task.state == "DONE"}
    for task_id in selected:
        if not TASK_ID.fullmatch(task_id) or task_id not in by_id:
            raise RuntimeError(f"Tarefa desconhecida ou inválida: {task_id}.")
        task = by_id[task_id]
        if task.state != "TODO":
            raise RuntimeError(f"{task_id} está {task.state}; a lista aceita apenas tarefas TODO.")
        missing = [dep for dep in task.dependencies if dep not in completed]
        if missing:
            raise RuntimeError(f"{task_id} possui dependências pendentes ou fora de ordem: {', '.join(missing)}.")
        # Simulate only the ordering; real execution rechecks DONE at each step.
        completed.add(task_id)


def check_pending_tasks(tasks: list[Task]) -> None:
    pending = [task.id for task in tasks if task.state == "IN_PROGRESS" or
               (task.state == "BLOCKED" and not task.human_wait)]
    if pending:
        raise RuntimeError(
            f"Há tarefas IN_PROGRESS/BLOCKED sem espera humana ({', '.join(pending)}): "
            "revisar e resolver antes de iniciar outra."
        )


def check_codex_approval_support() -> None:
    result = subprocess.run(["codex", "exec", "--help"], text=True,
                            capture_output=True, check=False)
    if result.returncode or "--approve-for-me" not in result.stdout:
        raise RuntimeError(
            "O runner requer Codex CLI com suporte a --approve-for-me. "
            "Confira codex exec --help e docs/WORKFLOW.md antes de executar. "
            "Nenhuma tarefa foi iniciada; não há fallback sem sandbox."
        )


def git(root: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=root, text=True,
                          capture_output=True, check=False)
    if proc.returncode:
        raise RuntimeError(f"git {' '.join(args)} falhou: {proc.stderr.strip()}")
    return proc.stdout.strip()


def check_clean_git(root: Path) -> None:
    if not (root / ".git").exists():
        raise RuntimeError("Inicialize Git e crie o commit base (veja docs/WORKFLOW.md).")
    if git(root, "status", "--porcelain"):
        raise RuntimeError("Há alterações não commitadas: confira git status antes de executar novas tarefas.")
    git(root, "rev-parse", "HEAD")


def make_prompt(task: Task) -> str:
    return f"""Você está em uma NOVA sessão independente do Codex.
    Trabalhe EXCLUSIVAMENTE na tarefa {task.id}. Não inicie outra tarefa nesta sessão.
    Siga AGENTS.md; consulte somente as regras relevantes de docs/WORKFLOW.md,
    docs/ENGINEERING-STANDARDS.md e docs/DECISIONS.md. Leia o handoff curto em
    docs/PROGRESS.md e a linha/critério de aceite da tarefa {task.id} em docs/TASKS.md.
    Confira git status/log e apenas arquivos técnicos relacionados. Respeite dependências.
    PLANEJAMENTO OBRIGATÓRIO para toda tarefa, inclusive tarefas pequenas:
    antes de alterar código ou testes, elabore um plano específico para {task.id}.
    O plano deve listar objetivo/critério de aceite, etapas de implementação,
    arquivos ou módulos envolvidos, testes/gates e possíveis bloqueios.
    Marque {task.id} IN_PROGRESS e registre esse plano em docs/PROGRESS.md
    ANTES de iniciar a implementação, em resumo conciso suficiente para o handoff.
    Mantenha o plano atualizado se o escopo mudar.
    Não espere aprovação do plano para trabalho já autorizado; respeite as
    autorizações humanas exigidas para captura, credenciais, custos e permissões.
    Somente depois de registrar o plano, implemente e execute os testes/gates aplicáveis.
    NÃO marque DONE sem evidências reais. Registre estado e aceite em docs/TASKS.md;
    mantenha em docs/PROGRESS.md somente resultados/limites essenciais e próximo passo.
    Ponha evidências detalhadas em arquivos especializados e ligue-os pela tarefa.
    Se o aceite depender de intervenção humana, primeiro faça todo o trabalho independente
    autorizado. Se houver entrega autônoma comprovada e separável, divida a tarefa:
    marque DONE apenas a parte entregue, crie uma nova TODO para TODOS os critérios
    restantes, inclua [CONTINUA:Txxx] na linha original usando o novo ID e registre
    [AGUARDA_HUMANO] seguido da ação na continuação, e redirecione
    TODAS as dependências que exigem o resultado completo à nova tarefa. Registre plano,
    limitações, evidências e atualize roadmap e handoff. Não afirme conclusão total.
    Se não houver parte concluída separável, registre BLOCKED com [AGUARDA_HUMANO] e
    o próximo passo concreto na linha do backlog. Em ambos os casos faça commit local
    com o ID original e deixe a árvore limpa. Nunca use esse marcador para erros,
    testes falhos, recusa de aprovação, problemas Git ou falhas de segurança.
    Se os critérios passarem, marque {task.id} DONE em docs/TASKS.md; faça commit local
    contendo as mudanças de código, testes e documentos, com {task.id} no título.
    Esta execução usa workspace-write com --approve-for-me. O diretório .git
    permanece protegido; para git add/commit autorizados, solicite a escalada
    pelo mecanismo de aprovação do Codex quando necessário. A revisão automática
    decide a autorização; não altere permissões, locks ou regras para contorná-la.
    Se a aprovação for negada ou indisponível, registre o motivo e BLOCKED, e pare.
    Nunca faça push, deploy, instalação privilegiada, bypass de sandbox nem habilite
    gastos/chaves sem autorização. Para outros bloqueios, registre BLOCKED e encerre.
    Depois do commit local de {task.id}, ENCERRE: NÃO comece a próxima tarefa.
    """


def validate_split(before: list[Task], after: list[Task], task_id: str) -> None:
    old = {task.id: task for task in before}
    new = {task.id: task for task in after}
    task = new[task_id]
    if not task.continuation:
        return
    follow = new.get(task.continuation)
    if (task.continuation in old or follow is None or follow.state != "TODO" or not follow.human_wait or
            task_id not in follow.dependencies):
        raise RuntimeError(f"{task_id}: continuação inválida ou não é TODO dependente da tarefa original.")
    # Conservative: all existing unfinished dependents must await the remaining scope.
    for prior in before:
        if prior.state in {"TODO", "BLOCKED", "DEFERRED"} and task_id in prior.dependencies:
            current = new.get(prior.id)
            if current is None or follow.id not in current.dependencies:
                raise RuntimeError(f"{prior.id}: dependência da continuação {follow.id} não registrada.")


def run(root: Path, maximum: int, dry_run: bool, selected: list[str] | None = None) -> int:
    task_file = root / "docs/TASKS.md"
    if not task_file.is_file():
        raise RuntimeError(f"docs/TASKS.md não encontrado em {root}")
    if selected is not None and not selected:
        raise RuntimeError("A lista de tarefas não pode estar vazia.")
    if dry_run:
        tasks = parse_tasks(task_file.read_text(encoding="utf-8"))
        check_pending_tasks(tasks)
        if selected is not None:
            validate_selection(tasks, selected)
            print(f"Sequência selecionada: {', '.join(selected[:maximum])}")
            return 0
        task = eligible_task(tasks)
        print(f"Próxima tarefa elegível: {task.id}" if task else "Nenhuma tarefa elegível.")
        return 0

    if not shutil.which("codex"):
        raise RuntimeError("Codex CLI não encontrado no PATH; instale e autentique primeiro.")
    if not shutil.which("git"):
        raise RuntimeError("Git não encontrado no PATH.")
    check_codex_approval_support()
    initial = parse_tasks(task_file.read_text(encoding="utf-8"))
    check_pending_tasks(initial)
    existing_wait = [task.id for task in initial if task.state == "BLOCKED" and task.human_wait]
    if existing_wait:
        print(f"Aguardando intervenção humana: {', '.join(existing_wait)}.", flush=True)
    if selected is not None:
        validate_selection(initial, selected)
    waiting: list[str] = []
    skipped: list[str] = []
    index = 0
    cursor = 0
    while index < maximum:
        check_clean_git(root)
        tasks = parse_tasks(task_file.read_text(encoding="utf-8"))
        check_pending_tasks(tasks)
        if selected is not None:
            if cursor >= len(selected):
                break
            task_id = selected[cursor]
            cursor += 1
            by_id = {item.id: item for item in tasks}
            task = by_id.get(task_id)
            if task is None or task.state != "TODO":
                raise RuntimeError(f"{task_id}: estado alterado inesperadamente durante o ciclo.")
            missing = [dep for dep in task.dependencies if dep not in by_id or by_id[dep].state != "DONE"]
            if missing:
                skipped.append(f"{task.id} (depende de {', '.join(missing)})")
                print(f"{task.id}: aguardando dependências {', '.join(missing)}.", flush=True)
                continue
        else:
            task = eligible_task(tasks)
        if task is None:
            break
        index += 1
        print(f"\n[{index}/{maximum}] Nova sessão Codex para {task.id}", flush=True)
        before = git(root, "rev-parse", "HEAD")
        # --approve-for-me selects workspace-write itself; CLI rejects --sandbox alongside it.
        result = subprocess.run(["codex", "exec", "--approve-for-me", "-"],
                                input=make_prompt(task), cwd=root, text=True, check=False)
        if result.returncode:
            raise RuntimeError(f"Codex terminou com erro ({result.returncode}) em {task.id}; confira estado Git.")
        updated_tasks = parse_tasks(task_file.read_text(encoding="utf-8"))
        check_pending_tasks(updated_tasks)
        updated = {t.id: t.state for t in updated_tasks}
        if updated.get(task.id) not in {"DONE", "BLOCKED"}:
            raise RuntimeError(f"{task.id} terminou como {updated.get(task.id)!r}; corrigir ou tratar bloqueio. Parado.")
        after = git(root, "rev-parse", "HEAD")
        if before == after:
            raise RuntimeError(f"{task.id} marcada DONE sem commit. Parado.")
        messages = git(root, "log", "--format=%s", f"{before}..{after}").splitlines()
        if not any(task.id in message for message in messages):
            raise RuntimeError(f"{task.id} não aparece no título de commit. Parado.")
        check_clean_git(root)
        if updated[task.id] == "DONE":
            validate_split(tasks, updated_tasks, task.id)
            current = next(item for item in updated_tasks if item.id == task.id)
            if current.continuation:
                waiting.append(f"{task.id} → {current.continuation}")
            print(f"{task.id}: DONE, commit local {after[:8]} verificado. Contexto encerrado.", flush=True)
        else:
            waiting.append(task.id)
            print(f"{task.id}: aguardando intervenção humana; commit {after[:8]} verificado.", flush=True)
    if waiting or skipped:
        print(f"Pendências: aguardam ação humana: {', '.join(waiting) or 'nenhuma'}; "
              f"dependências: {', '.join(skipped) or 'nenhuma'}.")
        return 2
    print("Ciclo concluído. Revise os commits antes de continuar.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--max-tasks", type=int, default=None)
    parser.add_argument("--tasks", nargs="+", metavar="TNNN", help="IDs TODO em ordem, por exemplo --tasks T040 T041")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    maximum = args.max_tasks if args.max_tasks is not None else (len(args.tasks) if args.tasks else 1)
    if not 1 <= maximum <= 35:
        parser.error("--max-tasks deve estar entre 1 e 35")
    try:
        return run(args.project_dir.resolve(), maximum, args.dry_run, args.tasks)
    except RuntimeError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
