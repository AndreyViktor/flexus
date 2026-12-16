# 0020 · protocolo do experimento de contexto

**Estado.** Aceito.

**Contexto.** A fase I liga o Context Builder ([especificação](../specs/fase-i-contexto.md#t047)). Para que o ganho não seja julgado depois de ver o resultado, as tarefas, as métricas, o critério de sucesso, a qualidade mínima, a amostra e a comparabilidade ficam fixados antes da primeira execução da condição B. Os nomes das métricas são as chaves de `python -m runner.report --project-dir . --json`, de [T031](../specs/fase-h-telemetria.md#t031).

## Decisão

### Comparação

- **Condição A:** Context Builder desligado. **Condição B:** Context Builder ligado. Fora isso, as duas condições usam o mesmo runtime promovido após T048, e nada mais muda entre elas.
- **Amostra:** somente as execuções deste experimento, com finalidade `experiment`. Ficam fora da amostra os registros da linha de base de H1 (todas as execuções até T031 e T047, inclusive) e os das tarefas da fase I (T033 a T036 e T048). A linha de base serve só para a estimativa de custo e duração abaixo.
- **T033 e T034** ficam fora da medição: valem nas duas condições, porque o runtime é o mesmo. Não se compara com um runtime anterior a T033.

### Tarefas, execuções e ordem

Escolhidas antes da execução, entre as `DONE` sem aceite pendente com registros completos (chamadas, eventos e custo estimado), de tamanhos diferentes:

| Tarefa | Commit inicial da tarefa | Linhas de produto + testes adicionadas | Custo estimado na linha de base (USD) |
| --- | --- | --- | --- |
| T030 | `54f230d` | 259 | 5,40 |
| T026 | `5ce3391` | 532 | 5,57 |
| T025 | `f906951` | 410 | 7,86 |
| T027 | `2fca7f5` | 893 | 6,63 |
| T031 | `57bdd6e` | 850 | 8,68 |

O commit inicial é o pai do primeiro commit da tarefa. Cada tarefa roda **duas vezes por condição**, na ordem **A, B, B, A**, e as tarefas seguem a ordem da tabela. São 20 execuções.

### Métricas

Por execução, lidas no relatório filtrado pela finalidade `experiment` e agrupadas por tarefa e condição:

| Métrica | Chave do relatório |
| --- | --- |
| Custo total por tarefa aceita | `cost_usd`; sem ele, `estimated_cost_usd`; agregado em `indicator` |
| Tokens por categoria | `uncached_input_tokens`, `cache_write_tokens`, `cache_read_tokens`, `output_tokens`, total `input_tokens` |
| Contexto inicial e maior contexto | `initial_context_tokens`, `max_context_tokens` |
| Chamadas | `calls` |
| Leituras repetidas | `repeated_reads` |
| Duração | `duration_seconds` |
| Aprovação na primeira revisão | `quality.first_review` |
| Rodadas de correção | `quality.corrections` |
| Reinícios | `quality.restarts`; cancelamentos com motivo `quality` pelo campo `reason` do estado da execução (`current.json`, gravado por `cancel`) |
| Revisão adicional | aprovação e achados acima de `note` do parecer adicional (abaixo), coletados por T048 |

Uma execução que não termina `DONE` conta como tarefa não aceita: seu custo entra no total da condição, mas não no denominador de tarefas aceitas.

### Critério de sucesso

1. **Custo por tarefa aceita** de cada tarefa e condição: soma do custo das duas execuções dividida pelo número delas que terminaram aceitas. Sem nenhuma execução aceita, o custo é infinito: a redução da tarefa vale −∞ quando falta em B e +100 % quando falta só em A; quando falta nas duas condições, a tarefa sai da mediana do item 3, e se isso ocorrer em mais de uma tarefa B é reprovada.
2. **Variação entre repetições:** para cada tarefa e condição, `|c1 − c2| / média(c1, c2)` com o custo de cada execução. A variação do experimento é a **mediana** desses 10 valores.
3. **Redução observada:** a mediana, entre as 5 tarefas, de `1 − custo_B / custo_A`.
4. B tem sucesso se a redução observada for **pelo menos 15 %** e **maior que a variação do experimento**, e se a qualidade mínima abaixo for atendida.

### Qualidade mínima

Contada nas 10 execuções de cada condição. Os limites valem como B comparado com A:

| Indicador | Limite de piora |
| --- | --- |
| Execuções aprovadas na primeira revisão | no máximo 1 a menos |
| Rodadas de correção (soma) | no máximo 1 a mais |
| Execuções canceladas com motivo `quality`, lidas no campo `reason` do estado da execução (`quality.restarts` fica sempre vazio, porque a execução cancelada não se repete) | nenhuma a mais |
| Revisão adicional aprovada | no máximo 1 a menos |
| Achados acima de `note` na revisão adicional (soma) | no máximo 2 a mais |

**Revisão adicional:** cada execução recebe uma sessão extra do reviewer, com o Context Builder desligado e sem saber a condição, sobre o commit final da execução. Custo menor com qualquer limite de qualidade violado é **reprovação**: redução de tokens sem a qualidade mínima não é ganho.

### Comparabilidade

| Item | Regra |
| --- | --- |
| Runtime | o mesmo commit promovido nas 20 execuções |
| Harness | Claude Code nas duas condições |
| Modelo e esforço por papel | os do perfil vigente na promoção, iguais nas duas condições e gravados no registro |
| Gates | os gates obrigatórios da etapa task do runtime promovido |
| Commit inicial | o da tabela de tarefas, em worktree descartável |
| Finalidade | `experiment` |
| Intervalo | pelo menos **2 h** entre execuções da mesma tarefa: o dobro da maior validade de escrita no cache do provedor, de 1 h, a tarifa mais longa em `prices/api.json` ([guia](../DOGFOODING.md)) |
| Interrupções | uma execução cancelada com motivo `infrastructure` ou `configuration` (lista de T030) é excluída e repetida na mesma posição da ordem. Com motivo `quality`, conta como não aceita e não se repete. Mais de 2 repetições por infraestrutura na mesma tarefa suspendem o experimento para decisão humana |
| Diferenças inevitáveis | registradas no relatório de T037: docs e schemas do commit inicial anteriores ao runtime atual, iguais nas duas condições; variação do provedor; mudança de preço durante o experimento |

### Estimativa de custo

Origem: relatório de T031 no commit deste ADR, `groups.task.Txxx.estimated_cost_usd` e `groups.role.reviewer`.

- Execuções: (5,40 + 5,57 + 7,86 + 6,63 + 8,68) = 34,13 USD por rodada × 4 = **136,54 USD**.
- Revisão adicional: média do reviewer 9,57 / 9 sessões = 1,06 USD × 20 = **21,27 USD**.
- **Total estimado: 157,80 USD**, sem margem. Com 30 % de margem para repetições e correções, autorizar até **206 USD**.
- Duração das sessões: 35 892 s × 4 + 20 × 849 s ≈ 160 600 s, cerca de **45 h**, sem gates e sem os intervalos.

## Consequências

T048 implementa a execução conforme este protocolo, e T037 aplica o critério sem ajustá-lo. Mudar tarefa, métrica, limite ou ordem exige novo ADR antes da primeira execução da condição B. A linha de base não tem repetições, então a variação só é conhecida com as execuções do experimento.
