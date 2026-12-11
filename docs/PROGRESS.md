# Estado e handoff

T007 em andamento, executada pelo runtime `cc5c4ee`, que já contém T004, T005 e T006. É a primeira tarefa entregue por papéis.

**Objetivo.** O ciclo recupera uma falha corrigível quando o operador autorizou sessões extras, para quando a falha se repete sem progresso ou quando uma permissão foi recusada, e registra métricas por papel sem expor dados.

**Plano resumido.** [Critérios e verificações completos](handoffs/T007/1-technical_planner.json).

1. `run --recoveries N` autoriza até N sessões extras por tarefa. O padrão é 0 e mantém a parada atual.
2. Falha corrigível de planner, tester ou developer volta ao mesmo papel em sessão nova. Parecer inválido, arquivo fora do papel, árvore suja, erro do harness, gate bloqueado e recusa de permissão param o ciclo.
3. A mesma falha repetida no papel para o ciclo, mesmo com autorização restante. Commits e estado `IN_PROGRESS` ficam preservados.
4. Métricas por sessão e por papel ficam fora da árvore, no diretório Git comum, sem texto livre. A saída bruta de agentes e gates sai do terminal do ciclo e só é gravada com `--logs`, em arquivo privado e com segredos conhecidos mascarados.

**Arquivos previstos.** `runner/delivery.py`, `runner/gates.py`, `runner/telemetry.py`, `providers/`, `scripts/flexus-worktree.py`, testes correspondentes, instruções do executor, ADR 0009, guias e evidência.

**Gates.** Os obrigatórios do runtime. Todos passaram no commit inicial.

**Possíveis bloqueios.** Nenhum impede o início. O ensaio usa sessões simuladas. Uma recuperação com modelo real tem custo e depende de autorização.

Mantenha `scripts/run-codex-tasks.py` e sua suíte idênticos a `v0.1.0`, porque o piloto fixa o hash. A promoção desta entrega ao runtime cabe a uma pessoa, conforme o [guia de operação](DOGFOODING.md).
