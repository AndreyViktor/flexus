"""The command that opens, ends or filters the panel of the machine.

It stays outside runner, which does not depend on the panel, and outside the panel, which does not know the versions.
"""
from __future__ import annotations

import argparse
import sys
import webbrowser

from runner import runtimes
from runner.install import data_folder, releases
from runner.machine import projects
from runner.machine.targets import locate_target


def panel_command(worktrees, args: argparse.Namespace) -> int:
    """Open, end or filter the panel of the machine. It takes no lock of a project and no slot."""
    if args.hide or args.show:
        root = (args.hide or args.show).resolve()
        (projects.hide if args.hide else projects.show)(worktrees.common, root)
        print(f"Projeto {'oculto no' if args.hide else 'de volta ao'} painel: {root}")
        return 0
    # import interno: status, limits e schedule carregam este módulo, e o painel dobraria o início deles
    from panel import single

    if args.stop:
        print("Painel encerrado." if single.stop(worktrees.common) else "Não há painel aberto.")
        return 0
    data = data_folder.data(worktrees.common)
    if args.project_dir:
        projects.remember(worktrees.common, locate_target(worktrees, args.project_dir).project)
    # The internal repository of a package installation is not a project of the person.
    elif not (data and worktrees.development == data / releases.SOURCE):
        projects.remember(worktrees.common, worktrees.development)
    revision = worktrees.active()
    found, reused = single.open_panel(worktrees.common, runtimes.install(worktrees, revision), revision, args.port,
                                      args.allow_actions, args.enable_chat)
    address = single.address(found)
    print(f"Painel em {address} · {'já estava aberto' if reused else 'aberto agora'}")
    print(f"Ações: {'ligadas' if found['actions'] else 'desligadas'} · "
          f"Assistente: {'ligado' if found['chat'] else 'desligado'}. Encerre com panel --stop.")
    # Scripts and tests read the address without opening a window.
    if sys.stdout.isatty():
        webbrowser.open(address)
    return 0
