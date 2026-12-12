# Nova configuração de papéis em T013 e T014

Medição de 2026-12-12, até 12:14 (UTC-3). Avalia tester Haiku 5.5 em `medium` e developer Opus 5.5 em `low`, com planner e reviewer Opus 5.5 em `high`. Continua a [medição de T004 a T008](2026-12-12-ciclo-de-vida.md). Os dados por sessão, com tokens, gates e paradas, estão em [JSON](2026-12-12-nova-configuracao.json).

## Como ler

- **Observado:** modelo, esforço enviado, tokens, chamadas, contexto, duração, gates e paradas.
- **Custo:** equivalente ao preço de API, não uma cobrança do plano. O cálculo coincide com o valor informado pela CLI em todas as sessões concluídas.
- **Estimado (†):** custo da supervisão e da janela de cota, por tokens observados e preço de tabela.
- **Julgamento (‡):** severidade, categoria e origem dos achados.

## Resultado por tarefa

| | T007 | T013 | T014 |
| --- | --- | --- | --- |
| Tester e developer | Haiku `medium`, Opus `high` | Haiku `medium`, Opus `low` | Haiku `medium`, Opus `low` |
| Custo até o aceite | US$ 6,39 | US$ 7,40 | US$ 7,48 |
| Duração das sessões | 56,6 min | 51,5 min | 55,6 min |
| Chamadas ao modelo | 60 | 67 | 73 |
| RED aceito na primeira vez | Sim | Sim | Sim |
| Aceita na primeira revisão | Sim | Não, 1 achado | Sim |
| Gates reprovados no Runner | 1, teste instável | 0 | 0 |
| Recuperações usadas | 0 | 0 | 0 |
| Linhas da entrega, com documentação | +1.056 −141 | +1.356 −27 | +771 −83 |

T008 não entra na comparação, porque ainda não foi aceita.

## Custo por papel

| Papel | T007 | T013 | T014 |
| --- | --- | --- | --- |
| Planner | 1,39 | 1,82 | 2,42 + 0,90 na retomada |
| Tester | 0,03 | 0,02 | 0,04 |
| Developer, entrega | 3,63 | 2,59 | 2,82 |
| Developer, correção | – | 0,67 | – |
| Reviewer | 1,35 | 1,42 + 0,88 na segunda revisão | 1,30 |

Valores em US$.

## Sessões de T013 e T014

| Tarefa e papel | Modelo e esforço enviado | Duração | Chamadas | Escrita no cache | Leitura do cache | Saída, com raciocínio | Raciocínio | Maior contexto | Custo (US$) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T013 planner | Opus · high | 2,8 min | 10 | 159.574 | 916.113 | 17.778 | 8.431 | 159.576 | 1,82 |
| T013 tester | Haiku · medium | 2,2 min | 10 | 67.440 | 502.537 | 9.005 | 5.185 | 67.442 | 0,02 |
| T013 developer | Opus · low | 17,2 min | 16 | 169.946 | 1.935.914 | 42.344 | 10.257 | 179.750 | 2,59 |
| T013 reviewer | Opus · high | 13,1 min | 11 | 116.827 | 1.009.765 | 14.276 | 6.616 | 128.814 | 1,42 |
| T013 developer, correção | Opus · low | 5,1 min | 11 | 54.094 | 559.066 | 6.131 | 1.359 | 66.041 | 0,67 |
| T013 reviewer, segunda revisão | Opus · high | 11,2 min | 9 | 78.335 | 609.149 | 6.642 | 1.339 | 90.282 | 0,88 |
| T014 planner | Opus · high | 13,9 min | 18 | 184.148 | 2.401.416 | 23.462 | 8.838 | 196.135 | 2,42 |
| T014 tester, sem cota | Haiku · medium | 2 s | 0 | – | – | – | – | – | 0 |
| T014 planner, retomada | Opus · high | 4,8 min | 9 | 83.277 | 541.256 | 6.419 | 1.292 | 83.279 | 0,90 |
| T014 tester | Haiku · medium | 3,4 min | 20 | 70.444 | 1.294.483 | 16.081 | 9.660 | 80.365 | 0,04 |
| T014 developer | Opus · low | 20,7 min | 15 | 197.655 | 2.109.043 | 40.970 | 10.893 | 207.459 | 2,82 |
| T014 reviewer | Opus · high | 12,8 min | 11 | 114.446 | 1.012.199 | 9.148 | 2.490 | 126.433 | 1,30 |

