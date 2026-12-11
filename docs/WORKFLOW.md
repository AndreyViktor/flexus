# Workflow de tarefas e Git

## Condução da tarefa

1. Abra uma sessão por tarefa. Confira Git, dependências e critérios de aceite. Antes de editar código ou testes, marque `IN_PROGRESS` no [backlog](TASKS.md) e registre no [handoff](PROGRESS.md) o objetivo, etapas, arquivos previstos, gates e possíveis bloqueios. Mantenha o plano atualizado conforme o escopo e prossiga com o trabalho já autorizado.
2. Marque `DONE` após cumprir o aceite e aprovar os gates aplicáveis. Registre o estado e vincule as evidências e os limites na linha do backlog com `[Evidências](caminho)`, relativo a `docs/`. Mantenha no handoff o estado atual, bloqueios e próximo passo. Faça commit local com o ID da tarefa no título e encerre a sessão.
3. Para commits ou ações que exigirem escalada, use o mecanismo normal de aprovação conforme [AGENTS.md](../AGENTS.md). Se a aprovação for recusada ou estiver indisponível, registre o bloqueio e encerre.

### Aceite manual e dependências

Esta notação vale para o ciclo de dogfooding. Consumidores da CLI da fase A usam apenas a [espera humana](#espera-humana).

| Na coluna de estado | Significado |
| --- | --- |
| `TODO + ACEITE_PENDENTE` | O planejamento já prevê aceite manual após a conclusão técnica. |
| `DONE + ACEITE_PENDENTE` | Conclusão técnica comprovada. Exige `[AGUARDA_HUMANO] ação concreta` na linha. |
| `DONE + ACEITO` | Aceite registrado. Exige `[Aceite](caminho)`, relativo a `docs/`, para um arquivo de evidência existente. |

| Na coluna de dependências | Liberada quando a tarefa indicada está |
| --- | --- |
| `Txxx:tecnica` | `DONE`, com ou sem aceite pendente. |
| `Txxx` | `DONE` sem aceite pendente. |
| `Txxx:aceite` | `DONE + ACEITO`. |

Use `DONE + ACEITE_PENDENTE` quando restar somente a validação de uma pessoa. Se faltar permissão, decisão de segurança ou outro critério, a conclusão técnica continua aberta e vale a espera humana.

O tipo da dependência é decidido no planejamento. Durante a sessão, mantenha os aceites e os tipos existentes. A pessoa registra o aceite entre ciclos, trocando o estado, substituindo `[AGUARDA_HUMANO]` pelo link da evidência e fazendo o commit.

### Espera humana

Quando um critério que não seja apenas o aceite manual depender de uma pessoa, avance o trabalho independente autorizado. Na CLI da fase A, esta seção também cobre o aceite manual. Se a parte entregue for verificável e separável, marque a tarefa original `DONE`, inclua `[CONTINUA:Txxx]` e abra uma continuação `TODO` dependente da original com todos os critérios restantes. Use `[AGUARDA_HUMANO] ação concreta` na continuação e redirecione para ela as dependências que exigem o resultado completo. Registre as evidências e atualize roadmap e handoff conforme o escopo restante.

Se a entrega for indivisível, marque `BLOCKED` no backlog com `[AGUARDA_HUMANO] ação concreta`. Reserve o marcador de espera humana para aceite ou intervenção real. Uma falha técnica, recusa de aprovação ou falha Git ou de segurança interrompe o ciclo.

## Contrato do ciclo

Os itens abaixo valem para a CLI da fase A, que usa somente Codex, e para o ciclo de dogfooding, que usa o harness informado em `--harness`.

- O Runner lê `docs/TASKS.md` no checkout consumidor. As linhas reconhecidas começam por `| Txxx | ESTADO | dependências |`. Na seleção automática, escolhe a primeira `TODO` elegível sem continuação humana pela ordem do arquivo. A seleção explícita exige IDs `TODO` únicos em ordem de dependência. O modo padrão roda uma tarefa, e a lista explícita usa seu próprio tamanho por padrão. Use `--max-tasks` para limitar o ciclo.
- `IN_PROGRESS` ou `BLOCKED` sem espera humana impede o início, incluindo dry-run. Em execução, o Runner exige Git limpo, HEAD existente e CLI do harness com suporte a aprovação revisada e sandbox. Abre uma sessão nova por tarefa com escrita no workspace. A trilha de aprovação também se aplica às operações em `.git`.
- Sucesso exige retorno zero, resultado confirmado pelo harness no ciclo de dogfooding, estado `DONE`, commit com ID no título e árvore limpa. No ciclo de dogfooding, a sessão também precisa preservar os aceites e as dependências que os exigem, e os [gates obrigatórios](GATES.md) da etapa task precisam aprovar o commit. Aceites pendentes e esperas humanas exigem commit e permitem avançar tarefas independentes. O Runner pula dependentes, relata pendências com código 2 e interrompe ao encontrar falha técnica. A avaliação do mérito das evidências e a aprovação do aceite cabem ao papel ou à pessoa responsável.

## Dogfooding com Git Worktrees

Use o [guia de operação](DOGFOODING.md) para instalar o runtime, executar o backlog, promover um candidato ou reativar uma versão validada.
