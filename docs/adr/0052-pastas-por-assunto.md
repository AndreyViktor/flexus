# ADR 0052 · Pastas por assunto no runner

**Data** 2026-12-31. **Estado** proposto.

## Contexto

O `runner` tinha 91 módulos numa pasta só, e achar o de um assunto exigia conhecer os nomes. Nada conferia que um módulo de uma subpasta chegava à versão promovida: o `__init__.py` do pacote satisfazia a busca de um submódulo ausente.

## Decisão

Cada módulo tem a pasta do [mapa](../ARCHITECTURE.md#pastas-do-runner) ou um motivo para ficar na raiz. Os gates mudam primeiro, para `runner/gates/`, e os outros grupos mudam depois.

- **Raiz.** Ficam os arquivos que versões instaladas procuram pelo nome no commit, os comandos `python -m` documentados, as opções da linha de comando e o `__init__.py`.
- **Nomes.** `machine`, `install` e `records`, porque uma pasta com o nome de um módulo da raiz o esconderia.
- **Sem repasse.** Os módulos movidos não deixam cópia na raiz. `python -m runner.gates` continua pelo `__main__.py` da pasta.
- **Fronteiras.** Cada par de pastas sem import hoje vira uma fronteira em `quality-gates/code-rules.json`, e a coluna `Importa` do mapa lista os pares previstos. A raiz fica sem fronteira.
- **Promoção.** `init` e `promote` recusam pasta com código sem `__init__.py` e import de primeira parte sem arquivo, antes dos gates. O rollback volta a uma versão já validada e não confere os imports.

## Consequências

Até a promoção desta versão, a versão ativa entrega às sessões o comando antigo que mede os limites do código. Registros antigos citam os caminhos da época.
