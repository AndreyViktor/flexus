# Workflow de tarefas e Git

A tarefa e seu aceite vivem no backlog. O handoff guarda plano e estado essenciais. Evidências detalhadas ficam ligadas pelo backlog. Uma tarefa por sessão nova e commits locais com o ID no título preservam rastreabilidade. Antes de editar, examine Git, pré-requisitos e fontes relevantes, marque IN_PROGRESS e registre objetivo, aceite, arquivos, etapas, gates e possíveis bloqueios.

## Contrato da fase A

- O Runner usa `docs/TASKS.md`, `docs/PROGRESS.md`, `AGENTS.md`, `docs/WORKFLOW.md`, `docs/ENGINEERING-STANDARDS.md` e `docs/DECISIONS.md` no consumidor. Apenas o backlog é lido diretamente pelo código. Os demais caminhos são referências no prompt.
- As linhas reconhecidas começam por `| Txxx | ESTADO | dependências |`. Na seleção automática, o Runner escolhe a primeira TODO elegível pela ordem do arquivo. Na seleção explícita, valide IDs únicos, TODO e em ordem de dependência. Use `--max-tasks` para limitar o ciclo. O modo padrão roda uma tarefa, e a lista explícita usa seu próprio tamanho por padrão.
- IN_PROGRESS ou BLOCKED sem espera humana impede início, incluindo dry-run. Em modo de execução, o Runner verifica suporte a `codex exec --approve-for-me` e exige HEAD existente e Git limpo a cada passagem. O Codex recebe sessão nova, sandbox e aprovação por mecanismo normal. Ausência da flag ou recusa impede a execução aplicável.
- Sucesso exige retorno zero, estado DONE, novo commit cujo título contém o ID e árvore limpa. Essa fase pede ao agente a execução dos gates e o registro de evidências. Para bloqueio humano válido, marque BLOCKED e registre `[AGUARDA_HUMANO] ação concreta`, com commit. O Runner pula dependentes, pode continuar independentes e relata pendências do ciclo com código 2. Falha técnica interrompe.
- Se houver parte concluída separável, registre `[CONTINUA:Txxx]` na tarefa de origem e abra nova TODO dependente dela, com todos os critérios restantes e a ação após `[AGUARDA_HUMANO]`. Redirecione as dependências em aberto à continuação. A seleção automática ignora continuidades marcadas. A avaliação do mérito e das evidências continua humana ou semântica.

Consulte a [metodologia](../methodology/ENGINEERING-STANDARDS.md) para gates e o [prompt](../agents/legacy-codex.md) para a sessão legada.
