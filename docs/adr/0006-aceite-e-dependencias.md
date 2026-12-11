# ADR 0006 · Conclusão técnica, aceite manual e dependências

**Data** 2026-12-11. **Estado** aceito.

## Contexto

No contrato da fase A, `DONE` é o único sinal que libera dependentes. Uma tarefa tecnicamente pronta que aguarda uma pessoa precisa ser dividida, e seus dependentes redirecionados, mesmo quando bastaria a evidência técnica. O script da fase A está congelado e lê o mesmo formato de backlog.

## Decisão

Registrar o aceite como segundo eixo na célula de estado, `DONE + ACEITE_PENDENTE` ou `DONE + ACEITO`, e o tipo de evidência na dependência, `Txxx:tecnica` ou `Txxx:aceite`. A dependência sem tipo exige o resultado completo. A [notação](../WORKFLOW.md#aceite-manual-e-dependências) fica no workflow.

A dependência técnica dispensa somente o aceite pendente. Esperas por permissão ou segurança mantêm a tarefa em `BLOCKED`, e todo dependente exige `DONE`.

O aceite é registrado por uma pessoa entre ciclos, com link para a evidência. O ciclo interrompe se a sessão registrar ou retirar um aceite, trocar uma dependência por técnica ou remover a dependência de uma tarefa com aceite pendente.

A migração é por linha. Linhas sem a nova notação mantêm o significado anterior, e `[CONTINUA:Txxx]` continua válido para divisões de escopo. O contrato vive em `runner/backlog.py`, e a seleção reutiliza as funções da fase A.

## Alternativas e consequências

Um marcador no texto do critério seria ignorado pela fase A, que liberaria dependentes de aceite. Com o eixo na célula de estado, ela não reconhece a linha e os mantém impedidos. Por isso, consumidores da fase A devem permanecer no contrato legado até trocar de versão. Uma coluna nova deslocaria as posições lidas pelo parser legado.

O ciclo verifica a forma do registro e a existência do arquivo. O mérito da evidência e a autoria do commit de aceite dependem de revisão. A comparação cobre cada sessão. Se o ciclo parar por essa regra, o commit permanece no Git e precisa ser revisto antes da próxima execução.
