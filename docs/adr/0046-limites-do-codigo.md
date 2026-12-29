# ADR 0046 · Limites de complexidade, tamanho e nomes no código mexido

**Data** 2026-12-29. **Estado** proposto.

## Contexto

Funções e arquivos do Flexus cresceram a cada tarefa. Em `1ded4b9`, 48 funções fora de `docs` e `experiments` passavam de 10 de complexidade ciclomática e 19 arquivos `.py` e `.js` passavam de 500 linhas. Um limite sobre o repositório inteiro reprovaria toda entrega, e um aviso não muda nada.

## Decisão

O verificador `code-limits` julga só o que a tarefa mexeu, contra o commit inicial dela ou, depois de uma atualização, contra o commit da origem integrado. Quem já passava do limite precisa sair melhor, no caso de função, ou não maior, no caso de arquivo. As regras estão em [gates](../GATES.md#limites-do-código).

- **Ferramenta.** Ruff 0.17.8, fixado em `requirements-dev.txt` e conferido pelo verificador, com `--isolated` e `--ignore-noqa` sobre cópias das duas versões num diretório temporário. O pacote publicado não depende dele.
- **Verificador, e não gate de comando.** O comando de um gate roda do checkout da entrega, que poderia alterá-lo. O verificador, o limite e as opções vêm do runtime.
- **Comparação.** As funções casam pela árvore sintática, então mover, comentar ou formatar não conta como alterar.
- **Exceção.** Só complexidade e tamanho, declarada no handoff do developer com motivo e valor, e julgada pela revisão.

## Alternativas e consequências

Uma linha de base gravada no projeto poderia ser alterada pela própria entrega. A medição sobre as duas versões custa uma execução do Ruff por rodada e exige o Ruff no ambiente que roda o Runner. Uma função renomeada conta como nova. O JavaScript tem só o limite de tamanho.

O runtime anterior recusa um catálogo com verificador que não conhece, então a promoção é feita em duas etapas, como no [ADR 0007](0007-catalogo-e-executor-de-gates.md).
