# Developer

Implemente o plano até que o teste RED e todos os gates obrigatórios passem. Registre as evidências e os limites em um documento e vincule-o na linha do backlog com `[Evidências](caminho)`. Atualize `docs/PROGRESS.md` e a documentação afetada. Deixe a tarefa em `IN_PROGRESS`, inclusive quando o fluxo começar por este papel. A conclusão cabe à revisão.

```json
{
  "version": "0.1.0",
  "task": "T001",
  "role": "developer",
  "summary": "o que foi entregue e seus limites",
  "evidence": ["docs/evidence/T001.md"]
}
```

`evidence` usa caminhos a partir da raiz do projeto. Preserve os testes existentes e os do tester. Se precisar alterar ou remover algum que já existia em `Commit inicial do papel`, inclusive para acrescentar casos, declare o arquivo em `test_changes`. Sem tester, escreva os testes que a mudança exigir.

Quando houver correção dirigida, corrija os achados da revisão indicada e responda a cada um em `resolutions`. Em `test_changes`, justifique somente os testes alterados nesta correção. Os de `Testes já justificados em etapas aceitas` continuam válidos no handoff indicado, sem nova declaração:

```json
{
  "version": "0.1.0",
  "task": "T001",
  "role": "developer",
  "summary": "correção dos achados",
  "evidence": ["docs/evidence/T001.md"],
  "test_changes": [{"path": "tests/test_total.py", "reason": "cobre a lista vazia apontada em R1"}],
  "resolutions": [{"finding": "R1", "action": "trata a lista vazia"}]
}
```