As 11 sessões com resposta do modelo usaram o modelo e enviaram o esforço configurados. A API não informa o esforço aplicado.

## Qualidade

- **T013.** A revisão achou um teste novo instável, que falharia em cerca de 5% das execuções sem defeito no código. Severidade média, origem no developer ‡. Uma correção resolveu. O retrabalho custou US$ 1,55, com a segunda revisão.
- **T014.** Aprovada sem achados. A revisão registrou duas observações para T015, T018 e T020 em [PROGRESS](../PROGRESS.md).
- **Revisões.** O reviewer introduziu defeitos em uma cópia do código. Os testes detectaram 15 de 17 em T013 e 17 de 17 em T014. Ele considerou que os dois restantes não impediam o aceite.

## Cota e supervisão

- A cota de 5 horas acabou às 03:29, logo após o plano de T014, e foi renovada às 05:10. O ciclo só voltou às 11:19, quando a pessoa retornou. Foram 6 h 09 min paradas com cota disponível.
- A retomada pelo planner custou US$ 0,90. Com retomada por etapa (T015), essa sessão não seria necessária.
- A janela que se esgotou somou cerca de US$ 27,58 †: US$ 15,86 do Runner, US$ 5,67 da supervisão, US$ 5,90 da sessão de planejamento aberta no mesmo projeto e US$ 0,15 de verificações. É um único caso. O peso de cada modelo na cota do plano não é conhecido.
- A supervisão de T013 e T014 custou cerca de US$ 3,13 †, fora das tabelas acima. Inclui responder à pessoa e preparar a espera de cota provisória.

## Leitura

1. **Haiku em `medium` é suficiente para o tester.** Os REDs foram aceitos na primeira vez, por US$ 0,02 a 0,04. Em `max`, uma sessão custou US$ 0,51.
2. **Opus em `low` custou menos por entrega que em `high`.** Foram US$ 2,59 e 2,82, contra 3,63 em T007, com uma das duas aprovada na primeira revisão. Por mil linhas adicionadas, porém, foram US$ 1,91 e 3,66, contra 3,43. Parte da diferença pode vir do tamanho da tarefa.
3. **A tarefa completa não ficou mais barata.** O planner mais caro, a correção de T013 e a retomada de T014 consumiram a economia do developer. Planner e reviewer somam 56% do custo de T013 e 62% do de T014.
4. **O custo vem do contexto, não do raciocínio.** A escrita no cache responde por 62% do custo das duas tarefas, e o raciocínio, por 7%. Reduzir esforço só economiza bastante se a sessão também ler menos.

## Recomendação

Mantenha a configuração em T015 e T016, para ter quatro tarefas comparáveis. Depois, mude um papel por vez. O planner é o primeiro candidato, com `medium`, e a redução de contexto da [fase I](../specs/fase-i-contexto.md) tem mais potencial que trocar de modelo.

## Limites

- São duas tarefas, diferentes das anteriores em tamanho e dificuldade. O resultado indica uma direção e não prova que `low` mantém a qualidade.
- Para uma prova, repita a mesma tarefa no mesmo commit inicial, sem acesso às tentativas anteriores.
- A severidade e a origem dos achados ainda dependem de classificação manual, até [T027](../specs/fase-h-telemetria.md#t027).

## Como reproduzir

```sh
python3 docs/metrics/lifecycle.py collect LOG_DO_CICLO > ciclo.json
```

O Runner também grava uma linha por sessão em `.git/flexus-runs/`. Os arquivos desta medição são `20261212T020826-80971.jsonl` e `20261212T111938-29575.jsonl`.
