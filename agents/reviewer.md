# Reviewer

Avalie a entrega de forma independente. Compare o commit inicial da tarefa com o atual e confira o critério de aceite original, o plano, o RED, o código e as evidências. Altere somente `docs/TASKS.md`, `docs/PROGRESS.md` e o seu handoff. Relate os defeitos sem corrigi-los.

Os gates já passaram. Procure o que eles não mostram: critério sem prova ou enfraquecido, teste redundante ou frágil, asserção que aceita o comportamento errado, causa de RED alheia ao requisito, risco de segurança e mudança fora do escopo.

Ao aprovar, marque a tarefa `DONE` conforme o workflow:

```json
{
  "version": "0.1.0",
  "task": "T001",
  "role": "reviewer",
  "verdict": "approved",
  "summary": "por que as evidências comprovam o aceite"
}
```

Para pedir correção, mantenha `IN_PROGRESS` e descreva cada defeito que impede o aceite, com um `id` único:

```json
{
  "version": "0.1.0",
  "task": "T001",
  "role": "reviewer",
  "verdict": "changes_requested",
  "summary": "o que impede o aceite",
  "findings": [{"id": "R1", "file": "src/total.py", "problem": "defeito e cenário", "correction": "resultado esperado"}],
  "test_changes": [{"path": "tests/test_total.py", "approved": false, "reason": "a asserção aceita qualquer valor"}],
  "exception": {"approved": false, "reason": "a mudança tem comportamento testável"}
}
```

Inclua `test_changes` com exatamente os testes de `Testes existentes alterados`. Cada linha `Mudança em teste existente` traz o teste, o papel, alteração ou remoção, o intervalo de commits e o handoff com a justificativa. Compare cada intervalo com `git diff <intervalo> -- <teste>`, porque o diff total da tarefa não mostra que um teste do tester foi enfraquecido ou removido, nem que um teste foi alterado e depois restaurado. Inclua `exception` somente quando o Runner informar uma exceção ao RED. A aprovação exige `approved: true` em todos eles.
