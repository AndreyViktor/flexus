# Estado e handoff

T013 está concluída e aprovada na [segunda revisão](handoffs/T013/6-reviewer.json). T014 está concluída e aprovada na [revisão](handoffs/T014/4-reviewer.json). T043 está concluída e aprovada na [revisão](handoffs/T043/4-reviewer.json). T015 está concluída e aprovada na [segunda revisão](handoffs/T015/6-reviewer.json). T016 está concluída e aprovada na [terceira revisão](handoffs/T016/12-reviewer.json). T018 está concluída e aprovada na [revisão](handoffs/T018/5-reviewer.json). T019 está concluída e aprovada na [revisão](handoffs/T019/4-reviewer.json). T020 está concluída e aprovada na [revisão](handoffs/T020/5-reviewer.json). T021 está concluída e aprovada na [revisão](handoffs/T021/4-reviewer.json), com aceite manual pendente. T023 está concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). T008 está concluída e aprovada na [segunda revisão](handoffs/T008/6-reviewer.json), e o que depende de uma pessoa está em T012. Por decisão de uma pessoa em 2026-12-14, a próxima etapa é a linha de base de telemetria (H1), na [ordem de execução](ROADMAP.md#ordem-de-execução) do roadmap. T024 está concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). T032 está concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). T026 está concluída e aprovada na [revisão](handoffs/T026/4-reviewer.json). T025 está concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json). T027 está concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). T030 está concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). T031 está em andamento. T031 está concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). T047 está concluída e aprovada na [segunda revisão](handoffs/T047/5-reviewer.json). T033 está concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json). T034 está concluída e aprovada na [terceira revisão](handoffs/T034/10-reviewer.json).

## T051 · PROGRESS só com o que está em andamento

**Objetivo.** `docs/PROGRESS.md` guarda o cabeçalho e só as seções de tarefas que não estão `DONE`. As seções concluídas passam para `docs/history/progress/{tarefa}.md`, e cada papel deixa de ler 70 KB de histórico por sessão. Os critérios `C1` a `C4`, as verificações e os arquivos estão no [handoff do planner](handoffs/T051/1-technical_planner.json), e o aceite, na [especificação](specs/fase-k-eficiencia.md#t051).

**Decisões do plano.**

- Verificador `progress` em `runner/gates.py`, ao lado de `task-evidence`, com o caminho do progresso da configuração. Uma seção é cada título `## `, e ela é da tarefa cujo ID aparece no título, como `## Situação de T008`. Falha se alguma dessas tarefas estiver `DONE` no backlog, com ou sem aceite. Sem o arquivo, passa.
- O gate entra no catálogo do Flexus (`quality-gates/dogfood.json`, no formato de objeto), obrigatório só na etapa task, e não na metodologia, para não reprovar consumidores que ainda guardam seções concluídas. O schema dos catálogos passa a aceitar o verificador.
- O reviewer passa a poder gravar `docs/history/progress/{tarefa}.md` da própria tarefa, e só esse arquivo. Os demais papéis não mudam.
- A migração move as 21 seções concluídas para 20 arquivos, com as duas de T008 juntas, sem alterar o texto. Links relativos dentro das seções movidas continuam relativos a `docs/`, como manda a especificação.
- Nenhuma suíte lê o PROGRESS ou o histórico real. O movimento é provado por comando na evidência.

**Etapas.**

1. RED em `tests/runner/test_gates.py` (verificador e catálogo) e `tests/runner/test_delivery.py` (escopo do reviewer e textos das instruções).
2. Verificador, schema, catálogo e escopo do reviewer.
3. Migração das seções, instruções (`AGENTS.md`, `docs/WORKFLOW.md`, `agents/codex-executor.md`, `agents/reviewer.md`), `docs/GATES.md` e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`, mais o `progress` em execução local com o catálogo do desenvolvimento.

**Fora da entrega.** O verificador em consumidores. Reescrever os links internos das seções movidas.

**Estado atual.** Plano registrado. Os handoffs desta tarefa seguem `0.2.0`, porque o runtime `da3baa4` só aceita essa versão. O runtime `da3baa4` não aceita `docs/history/progress/` no escopo do reviewer nem o verificador novo no schema. Os riscos estão no handoff do planner. Bloqueios: nenhum. Próximo passo: RED.

## T034 · fatos do Runner e requisito original

**Objetivo.** O prompt de cada papel separa o que o Runner verificou pelo Git e pelos gates do que os papéis anteriores concluíram, e o reviewer recebe a linha do backlog e a seção da especificação do commit inicial da tarefa, com a diferença quando mudaram. Cobre o limite de [T006](evidence/T006.md): o Runner não detectava mudança no critério da própria linha. Os critérios `C1` a `C5`, as verificações e os arquivos estão no [handoff do planner](handoffs/T034/1-technical_planner.json), e o aceite, na [especificação](specs/fase-i-contexto.md#t034).

**Decisões do plano.**

- Tudo em `runner/delivery.py`, no `Flow`. O `make_prompt` e `pinned_prompt` continuam só juntando linhas. Os nomes de campo existentes, como `Commit inicial da tarefa`, `RED confirmado em`, `Testes existentes alterados` e `Exceção ao RED`, se mantêm e passam a ficar sob dois cabeçalhos: fatos verificados pelo Runner e alegações dos papéis anteriores.
- Fatos: commit inicial e atual, arquivos por etapa aceita pelo Git (`changes`), resumo do diff por `git diff --numstat`, RED, gates do Runner a partir dos eventos `gate` e `red` em memória (`Telemetry.events`), só com id, resultado e duração, testes existentes alterados (`altered_tests`) e arquivos fora do plano (`_unplanned`).
- Alegações: handoffs anteriores, exceção ao RED do plano e achados da revisão anterior, cada uma com o handoff de origem e em uma linha.
- Requisito original, só para o reviewer: linha da tarefa e seção de cada link relativo com âncora da linha, lidas do commit inicial e citadas com `> ` em cada linha, para nenhuma virar campo do Runner. A diferença unificada aparece quando a linha, sem a coluna de estado, ou a seção mudou até o HEAD.
- Saída de gate e texto livre de erro continuam fora do prompt. Só o motivo da recuperação, mascarado e em uma linha, entra.

**Etapas.**

1. RED em casos novos de `tests/runner/test_delivery.py`.
2. Blocos de fatos, alegações e requisito original em `runner/delivery.py`.
3. Workflow, instruções do executor e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Julgar o mérito da mudança no critério, que cabe à revisão. Limite de tamanho e seleção do pacote (T035).

**Estado atual.** Plano registrado. Os handoffs desta tarefa seguem `0.2.0`, porque o runtime `da3baa4` só aceita essa versão, e o prompt novo vale após uma pessoa promover o runtime. RED escrito em `FactsAndRequirementTests` de [`tests/runner/test_delivery.py`](../tests/runner/test_delivery.py), com o gate `runner` falhando em `test_developer_prompt_repeats_each_accepted_stage_range` (C1). Os testes de C2 e C3 também falham; o de C4 é guarda de regressão e passa antes da implementação. C5 (cabeçalhos em `docs/WORKFLOW.md` e `agents/codex-executor.md`) não tem teste, porque os nomes dos cabeçalhos ainda não existem: a revisão confere o texto. Implementação: `Flow._facts`, `Flow._claims` e `Flow._requirement` em `runner/delivery.py` montam os blocos `Fatos verificados pelo Runner`, `Alegações de papéis anteriores, a conferir antes de usar` e, para o reviewer, `Requisito original da tarefa`; `docs/WORKFLOW.md` e `agents/codex-executor.md` os descrevem, e C5 ganhou `test_block_headers_are_documented`. [Evidências](evidence/T034.md) com limites. A [revisão](handoffs/T034/5-reviewer.json) pediu correção: faltam testes que confiram o bloco de fatos com o Git (C1, R1) e a separação entre fatos e alegações (C2, R2). Correção dirigida: `test_facts_match_git_for_every_session` confere o bloco de fatos com o Git em cada sessão (R1), e `test_claims_and_facts_stay_in_their_own_blocks`, a separação dos blocos com exceção ao RED e correção dirigida (R2). As notas N1 e N2 ajustaram o limite das âncoras e a linha sem gates. A [segunda revisão](handoffs/T034/8-reviewer.json) deu R1 e R2 por resolvidos e pediu nova correção: o resultado e a duração das linhas `Gate executado` não têm teste (C1, R3), e um resultado fixo em `PASS` passaria pela suíte. A ideia de ignorar o link de evidências na comparação do requisito (antiga N3) fica para avaliação em T035. Correção de R3: `test_reviewer_facts_state_result_and_duration_of_each_gate` exige o formato exato, o resultado e a duração de cada linha `Gate executado` do reviewer num ciclo com recuperação do developer. A nota N4 (prompt do tester) não foi tratada nesta correção. A [terceira revisão](handoffs/T034/10-reviewer.json) deu R3 por resolvido, retirou N4 e aprovou a entrega, com a nota N5: nenhum teste exige que cada gate do catálogo apareça nas linhas `Gate executado`. Estado: `DONE`. Bloqueios: nenhum. Próximo passo: uma pessoa promover o runtime para que os blocos novos valham no ciclo.

## T033 · handoffs com conhecimento reutilizável

**Objetivo.** Planner, tester e developer passam ao papel seguinte, em campos validados do handoff, o que ele teria de redescobrir: arquivos com símbolos e motivo, padrões, restrições, decisões, estratégia de teste, cobertura, desvios e limites. Os critérios `C1` a `C7`, as verificações e os arquivos estão no [handoff do planner](handoffs/T033/1-technical_planner.json), e o aceite, na [especificação](specs/fase-i-contexto.md#t033).

**Decisões do plano.**

- Versão nova `schemas/handoff-0.3.0.schema.json`, derivada da `0.2.0` sem alterá-la, e `HANDOFF_VERSION` `0.3.0`. Os handoffs `0.1.0` e `0.2.0` do histórico continuam legíveis por `read_handoff`, e uma sessão nova que grava `0.2.0` passa a ser recusada. O parecer só muda a versão.
- Plano: `files` vira lista de objetos `{path, symbols, reason, new}` e entram `patterns`, `constraints`, `dependencies`, `decisions`, `test_strategy`, `edge_cases`, `invariants` e `out_of_scope`, obrigatórios e podendo ser vazios. O Runner recusa, como falha corrigível, `path` sem `new: true` que não exista no commit do planner.
- Tester: `tests` (`path`, `symbols`, `criteria`), `fixtures` e `limitations`, além de `red`. Critério fora do plano é falha corrigível.
- Developer: `decisions`, `deviations` (`reason`, `paths`), `components` e `tests_added`. O Runner calcula pelo Git os arquivos alterados pelas etapas do developer fora de `files` do plano e fora dos desvios declarados e informa ao reviewer como fato, sem recusar.
- Limites no schema: listas com até 30 itens, texto com até 1.000 caracteres em uma linha, caminho e símbolo com até 300 e 200. Excesso é falha corrigível de planner, tester e developer, pela recuperação existente.

**Etapas.**

1. RED em testes novos de `tests/runner/test_delivery.py`.
2. Schema `0.3.0`, `runner/delivery.py` e `EXECUTION` do controlador, com as fixtures passando a gravar `0.3.0`.
3. Instruções dos papéis, workflow, ADR curto e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Selecionar o que entra no prompt (T035) e o bloco geral de fatos (T034).

**Estado atual.** Concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json), com [evidências](evidence/T033.md). Os handoffs desta tarefa seguem `0.2.0`, porque o runtime `da3baa4` só aceita essa versão; a `0.3.0` vale após uma pessoa promover o runtime. A revisão deixou três notas sem bloqueio: teste do acúmulo de desvios entre rodadas do developer, `$defs.paths` sem uso no schema e a tabela de recuperação em `docs/DOGFOODING.md`. Bloqueios: nenhum. Próximo passo: promover o runtime para que a `0.3.0` valha no ciclo.

## T047 · protocolo do experimento de contexto

**Objetivo.** Um ADR fixa, antes da primeira execução da condição B, as tarefas, as métricas, o critério de sucesso, a qualidade mínima, a amostra, a ordem, a comparabilidade e a estimativa de custo do experimento do Context Builder. Os critérios `C1` a `C6`, as verificações e os arquivos estão no [handoff do planner](handoffs/T047/1-technical_planner.json), e o aceite, na [especificação](specs/fase-i-contexto.md#t047).

**Decisões do plano.**

- Entrega só de documentação, sem código nem modelo real. O plano declara a exceção ao RED, e a revisão avalia o motivo.
- O ADR `0020` usa os nomes das métricas do relatório de T031 (`python -m runner.report --json`), para que T037 calcule cada uma sem interpretação.
- O critério de sucesso é uma regra fixada agora e calculada só com as execuções do experimento. A linha de base não tem repetições da mesma tarefa, então serve apenas para a estimativa de custo e duração.
- As tarefas saem das já concluídas sem aceite pendente, com tamanhos diferentes pelo custo e pelas linhas do relatório. As tarefas da fase I ficam fora.

**Etapas.**

1. ADR `docs/adr/0020-protocolo-do-experimento-de-contexto.md` e linha em `docs/DECISIONS.md`.
2. Evidência com o relatório usado na estimativa e a conferência de cada métrica.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Executar o experimento (T048) e decidir o padrão (T037).

**Estado atual.** ADR 0020 e [evidências](evidence/T047.md) entregues. A [revisão](handoffs/T047/3-reviewer.json) pediu correção: o limite de reinícios com motivo `quality` não é mensurável com a regra de interrupções (R1) e falta o caso de nenhuma execução aceita no custo por tarefa aceita (R2). A [correção](handoffs/T047/4-developer.json) mede o limite pelas execuções canceladas com motivo `quality` no estado da execução e fixa custo infinito sem execução aceita. A [segunda revisão](handoffs/T047/5-reviewer.json) aprovou e marcou `DONE`. Bloqueios: nenhum. Próximo passo: T048 executa conforme o ADR 0020, e T037 aplica o critério.

## T031 · relatório da linha de base

**Objetivo.** Um comando gera, só a partir dos registros, dos eventos, do backlog e do Git local, o relatório de consumo, contexto, custo, tempo, tamanho da entrega e qualidade por tarefa, papel e tentativa, com os mesmos bytes para a mesma entrada. Os critérios `C1` a `C14`, as verificações e os arquivos estão no [handoff do planner](handoffs/T031/1-technical_planner.json), e o aceite, na [especificação](specs/fase-h-telemetria.md#t031).

**Decisões do plano.**

- `python -m runner.report --project-dir DIR [--json]` lê `.git/flexus-runs` do projeto (`*.jsonl`, exceto `events.jsonl`, e `*.events.ndjson`), `docs/TASKS.md` e o histórico Git. Não grava, não usa lock, rede, modelo nem transcrição. Gera Markdown ou JSON com chaves ordenadas, sem horário de geração.
- `runner/report.py` separa a leitura (`collect`) do cálculo (`build`) e da formatação (`markdown`) e reutiliza `telemetry.load`, `load_events`, `repeated_reads`, `prices.estimate` e `backlog.parse_tasks`. Não entra no runtime, porque não faz parte do ciclo.
- A tentativa e a finalidade vêm do `task_start` do ciclo. O ciclo de um registro antigo vem do nome do arquivo. Sem eventos, tentativa, finalidade, divisão do tempo e reinícios ficam ausentes.
- Cada valor leva a origem: medido pelo Runner, informado pelo harness, estimado ou ausente, com tokens parciais marcados. O custo estimado gravado prevalece, e sem ele vem de `prices.estimate`.
- Reinícios contam uma vez por tarefa e tentativa. Revisões sem evento `review` aparecem como não classificadas. Retrabalho são as sessões, e seu custo, além da primeira de cada papel na tarefa.
- O tamanho da entrega vem dos commits com o ID no escopo do título, classificados por `defaults/paths-0.1.0.json`. Percentuais abaixo de 5 tarefas e valores por mil linhas abaixo de 20 linhas de produto e testes mostram "amostra insuficiente".

**Etapas.**

1. RED em `tests/runner/test_report.py`, novo.
2. Tabela de caminhos e `runner/report.py`.
3. Guia de operação, com o relatório manual de `docs/metrics` substituído como procedimento, e evidência com o relatório real e a comparação de T008.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Agrupamento por perfil (T039). Defeito posterior, supervisão, esperas e intervenções (T046). Anotações sobre registros antigos (T045).

**Estado atual.** Implementação entregue em `runner/report.py` e `defaults/paths-0.1.0.json`, com testes em [`tests/runner/test_report.py`](../tests/runner/test_report.py), guia em [Relatório da linha de base](DOGFOODING.md#relatório-da-linha-de-base) e [evidências](evidence/T031.md). A [revisão](handoffs/T031/4-reviewer.json) pediu correção; a [correção](handoffs/T031/5-developer.json) passa a detectar renomeações em `commits()` e acrescenta os testes do parser em repositório de fixture e dos casos de C2, C3, C4, C6, C7, C8 e C12. A [segunda revisão](handoffs/T031/6-reviewer.json) pediu correção: falta o teste do custo estimado vindo de `prices.estimate` e da precedência do custo gravado (C3). A [segunda correção](handoffs/T031/7-developer.json) acrescenta esse teste. Concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). O comando roda pelo checkout de desenvolvimento, fora do runtime. Bloqueios: nenhum. Próximo passo: T047 fixa o protocolo do experimento de contexto sobre esta linha de base.

## T030 · finalidade e reinícios

**Objetivo.** Cada ciclo registra a finalidade, e cada cancelamento, um motivo de lista fechada. A tentativa seguinte da tarefa aponta para a anterior, e um reinício por experimento ou troca de configuração não conta como falha de qualidade. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T030/1-technical_planner.json), e o aceite, na [especificação](specs/fase-h-telemetria.md#t030).

**Decisões do plano.**

- `run --purpose` aceita `implementation`, `preparation` e `experiment`, com `implementation` como padrão. A finalidade fica em `cycle.purpose` do estado da execução, que a retomada e `tick` mantêm. `run --resume --purpose` é recusado, como as demais opções fixas.
- `cancel --reason` é obrigatório e aceita `quality`, `configuration`, `experiment`, `scope` e `infrastructure`. Só `quality` conta como falha de qualidade. A tabela motivo → classificação fica em `runner/telemetry.py`, e o schema repete a lista, conferida por teste.
- O motivo segue no pedido (`request.json`) quando o ciclo detém o lock e fica em `reason` no estado cancelado. Os campos novos do estado são opcionais na versão `0.1.0`, como em T019 e T020, e estados antigos continuam legíveis.
- Ao abrir a tentativa N > 1, `Execution.begin` lê o arquivo da tentativa N − 1 e grava `task.previous` com tentativa, estado e motivo. Um evento `task_start`, versão de eventos `0.3.0`, traz finalidade, tentativa da tarefa, tentativa anterior, estado anterior, motivo e `quality_failure`, inclusive na retomada.
- O evento de cancelamento e a exibição em `status` ficam para T044 e T028.

**Etapas.**

1. RED em `tests/runner/test_state.py`, `test_requests.py`, `test_events.py` e `tests/worktrees/test_worktree_runtime.py`.
2. Listas e classificação em `runner/telemetry.py`, campos opcionais em `schemas/execution-0.1.0.schema.json` e motivo e tentativa anterior em `runner/state.py`.
3. Evento `task_start` em `Telemetry.begin`, chamado por `runner/cycle.py` e `runner/delivery.py`, e opções `--purpose` e `--reason` em `scripts/flexus-worktree.py`.
4. Guia de operação e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Evento próprio de cancelamento, pausa e troca de configuração (T044), exibição (T028), relatório (T031), importação da supervisão e anotações sobre registros antigos (T045).

**Estado atual.** Implementação entregue pelo developer no [handoff](handoffs/T030/3-developer.json), com as [evidências](evidence/T030.md): `run --purpose`, `cancel --reason`, `task.previous` no estado e evento `task_start` na versão `0.3.0`. Concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). `cancel --reason` vale após a promoção de um runtime com esta entrega. Bloqueios: nenhum. Próximo passo: T031 deve contar reinícios por `(task, task_attempt)`, porque a retomada repete o `task_start` da mesma tentativa.

## T027 · achados estruturados e avaliação por critério

**Objetivo.** O parecer classifica cada achado e avalia cada critério numerado do plano, e um critério não comprovado impede a aprovação. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T027/1-technical_planner.json), e o aceite, na [especificação](specs/fase-h-telemetria.md#t027).

**Decisões do plano.**

- Os handoffs passam à versão `0.2.0`, em `schemas/handoff-0.2.0.schema.json`, para os quatro papéis. Sessões novas precisam gravar `0.2.0`. Handoffs `0.1.0` já aceitos e os do histórico continuam lidos pelo schema `0.1.0`, escolhido pelo campo `version`.
- O planner numera os critérios com `id` `C1`, `C2`... em sequência. Um plano `0.1.0` aceito antes da troca recebe os números pela posição. Na tarefa trivial, o reviewer numera os critérios da linha do backlog a partir de `C1`.
- Cada achado traz `severity` (`high`, `medium`, `low`, `note`), `category`, `origin`, `criterion` (um ID do plano ou `null`), `file`, `problem`, `correction` e `cause`, com `description` e `basis` (`confirmed` ou `assessed`). As categorias incluem `missing_coverage`, `defective_test`, `regression`, `implementation_defect` e `unproven_acceptance`.
- O parecer avalia cada critério em `criteria` como `proven`, `not_proven` ou `manual_acceptance`, com a evidência. A aprovação exige nenhum `not_proven` e admite somente achados `note`, conforme a recomendação da especificação. Um pedido de correção exige ao menos um achado acima de `note`.
- Na revisão seguinte, `previous_findings` traz exatamente os achados da revisão anterior, com `resolved`, `persists` ou `withdrawn`. Um achado `persists` reaparece em `findings` com o mesmo ID.
- Um evento `review`, com versão de eventos `0.2.0`, guarda só contagens por veredito, estado do critério, gravidade, categoria, origem, base da causa e situação dos achados anteriores. Parecer inválido continua parando o ciclo sem nova sessão de revisão.

**Etapas.**

1. RED em `tests/runner/`: validação do schema `0.2.0`, conferências do parecer no fluxo, achados anteriores, evento sem texto e leitura de T007 e T008.
2. Schema `0.2.0`, leitura por versão e conferências em `runner/delivery.py`, com os critérios e os achados anteriores no prompt do reviewer.
3. Evento `review` em `runner/telemetry.py` e o schema novo no runtime.
4. Instruções dos papéis, workflow, guia de operação, ADR sobre a versão do handoff e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Conhecimento reutilizável no handoff (T033) e relatório de qualidade (T031).

**Estado atual.** A correção dirigida da [revisão](handoffs/T027/4-reviewer.json) implementou as conferências do parecer no fluxo, a exigência de `0.2.0` da sessão nova, o evento `review`, a numeração do plano `0.1.0` na retomada e os exemplos das instruções, com testes por critério na [evidência](evidence/T027.md). Concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). A versão `0.2.0` do handoff vale após a promoção de um runtime com esta entrega. Bloqueios: nenhum. Próximo passo: promover o runtime antes da próxima tarefa que dependa de T027.

## T025 · eventos essenciais do ciclo

**Objetivo.** Gates, RED, recuperações, correções, interrupções e o resultado final da tarefa e do ciclo ficam em eventos versionados, suficientes para reconstruir tentativas e retrabalho sem transcrições. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T025/1-technical_planner.json), e o aceite, na [especificação](specs/fase-h-telemetria.md#t025).

**Decisões do plano.**

- Os eventos ficam em `.git/flexus-runs/{ciclo}.events.ndjson`, versão `0.1.0`, com chaves fixas por evento: `gate`, `red`, `recovery`, `correction`, `interruption`, `task_end` e `cycle_end`. A extensão mantém `*.jsonl` restrito aos registros de sessão.
- `Result`, em `runner/gates.py`, ganha duração e `same_as`, e `execute` e `confirm_failure` informam cada resultado por callback. Nenhum evento traz saída de gate, motivo da exceção ou mensagem de erro.
- Como o estado da execução, nada é gravado antes de o ciclo abrir ou adotar uma tarefa. Os eventos anteriores ficam em memória até lá, então um comando recusado continua sem gravar.
- `cycle_end` é `finished`, com o código de saída, ou `stopped`, com a causa de T014. Uma tarefa sem `task_end` termina com `interruption`.
- `load` e o novo `load_events` ignoram a última linha incompleta e avisam em stderr.

**Etapas.**

1. RED em `tests/runner/` e `tests/worktrees/`: resultados de gate, reconstrução de um ciclo simulado, todas as causas, linha truncada e eventos sem texto.
2. Duração, `same_as` e callbacks em `runner/gates.py`.
3. Eventos e leitor em `runner/telemetry.py`, ligados em `runner/cycle.py`, `runner/delivery.py` e `scripts/flexus-worktree.py`.
4. Guia de operação, em Métricas e logs, e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Exibição e relatório (T031). Espera, retomada, pausa, cancelamento, troca de configuração e intervenção humana (T044).

**Estado atual.** Concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json), após a correção de [R1](handoffs/T025/4-reviewer.json) pelo [developer](handoffs/T025/5-developer.json). Eventos em `.events.ndjson` com `session`, `gate`, `red`, `recovery`, `correction`, `interruption`, `task_end` e `cycle_end`. [Evidências](evidence/T025.md). Bloqueios: nenhum. Próximo passo: tarefas liberadas por T025, como T044.

## T026 · preços versionados e custo estimado

**Objetivo.** Cada registro de sessão traz o custo equivalente de API calculado a partir dos tokens por uma tabela de preços versionada, ao lado do custo que o harness informa, ou `null` com o motivo. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T026/1-technical_planner.json), e o aceite, na [especificação](specs/fase-h-telemetria.md#t026).

**Decisões do plano.**

- A tabela é dado em `prices/api.json`, validada por `schemas/prices-0.1.0.schema.json` e por `runner/prices.py`, que recusa vigência sobreposta do mesmo modelo. Cada entrada tem provedor, modelo, vigência, moeda, origem e preços por milhão de entrada, escrita no cache de 5 min e de 1 h, leitura e saída, com faixas opcionais por tamanho do contexto.
- As entradas de Opus 5.5 e Haiku 5.5 são `inferred`, com as tarifas do [relatório de 2026-12-11](metrics/2026-12-11-uso-de-tokens.md). A entrada sem cache não consta dele: US$ 4 por milhão reproduz as oito sessões Opus com diferença de até US$ 0,00004. A escrita de 5 min também não consta e é inferida, com o critério documentado.
- O registro passa à versão `0.5.0`, com `responses`, o consumo por resposta, e `estimated_cost`, com valor, versão da tabela, aproximações e motivo do `null`. `cost_usd` continua sendo o custo informado.
- A faixa de contexto é escolhida pela entrada de cada resposta. Sem o consumo por resposta, ou com ele divergente do total, o custo usa a faixa base e fica marcado como aproximado.

**Etapas.**

1. RED em `tests/runner/` e `tests/providers/`: validação da tabela, as oito sessões, `null` por campo, faixas de contexto e o registro com os dois custos.
2. Tabela, schema e cálculo em `runner/prices.py`.
3. `responses` em `Metrics`, campo `estimated_cost` no registro `0.5.0` e inclusão dos arquivos novos no runtime.
4. Guia de operação, com o procedimento para atualizar preços, e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Estimar cota da assinatura, definir orçamento, consultar a tabela oficial sem rede autorizada e preços do Codex.

**Estado atual.** Implementação entregue: `prices/api.json`, `schemas/prices-0.1.0.schema.json`, `runner/prices.py`, `Metrics.responses`, registro `0.5.0` com `estimated_cost` e os três arquivos no runtime. As oito sessões Opus do relatório ficam a até US$ 0,00005 do custo da CLI. Gates aprovados. [Evidências](evidence/T026.md). Aprovada na [revisão](handoffs/T026/4-reviewer.json). Bloqueios: nenhum. Próximo passo: próxima tarefa elegível do backlog.

## T032 · uso de ferramentas e leituras repetidas

**Objetivo.** O registro de sessão traz o volume de saída das ferramentas por classe e as leituras de arquivos rastreados, e uma função conta as leituras repetidas na sessão e entre sessões da tarefa. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T032/1-technical_planner.json), e o aceite, na [especificação](specs/fase-h-telemetria.md#t032).

**Decisões do plano.**

- As classes são `read`, `search`, `git`, `test`, `edit` e `other`. `tool_output` guarda, por classe, `calls` e `chars`, os caracteres de saída que entram no contexto. Só a sessão principal conta, e o resultado de um subagente entra em `other`.
- No Claude Code, `Read` é leitura, `Grep` e `Glob` são busca, `Edit`, `Write`, `MultiEdit` e `NotebookEdit` são edição, e `Bash` passa pela classificação de comandos. No Codex, `command_execution` passa pela mesma classificação, e `file_change` é edição. A classificação usa o primeiro comando da linha, depois de `cd` e de variáveis de ambiente, e é aproximada. Comando não reconhecido fica em `other`.
- `reads` mapeia cada caminho rastreado lido, relativo à raiz, para a lista dos IDs de blob do Git do arquivo no momento de cada leitura. Caminho fora da raiz, ignorado, não rastreado ou inexistente fica fora. O comando e o conteúdo nunca entram no registro.
- `runner.telemetry.repeated_reads` recebe os registros e conta, em cada sessão, as releituras na própria sessão e as leituras de arquivos já lidos em sessão anterior da tarefa, separando conteúdo igual e alterado.
- O registro passa à versão `0.4.0`, e os formatos anteriores leem os campos novos como `null`.

**Etapas.**

1. RED em `tests/providers/` e `tests/runner/`: classes e volumes dos dois harnesses, caminhos filtrados e leituras repetidas por dois papéis.
2. Classificação de comandos e extração das leituras em módulo comum dos adaptadores.
3. Campos novos em `Metrics`, registro `0.4.0` e contagem das leituras repetidas.
4. Guia de operação, em Métricas e logs, e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Mudar o prompt, estimar tokens por ferramenta e o relatório por papel (T031).

**Estado atual.** Implementação entregue: `providers/tools.py`, campos `tool_output` e `reads` em `Metrics`, adaptadores Claude Code e Codex, registro `0.4.0` e `runner.telemetry.repeated_reads`. Gates aprovados. Os registros locais existentes são de formatos anteriores e não trazem leituras. Concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). [Evidências](evidence/T032.md). Os primeiros números reais virão de ciclos com um runtime que inclua esta tarefa. Bloqueios: nenhum. Próximo passo: T026, preços versionados e custo estimado, seguindo a [ordem de execução](ROADMAP.md#ordem-de-execução).

## T024 · métricas incrementais e contexto

**Objetivo.** O registro de sessão guarda o consumo medido durante a sessão, com chamadas ao modelo, contexto inicial e maior contexto, e mantém o último consumo conhecido, marcado como parcial, quando a sessão não termina. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T024/1-technical_planner.json), e o aceite, na [especificação](specs/fase-h-telemetria.md#t024).

**Decisões do plano.**

- O Claude Code informa `message.usage` em cada evento `assistant`. O adaptador guarda o último uso de cada `message.id`, então os eventos repetidos da mesma mensagem substituem e não somam. Mensagem sem `id` e erro sintético de API (`is_api_error_message`) ficam fora.
- `calls` conta as mensagens distintas, da sessão principal e de subagentes. O contexto de uma resposta é a soma das três categorias de entrada, e `initial_context_tokens` e `max_context_tokens` usam só a sessão principal (`parent_tool_use_id` nulo). Os tokens de subagentes entram nas somas.
- A cada mudança da soma, o adaptador avisa o Runner, que acrescenta ao `.jsonl` uma linha da sessão com `partial` `true`. A linha final vem depois. `runner.telemetry.load` devolve uma linha por sessão, a última de cada trio `cycle`, `task` e `session`.
- No fim com `modelUsage` preenchido, o total do harness prevalece, `partial` é `false` e `incremental_divergence` traz, por categoria, o total menos a soma incremental, vazio quando coincidem. Sem esse total, os tokens vêm da soma, com `partial` `true`. Sem nenhum número, `partial` fica `null`.
- O Codex só informa o total, então chamadas, contexto e divergência ficam `null`.
- O registro passa à versão `0.3.0`. `load` continua lendo os formatos anteriores, com os campos novos `null`.
- A sandbox recusa porta local, então a CLI real com API simulada não roda aqui. A saída incremental fica declarada como parcial no guia, e a divergência mede a diferença nas sessões reais.

**Etapas.**

1. RED em `tests/providers/` e `tests/worktrees/`: mensagens repetidas, subagente e divergência no adaptador; Runner e harness encerrados com `SIGKILL` no meio da sessão simulada.
2. Soma incremental, contexto e aviso de progresso nos adaptadores.
3. Linhas parciais no registro e leitura de uma linha por sessão.
4. Guia de operação, em Métricas e logs, e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Limitar ou interromper a sessão por consumo, custo, uso de ferramentas e linha final truncada (T025).

**Estado atual.** Concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). R1 foi corrigido: `runner.telemetry.load` agrupa as linhas por `cycle`, `task` e `session`, e um ciclo com várias tarefas preserva o registro final de cada uma. A saída incremental do Claude Code segue sem conferência em sessão real, e a linha final truncada fica para T025. [Evidências](evidence/T024.md). Bloqueios: nenhum.

## T023 · identidade, configuração e tokens da sessão

**Objetivo.** Cada registro de sessão em `.git/flexus-runs/*.jsonl` passa a trazer identificação, configuração pedida e observada e tokens por categoria e por modelo. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T023/1-technical_planner.json), e o aceite, na [especificação](specs/fase-h-telemetria.md#t023).

**Decisões do plano.**

- O registro novo tem `version` `0.2.0`. `cycle` é o nome da execução, o mesmo do arquivo. `stage` é a posição da etapa na tarefa, e `session` é o número do handoff. `session_id`, `started_at` e `ended_at` completam a identidade, com horários em UTC.
- `model` e `effort` mantêm o significado: modelo solicitado e esforço configurado. Entram `alias`, `observed_model` e `applied_effort`. Nenhum dos dois harnesses confirma o esforço, então `applied_effort` fica `null`, e o Codex deixa `observed_model` em `null`.
- `Metrics` ganha, ao final dos campos atuais, `uncached_input_tokens`, `cache_write_tokens`, `cache_read_tokens`, a validade da escrita no cache (`cache_write_5m_tokens` e `cache_write_1h_tokens`) e `models`, com as quatro categorias de cada modelo. `input_tokens` e `cached_input_tokens` não mudam.
- O adaptador extrai os números e o modelo observado. O Runner grava a identidade e os horários. Uma única função de `runner/telemetry.py` lê os três formatos e deixa `null` o que não existia, sem derivar valores.

**Etapas.**

1. RED em `tests/providers/` e `tests/runner/`: sessão Claude simulada com dois modelos e as chaves exatas do registro novo.
2. Categorias, validade do cache e modelo observado nos adaptadores.
3. Identidade, configuração e horários no registro gravado pelo Runner.
4. Leitura dos três formatos.
5. Guia de operação, em Métricas e logs, e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Medição durante a sessão, cálculo de custo, mudança no estado da execução e ligação entre ciclos retomados.

**Estado atual.** Concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). R1 e R2 foram corrigidos: o registro confere identidade e horários no fluxo e na parada, e `runner.telemetry.load` lê os 73 registros locais dos três formatos anteriores sem erro. [Evidências](evidence/T023.md). Bloqueios: nenhum.

## T021 · agendador do sistema

**Objetivo.** Um comando imprime as definições de launchd e cron que chamam `tick` e verifica se elas podem funcionar sem pessoa. Nada é instalado. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T021/1-technical_planner.json), e o aceite, na [especificação](specs/fase-g-resiliencia.md#t021).

**Decisões do plano.**

- `schedule launchd`, `schedule cron` e `schedule check` aceitam `--project-dir` e `--harness`. Rodam pelo runtime, sem lock e sem gravar.
- A definição declara só `PATH` e `HOME`. O `PATH` traz os diretórios de Git, harness e Node, mais os do sistema. O do terminal não é copiado, porque pode passar do limite de tamanho do cron.
- No launchd, `StartCalendarInterval` a cada 15 minutos, porque `StartInterval` perde o disparo durante a suspensão. No cron, `*/15`.
- O log é `.git/flexus-runs/tick.log`, no projeto alvo, legível só pelo usuário.
- A verificação usa o ambiente da definição, não o do terminal. A assinatura é testada pelo próprio Git, com objetos em diretório temporário, sem terminal e com limite de tempo.

**Etapas.**

1. RED em `tests/worktrees/`: `schedule launchd` precisa sair com 0. Hoje sai com 2, porque o comando não existe.
2. Ambiente, comando e as duas definições, com comparação exata.
3. Verificação de Python, Git, harness, Node e assinatura.
4. Execução das duas definições com ambiente mínimo e harness simulado.
5. Guia de operação e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** Instalação, outros sistemas operacionais, opção de intervalo e rotação do log.

**Aceite manual.** Após a conclusão técnica, uma pessoa promove o runtime, instala o agendador e confirma, com o registro de eventos, que um ciclo atravessou uma janela real de cota.

**Estado atual.** T021 está em `DONE + ACEITE_PENDENTE`. A [revisão](handoffs/T021/4-reviewer.json) repetiu os testes do agendador em `00851ad`, conferiu o guia com `man launchd.plist` e `man 5 crontab` e exercitou `schedule` pela CLI, em worktrees temporários, com dependências, Git e harness ausentes. O [guia](DOGFOODING.md#agendador-do-sistema) explica a operação, e as [evidências](evidence/T021.md) trazem os testes por critério, as diferenças em relação ao plano e os limites. Bloqueios: nenhum. Próximo passo: uma pessoa promove o runtime, roda `schedule check`, instala o agendador e registra o aceite.

**Observações da revisão, que não impedem o aceite.**

- O guia diz que `--harness` só define o que verificar. Ele também define quais diretórios entram no `PATH` da definição. Se o ciclo usar outro harness, gere a definição de novo com ele, ou `tick` pode não o encontrar.
- A revisão não rodou `schedule check` com a chave real da pessoa, porque isso usa a credencial e pode abrir um pedido de senha ou biometria. O resultado da assinatura no ambiente real só será conhecido no aceite manual.
- A saída de `schedule check` sem as dependências do Python foi conferida pela CLI nesta revisão, mas os testes cobrem só a função.

## T020 · comando de retomada agendada

**Objetivo.** `tick` decide, sem LLM, se existe uma espera vencida e autorizada e continua só essa execução. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T020/1-technical_planner.json), e o aceite, na [especificação](specs/fase-g-resiliencia.md#t020).

**Decisões do plano.**

- `run --auto-resume N`, de 0 a 20, autoriza N retomadas automáticas no ciclo inteiro, de cota ou de provedor. O consumo é gravado com a adoção do estado, antes da sessão. Com `--resume`, a opção é recusada, como `--recoveries`.
- Só `waiting_quota` e `waiting_provider` são elegíveis. A decisão lê o estado, não o código de saída, e ocorre depois de aplicar um pedido pendente de pausa ou cancelamento.
- Cota com renovação informada: dois minutos de margem. Sem renovação: 15, 30, 60, 120, 240 e 240 minutos, e a sétima espera seguida exige uma pessoa. Provedor: o horário já gravado em T018.
- `tick` usa o caminho de `run --resume` e nunca passa `--now`, `--confirm-partial`, `--allow-overage` ou `--logs`.
- Sem execução elegível ou com o lock ocupado, sai com 0. Uma validação recusada sai com 1. Nos demais casos, vale o código do ciclo.
- Os eventos ficam em `flexus-runs/events.jsonl`, só com valores estruturados, e entram apenas quando diferem do último.

**Etapas.**

1. RED em `tests/worktrees/`: `tick` sem execução registrada precisa sair com 0 sem chamar o harness. Hoje sai com 2, porque o comando não existe.
2. Campo opcional no estado, `--auto-resume` e função de decisão com relógio simulado.
3. Comando `tick`, consumo na adoção e saída de quem perde o lock.
4. Eventos na transição.
5. Ensaio de três tarefas com duas janelas de cota, demais testes, guia de operação, ADR 0018 e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`.

**Fora da entrega.** O agendador do sistema é de T021, os demais eventos, de T025, e a exibição em `status`, de T028.

**Estado atual.** T020 está em `DONE`. A [revisão](handoffs/T020/5-reviewer.json) reproduziu o RED em `19b2b18`, repetiu os sete gates em `7ae17a8` e aplicou seis mutações em uma cópia, com cinco detectadas. O teste de `tick` simultâneos, que teve corridas na primeira entrega, passou 40 vezes seguidas. O [ADR 0018](adr/0018-retomada-agendada.md) registra a decisão, o [guia](DOGFOODING.md#retomada-agendada) explica a operação, e as [evidências](evidence/T020.md) trazem os testes por critério, as diferenças em relação ao plano e os limites. Bloqueios: nenhum. Próximo passo: uma pessoa decide sobre a promoção do runtime, da qual `tick` depende no dogfooding. T021 está liberada.

**Observações da revisão, que não impedem o aceite.**

- Nenhum teste percebe se `Execution.adopt` gravar o estado antes do evento `resume`. Uma sonda pela CLI, com `events.jsonl` em link simbólico, confirmou que o código atual sai com 1, sem sessão e sem mudar o estado. Com a ordem trocada, a unidade seria gasta sem sessão. O caso pode entrar nos testes de T021.
- Uma sessão pode criar ou aumentar `cycle.auto_resume` no estado, até 20. O ADR 0018 registra essa exceção ao ADR 0014 e continua proposto. A pessoa deve considerá-la ao promover o runtime.
- O gate `worktrees` levou 428 segundos nesta revisão, com outros testes em paralelo, e cresce a cada tarefa da fase G.

## T019 · pausa, cancelamento e consulta

**Objetivo.** Uma pessoa pausa, cancela e consulta a execução durante o ciclo, sem disputar o lock. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T019/1-technical_planner.json), e o aceite, na [especificação](specs/fase-g-resiliencia.md#t019).

**Decisões do plano.**

- `pause` e `cancel` gravam um pedido em `.git/flexus-state/request.json`. Só quem tem o lock altera o estado: o ciclo ativo ou, com o lock livre, o próprio comando.
- O ciclo confere o pedido antes de abrir cada sessão. `pause --now` e `cancel` também enviam `SIGTERM` ao Runner registrado, pelo caminho de T016. Nos dois casos, o código de saída é 130.
- `paused` e `cancelled` já existem no schema. Entram só o formato do pedido e um campo opcional com o processo do Runner, na versão 0.1.0.
- Pausar uma espera mantém a causa e o horário. Com execução pausada, `run` sem `--resume` é recusado, mesmo com a tarefa em `TODO`.
- `cancel` não limpa a árvore nem muda o backlog. Ele lista commits, alterações locais e o que a pessoa precisa decidir.
- `status` é atendido sem abrir o lock e sem atualizar o índice do Git.

**Etapas.**

1. RED em `tests/worktrees/`: `status` durante uma sessão ativa precisa sair com 0 e mostrar a tarefa. Hoje sai com 1 e `O runtime está ocupado`, conferido contra o ciclo desta tarefa.
2. Pedido atômico e aplicação única ao estado.
3. Conferência antes de cada sessão, processo do Runner e encerramento imediato.
4. Comandos `pause`, `cancel` e `status`, com `--project-dir`.
5. Recusa da retomada e do cancelamento enquanto o grupo da sessão anterior estiver ativo, pendência de T016.
6. Demais testes, guia de operação, ADR 0017 e evidência.

**Fora da entrega.** A retomada automática é de T020, o motivo do cancelamento, de T030, e o acompanhamento contínuo, de T028.

**Estado atual.** T019 está em `DONE`. A [revisão](handoffs/T019/4-reviewer.json) reproduziu o RED em `52b8e39`, repetiu os sete gates em `3cb6e99` e aplicou 19 mutações em cópias, com 17 detectadas. O [ADR 0017](adr/0017-pausa-cancelamento-e-consulta.md) registra a decisão, o [guia](DOGFOODING.md#pausa-cancelamento-e-consulta) explica a operação, e as [evidências](evidence/T019.md) trazem os testes por critério, as diferenças em relação ao plano e os limites. Bloqueios: nenhum. Próximo passo: T020, liberada por T018 e T019. Os comandos só valem no dogfooding depois que uma pessoa promover o runtime.

**Observações da revisão, que não impedem o aceite.**

- Duas proteções não têm teste próprio: a conferência da identidade do Runner antes do `SIGTERM`, em `control`, e a do grupo ativo em `Execution.apply`, usada quando `run` encontra um `cancel` pendente. A revisão conferiu as duas pela CLI, com harness simulado, e o comportamento está correto. Os casos podem entrar nos testes de T020.
- Se o Runner cair durante uma tentativa aberta com `--resume --now`, um `pause` posterior volta a aplicar o horário da espera anterior. A retomada é recusada com `espera por None até ...` e continua com `--now`. Sem o `pause`, ela não exige o horário. T020 precisa considerar esse caso ao ler `wait`.
- Uma sessão que esgota a cota com `pause` pendente termina em `paused`, como previsto, mas o ciclo sai com 3. O guia diz que o ciclo pausado sai com 130. T020 deve decidir pelo estado, não pelo código.
- `status` informa que o Runner não está ativo quando o estado não traz o campo `runner`. Isso ocorre com um ciclo iniciado por runtime anterior a T019, como o desta tarefa, consultado pelo checkout de desenvolvimento. Nesse caso, a mensagem correta é que a atividade não foi verificada.
- Em `control`, o texto da recusa por sessão ativa é montado duas vezes com a mesma expressão. Uma variável basta.

## T018 · espera de cota e de provedor

**Objetivo.** Cota esgotada ou provedor indisponível encerra o ciclo em espera, com o lock livre e código próprio. `run --resume` continua no horário, sem gastar recuperação. Os critérios, as verificações e os arquivos estão no [handoff do planner](handoffs/T018/1-technical_planner.json), e o aceite, na [especificação](specs/fase-g-resiliencia.md#t018).

**Decisões do plano.**

- `waiting_quota` e `waiting_provider` já existem no schema do estado. Entra só um campo opcional com provedor, horário e número de esperas seguidas, na versão 0.1.0.
- As duas esperas saem com código 3. O 2 já indica pendências.
- Cota sem horário informado também espera, e a retomada fica liberada. O intervalo automático desse caso é de T020.
- Provedor: 5, 10, 20, 40, 60 e 60 minutos. A sétima falha seguida para o ciclo com `no_progress`. Uma sessão que termina de outro modo zera a contagem.
- Antes do horário, `--resume` recusa com o tempo restante, inclusive em dry-run. `--now` permite a tentativa e exige `--resume`.

**Etapas.**

1. RED em `tests/worktrees/`: cota simulada precisa sair com 3 e gravar `waiting_quota`. Hoje sai com 1 e grava `stopped`.
2. Campo da espera no estado e transição única para espera ou parada.
3. Recusa antes do horário, `--now` e código de saída na CLI.
4. Trabalho parcial de uma espera tratado como parada de horário conhecido, e resumo sem contar parada humana.
5. Demais testes, guia de operação, ADR 0016 e evidência.

**Fora da entrega.** O processo ativo no grupo após a queda do Runner, observado na revisão de T016, fica para T019, que já encerra a sessão. O `codex exec` sem rede, que não termina, exige um prazo por sessão, fora do aceite de T018, e fica registrado como limite.

**Estado atual.** T018 está em `DONE`. A [revisão](handoffs/T018/5-reviewer.json) reproduziu o RED em `32edfb8`, repetiu os sete gates em `d2526c6` e aplicou 16 mutações em cópias, com 15 detectadas. O [ADR 0016](adr/0016-espera-de-cota-e-provedor.md) registra a decisão, o [guia](DOGFOODING.md#espera-de-cota-e-de-provedor) explica a operação, e as [evidências](evidence/T018.md) trazem os testes por critério e os limites. Bloqueios: nenhum. Próximo passo: promover o runtime, se a pessoa autorizar, e seguir para T019, que com T018 libera T020.

**Observações da revisão, que não impedem o aceite.**

- A mutação não detectada retira de `Execution.wait`, em `runner/state.py`, a limpeza do campo `wait`. O fechamento do ciclo já faz essa limpeza, então a linha é redundante e pode sair quando o arquivo mudar.
- A revisão conferiu pela CLI, com harness simulado, dois casos sem teste próprio: a espera `waiting_provider` no Codex, com `--now`, e o código 1 quando a espera não pode ser gravada. Também conferiu as duas esperas no tester e no reviewer. Os casos da CLI podem entrar nos testes de T020.
- O ADR 0016 continua como proposto. Atualize o estado quando o arquivo mudar.

## T016 · trabalho parcial e sessão órfã

**Objetivo.** Retomar o papel interrompido a partir de HEAD, com o trabalho parcial disponível para consulta em uma ref Git e com uma única sessão ativa no projeto. T015 está concluída. Os critérios, as verificações e os arquivos previstos estão no [handoff do planner](handoffs/T016/1-technical_planner.json).

1. O tester reproduz a recusa atual de `run --resume` em um worktree temporário. Um arquivo novo deixado pelo harness antes de uma parada conhecida deve ficar acessível pela ref à sessão retomada.
2. O developer estende o estado de execução e o lançamento comum aos dois harnesses para identificar o processo, tratar os sinais e verificar se a sessão anterior continua ativa.
3. Na retomada, o Runner confere a origem e o horário das alterações, pede confirmação quando necessário, grava e verifica a ref e só então limpa os caminhos preservados. O prompt recebe a ref quando o papel e a tentativa coincidem.
4. Validar falhas de gravação, interrupções e prompts com Git e processos reais em fixtures. Documentar no guia de operação a confirmação e os comandos de consulta e remoção manual.

**Estado atual.** T016 está em `DONE`. A [terceira revisão](handoffs/T016/12-reviewer.json) confirmou as correções de R5 a R7 e aprovou a entrega. O [ADR 0015](adr/0015-preservacao-da-tentativa.md) registra a decisão, o [guia](DOGFOODING.md#retomada) explica a confirmação e as refs, e as [evidências](evidence/T016.md) trazem os testes por critério e os limites. Bloqueios: nenhum. Próximo passo: promover o runtime, se a pessoa autorizar, e seguir para T018.

**Observações da revisão, que não impedem o aceite.**

- Se o Runner cair e o lançador do harness for encerrado à parte com `SIGKILL`, o processo de trabalho pode continuar ativo sem o lock, e a prévia da retomada libera nova sessão. Um lançador em Node, como o do Codex, não repassa o lock ao filho. O caso foi reproduzido com harness simulado. Até a correção, confira os dois processos antes de retomar. A correção prevista é recusar a retomada enquanto houver processo ativo no grupo registrado, com `group_active`, em T018 ou T019.
- Nenhum teste interrompe um papel posterior depois que o papel retomado foi aceito. O código não passa a ref a esse papel, conferido à mão, mas retirar as duas proteções, em `runner/delivery.py` e `runner/state.py`, não faz nenhum teste falhar.
- Com `flexus.yaml` ignorado e um documento de `paths` trocado por diretório, `--resume --confirm-partial` recusa sem alterar nada. Uma pessoa precisa desfazer a troca antes de retomar.
- `flexus.yaml` versionado como link simbólico não é aceito na retomada. O ciclo inicial também para com ele, no RED, então não houve regressão.
- Um sinal repetido durante a saída pode trocar o código 130 por 254. O harness termina e o estado registra `interrupted` do mesmo modo.
- O ADR 0015 continua como proposto e diz que o sinal encerra só o filho aberto pelo Runner. Desde R5, encerra o grupo. Atualize o texto e o estado quando o arquivo mudar.
- O commit `2a399a5` ampliou o texto de autorização de `git add` e de commits assinados em `AGENTS.md`, nas instruções do executor e nos padrões locais. O texto atribui a ampliação à pessoa responsável, e a revisão não tem como comprovar isso pelo Git. Confirme antes da promoção.

## T015 · retomada explícita por etapa

O plano completo está no [handoff do planner](handoffs/T015/1-technical_planner.json), e o aceite, na [especificação](specs/fase-g-resiliencia.md#t015).

**Objetivo.** `run --resume` continua o ciclo registrado em uma sessão nova do papel interrompido, sem repetir plano, RED ou implementação já aceitos.

**Decisões do plano.**

- O fluxo é percorrido de novo sobre os handoffs aceitos, lidos do Git, e só abre sessão na etapa pendente. Não há um segundo fluxo para a retomada.
- Todas as conferências vêm antes de gravar. Uma recusa deixa o estado intacto.
- O estado não dispensa gates: eles são repetidos no HEAD. Uma revisão aprovada só vale no processo que a recebeu, então uma interrupção na verificação final reabre o reviewer.
- Seleção, limites e harness vêm do estado. O estado não autoriza custo nem captura, então `--allow-overage` e `--logs` precisam ser repetidos com `--resume`.
- No consumidor, gates e regras locais continuam vindo do commit inicial do ciclo, e não do HEAD.
- Refs do Runner guardam o commit inicial do ciclo e de cada tarefa, o aceite de cada etapa e a verificação final. O estado não escolhe nenhum deles.

**Etapas.**

1. RED em `tests/worktrees/`: parar no gate do developer e retomar precisa abrir só developer e reviewer. Em uma cópia temporária, falha hoje com `unrecognized arguments: --resume`.
2. Leitura e adoção do estado, conferência das etapas e dos commits não aceitos.
3. Fluxo e ciclo a partir da posição registrada, com fila, limites e pendências.
4. CLI: `--resume`, dry-run, recusas e aviso de execução retomável.
5. Demais testes, ADR 0014, guia de operação, workflow, instrução do executor e evidência.

**Runtime.** Promovido depois de T015, com T008, T013, T014, T043 e os papéis em inglês. O ciclo já grava o estado usado por `--resume`. As [métricas](metrics/2026-12-12-t043-e-t015.md) de T043 e T015 trazem a comparação de custo e qualidade.

**Estado atual.** As cinco etapas estão feitas. A [primeira revisão](handoffs/T015/4-reviewer.json) pediu correção, e a [segunda](handoffs/T015/6-reviewer.json) aprovou. O [ADR 0014](adr/0014-retomada-por-etapa.md) registra as decisões, o [guia](DOGFOODING.md#retomada) explica a retomada, e as [evidências](evidence/T015.md) trazem os testes por critério, os achados das duas revisões, as diferenças em relação ao plano e os limites. A segunda revisão reproduziu o RED em `f643f38`, repetiu os sete gates e aplicou 11 mutações em cópias. Dez foram detectadas. A restante omite `red`, `approved_commit`, `correction` e `corrections_left` ao completar o registro pela ref. O código grava esses campos corretamente, e a retomada não decide por eles, mas falta uma asserção, que pode entrar em T016. Próximo passo: T016.

**Correção feita.**

- R1: o Runner grava `refs/flexus/accepted/Txxx/N-papel` a cada aceite, antes do estado, e a retomada exige que refs e registro coincidam. Uma queda entre as duas gravações é completada pela ref, sem repetir a sessão.
- R2: um teste interrompe uma tarefa posterior a uma espera humana e a uma dependente pulada e confere o código 2 e as pendências. O código não mudou.

**Arquivos e gates.** Lista no handoff. Gates obrigatórios do runtime na etapa task. Bloqueios: nenhum.

## T043 · declaração de alterações em testes

O plano completo está no [handoff do planner](handoffs/T043/1-technical_planner.json), e o aceite, na [especificação](specs/fase-g-resiliencia.md#t043).

**Objetivo.** O Runner informa pelo Git quais testes mudaram em cada etapa. O agente só justifica, e a revisão avalia todo o histórico da tarefa.

**Decisões do plano.**

- O histórico é a união das etapas aceitas, calculada por uma função que recebe o formato de `roles` do estado. T015 usa a mesma função.
- Repetir um teste já justificado em etapa aceita gera aviso. Teste sem justificativa e outros excedentes continuam recusados, com motivo separado.
- Os schemas do handoff e do estado não mudam.

**Etapas.**

1. RED em `tests/runner/test_delivery.py`: o cenário de T008 precisa chegar à segunda revisão sem recuperação. Em uma cópia temporária, ele para hoje na segunda sessão do developer.
2. Função do histórico e lista única de etapas aceitas em `runner/delivery.py`.
3. Commit inicial do papel e testes já justificados nos prompts, e nova conferência da declaração.
4. Histórico por teste no prompt do reviewer.
5. Demais testes, instruções dos papéis, workflow, guia de operação, ADR 0013 e evidência.

**Estado atual.** As cinco etapas estão feitas. O [ADR 0013](adr/0013-declaracao-de-testes-alterados.md) registra as decisões, e as [evidências](evidence/T043.md) trazem os testes por critério e os limites. T015 reconstrói o histórico com `altered_tests`, em `runner/delivery.py`. A revisão reproduziu o RED em `2deb1f0`, repetiu as suítes `runner`, `providers`, `config` e `worktrees` e detectou 16 mutações em cópias. Próximo passo: T015.

**Observação da revisão, que não impede o aceite.** Um teste removido em uma etapa aceita e recriado em outra chega à revisão só como remoção, limite já registrado nas evidências. Como a linha não traz o intervalo da recriação, o reviewer precisa ler também o arquivo atual. Se o autor declarar o teste recriado, o aviso diz que ele não foi alterado na etapa.

**Arquivos e gates.** Lista no handoff. Gates obrigatórios do runtime na etapa task. Bloqueios: nenhum.

## T014 · causa das interrupções

O plano completo está no [handoff do planner](handoffs/T014/1-technical_planner.json), e o aceite, na [especificação](specs/fase-g-resiliencia.md#t014).

**Objetivo.** Dar a cada parada uma causa da lista da fase G, para que cota esgotada não pareça falha de implementação. Esperar, repetir e agendar ficam para T018 e T020.

**Decisões do plano.**

- Cada adaptador classifica os próprios erros. O Claude Code informa a categoria em campo estruturado. O Codex só informa texto, comparado pelo início da mensagem de erro.
- Causa ausente ou fora da lista é `unknown` e para o ciclo. Recusa de permissão prevalece sobre as demais.
- O registro da sessão ganha causa, renovação em UTC, limite e uso excedente. O estado guarda só a causa até T018.
- Uso excedente pago impede a sessão seguinte, com causa `permission`. A opção `run --allow-overage` é a autorização explícita.
- O que volta ao papel com `--recoveries` não muda.

**Etapas.**

1. RED em `tests/worktrees/`: cota simulada precisa deixar a causa `quota` no estado.
2. Lista de causas no contrato e classificação nos dois adaptadores.
3. Causa em cada parada do Runner, no registro e no estado.
4. Barreira do uso excedente e opção de autorização.
5. Testes por causa, ADR, guia de operação, especificação e evidência.

**Estado atual.** As cinco etapas estão feitas. O [ADR 0012](adr/0012-causa-das-interrupcoes.md) registra as decisões, o [guia](DOGFOODING.md#causa-da-parada) traz a tabela de causas e `--allow-overage`, e as [evidências](evidence/T014.md) trazem a origem das amostras, os testes alterados e os limites. A revisão repetiu as suítes `providers`, `runner` e `worktrees` e detectou 17 mutações em uma cópia.

**Observações da revisão, que não impedem o aceite.**

- O uso excedente é lembrado só durante a execução. Um novo `run` sem `--allow-overage` abre a primeira sessão mesmo que o anterior tenha parado por esse motivo. T015 e T020 precisam considerar a causa gravada antes de continuar.
- No Claude Code, um aviso de limite com outro `status` depois do `rejected` apaga horário e limite. A causa continua `quota` se houver `error: rate_limit`. T018 precisa aceitar cota sem horário.

**Plano conferido.** O plano da tentativa anterior foi mantido, porque `providers/` e `runner/` não mudaram desde então. Ele agora usa a amostra abaixo no RED e nos testes do adaptador. O horário dela já passou, então o teste que confere a renovação precisa fixar o relógio.

**Amostra real de cota.** Sessão do tester em 2026-12-12 06:29 UTC, Claude Code 2.1.345. A CLI saiu com 1 em 2 s, sem tokens. O histórico da sessão registrou `error: rate_limit`, `apiErrorStatus: 429`, `apiError: usage_limit_reached` e `rate_limit_info` com `status: rejected`, `resetsAt: 1797063000` (segundos UTC), `rateLimitType: five_hour`, `overageStatus: rejected`, `overageDisabledReason: org_level_disabled` e `isUsingOverage: false`. O texto foi `You've hit your 5-hour limit · resets 5:10am (America/Sao_Paulo)`. O Runner confirmou o texto do erro e o código de saída. A forma exata do evento em `stream-json` não foi gravada.

**Limites conhecidos.** A amostra acima vem do histórico da sessão, não do fluxo de eventos. Sem o evento, `error: rate_limit` ainda resulta em `quota`, sem horário nem limite. Sem rede, o `codex exec` observado ficou tentando reconectar e não terminou em 45 s, o que T018 precisa tratar.

**Arquivos e gates.** Lista no handoff. Gates obrigatórios do runtime na etapa task. Bloqueios: nenhum.

## T013 · estado persistente da execução

O plano completo está no [handoff do planner](handoffs/T013/1-technical_planner.json), e o aceite, na [especificação](specs/fase-g-resiliencia.md#t013).

**Objetivo.** Gravar a cada transição o que é necessário para retomar e validar um ciclo, sem mudar o comportamento de uma execução sem interrupção. Ler o estado para retomar fica para T015.

**Decisões do plano.**

- O estado fica em `.git/flexus-state/current.json`, no diretório Git comum do projeto alvo. As tentativas anteriores ficam arquivadas ao lado. `flexus-runs` continua só com métricas e logs.
- O arquivo guarda commits, caminhos e valores de listas fechadas. O texto do RED e dos achados continua somente nos handoffs commitados.
- O estado começa quando a tarefa vai abrir. Uma execução recusada antes disso preserva o estado da interrupção anterior.
- T013 registra apenas as causas que os erros atuais já distinguem. As demais ficam `unknown` até T014.

**Estado atual.** `runner/state.py` grava o estado, o ciclo e a entrega por papéis registram cada transição, e o controlador liga os dois. O [ADR 0011](adr/0011-estado-da-execucao.md) registra as decisões, e o [guia](DOGFOODING.md#estado-da-execução) explica a consulta e um estado recusado. As diferenças em relação ao plano e os limites estão nas [evidências](evidence/T013.md). Bloqueios: nenhum.

**Correção feita.** R1, do [parecer](handoffs/T013/4-reviewer.json): `test_state_is_private_and_holds_no_text_of_agents_gates_or_errors` proibia `401`, que podia surgir por acaso em um hash. O teste agora usa o marcador `ERRO-DA-API`, que não ocorre em hash, PID ou caminho. A implementação não mudou. Na nova revisão, os gates da etapa task passaram, o teste corrigido passou em oito repetições e falhou quando a mensagem do erro foi gravada no estado.

**Observações da revisão, que não impedem o aceite.**

- Em um ciclo com várias tarefas, o arquivo de uma tarefa concluída fica com `state: running`, porque `state` descreve o ciclo no momento do arquivamento. O desfecho da tarefa está em `stage`. O [guia](DOGFOODING.md#estado-da-execução) só explica `running` para o estado atual.
- Nenhum teste cobre a recusa de `flexus-state` como link simbólico nem a chamada a `fsync`. As duas proteções estão no código.

## Situação de T008

**Conclusão.** A entrega vai de `9d4f12f` a `768f6a8` e continua válida em `24b7a4d`. Os commits entre os dois são de outras tarefas, já revisadas, e de planejamento. A segunda revisão repetiu as suítes `config`, `runner` e `worktrees` nos dois commits e o ensaio completo em `24b7a4d`, com o mesmo resultado da [evidência](evidence/T008.md). Mutações em uma cópia confirmaram os testes das proteções, com a exceção abaixo.

**Observações da revisão, que não impedem o aceite.**

- Em `test_catalog_without_a_required_task_gate_is_refused`, o catálogo só com gate de release é recusado pelo formato de lista, não pela falta de gate na etapa task. A regra funciona com um catálogo no formato de objeto, conferido à mão. Sem ela, o executor de gates ainda para o ciclo antes da primeira sessão, e só o dry-run deixaria passar. Corrija o caso quando o arquivo mudar.
- O texto de [PILOT](PILOT.md#duas-entradas) para o `AGENTS.md` do consumidor cita uma regra local de não assinar commits, que não existe lá. A pessoa decide isso em T012. Os esforços propostos também são anteriores à mudança em [flexus.yaml](../flexus.yaml).
- `validate_split` exige que a continuação não exista no backlog inicial. A divisão é válida desde `9d4f12f`, mas seria recusada em um ciclo iniciado agora, porque T012 já existe. T015 precisa comparar com o commit inicial da tarefa ao retomar.

**Por que parou antes da revisão.** `test_changes`, no [handoff do developer](handoffs/T008/5-developer.json), cita `tests/config/test_configuration.py`, que não mudou na correção. A supervisão conferiu pelo Git que a declaração só sobra: o arquivo mudou na primeira entrega, foi avaliado na [primeira revisão](handoffs/T008/4-reviewer.json), e nenhum teste alterado na correção ficou sem justificativa. [T043](specs/fase-g-resiliencia.md#t043) corrige o contrato.

**Depois de T008.** T012 depende de ações de uma pessoa, e T009 depende de T012. O runtime promovido depois de T015 já inclui o código de T008.

**Papéis.** [flexus.yaml](../flexus.yaml) passa o tester para esforço `medium` e o developer para o modelo `reasoning` com esforço `low`. Planner e reviewer continuam em `reasoning`, `high`.

**Próximo passo.** Entregar a retomada automática após o fim da cota, nesta ordem: T016, T018, T019, T020 e T021. [T043](specs/fase-g-resiliencia.md#t043) já corrigiu o contrato de `test_changes` que parou T008. Até a promoção após T016, o runtime ativo mantém a regra antiga: na correção dirigida, declare somente os testes alterados nessa etapa. As [especificações](specs/README.md) das fases G a J já estão em `main`. Por decisão de uma pessoa, T013, T014 e T027 não dependem mais de T008. A promoção está prevista após T016 e após T020, conforme o [roadmap](ROADMAP.md#promoções).

## Contexto de T008

O plano completo está no [handoff do planner](handoffs/T008/1-technical_planner.json). Ele retoma o da segunda tentativa, encerrada durante o developer para trocar o modelo e o esforço dos papéis.

**Objetivo.** Executar o ciclo por papéis no Meeting Copilot com runtime fixado e gates do produto, com rollback verificado, checklist de release e comparação com baseline equivalente.

**Situação encontrada.**

- `run` só executa no próprio Flexus. O consumidor usa o wrapper da fase A, sem papéis, gates ou métricas.
- O agente simulado dos testes depende de arquivos do Flexus. O tester o adapta ao consumidor junto com o RED.
- A autorização de assinatura vale para o Flexus, mas está no workflow, que o ciclo levaria ao prompt do consumidor.
- O checkout do consumidor fica fora da área de escrita das sessões. O ensaio usa um clone temporário.
- T038 está `BLOCKED` sem espera humana no consumidor e impede qualquer seleção, nas duas entradas.
- Em clone de `0843302`, com Node 26, `npm run verify` passou em 45 s, com 1.177 testes aprovados e 35 ignorados. Com o Node 20, primeiro no `PATH` desta máquina, os testes falham. `verify:swift` não roda dentro da sandbox da sessão, então o ensaio declara os perfis sem `swift` e o registra como não executado. Esses resultados são da primeira tentativa.

**Estado atual.** O developer respondeu aos oito achados do [parecer](handoffs/T008/4-reviewer.json) no [handoff](handoffs/T008/5-developer.json). Novos testes cobrem perfis, `paths.progress` e a seção de commits assinados. O ensaio em clones do Flexus e do Meeting Copilot em `0843302`, com Node 26 e agente simulado, executou os gates npm reais, recusou o consumidor após a promoção, aceitou-o após o rollback e parou em uma falha introduzida. [PILOT](PILOT.md) traz a configuração, o checklist e o protocolo de comparação. O [ADR 0010](adr/0010-execucao-em-consumidor.md) registra a decisão. T012 recebe o que depende de uma pessoa, e T008 tem `[CONTINUA:T012]`. Os limites estão em [evidências](evidence/T008.md). Bloqueios novos: nenhum.

**Etapas.**

1. RED em `tests/worktrees/` para `run --project-dir`. Feito pelo tester, com o caso descrito acima.
2. Versão do runtime fixada em `flexus.yaml` do consumidor e ciclo executado na raiz dele, com seu catálogo e suas regras locais. A autorização de assinatura passa para os padrões locais do Flexus, com o mesmo texto.
3. Ensaio em clones temporários com agente simulado, gates reais, troca de versão e rollback. Feito, com o script [T008-ensaio.py](evidence/T008-ensaio.py).
4. Proposta de configuração, checklist de release e protocolo de comparação em [PILOT.md](PILOT.md).
5. Divisão da tarefa: T008 entrega a parte verificável, e a continuação T012 recebe o que depende de uma pessoa. T009 passa a depender de T012.

**Arquivos e gates.** Controlador, configuração, testes e documentos listados no handoff. Gates obrigatórios do runtime na etapa task.

**Dependem de uma pessoa, na continuação.** Promover a versão de T008, autorizar a escrita e a assinatura de commits no consumidor, decidir T038, autorizar o custo das execuções com modelo real e executar a comparação. O aceite físico segue nas tarefas do consumidor.

**Pontos em aberto de T007.**

- Parar em toda recusa, mesmo com resultado válido, pode interromper uma entrega em que o agente contornou a recusa por um caminho permitido. Avalie a frequência no piloto.
- A comparação de falhas ignora durações. Duas asserções que só diferem em um valor como `3 s` contam como a mesma falha e param o ciclo.
- O mascaramento por formato não reconhece nomes como `aws_secret_access_key` ou `DB_PASSPHRASE` quando o valor não está no ambiente do Runner. Revise o arquivo de `--logs` antes de compartilhar.
- O total de paradas que exigem uma pessoa não conta `DONE + ACEITE_PENDENTE`, que aparece nas pendências do ciclo.

Mantenha `scripts/run-codex-tasks.py` e sua suíte idênticos a `v0.1.0`, porque o piloto fixa o hash.
