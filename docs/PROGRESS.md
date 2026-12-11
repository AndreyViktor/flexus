# Estado e handoff

T005 concluída: um executor único aplica os gates de metodologia e de projeto nas etapas task, feature e release, e o dogfooding o usa no ciclo e na promoção. [Guia](GATES.md) · [Evidências e limites](evidence/T005.md).

A próxima tarefa é T006. Antes dela, uma pessoa promove este commit ao runtime conforme o [guia de operação](DOGFOODING.md). Com isso passam a valer o novo executor, a exigência de `[Evidências](caminho)` em tarefas `DONE` e a [notação de aceite](WORKFLOW.md#aceite-manual-e-dependências).

Mantenha `quality-gates/dogfood.json` como lista de `{id, python}` até essa promoção. O runtime `3d45dae` recusa outro formato.
