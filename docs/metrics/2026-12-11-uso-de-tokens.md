# Uso de tokens de T003 a T008

Medição de 2026-12-11, até 22:38 (UTC-3), com T008 pausada durante a sessão do developer. Serve para avaliar a eficiência do processo e comparar o Runner de sessão única (T004 a T006) com o Runner por papéis (T007 em diante). Os dados por sessão estão em [JSON](2026-12-11-uso-de-tokens.json).

## Resultado

| Trabalho | Sessões | Duração | Entrada | Em cache | Saída | Custo estimado |
| --- | --- | --- | --- | --- | --- | --- |
| T004 · sessão única | 1 | 7,7 min | 982.181 | 869.801 | 35.039 | US$ 1,77 |
| T005 · sessão única | 1 | 20,8 min | 1.989.680 | 1.843.139 | 57.007 | US$ 2,68 |
| T006 · sessão única | 1 | 38,9 min | 5.150.845 | 4.957.946 | 73.657 | US$ 4,01 |
| T007 · por papéis | 4 | 56,6 min | 6.440.109 | 5.970.351 | 120.561 | US$ 6,39 |
| T008 · tentativa 1, interrompida | 2 | 11,2 min | 3.642.378 | 3.434.308 | 35.905 | US$ 1,86 |
| T008 · tentativa 2, parcial | 3 | em aberto | 2.488.881 | 2.215.344 | 44.901 | US$ 2,63 |
| T003 e preparação · sessão supervisora | 1 | interativa | 2.755.290 | 2.531.734 | 55.257 | US$ 3,40 |
| Supervisão de T004 a T008 · mesma sessão | – | interativa | 9.109.536 | 8.993.476 | 38.027 | US$ 3,49 |
| **Total** | | | **32.558.900** | **30.816.099** | **460.354** | **US$ 26,23** |

A duração soma as sessões e exclui os gates que o Runner executa entre elas. "Entrada" inclui o que veio do cache. O custo é uma estimativa equivalente ao preço de API, não uma cobrança. O uso real é um plano Pro com limite de 5 horas, e nenhuma fonte informou quanto cada sessão consumiu desse limite.

## T007 por papel

| Papel | Modelo | Duração | Chamadas ao modelo | Entrada | Saída | Maior contexto | Custo | Parte do custo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Planner | Opus 5.5 | 4,6 min | 10 | 865.154 | 18.866 | 119.919 | US$ 1,39 | 22% |
| Tester | Haiku 5.5 | 4,4 min | 16 | 934.269 | 17.220 | 69.726 | US$ 0,03 | 0,5% |
| Developer | Opus 5.5 | 31,9 min | 24 | 3.658.712 | 71.213 | 200.271 | US$ 3,63 | 57% |
| Reviewer | Opus 5.5 | 15,7 min | 10 | 981.974 | 13.262 | 125.524 | US$ 1,35 | 21% |

## Para onde foi o custo

| Parcela | Tarifa inferida, Opus 5.5 | Sessão única | T007 | Supervisão | Total |
| --- | --- | --- | --- | --- | --- |
| Escrita no cache: contexto novo | US$ 8,00 por milhão | 43% | 51% | 27% | 48% |
| Leitura do cache: contexto repetido | US$ 0,20 por milhão | 18% | 16% | 52% | 21% |
| Saída | US$ 20,00 por milhão | 39% | 32% | 22% | 32% |

As tarifas foram calculadas a partir dos custos informados pela CLI em oito sessões Opus e os reproduzem com diferença menor que US$ 0,001. Confirme-as na tabela oficial antes de usá-las em outro contexto.

## Leitura dos dados

1. **O total de tokens engana.** Leituras do cache são 95% da entrada e 21% do custo. Reduzir o contexto novo, quase todo saída de comandos e arquivos lidos, vale mais que reduzir leituras repetidas.
2. **T007 custou 60% mais que T006**, com volume de código parecido: 921 linhas adicionadas contra 962, em Python e JSON fora de `docs/`. O developer custou US$ 3,63, perto dos US$ 4,01 da sessão única. Planner e reviewer somaram US$ 2,74.
3. **O custo extra comprou garantias.** T007 teve RED confirmado antes da implementação e revisão por outra sessão, que aprovou sem correções. T006 não teve nenhuma das duas.
4. **Separar papéis não reduziu o maior contexto.** O developer chegou a 200 mil tokens, como a sessão única de T006 (205 mil).
5. **Cada sessão começa com cerca de 32 mil tokens** antes de abrir o projeto. Em Opus 5.5, são até US$ 0,25 por sessão.
6. **Supervisionar custou US$ 3,49**, mais que planner e reviewer de T007 juntos. Foram 75 chamadas, muitas só para comentar um evento, com contexto de 63 mil a 183 mil tokens. Parte delas diagnosticou as duas paradas do ciclo.
7. **Uma parada custou US$ 1,86.** O tester de T008 não tinha autorização registrada para assinar o commit, e o Runner não retoma tarefa em `IN_PROGRESS`. O segundo planner, que recebeu a referência ao plano anterior, custou US$ 0,93, contra US$ 1,82 do primeiro.

## Limites da comparação

- As tarefas são diferentes. Uma só tarefa completa por papéis não mede o efeito do Runner. Para isso, repita a mesma tarefa, no mesmo commit inicial, com as duas versões.
- O tester usa Haiku 5.5 e os demais papéis usam Opus 5.5. A diferença mistura separação de papéis e troca de modelo.
- O custo de T008 tentativa 2 e o da sessão supervisora foram calculados pelas tarifas inferidas, porque a CLI ainda não os informou. Os números da tentativa 2 vão aumentar.
- Linhas adicionadas não medem dificuldade nem qualidade.
- T001, T002, T010 e T011 foram feitas no Codex e não têm dados aqui.

## Perguntas para a avaliação

Hipóteses a testar, ainda sem decisão:

1. Quais saídas de comando ocuparam mais contexto no planner, no developer e no reviewer? Quanto disso foi usado?
2. Quanto do que o developer leu já estava no plano? Um handoff mais específico evitaria a releitura?
3. Planner ou reviewer manteriam a qualidade com um modelo mais barato ou esforço menor? Medição posterior: as sessões Opus usaram `high` e as Haiku `medium`, o padrão da CLI. Veja o [ciclo de vida](2026-12-12-ciclo-de-vida.md).
4. Quais tarefas justificam quatro sessões, e quais deveriam usar `[TRIVIAL]`?
5. A supervisora pode ser acionada somente em erro ou no fim do ciclo?
6. Retomar a partir do último handoff aceito compensa a complexidade no Runner?

## Como reproduzir

- **Runner:** `.git/flexus-runs/*.jsonl` tem um registro por sessão desde a versão com T007. Sessões em andamento não aparecem.
- **Transcrições:** `~/.claude/projects/-Users-5by5andrey-viktor-side-prj-flexus/<sessão>.jsonl`, com os IDs do JSON. Cada resposta pode ocupar várias linhas. Conte o campo `usage` uma vez por `message.id`. A soma coincide com os totais do Runner.
- **Cuidado:** as transcrições contêm conteúdo integral das sessões. Mantenha-as fora do Git e revise-as antes de enviar a outro serviço. O Claude Code apaga transcrições antigas, por padrão após 30 dias.
