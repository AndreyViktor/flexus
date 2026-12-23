# 0028 · versão explícita do modelo por papel

**Estado.** Proposto.

**Contexto.** Os papéis usavam só aliases, e trocar o modelo de um alias exige promoção ([ADR 0005](0005-adaptadores-de-harness.md)). Em 2026-12-23, uma pessoa pediu para escolher o modelo e a versão exatos de cada etapa em cada workflow. A CLI do Claude Code aceita qualquer ID e troca em silêncio o que não suporta: Opus 4.6 e Sonnet 4.6 rodam `xhigh` como `high`, e o Haiku 4.5 ignora o esforço e sai do modo `auto`.

**Decisão.** `agents.<papel>.model` aceita um alias ou uma versão que comece por `claude-` ou `gpt-`. `resolve_agent` recusa, antes da primeira sessão, versão de outro harness, versão que não roda em `auto` e esforço que a CLI não aplica. A base é `versions`, no adaptador, medida por [T069.py](../evidence/T069.py). Uma versão fora do catálogo é aceita, para que um modelo novo não espere uma promoção, e a conferência do modelo no início da sessão continua. O registro fica com `alias` nulo. A tabela de preços cobre todo o catálogo.

**Consequências.** Um nome errado com forma válida só falha na primeira sessão do papel, com causa `configuration`. Uma versão que a CLI instalada não conhece roda, mas o custo informado usa preços de outro modelo: com a CLI 2.1.346, o Sonnet 5.6 sai pelo dobro. A estimativa pela tabela mostra essa diferença. O catálogo precisa ser conferido quando a CLI mudar. O valor novo só vale depois de promovido, e um rollback para um runtime anterior recusa o arquivo que o usa. O schema continua 0.1.0, porque todo arquivo válido antes continua válido. Agentes diferentes por workflow são de T070.
