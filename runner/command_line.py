"""Command line of Flexus: the options of each command and of the private entries, without running anything."""
from __future__ import annotations

import argparse
from pathlib import Path

from runner.machine import limits
from runner.records.telemetry import PURPOSES, REASONS

# The value of limits --executions that removes the maximum.
NO_MAXIMUM = "none"


def maximum(text: str) -> int | str:
    return text if text == NO_MAXIMUM else int(text)


def interval(text: str) -> float:
    seconds = float(text)
    if not seconds >= 1:
        raise argparse.ArgumentTypeError("o intervalo mínimo é 1 segundo")
    return seconds


def add_execution_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--execution", metavar="ID",
                        help="execução do projeto, como T079-2 ou principal. Padrão: a única não encerrada")


def add_project_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project-dir", type=Path, metavar="CAMINHO",
                        help="raiz Git do consumidor. Padrão: o próprio Flexus")


def add_harness_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--harness", metavar="NOME",
                        help="harness de origem, codex ou claude-code, herdado por provider: default")


def add_panel_permissions(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--allow-actions", action="store_true", help="permite pausar e cancelar pelo painel")
    parser.add_argument("--enable-chat", action="store_true",
                        help="permite enviar mensagens ao Claude Code, que consomem cota ou custo")


def add_cycle_options(parser: argparse.ArgumentParser, purposes: tuple[str, ...]) -> None:
    add_project_option(parser)
    add_execution_option(parser)
    parser.add_argument("--worktree", action="store_true",
                        help="executa a única tarefa de --tasks num worktree e numa branch próprios, ao lado de outras "
                             "execuções do projeto")
    parser.add_argument("--parallel", type=int, metavar="N",
                        help="executa ao mesmo tempo até N tarefas sem dependência, separação nem arquivos em comum "
                             "nos planos, cada uma em worktree")
    parser.add_argument("--purpose", choices=purposes,
                        help="finalidade do ciclo, registrada no estado e nos eventos. Padrão: implementation")
    parser.add_argument("--context-builder", action=argparse.BooleanOptionalAction,
                        help="liga ou desliga o pacote de contexto com manifesto no prompt de cada papel, gravado no "
                             "estado do ciclo. Padrão: context_builder de flexus.yaml, ou ligado")
    parser.add_argument("--previous-attempts", action="store_true",
                        help="com --context-builder, autoriza o pacote a oferecer as tentativas anteriores da tarefa; "
                             "a tarefa fica marcada como não comparável")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true",
                        help="continua o ciclo interrompido, com a seleção, os limites e o harness dele. "
                             "--allow-overage e --logs precisam ser repetidos")
    parser.add_argument("--confirm-partial", action="store_true",
                        help="confirma a preservação de alterações posteriores à parada ou sem horário comprovado")
    parser.add_argument("--now", action="store_true",
                        help="com --resume, tenta antes do fim da espera registrada")
    parser.add_argument("--accept-config", action="store_true",
                        help="com --resume, aceita commits posteriores à parada que mudam só agents, do projeto ou "
                             "de workflows.<perfil>, em flexus.yaml e continua o papel pendente com a nova configuração")
    parser.add_argument("--tasks", nargs="+", metavar="TNNN")
    parser.add_argument("--max-tasks", type=int)
    add_harness_option(parser)
    parser.add_argument("--recoveries", type=int, metavar="N",
                        help="sessões extras autorizadas por tarefa para falhas corrigíveis, de 0 a 3. "
                             "Padrão: recoveries de flexus.yaml, ou 2")
    parser.add_argument("--auto-resume", type=int, metavar="N",
                        help="retomadas que tick pode fazer sozinho no ciclo, de 0 a 20. "
                             "Padrão: auto_resume de flexus.yaml, ou 5")
    parser.add_argument("--allow-overage", action="store_true",
                        help="autoriza novas sessões depois que o harness informar uso excedente pago. Padrão: parar")
    parser.add_argument("--logs", action="store_true",
                        help="grava mensagens dos agentes e saídas de gates em arquivo privado, com segredos mascarados")


