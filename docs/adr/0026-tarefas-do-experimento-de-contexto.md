# 0026 · tarefas do experimento de contexto

**Estado.** Aceito.

**Contexto.** O [ADR 0020](0020-protocolo-do-experimento-de-contexto.md) escolheu T030, T026, T025, T027 e T031, executadas na linha de base de H1. Ele permite trocar as tarefas por um novo ADR antes da primeira execução da condição B. Nenhuma execução do experimento foi feita: `.git/flexus-experiment` não existe. Em 2026-12-22, a conferência dos commits iniciais com o runtime promovido após T048 (`796a518`) mostrou três problemas:

1. O verificador `progress`, criado em T051, recusa os cinco commits iniciais, porque o `docs/PROGRESS.md` de cada um ainda tem de 10 a 16 seções de tarefas concluídas. O experimento roda os gates do runtime no commit inicial antes da primeira sessão, então nenhuma das 20 execuções começaria.
2. Os commits iniciais são anteriores a T052, que criou `tests/worktrees/test_runtime_*.py`. Os nove gates `worktrees-*` rodariam 0 testes e passariam sem verificar nada, porque o `unittest` do Python 3.9 sai com 0 quando não encontra testes.
3. Nesses commits, o `docs/PROGRESS.md` tem de 36 a 54 KB. O Context Builder (B) deixaria de fora um histórico que T051 já removeu do fluxo atual, e a redução observada mediria em parte um problema já resolvido.

**Decisão.** Substituir as tarefas do ADR 0020 por cinco tarefas `DONE`, sem aceite pendente e sem intervenção manual nos commits. Todas foram executadas depois da promoção após T052, no runtime `796a518`, o mesmo do experimento:

| Tarefa | Commit inicial | Linhas de produto + testes adicionadas | Custo estimado da execução original (USD) | Duração das sessões originais |
| --- | --- | --- | --- | --- |
| T053 | `899f24e` | 162 | 2,97 | 21 min |
| T017 | `bbcafd0` | 258 | 5,83 | 49 min |
| T046 | `fc212d0` | 289 | 7,61 | 52 min |
| T044 | `7291a71` | 418 | 8,22 | 79 min |
| T045 | `8437b71` | 536 | 5,56 | 14 min |

As tarefas seguem a ordem da tabela. Cada commit inicial tem a tarefa em `TODO`, os nove `test_runtime_*.py` e um `docs/PROGRESS.md` que passa no verificador `progress`. O catálogo `quality-gates/dogfood.json` de cada commit é idêntico ao do runtime. As linhas contam `runner/`, `providers/`, `scripts/`, `tests/` e `config/`, do commit inicial ao último commit da tarefa.

Ficam de fora:
- **T028:** um commit manual corrigiu o `diff-check`.
- **T056:** depende dos registros reais em `.git/flexus-runs`, que o repositório descartável não tem.
- **T022:** só tem ADR, sem código.
- **T055:** é pequena e parecida com T053.
- **T054:** está no mesmo bloco de correções do relatório que T053.

O restante do ADR 0020 vale sem mudança: as condições, a ordem A, B, B, A, as 20 execuções, as métricas, o critério de sucesso, a qualidade mínima, a revisão adicional, a comparabilidade e o intervalo de 2 h.

**Execuções originais.** As execuções originais das cinco tarefas ficam fora da amostra e servem só de referência. Elas rodaram em sequência no mesmo ciclo, com menos de 2 h entre o fim de uma e o início da seguinte, então o cache do provedor já estava aquecido. T046 foi retomada em outros dois ciclos. Nenhuma tem revisão adicional, e cada tarefa tem uma única execução. Se a primeira execução A de uma tarefa custar menos da metade ou mais do dobro da execução original, a pessoa que conduz o experimento avalia o ambiente antes de seguir.

### Estimativa de custo

A origem é o relatório do desenvolvimento em 2026-12-22: `groups.task.Txxx.estimated_cost_usd`, mais a média do reviewer usada pelo plano do comando `experiment`.

- **Execuções:** (2,97 + 5,83 + 7,61 + 8,22 + 5,56) = 30,19 USD por rodada × 4 = **120,76 USD**.
- **Revisão adicional:** 1,18 USD × 20 = **23,68 USD**.
- **Total estimado:** **144,44 USD**. Com 30 % de margem para repetições e correções, a autorização vai até **188 USD**.
- **Duração:** são 12 927 s de sessões por rodada × 4, mais 20 × 849 s da revisão adicional, cerca de **19 h** de sessões, sem contar os gates e as esperas de cota. Cada rodada leva mais de 2 h, então o intervalo de 2 h não acrescenta tempo se as tarefas forem intercaladas. A estimativa é de 2 a 4 dias corridos, conforme a cota.

## Consequências

- `experiments/contexto.json` passa a listar as tarefas e os commits desta tabela. O comando `experiment` lê o protocolo do checkout de desenvolvimento, então a troca vale sem promover o runtime.
- T037 aplica o critério do ADR 0020 a estas tarefas.
- O custo estimado é menor que o do ADR 0020, de 157,80 USD, porque essas tarefas rodaram sem gates repetidos e com o PROGRESS enxuto.
- A linha de base de H1 continua como referência histórica, mas não serve para comparar com estas execuções, pelo corte da promoção após T052 descrito no [roadmap](../ROADMAP.md#ordem-de-execução).
