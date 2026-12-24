# 0034 · achados que não bloqueiam vão para um backlog

**Estado.** Proposto.

**Contexto.** Qualquer achado acima de `note` devolvia a tarefa ao developer. Das 23 reprovações com severidade registrada, 20 não tinham achado `high` ([especificação](../specs/fase-j-perfis.md#t076)).

**Decisão.** O handoff 0.4.0 separa o que bloqueia do que só precisa de registro.

- **Severidade.** Só `high` bloqueia, com a consequência concreta em `consequence`. `changes_requested` exige um `high`, e `approved` aceita `medium`, `low` e `note`, sem critério `not_proven`, teste recusado ou exceção recusada. `missing_coverage` só é `high` com o critério `not_proven`. Um achado que persiste não perde severidade.
- **Correção.** O developer recebe só os `high`. A revisão seguinte responde a todos os achados da anterior, então um `medium` ou `low` chega ao backlog ou sai com `resolved` ou `withdrawn` e motivo.
- **Backlog.** `docs/FINDINGS.md` é uma tabela no fim do arquivo, com ID `<tarefa>/<sessão>#<achado>`, tarefa, severidade, categoria, arquivo, problema, correção sugerida e estado. A revisão escreve `aberto` ao aprovar, e o Runner compara as células com o handoff. A barra vertical vai como `\|`. Só uma pessoa muda o estado, para `virou Txxx` ou `descartado: motivo`.
- **Comparação.** Parte do commit inicial do papel, então uma revisão retomada corrige as linhas da sessão recusada. Uma aprovação substitui as linhas que aprovações aceitas do mesmo papel gravaram nesta entrega, identificadas pelo que cada etapa acrescentou no Git. Conteúdo existente alterado é violação de escopo; linha faltando, sobrando ou diferente é falha de entrega. Só as revisões gravam o arquivo, e ele não repete os gates.
- **Duas revisões.** Um `high` de qualquer uma bloqueia, cada uma grava as próprias linhas, e o prompt de uma não traz os achados da outra ([ADR 0029](0029-segunda-revisao-critical.md)).
- **Versões.** Handoffs 0.1.0 a 0.3.0 seguem a regra antiga, inclusive numa entrega retomada. Uma sessão nova grava 0.4.0.
- **Medição.** O evento `review` 0.10.0 traz `handoff_version`. O relatório marca `review_rule`, conta `backlog_findings` e avisa do corte, e a calibração não compara tarefas das duas regras.

**Consequências.** Menos correções, e a aprovação na primeira revisão sobe sem que a qualidade mude, por isso o corte de medição. Uma linha escrita errada para o ciclo e custa outra revisão, porque o reviewer não tem recuperação. As linhas da primeira revisão ficam visíveis no arquivo à segunda, que é instruída a não as ler: a independência é de prompt. Logo após a promoção, a calibração fica sem amostra até haver 5 tarefas aceitas na regra nova. Um rollback para um runtime anterior não lê handoffs 0.4.0.
