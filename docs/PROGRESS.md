# Estado e handoff

T006 concluída: o ciclo de dogfooding entrega cada tarefa por sessões de planner, tester, developer e reviewer. O Runner valida os handoffs, comprova o RED e só aceita `DONE` da revisão. [Fluxo](WORKFLOW.md#entrega-por-papéis) · [Evidências e limites](evidence/T006.md).

A próxima tarefa é T007. Antes dela, uma pessoa promove este commit ao runtime conforme o [guia de operação](DOGFOODING.md). O runtime ativo ainda é `3d45dae`, porque a promoção prevista após T005 não ocorreu. Uma única promoção ativa T004, T005 e T006. Com ela, cada tarefa comum passa a abrir quatro sessões, com custo a considerar.

Mantenha `quality-gates/dogfood.json` como lista de `{id, python}` até essa promoção. O runtime `3d45dae` recusa outro formato.
