# ADR 0038 · Várias execuções por projeto

**Estado:** proposto em T079, pendente de revisão.

O repositório guardava um só estado de execução, em `.git/flexus-state`, e todo ciclo usava o checkout principal. A fase M exige tarefas do mesmo projeto ao mesmo tempo.

- **Entrada.** `run --worktree` com exatamente uma tarefa em `--tasks`. Sem a opção, nada muda.
- **Identidade.** `<tarefa>-<tentativa>`, como `T079-2`, com número único no repositório. O par tarefa e tentativa da telemetria e os nomes de `refs/flexus/attempts` continuam distintos sem mudar formatos. A execução do checkout principal se chama `principal`.
- **Estado.** `.git/flexus-executions/<id>/`, com `execution.json`, `flexus-state` e o lock. As refs do Runner ficam em `refs/flexus/executions/<id>/`. O estado do checkout principal continua onde estava.
- **Checkout.** Worktree irmão `<raiz>-<id>` e branch `flexus/<id>`, criados do HEAD da branch do checkout principal, que só é lido. No Flexus, o ciclo parte do worktree da versão instalada, nunca de `flexus-runtime`.
- **Exclusão.** A reserva usa `flock` no diretório `.git/flexus-state`, sem arquivo novo, e `Execution.begin` passa pela mesma exclusão. A ordem é lock da execução e depois o mutex, e a varredura, que já tem o mutex, só tenta o lock sem esperar.
- **Tarefa única.** Uma tarefa aberta ou na fila de outra execução, ou concluída numa branch ainda não integrada, é recusada. Uma execução cancelada a libera.
- **Remoção.** Só de execução encerrada, sem lock, com a ponta da branch na branch de origem e a árvore limpa, por `git worktree remove` sem `--force` e `update-ref -d` com o hash esperado. O diretório do estado fica.

## Alternativas e consequências

Um estado único com várias tarefas exigiria um só processo dono de todas e um schema novo. Clonar o repositório separaria as refs e obrigaria a buscar os commits de volta. Remover worktrees por idade apagaria trabalho.

A integração da branch passou a ser automática no [ADR 0039](0039-integracao-em-serie.md). Squash e rebase não são reconhecidos como integração. A [operação](../DOGFOODING.md#execuções-simultâneas-no-mesmo-projeto) e as [evidências](../evidence/T079.md) registram os limites.

**Atualização de T087.** A localização dos worktrees de tarefas mudou para a [pasta de dados do usuário](0042-pasta-de-dados-do-usuario.md).
