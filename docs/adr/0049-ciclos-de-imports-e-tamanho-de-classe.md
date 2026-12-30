# ADR 0049 · Ciclos de imports e tamanho de classe no código mexido

**Data** 2026-12-30. **Estado** proposto.

## Contexto

O [ADR 0046](0046-limites-do-codigo.md) limita função e arquivo, mas não o acoplamento entre módulos nem o crescimento de classes. O checkout tinha grupos de módulos em círculo, um deles criado pela T114 sem que nada o apontasse.

## Decisão

O verificador `code-limits` também julga, contra a mesma referência, os [ciclos de imports](../GATES.md#ciclos-de-imports) e o tamanho das classes Python.

- **Ciclo** é o grupo de módulos que se alcançam. Reprova o grupo que não cabe num grupo da referência, sem exceção: quem precisa da anotação usa `TYPE_CHECKING`, que só avisa.
- **Classe** tem até 300 linhas, e a maior não cresce. A exceção usa `limit_exceptions`, que já existe.
- **Avisos** à revisão: arquivo com mais de 400 linhas, módulo que importa mais módulos do projeto e ciclo só de anotação.
- **Leitura de imports** em `runner/module_imports.py`, sem import do Runner, para o verificador não entrar no ciclo entre `gates` e `code_limits`.

## Alternativas e consequências

Reprovar todo import novo dentro de um grupo existente travaria, sem exceção possível, a refatoração desses grupos. Uma ferramenta externa de dependências traria mais um pacote fixado para uma busca pequena sobre a árvore sintática já lida. Um limite para a quantidade de imports depende dos dados do aviso.

O limite de classe vale também para os testes, onde há várias classes grandes: um caso novo vai para outra classe ou pede exceção. As regras só valem nos ciclos depois da promoção do runtime.
