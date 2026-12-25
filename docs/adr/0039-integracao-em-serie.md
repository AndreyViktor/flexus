# ADR 0039 · Integração em série

**Estado:** proposto em T080, pendente de revisão.

As execuções em worktree ([ADR 0038](0038-varias-execucoes-por-projeto.md)) deixavam cada tarefa na própria branch, e uma pessoa integrava à mão. Duas entregas aprovadas em separado podem não funcionar juntas, e `docs/TASKS.md` e `docs/PROGRESS.md` conflitam em quase toda integração.

- **Quando.** A tarefa de uma execução em worktree que termina `DONE`, com ou sem aceite pendente, entra na branch de origem antes de o ciclo concluir. `BLOCKED` fica na branch. Sem `--worktree`, nada muda.
- **Vez.** `flock` no diretório `.git/flexus-executions`, da leitura da origem até o avanço ou a recusa, com os gates dentro. É solta antes de uma correção.
- **Atualização.** Commit de merge na branch da execução, com o commit aprovado como primeiro pai e a ponta da origem como segundo, `chore(Txxx): atualizar a branch com <origem>`, assinado quando `commit.gpgSign` pedir. A árvore vem de `git merge-tree --write-tree`, sem tocar no worktree, o que exige Git 2.38. Sem commit novo na origem, não há merge.
- **Documentos.** `TASKS.md`, `FINDINGS.md` e `PROGRESS.md` são recalculados por linha de tarefa ou achado e por seção. A linha nova da origem vem antes da linha nova da execução. A mesma linha alterada dos dois lados é decisão de uma pessoa, e o ciclo para. Outro texto irreconciliável segue o resultado do Git.
- **Ordem dos locks.** Uma execução em worktree já tem a vaga da máquina quando espera a vez e o lock do checkout principal. Por isso o controlador desse checkout não segura o lock enquanto espera vaga: toma o lock, tenta a vaga sem esperar, solta o lock se a máquina estiver cheia e o retoma depois de obter a vaga. Outro lock, no próprio diretório do Git, fica durante o ciclo inteiro e recusa um segundo ciclo do checkout. Sem isso, os dois lados esperam para sempre.
- **Gates.** Os da etapa task passam sobre o commit que vai entrar. Um merge só reaproveita `PASS` dele mesmo.
- **Avanço.** Só em fast-forward, sob o lock do checkout principal: `git merge --ff-only --no-autostash` onde a origem estiver em checkout, senão `git fetch` local. Se a origem andou, a atualização e os gates se repetem.
- **Recusa.** Conflito ou gate reprovado devolve a tarefa ao developer e gasta uma correção do limite. O conflito fica com os marcadores só na branch da execução, e a entrega é recusada enquanto restar um. A revisão seguinte recebe a origem. Sem correção, o ciclo para sem mover a principal. A mudança da tarefa passa a ser medida contra a origem integrada.
- **Provas.** Cada atualização tem uma ref em `refs/flexus/executions/<id>/integration/Txxx/`, gravada antes do estado, que guarda em `task.integrations` as recusas: revisão, origem, commit e caminhos em conflito. A retomada confere o registro com as refs.
- **Retomada.** Tarefa verificada com `completed` no commit aprovado está com a integração pendente e é integrada sem sessão nova. HEAD já contido na origem só conclui. A configuração da retomada vem do primeiro pai da primeira atualização, ou de um commit posterior que só troque agentes.

## Alternativas e consequências

Rebase ou squash mudariam os commits citados em handoffs e refs, e o encerramento do worktree não os reconheceria. Um driver de merge do Git valeria para qualquer operação da pessoa e dependeria de configuração local. Segurar a vez durante a correção prenderia as demais tarefas por sessões inteiras. Uma etapa nova no estado mudaria o formato de `status`.

Os gates da integração são os do catálogo fixado no início do ciclo. Conflito que os gates não cobrem, como dois ADRs com o mesmo número, passa. A [operação](../DOGFOODING.md#execuções-simultâneas-no-mesmo-projeto) e as [evidências](../evidence/T080.md) registram os limites.
