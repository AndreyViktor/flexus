# ADR 0051 · Imports no topo do arquivo

**Data** 2026-12-31. **Estado** proposto.

## Contexto

Um import dentro de função esconde uma dependência de quem lê o começo do arquivo. Alguns são necessários, por ciclo, custo de início ou caminho dos módulos ainda não definido.

## Decisão

O verificador `code-limits` reprova o import interno novo sem [motivo escrito](../GATES.md#outras-regras).

- **Motivo no código.** Um comentário ao lado do import, ou um para o arquivo inteiro, em português como os motivos de `code-rules.json`. Quem lê o import lê o porquê, e o motivo acompanha o código movido.
- **Não em `code-rules.json`.** Um campo novo seria recusado pelo schema da versão ativa, e a lista por arquivo e nome se afastaria do código.
- **Não em `noqa`.** O `noqa` não exige texto, e o verificador roda o Ruff com `--ignore-noqa`.
- **Regra própria.** O `PLC0415` do Ruff não diz o módulo nem separa o que a task introduziu, e ligá-lo daria duas regras para o mesmo caso.

## Consequências

A comparação é pelo nome do módulo, então mover um import não o torna novo. Com motivo para o arquivo inteiro, um import novo ali não aparece para a revisão. Projetos que declaram `code-limits` passam a ter a regra na versão que a traz.
