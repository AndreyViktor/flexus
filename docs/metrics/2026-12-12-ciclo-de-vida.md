# Eficiência por tarefa, de T004 a T008

Medição de 2026-12-12, até 01:43 (UTC-3). Cobre o ciclo inteiro de cada tarefa, com retrabalho, paradas e supervisão. Continua o [uso de tokens](2026-12-11-uso-de-tokens.md). Os dados por sessão estão em [JSON](2026-12-12-ciclo-de-vida.json).

**T008 ainda não foi aceita.** O ciclo parou antes da segunda revisão, e os números dela são parciais.

## Como ler

- **Observado:** modelo, esforço enviado, tokens, chamadas, contexto, duração, gates e paradas.
- **Informado pela CLI:** custo de sessões concluídas. É uma estimativa equivalente ao preço de API, não uma cobrança do plano.
- **Estimado (†):** custo de sessão interrompida e da supervisão, por tokens observados e preço de tabela. O cálculo reproduz o custo da CLI nas 16 sessões concluídas.
- **Julgamento (‡):** severidade e origem dos achados. O handoff do reviewer ainda não tem esses campos.
- **Indisponível:** consumo do limite de 5 horas do plano.

## Custo por tarefa

| Tarefa | Runner | Sessões | Chamadas | Duração das sessões | Custo | Aceita na primeira revisão | Estado |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T004 | Sessão única | 1 | 12 | 7,7 min | US$ 1,77 | Sem revisão | Aceita |
| T005 | Sessão única | 1 | 17 | 20,8 min | US$ 2,68 | Sem revisão | Aceita |
| T006 | Sessão única | 1 | 32 | 38,9 min | US$ 4,01 | Sem revisão | Aceita |
| T007 | Por papéis | 4 | 60 | 56,6 min | US$ 6,39 | Sim | Aceita |
| T008 | Por papéis | 10, em 3 tentativas | 231 | 93,8 min | US$ 10,53 † | Não | Em aberto |

| T008 | Custo | Motivo do fim |
| --- | --- | --- |
| Tentativa 1 | US$ 1,86 | O tester não tinha autorização registrada para assinar o commit. |
| Tentativa 2 | US$ 2,63 † | Encerrada por decisão, para trocar modelos e esforço. Não é falha de qualidade. |
| Tentativa 3 | US$ 6,04 | Handoff do developer recusado pelo Runner. |

A supervisão custou mais US$ 1,40 † durante a tentativa 3, além de US$ 2,42 † para criar a configuração de esforço e o coletor. Nenhum dos dois está na tabela.

## Tentativa 3 de T008 por papel

| Papel | Modelo e esforço enviado | Duração | Chamadas | Escrita no cache | Leitura do cache | Saída, com raciocínio | Raciocínio | Maior contexto | Custo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Planner | Opus 5.5 · high | 4,3 min | 10 | 103.289 | 705.591 | 10.376 | 3.663 | 103.291 | US$ 1,18 |
| Tester | Haiku 5.5 · max | 7,8 min | 32 | 174.819 | 4.213.664 | 95.909 | 79.735 | 184.740 | US$ 0,51 |
| Developer, entrega | Sonnet 5.5 · medium | 12,3 min | 30 | 98.555 | 2.528.841 | 22.934 | 3.812 | 108.476 | US$ 0,88 |
| Reviewer | Opus 5.5 · high | 9,9 min | 13 | 120.535 | 1.203.269 | 14.560 | 4.822 | 130.339 | US$ 1,50 |
| Developer, correção | Sonnet 5.5 · medium | 35,7 min | 66 | 154.311 | 7.757.228 | 58.449 | 20.841 | 166.215 | US$ 1,98 |

A entrada sem cache somou 310 tokens, e toda escrita usou o cache de 1 hora. Os gates do Runner somaram mais 5,3 min, no início e entre as sessões.

## Qualidade

| | T007 | T008, tentativa 3 |
| --- | --- | --- |
| RED confirmado na primeira vez | Sim | Sim |
| Gates reprovados no Runner | 1, instabilidade do teste | 0 em 2 rodadas. O commit da correção não chegou aos gates do Runner |
| Recuperações usadas | 0 | 0, nenhuma autorizada |
| Pedidos de correção | 0 | 1, com 8 achados |
| Severidade ‡ | – | 4 altas, 4 médias |
| Categoria ‡ | – | 5 de entrega incompleta, 2 de cobertura ausente, 1 de documentação errada |
| Origem ‡ | – | Developer em todos |
| Testes com defeito | 0 | 0 |
| Intervenções | 1 da supervisora, no teste instável | 1 pendente, pelo handoff recusado |

T008 também exigiu duas decisões da pessoa antes da tentativa 3: autorizar a assinatura e trocar a configuração.

A supervisora executou as quatro suítes no commit da correção, `768f6a8`, e todas passaram: runner 118, providers 14, config 19 e worktrees 27 testes. Isso não substitui os gates do Runner nem a segunda revisão.

## Modelo e esforço

As cinco sessões da tentativa 3 usaram o modelo e enviaram o esforço configurados. A API não informa o esforço aplicado, então a prova é a requisição gravada na transcrição.

A CLI 2.1.345 troca o esforço sem parar em dois casos testados:

- Nível desconhecido: avisa em stderr e usa `medium` no Haiku 5.5. O schema do Flexus já recusa o nível.
- Modelo sem suporte, como Haiku 4.5: ignora o esforço sem aviso. O Runner ainda não detecta.

`CLAUDE_CODE_EFFORT_LEVEL` também prevalecia sobre `--effort`. O Runner deixou de repassá-la em `4fd0d6c`.

## Leitura

1. **O retrabalho e as paradas pesam mais que o preço do modelo.** Dos US$ 10,53 de T008, US$ 4,49 são de tentativas descartadas e US$ 1,98 da correção.
2. **Haiku em `max` custou 19 vezes mais que em `medium`** (US$ 0,51 contra US$ 0,03), e os dois tiveram o RED aceito na primeira vez. O raciocínio gerou 83% da saída. O prompt passou de 100 mil tokens, faixa em que o Haiku 5.5 cobra cinco vezes mais.
3. **A revisão independente evitou um aceite indevido.** Os gates aprovaram uma entrega que o próprio developer declarou parcial.
4. **Sonnet em `medium` entregou só parte do plano na primeira sessão.** As duas sessões somaram US$ 2,85, contra US$ 3,63 do developer Opus em T007, que é outra tarefa.
5. **O Runner não retoma uma tarefa interrompida.** Por isso um handoff recusado ameaça todo o trabalho anterior.
6. **A última parada tem origem no processo.** O Runner exige em `test_changes` exatamente os testes alterados na sessão. O developer declarou também um alterado na sessão anterior, e as instruções não explicam essa regra.

## Limites

- **T008 não compara Sonnet com Opus.** O developer Sonnet leu o código parcial da tentativa com Opus, que a supervisora deixou acessível no Git. O script principal ficou quase igual.
- Tester e developer mudaram ao mesmo tempo, e há uma tarefa por configuração.
- As tarefas diferem em tamanho e dificuldade.
- Para comparar modelos, repita a mesma tarefa, no mesmo commit inicial, sem acesso às tentativas anteriores.

## Como reproduzir

```sh
python3 docs/metrics/lifecycle.py collect LOG_DO_CICLO > ciclo.json
```

[lifecycle.py](lifecycle.py) lê a saída do terminal salva de cada ciclo e as transcrições do Claude Code, sem gravar nelas. A classificação dos achados e as intervenções são manuais. As transcrições contêm o conteúdo integral das sessões. Mantenha-as fora do Git.
