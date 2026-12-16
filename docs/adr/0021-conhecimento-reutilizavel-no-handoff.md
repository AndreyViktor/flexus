# 0021 · versão 0.3.0 do handoff

**Estado.** Proposto.

**Contexto.** Cada papel redescobria arquivos, padrões, decisões e cobertura que o anterior já conhecia, e o plano em texto livre crescia sem limite. O plano de T008 já ocupa 13 KB.

**Decisão.** Criar `schemas/handoff-0.3.0.schema.json` ao lado da `0.2.0`, sem alterá-la. O plano informa `files` como objetos `{path, symbols, reason, new}` e as listas obrigatórias, que podem ser vazias, `patterns`, `constraints`, `dependencies`, `decisions`, `test_strategy`, `edge_cases`, `invariants` e `out_of_scope`. O tester informa `tests` com os critérios cobertos, `fixtures` e `limitations`. O developer informa `decisions`, `deviations`, `components` e `tests_added`. Listas têm até 30 itens, texto até 1.000 caracteres em uma linha, caminho 300 e símbolo 200. O parecer muda só a versão.

**Consequências.** O Runner recusa, como falha corrigível, caminho do plano inexistente sem `new: true`, critério do tester fora do plano, antes de repetir o RED, e campo acima do limite. O reviewer recebe pelo Git a linha `Arquivos fora do plano sem desvio declarado`, como fato e não como recusa, ou `não verificado` em tarefa trivial ou com plano anterior à `0.3.0`. A comparação usa igualdade de caminho, então um diretório no plano gera falso positivo informado. Handoffs `0.1.0` e `0.2.0` continuam legíveis e retomáveis, e uma sessão nova que grava `0.2.0` é recusada após a promoção.
