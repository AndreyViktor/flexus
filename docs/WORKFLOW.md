# Workflow de tarefas e Git

A tarefa e seu aceite vivem no backlog. O handoff guarda plano e estado essenciais. Evidências detalhadas ficam ligadas pelo backlog. Uma tarefa por sessão nova e commits locais com o ID no título preservam rastreabilidade. Antes de editar, examine Git, pré-requisitos e fontes relevantes, marque IN_PROGRESS e registre objetivo, aceite, arquivos, etapas, gates e possíveis bloqueios.

## Contrato da fase A

- O Runner usa `docs/TASKS.md`, `docs/PROGRESS.md`, `AGENTS.md`, `docs/WORKFLOW.md`, `docs/ENGINEERING-STANDARDS.md` e `docs/DECISIONS.md` no consumidor. Apenas o backlog é lido diretamente pelo código. Os demais caminhos são referências no prompt.
- As linhas reconhecidas começam por `| Txxx | ESTADO | dependências |`. Na seleção automática, o Runner escolhe a primeira TODO elegível pela ordem do arquivo. Na seleção explícita, valide IDs únicos, TODO e em ordem de dependência. Use `--max-tasks` para limitar o ciclo. O modo padrão roda uma tarefa, e a lista explícita usa seu próprio tamanho por padrão.
- IN_PROGRESS ou BLOCKED sem espera humana impede início, incluindo dry-run. Em modo de execução, o Runner verifica suporte a `codex exec --approve-for-me` e exige HEAD existente e Git limpo a cada passagem. O Codex recebe sessão nova, sandbox e aprovação por mecanismo normal. Ausência da flag ou recusa impede a execução aplicável.
- Sucesso exige retorno zero, estado DONE, novo commit cujo título contém o ID e árvore limpa. Essa fase pede ao agente a execução dos gates e o registro de evidências. Para bloqueio humano válido, marque BLOCKED e registre `[AGUARDA_HUMANO] ação concreta`, com commit. O Runner pula dependentes, pode continuar independentes e relata pendências do ciclo com código 2. Falha técnica interrompe.
- Se houver parte concluída separável, registre `[CONTINUA:Txxx]` na tarefa de origem e abra nova TODO dependente dela, com todos os critérios restantes e a ação após `[AGUARDA_HUMANO]`. Redirecione as dependências em aberto à continuação. A seleção automática ignora continuidades marcadas. A avaliação do mérito e das evidências continua humana ou semântica.

A [metodologia](../methodology/ENGINEERING-STANDARDS.md) contém práticas comuns. O texto da sessão legada fica em [`make_prompt`](../scripts/run-codex-tasks.py).

## Dogfooding com Git Worktrees

Execute os comandos da raiz de desenvolvimento. O exemplo usa o checkout principal `flexus`, Python 3.9 ou posterior, Git com suporte a `git worktree list --porcelain -z` e um ambiente virtual com [as dependências de configuração](CONFIGURATION.md). Para executar tarefas, configure também o Codex CLI com a aprovação descrita acima.

```sh
python scripts/flexus-worktree.py init HEAD
python ../flexus-runtime/scripts/flexus-worktree.py status
python ../flexus-runtime/scripts/flexus-worktree.py run --dry-run
python ../flexus-runtime/scripts/flexus-worktree.py run --tasks T003
```

`init` valida um commit ou tag que aponta para o HEAD limpo de desenvolvimento e cria o worktree irmão `flexus-runtime`. A tag histórica `v0.1.0` antecede a CLI de worktrees. Nas operações seguintes, use a CLI do runtime. `run` aceita `--tasks`, `--max-tasks` e `--dry-run` com a seleção e os códigos de saída do Runner legado. O alvo é sempre o checkout principal.

Ao revisar um candidato, conclua e faça commit no desenvolvimento. Use `status` para obter os commits validados.

```sh
python ../flexus-runtime/scripts/flexus-worktree.py promote HEAD
python ../flexus-runtime/scripts/flexus-worktree.py rollback <commit-validado>
```

Substitua `<commit-validado>` por um hash ou tag de `status`. A troca testa o candidato com os gates ativos e com as definições novas ou alteradas. Rollback troca apenas o runtime. Os comandos concorrem pelo mesmo lock e falham imediatamente se houver ciclo ativo. Em dogfooding, reserve o worktree de execução para a CLI e faça edições e commits no desenvolvimento. A CLI detecta alterações manuais no runtime e interrompe. O lock coordena processos da CLI sob o mesmo usuário.

Um gate com falha interrompe o ciclo e preserva o commit e o estado registrados pelo executor. Corrija a falha no desenvolvimento antes do próximo ciclo. O gate fixado será reavaliado antes que outra sessão comece.