def add_experiment_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--task", required=True, metavar="TNNN", help="tarefa do protocolo experiments/contexto.json")
    parser.add_argument("--condition", required=True, choices=("A", "B"),
                        help="A sem o Context Builder, B com ele. Nada mais muda")
    parser.add_argument("--authorize-cost", action="store_true",
                        help="autoriza as sessões do modelo. Sem ela, só mostra o plano")
    parser.add_argument("--accept-difference", action="store_true",
                        help="aceita configuração diferente da primeira execução e grava a diferença no registro")
    add_harness_option(parser)


def add_execution_commands(commands) -> None:
    """The commands about an execution already recorded. Commands is the group of subcommands of the parser."""
    query = commands.add_parser(
        "status", help="mostra o runtime e o andamento da execução registrada, mesmo durante um ciclo, sem gravar")
    add_project_option(query)
    add_execution_option(query)
    query.add_argument("--json", action="store_true", help="imprime o andamento no formato de status-0.5.0")
    query.add_argument("--follow", action="store_true",
                       help="reimprime o andamento quando ele muda e termina com 0 no fim do ciclo")
    query.add_argument("--interval", type=interval, default=5, metavar="SEGUNDOS",
                       help="intervalo entre as leituras de --follow. Padrão: 5, mínimo 1")
    pause = commands.add_parser("pause", help="pausa a execução antes da próxima sessão")
    add_project_option(pause)
    add_execution_option(pause)
    pause.add_argument("--now", action="store_true", help="encerra a sessão atual e preserva o trabalho parcial")
    cancel = commands.add_parser(
        "cancel", help="encerra a execução registrada e preserva commits, refs, backlog e alterações locais")
    add_project_option(cancel)
    add_execution_option(cancel)
    cancel.add_argument("--reason", required=True, choices=tuple(REASONS),
                        help="motivo do cancelamento. Somente quality conta como falha de qualidade")
    seen = commands.add_parser(
        "seen", help="marca como vistos os avisos de efeito sem volta de uma tarefa, que saem do painel e do relatório")
    add_project_option(seen)
    seen.add_argument("--task", required=True, metavar="TNNN", help="tarefa do aviso")


def add_version_commands(commands) -> None:
    first = commands.add_parser("init", help="valida e instala o primeiro runtime")
    first.add_argument("ref", nargs="?", default="HEAD")
    migration = commands.add_parser(
        "migrate", help="mostra o que sai de perto do desenvolvimento para a pasta de dados. Com --apply, move")
    migration.add_argument("--apply", action="store_true", help="move o que foi mostrado")
    for command in (first, migration):
        command.add_argument("--home", type=Path, metavar="CAMINHO", help="pasta de dados. Padrão: ~/.flexus")
    commands.add_parser("promote", help="valida e ativa o HEAD de desenvolvimento").add_argument("ref", nargs="?", default="HEAD")
    commands.add_parser("rollback", help="reativa um commit validado").add_argument("ref")
    removal = commands.add_parser(
        "remove", help="remove o worktree de uma versão instalada e sem uso. O commit continua validado")
    removal.add_argument("ref", metavar="COMMIT")
    removal.add_argument("--confirm-unknown", action="store_true",
                         help="remove uma versão anterior ao registro de uso, cujo uso não pode ser conferido")
    packaging = commands.add_parser(
        "release", help="empacota um commit promovido e cria a tag local da versão. Não publica")
    packaging.add_argument("ref", metavar="COMMIT")
    packaging.add_argument("--output", type=Path, required=True, metavar="PASTA", help="onde gravar o pacote")


def add_backlog_commands(commands) -> None:
    add_cycle_options(commands.add_parser("run", help="executa o backlog do Flexus ou do projeto indicado"), PURPOSES)
    scheduled = commands.add_parser(
        "tick", help="continua as execuções com espera vencida e retomada automática autorizada, do Flexus e dos "
                     "projetos registrados. Para agendadores")
    add_project_option(scheduled)
    add_execution_option(scheduled)
    planned = commands.add_parser(
        "schedule", help="imprime a definição de launchd ou cron que chama tick, ou verifica o ambiente dela. Não instala")
    planned.add_argument("action", choices=("launchd", "cron", "check"))
    add_project_option(planned)
    add_harness_option(planned)
    trial = commands.add_parser(
        "experiment", help="executa uma tarefa do protocolo do experimento num repositório descartável. "
                           "Sem --authorize-cost, só mostra o plano")
    add_experiment_options(trial)


