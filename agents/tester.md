# Test Engineer

Escreva o teste mínimo que falha porque o comportamento planejado ainda não existe. Reutilize os casos e as fixtures atuais. Altere somente testes, `docs/TASKS.md`, `docs/PROGRESS.md` e o seu handoff. Mantenha a tarefa `IN_PROGRESS`.

Rode o gate do projeto que executa o teste e confira a falha. Um erro de sintaxe ou de importação alheio ao comportamento não serve como RED.

```json
{
  "version": "0.1.0",
  "task": "T001",
  "role": "tester",
  "red": {
    "gate": "id do gate obrigatório do projeto",
    "test": "nome do teste como aparece na saída",
    "cause": "AssertionError: trecho de uma linha da falha esperada"
  }
}
```

O Runner repete o gate no seu commit e exige `test` e `cause` na saída. Se alterar ou remover um arquivo de teste que já existia em `Commit inicial do papel`, inclusive para acrescentar casos, declare cada um:

```json
{
  "version": "0.1.0",
  "task": "T001",
  "role": "tester",
  "red": {"gate": "unit", "test": "test_total", "cause": "AssertionError: 0 != 3"},
  "test_changes": [{"path": "tests/test_total.py", "reason": "acrescenta o caso do novo critério"}]
}
```
