# Estado e handoff

T013 está concluída e aprovada na [segunda revisão](handoffs/T013/6-reviewer.json). T014 está concluída e aprovada na [revisão](handoffs/T014/4-reviewer.json). T043 está concluída e aprovada na [revisão](handoffs/T043/4-reviewer.json). T015 está concluída e aprovada na [segunda revisão](handoffs/T015/6-reviewer.json). T016 está concluída e aprovada na [terceira revisão](handoffs/T016/12-reviewer.json). T018 está concluída e aprovada na [revisão](handoffs/T018/5-reviewer.json). T019 está concluída e aprovada na [revisão](handoffs/T019/4-reviewer.json). T020 está concluída e aprovada na [revisão](handoffs/T020/5-reviewer.json). T021 está concluída e aprovada na [revisão](handoffs/T021/4-reviewer.json), com aceite manual pendente. T023 está concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). T008 está concluída e aprovada na [segunda revisão](handoffs/T008/6-reviewer.json), e o que depende de uma pessoa está em T012. Por decisão de uma pessoa em 2026-12-14, a próxima etapa é a linha de base de telemetria (H1), na [ordem de execução](ROADMAP.md#ordem-de-execução) do roadmap. T024 está concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). T032 está concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). T026 está concluída e aprovada na [revisão](handoffs/T026/4-reviewer.json). T025 está concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json). T027 está concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). T030 está concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). T031 está em andamento. T031 está concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). T047 está concluída e aprovada na [segunda revisão](handoffs/T047/5-reviewer.json). T033 está concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json). T034 está concluída e aprovada na [terceira revisão](handoffs/T034/10-reviewer.json). T051 está concluída e aprovada na [segunda revisão](handoffs/T051/6-reviewer.json), com a seção em `docs/history/progress/T051.md`. T049 está concluída e aprovada na [segunda revisão](handoffs/T049/7-reviewer.json), com a seção em `docs/history/progress/T049.md`. T050 está concluída e aprovada na [revisão](handoffs/T050/5-reviewer.json), com a seção em `docs/history/progress/T050.md`. T052 está concluída e aprovada na [revisão](handoffs/T052/4-reviewer.json). T035 está em andamento.

## T035 · Context Builder por papel

**Objetivo.** Montar, com o recurso ligado, um pacote inicial determinístico por papel, com manifesto e limite de tamanho, sem cortar as regras obrigatórias. Desligado, o prompt fica igual. Os critérios `C1` a `C6`, as verificações e os arquivos estão no [handoff do planner](handoffs/T035/1-technical_planner.json), e o aceite, na [especificação](specs/fase-i-contexto.md#t035).

**Decisões do plano.**

- Módulo novo `runner/context.py`, chamado por `pinned_prompt` em `scripts/flexus-worktree.py` só quando o ciclo foi aberto com `run --context-builder`. A opção fica em `cycle.context_builder` do estado, vale na retomada e é recusada junto com `--resume`, como `--purpose`. Não entra em `flexus.yaml`, que uma sessão pode alterar.
- As regras continuam no prompt como hoje. O pacote vem depois delas e o manifesto as lista como obrigatórias, fora do limite. O limite vale só para os itens do papel, em bytes UTF-8 do conteúdo incluído.
- O pacote lê o commit do HEAD com `git`, a partir de `task.base` e das etapas aceitas em `task.roles` do estado. Trechos curtos por símbolo, localizado por texto, ou o arquivo inteiro. O que não cabe vira referência com caminho, símbolo e intervalo, com aviso.
- Caminho absoluto, fora do projeto, `.env`, ignorado pelo Git, link simbólico ou ausente no commit nunca é lido e aparece como aviso. Todo texto incluído passa por `telemetry.mask`.
- O requisito original e os fatos do reviewer continuam nos blocos de T034, sem duplicar.

**Etapas.**

1. Extrair de `Flow._requirement` para `runner/prompt.py` a busca da linha da tarefa e das seções ligadas, sem mudar o comportamento.
2. Criar `runner/context.py` com o pacote por papel, o manifesto, o limite e as recusas de caminho.
3. Ligar o pacote em `pinned_prompt` pela opção `--context-builder`, gravada no estado. Incluir `runner/context.py` em `EXECUTION` e em `RUNTIME_CODE`.
4. ADR 0022, índice de decisões e seção no guia de configuração.
5. Evidência e mover a seção de T052 para `docs/history/progress/T052.md` sem alterar o texto, para o gate `progress` passar.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, os `worktrees-*`, `dependencies` e `progress`. RED esperado no gate `runner`, por `tests/runner/test_context.py`.

**Fora da entrega.** Validade, invalidação e tentativas abandonadas (T036), comando do experimento e registro da condição (T048), persistência dos manifestos, campo em `flexus.yaml`, busca semântica, índice e reuso entre tarefas.

**Estado atual.** Plano registrado e RED do tester em `tests/runner/test_context.py`. Developer: `runner/context.py` com `build`, `Rule` e `LIMIT`; `task_row` e `linked_sections` extraídos para `runner/prompt.py` e usados em `Flow._requirement`; `run --context-builder` em `scripts/flexus-worktree.py`, gravado em `cycle.context_builder` e recusado com `--resume`. ADR [0022](adr/0022-pacote-de-contexto-por-papel.md), seção no [guia de configuração](CONFIGURATION.md#context-builder) e [evidências](evidence/T035.md). Seção de T052 movida para `docs/history/progress/T052.md`. Aguarda revisão.