def add_runbook_commands(commands) -> None:
    runbook = commands.add_parser(
        "runbook", help="monta e executa um roteiro de ciclos, promoções e esperas autorizado de uma vez")
    add_project_option(runbook)
    actions = runbook.add_subparsers(dest="action", required=True)
    for name, text in (("set", "grava o rascunho dos passos"), ("show", "mostra o rascunho e o roteiro autorizado"),
                       ("authorize", "autoriza a lista do rascunho e a executa"),
                       ("stop", "para depois do passo atual"), ("resume", "retoma do passo que parou"),
                       ("close", "encerra o roteiro sem cancelar o ciclo ativo")):
        action = actions.add_parser(name, help=text)
        # Also accepted before the action, where the launcher of the package puts it.
        action.add_argument("--project-dir", type=Path, metavar="CAMINHO", default=argparse.SUPPRESS,
                            help="raiz Git do consumidor. Padrão: o próprio Flexus")
        if name == "set":
            action.add_argument("--harness", metavar="NOME", required=True, help="harness dos ciclos do roteiro")
            action.add_argument("steps", nargs="+", metavar="PASSO", help="cycle:T001,T002, promote ou wait")


def add_machine_commands(commands) -> None:
    board = commands.add_parser(
        "panel", help="abre o painel local desta máquina em segundo plano, ou reaproveita o que já está aberto")
    add_project_option(board)
    board.add_argument("--port", type=int, help="porta do painel ao iniciá-lo. Padrão: 8790")
    add_panel_permissions(board)
    only = board.add_mutually_exclusive_group()
    only.add_argument("--stop", action="store_true", help="encerra o painel e as sessões que ele abriu")
    only.add_argument("--hide", type=Path, metavar="CAMINHO", help="oculta um projeto do painel")
    only.add_argument("--show", type=Path, metavar="CAMINHO", help="volta a mostrar um projeto oculto")
    machine = commands.add_parser(
        "limits", help="mostra ou altera os limites da máquina, comuns a todos os projetos e versões")
    machine.add_argument("--executions", type=maximum, metavar=f"N|{NO_MAXIMUM}",
                         help=f"máximo de execuções simultâneas, ou {NO_MAXIMUM} para retirá-lo. Padrão: sem máximo")
    machine.add_argument("--gates", type=int, metavar="N", help="rodadas de gates simultâneas. Padrão: 1")
    machine.add_argument("--excess", choices=(limits.WAIT, limits.REFUSE),
                         help="o que a execução além do máximo faz. Padrão: wait")


def command_parser(description: str, source: Path) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    number = source / "VERSION"
    parser.add_argument("--version", action="version",
                        version=f"flexus {number.read_text().strip() if number.is_file() else 'sem número'}")
    commands = parser.add_subparsers(dest="command", required=True)
    # The help lists the commands in this order.
    add_execution_commands(commands)
    add_version_commands(commands)
    add_backlog_commands(commands)
    add_runbook_commands(commands)
    add_machine_commands(commands)
    return parser


def add_cycle_entry(parser: argparse.ArgumentParser) -> None:
    """The child process launched with the lease of the controller."""
    parser.add_argument("lease", type=int)
    parser.add_argument("--scheduled", action="store_true")
    add_cycle_options(parser, PURPOSES)


def add_experiment_entry(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("lease", type=int)
    add_experiment_options(parser)


def add_panel_entry(parser: argparse.ArgumentParser) -> None:
    """The panel in the background, which runs from the worktree of its version."""
    parser.add_argument("port", type=int)
    add_panel_permissions(parser)


# Private entries, absent from the help. All of them start with the revision. _adopt is of the launcher of the package.
PRIVATE = {"_cycle": add_cycle_entry, "_experiment": add_experiment_entry, "_adopt": None, "_panel": add_panel_entry,
           "_runbook": add_project_option}


def parse(arguments: list[str], description: str, source: Path) -> argparse.Namespace:
    """Source is the checkout of the script, which has the number of the version.

    A public command keeps in `arguments` what came after its name, which the controller repeats to the worker.
    """
    if not arguments or arguments[0] not in PRIVATE:
        args = command_parser(description, source).parse_args(arguments)
        args.arguments = arguments[1:]
        return args
    worker = argparse.ArgumentParser()
    worker.add_argument("revision")
    if add := PRIVATE[arguments[0]]:
        add(worker)
    return worker.parse_args(arguments[1:], argparse.Namespace(command=arguments[0]))
