# Workflow de tarefas e Git

## Condução da tarefa

Esta seção vale para uma sessão única, manual ou da CLI da fase A. No ciclo de dogfooding, as mesmas responsabilidades se dividem entre os [papéis](#entrega-por-papéis).

1. Abra uma sessão por tarefa. Confira Git, dependências e critérios de aceite. Antes de editar código ou testes, marque `IN_PROGRESS` no [backlog](TASKS.md) e registre no [handoff](PROGRESS.md) o objetivo, etapas, arquivos previstos, gates e possíveis bloqueios. Mantenha o plano atualizado conforme o escopo e prossiga com o trabalho já autorizado.
2. Marque `DONE` após cumprir o aceite e aprovar os gates aplicáveis. Registre o estado e vincule as evidências e os limites na linha do backlog com `[Evidências](caminho)`, relativo a `docs/`. Mantenha no handoff o estado atual, bloqueios e próximo passo. Faça commit local conforme as [regras de commit](#commits) e encerre a sessão.
3. Para commits ou ações que exigirem escalada, use o mecanismo normal de aprovação conforme [AGENTS.md](../AGENTS.md). Se a aprovação for recusada ou estiver indisponível, registre o bloqueio e encerre. A autorização para assinar commits fora da sandbox, quando existir, fica nos padrões locais do projeto, em `docs/ENGINEERING-STANDARDS.md`.

### Commits

O título segue `tipo(Txxx): descrição`, com o ID da tarefa no escopo e a descrição em português, no infinitivo. O tipo é `docs` para planejamento, handoff, aprovação e documentação, `test` para testes e RED, `feat` para funcionalidade nova, `fix` para correção e `chore` para configuração e manutenção. Um commit sem tarefa usa a área no escopo, por exemplo `chore(config): ...`.

### Entrega por papéis

O ciclo de dogfooding abre uma sessão nova para cada papel e só avança quando o Runner aceita o resultado. A tabela é o perfil `standard`; os papéis e limites de cada perfil estão na [configuração](CONFIGURATION.md) e no [ADR 0028](adr/0028-perfis-declarativos.md). Cada sessão faz commit local conforme as [regras de commit](#commits).

| Ordem | Papel | Entrega | O Runner exige |
| --- | --- | --- | --- |
| 1 | [Technical Planner](../agents/technical_planner.md) | Plano com uma verificação por critério. Marca `IN_PROGRESS`. | Somente backlog, handoff do projeto e handoff do papel alterados. |
| 2 | [Test Engineer](../agents/tester.md) | Teste mínimo RED. | Somente testes alterados. O gate declarado falha com o teste e a causa informados. |
| 3 | [Developer](../agents/developer.md) | Implementação e evidências. | Todos os gates obrigatórios da etapa task aprovados, inclusive o do RED. |
| 4 | [Reviewer](../agents/reviewer.md) | Parecer independente. Ao aprovar, marca `DONE` e move a seção da tarefa no handoff para `docs/history/progress/{tarefa}.md`. | Parecer sobre cada teste existente alterado e sobre a exceção ao RED. Gates aprovados no commit final. |

- **Handoffs.** Cada sessão grava `docs/handoffs/Txxx/N-papel.json` conforme o [schema 0.4.0](../schemas/handoff-0.4.0.schema.json), com critérios numerados, parecer por critério e achados classificados. Planner, tester e developer referenciam caminhos e símbolos em vez de copiar código ou histórico: arquivos do plano com motivo, padrões, restrições, decisões, estratégia de teste, casos de borda, invariantes e fora do escopo; testes com os critérios cobertos, fixtures e limitações; decisões, desvios, componentes e testes acrescentados. Caminho inexistente sem `new`, critério fora do plano e campo acima do limite são falhas corrigíveis. O reviewer recebe os arquivos alterados fora do plano sem desvio declarado como fato. Handoffs [0.1.0](../schemas/handoff-0.1.0.schema.json), [0.2.0](../schemas/handoff-0.2.0.schema.json) e [0.3.0](../schemas/handoff-0.3.0.schema.json) do histórico continuam legíveis, com a regra da versão deles, mas uma sessão nova que grava uma delas é recusada. Veja o [ADR 0021](adr/0021-conhecimento-reutilizavel-no-handoff.md). As instruções de cada papel trazem exemplos. Handoffs de sessões anteriores ficam preservados.
- **Segunda revisão.** Um perfil com `second_reviewer` ao fim de `roles`, como `critical` nos defaults, abre em cada rodada o reviewer e depois o `second_reviewer`, em sessões novas, sobre o mesmo commit do developer. O `second_reviewer` segue as [instruções do reviewer](../agents/reviewer.md), grava `N-second_reviewer.json` no schema do reviewer e usa um agente próprio, com harness e modelo diferentes dos do reviewer. O prompt de cada revisão não traz o handoff, a etapa aceita nem os achados da outra. A primeira revisão deixa `IN_PROGRESS` em qualquer veredito, e a linha `Estado do backlog ao aprovar` diz a cada uma o estado esperado, sem depender do veredito da outra. O `second_reviewer` marca `DONE` e move a seção do handoff ao aprovar, mas só conclui depois da aprovação da primeira na mesma rodada; caso contrário a correção dirigida pede ao developer que volte a tarefa para `IN_PROGRESS`. Quando alguma pede correção, os achados `high` das duas voltam ao developer numa única correção dirigida, como `<handoff>#<id>`, consumindo uma só correção do limite. Com `feature` em `gates`, os gates dessa etapa rodam no commit do developer depois dos da etapa task, antes das revisões e de novo antes de uma revisão retomada; uma falha só neles é falha corrigível do developer. Veja o [ADR 0029](adr/0029-segunda-revisao-critical.md).
- **Histórico do handoff.** `docs/PROGRESS.md` guarda o cabeçalho e só as seções de tarefas que não estão `DONE`, e o gate `progress` recusa as demais. As seções concluídas ficam em `docs/history/progress/{tarefa}.md`, com o texto sem alteração. Esse histórico não é lido por padrão, só para investigar uma tarefa anterior. Além do backlog, do handoff e do próprio handoff de papel, o reviewer só pode gravar o arquivo de histórico da sua tarefa e `docs/FINDINGS.md`, que os outros papéis não alteram.
- **Correção dirigida.** Uma revisão com pedido de correção devolve a tarefa ao developer, que recebe e responde só aos achados `high`. Seguem novos gates e nova revisão, que responde a todos os achados da anterior. Um achado que persiste mantém ou aumenta a severidade. Após duas correções sem aprovação, o ciclo para.
- **Severidade e backlog de achados.** Só `high`, com a consequência em `consequence`, bloqueia a entrega; `changes_requested` exige ao menos um, e `approved` aceita `medium`, `low` e `note`. Um `missing_coverage` só é `high` com o critério `not_proven`. Ao aprovar, a revisão acrescenta a `docs/FINDINGS.md` uma linha por achado `medium` ou `low`, com ID `<tarefa>/<sessão>#<achado>`, tarefa, severidade, categoria, arquivo, problema, correção sugerida e estado `aberto`. O Runner confere cada célula com o handoff e recusa linha faltando, sobrando ou diferente. Só uma pessoa altera uma linha existente, trocando o estado por `virou Txxx` ou `descartado: motivo`, entre ciclos e com commit próprio. Veja o [ADR 0034](adr/0034-achados-em-backlog.md).
- **Correção por integração.** Em `run --worktree`, um conflito ou um gate reprovado depois de atualizar a branch com a origem também devolve a tarefa ao developer e gasta uma correção do mesmo limite. O developer recebe a origem, o commit da atualização e os conflitos, volta a tarefa para `IN_PROGRESS`, não responde a achados e não pode deixar marcadores. Nova revisão confere o resultado.
- **Recuperação.** Com `run --recoveries N`, uma entrega corrigível de planner, tester ou developer volta ao mesmo papel em sessão nova. N vai de 0, padrão, a 3 e vale para a tarefa inteira. A [tabela](DOGFOODING.md#recuperação-autorizada) lista o que é corrigível.
- **Testes existentes.** Quem altera ou remove um arquivo de teste existente, inclusive para acrescentar casos, justifica o arquivo no próprio handoff. Vale para toda mudança desde `Commit inicial do papel`, inclusive de sessão recusada. Na correção dirigida, os testes já justificados em etapas aceitas dispensam nova declaração, e repeti-los gera só um aviso. O Runner informa à revisão cada etapa que alterou um teste, e a conclusão exige aprovação para cada um. Veja o [ADR 0013](adr/0013-declaracao-de-testes-alterados.md).
- **Fatos, alegações e requisito.** Cada prompt de papel separa três blocos, com estes cabeçalhos. `Fatos verificados pelo Runner` traz o commit inicial da tarefa e o atual, os arquivos de cada etapa aceita pelo Git, o resumo do diff desde o commit inicial, o RED, os gates executados pelo Runner na tarefa, só com commit, id, resultado e duração, os testes existentes alterados e, ao reviewer, os arquivos fora do plano. `Alegações de papéis anteriores, a conferir antes de usar` traz os handoffs anteriores, a exceção ao RED do plano e os achados da revisão anterior, cada um com o handoff de origem. Confira uma alegação no Git ou no código antes de usá-la. O reviewer recebe ainda `Requisito original da tarefa`: a linha do backlog e as seções ligadas por link com âncora, lidas do commit inicial e citadas com `> `, com a diferença unificada quando mudaram até o HEAD, ignorando a coluna de estado.
- **Exceção ao RED.** O planner pode justificar que nenhum teste falharia pela ausência do comportamento. O Runner dispensa o tester, e a revisão aprova ou recusa o motivo.
- **Defeito posterior.** A tarefa que corrige um defeito descoberto depois que outra ficou `DONE` traz `[CORRIGE:Txxx]` na sua linha do backlog, uma vez por tarefa corrigida, escrito pela pessoa ao criar a tarefa ou pelo planner. Só o [relatório](DOGFOODING.md#relatório-da-linha-de-base) usa o marcador: o Runner não o valida nem muda o fluxo.
- **Perfil da tarefa.** Uma pessoa escreve `[FLUXO:<perfil>] motivo` na linha do backlog, com `lightweight`, `standard` ou `critical`, nessa ordem de nível. Sem marcador vale `standard`, e `[TRIVIAL]` continua `lightweight`. O parser recusa, antes de qualquer sessão e também no dry-run, nome desconhecido, marcador malformado ou repetido, sem motivo ou combinado com `[TRIVIAL]`. O motivo vai até o primeiro ponto. O perfil vem do backlog do commit inicial e fica em `task.workflow`, no `task_start` dos eventos e na seção `Perfis` do relatório, com a origem (`declared`, `trivial` ou `default`) e o motivo. Uma sessão de qualquer papel que inclua, remova ou troque o marcador de qualquer tarefa para o ciclo com causa `security`. `minimum_profiles` de `flexus.yaml`, lido do commit inicial da tarefa, para o ciclo antes de cada revisão quando um arquivo alterado exige perfil maior. O planner pode recomendar um perfil maior em `profile_recommendation`: a recomendação aparece em `Pendências:` com o handoff, o ciclo devolve 2 e nada muda na execução. Veja o [ADR 0028](adr/0028-perfis-declarativos.md).
- **Tarefas separadas.** Uma pessoa escreve `[SEPARAR:Txxx] motivo` na linha do backlog para proibir que as duas tarefas executem juntas, nos dois sentidos. O motivo vai até o primeiro ponto. Uma sessão que inclua, remova ou altere o marcador para o ciclo com causa `security`.
- **Tarefa trivial.** Uma pessoa escreve `[TRIVIAL] motivo` na linha do backlog. O fluxo segue o perfil `lightweight`, com developer e reviewer, com os mesmos gates e a avaliação da dispensa do RED. Uma sessão não pode incluir esse marcador.
- **Espera humana.** Qualquer papel pode registrar `BLOCKED` com `[AGUARDA_HUMANO]`. Deixe os gates aprovados e os testes existentes como estavam no commit inicial. Ao voltar para `TODO`, o fluxo recomeça pelo plano.
- **Parada.** Um resultado recusado sem recuperação disponível, a mesma falha repetida no papel ou uma permissão recusada interrompe o ciclo e preserva os commits, com a tarefa em `IN_PROGRESS`. Quando houver estado persistente compatível, a [retomada](DOGFOODING.md#retomada) reabre somente o papel pendente. Antes de devolver a tarefa a `TODO`, uma pessoa revisa ou reverte a entrega parcial, porque o próximo fluxo parte desse commit.

### Escolha do perfil

Critérios derivados das tarefas executadas e da [calibração](evidence/T042.md) do relatório, sem os ciclos de experimento. Na dúvida, use `standard`, o padrão. Aprovação e correções são da tarefa inteira, e tarefas diferentes não provam causa.

- **`lightweight`.** Mudança pequena e localizada, sem contrato, estado ou formato novo. Exemplos: T055 (11 linhas de produto, aprovada na primeira revisão, US$ 3,32 estimados) e T057 (104 linhas, aprovada na primeira revisão, US$ 3,62). Ainda não há amostra do perfil.
- **`standard`.** Comportamento novo ou alterado do Runner, com teste. É o único perfil com amostra: 31 tarefas aceitas, 33,3% de aprovação na primeira revisão e US$ 2,80 por tarefa aceita no developer `coding · low`. Exemplos: T039 (aprovada na primeira revisão, US$ 8,83) e T050 (aprovada na primeira revisão, US$ 5,28).
- **`critical`.** Só quando um defeito que escape da revisão causaria dano difícil de reparar: corromper ou perder dados ou estado já gravados, afetar segurança, permissões ou credenciais, ou executar uma ação difícil de desfazer, como uma migração. Alterar um arquivo de estado, telemetria ou versão não basta: sem esse risco, use `standard`. Critério restrito por decisão de uma pessoa em 2026-12-23, porque o perfil acrescenta uma revisão com esforço `max`. Ainda não há amostra do perfil.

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
- `IN_PROGRESS` ou `BLOCKED` sem espera humana impede o início, incluindo dry-run. Em execução, o Runner exige Git limpo, HEAD existente e CLI do harness com suporte a aprovação revisada e sandbox. A CLI da fase A abre uma sessão por tarefa, e o ciclo de dogfooding, uma por [papel](#entrega-por-papéis), com escrita no workspace. A trilha de aprovação também se aplica às operações em `.git`.
- Com `run --worktree`, o ciclo lê o backlog e faz os commits num worktree e numa branch próprios, sem alterar o checkout principal. A mesma tarefa nunca está em duas execuções. A tarefa `DONE` entra na branch de origem antes de o ciclo concluir, uma por vez, em fast-forward e com os gates da etapa task sobre o resultado; o sucesso só vale depois disso. Veja [execuções simultâneas](DOGFOODING.md#execuções-simultâneas-no-mesmo-projeto) e o [ADR 0039](adr/0039-integracao-em-serie.md).
- Com `run --parallel N`, o ciclo abre até N dessas execuções, só com tarefas sem dependência, separação nem arquivos em comum nos planos. Veja [tarefas em paralelo](DOGFOODING.md#tarefas-em-paralelo) e o [ADR 0044](adr/0044-tarefas-sem-correlacao.md).
- Sucesso exige retorno zero, resultado confirmado pelo harness no ciclo de dogfooding, estado `DONE`, commit com ID no título e árvore limpa. No ciclo de dogfooding, as sessões também precisam preservar os aceites e as dependências que os exigem, e os [gates obrigatórios](GATES.md) da etapa task precisam aprovar o commit. Aceites pendentes e esperas humanas exigem commit e permitem avançar tarefas independentes. O Runner pula dependentes, relata pendências com código 2 e interrompe ao encontrar falha técnica. A avaliação do mérito das evidências e a aprovação do aceite cabem ao papel ou à pessoa responsável.

## Dogfooding com Git Worktrees

Use o [guia de operação](DOGFOODING.md) para instalar o runtime, executar o backlog, promover um candidato ou reativar uma versão validada.
