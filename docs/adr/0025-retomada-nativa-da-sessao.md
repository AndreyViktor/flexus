# 0025 · retomada nativa da sessão

**Estado.** Proposto.

**Contexto.** A retomada por etapa ([ADR 0014](0014-retomada-por-etapa.md)) sempre abre sessão nova do papel pendente. A [especificação de T022](../specs/fase-g-resiliencia.md#t022) pede avaliar se continuar a conversa do próprio harness preserva as garantias da sessão e reduz o custo de cache. As [evidências](../evidence/T022.md) rodaram as CLIs reais com configuração isolada e calcularam o custo do primeiro pedido pelos registros de sessão.

**Decisão.** Claude Code: recusar. `claude --resume` aplica modo, modelo e diretório da nova linha de comando e os mostra no `init`, mas o `init` não informa o esforço nem as regras de `--settings`, e o id é aceito a partir de outro diretório (C1). A retomada só economiza abaixo da validade de 1 h do cache, quando o primeiro pedido custa de 5 % a 8 % da sessão nova nos papéis em Opus; acima dela custa 2 a 3 vezes mais, porque reescreve o contexto máximo. As interrupções de cota registradas renovaram após 1,50 h e 1,85 h, e as esperas de provedor de 60 minutos atingem a validade (C2). Codex: recusar. `codex exec resume` recusa `--approve-for-me` e não oferece `--sandbox`, então o modo de aprovação e a sandbox exigidos não podem ser garantidos (C1). A sessão nova continua o único caminho do Runner.

**Consequências.** Nada muda em `runner/`, `providers/` ou nos testes. A economia possível em esperas curtas de provedor fica sem uso. Reavaliar se uma versão das CLIs informar esforço e regras no `init` e o Codex aceitar aprovação e sandbox na retomada, ou se os registros mostrarem interrupções curtas frequentes.
