# Estado e handoff

T008 está em andamento, na terceira tentativa. O plano completo está no [handoff do planner](handoffs/T008/1-technical_planner.json). Ele retoma o da segunda tentativa, encerrada durante o developer para trocar o modelo e o esforço dos papéis, definidos em [flexus.yaml](../flexus.yaml). O código parcial dela está em `refs/flexus/attempts/T008-2`, sem revisão, apenas para consulta.

**Objetivo.** Executar o ciclo por papéis no Meeting Copilot com runtime fixado e gates do produto, com rollback verificado, checklist de release e comparação com baseline equivalente.

**Situação encontrada.**

- `run` só executa no próprio Flexus. O consumidor usa o wrapper da fase A, sem papéis, gates ou métricas.
- O agente simulado dos testes depende de arquivos do Flexus. O tester o adapta ao consumidor junto com o RED.
- A autorização de assinatura vale para o Flexus, mas está no workflow, que o ciclo levaria ao prompt do consumidor.
- O checkout do consumidor fica fora da área de escrita das sessões. O ensaio usa um clone temporário.
- T038 está `BLOCKED` sem espera humana no consumidor e impede qualquer seleção, nas duas entradas.
- Em clone de `0843302`, com Node 26, `npm run verify` passou em 45 s, com 1.177 testes aprovados e 35 ignorados. Com o Node 20, primeiro no `PATH` desta máquina, os testes falham. `verify:swift` não roda dentro da sandbox da sessão, então o ensaio declara os perfis sem `swift` e o registra como não executado. Esses resultados são da primeira tentativa.

**Estado atual.** A revisão pediu correção. `run --project-dir`, o campo `runtime`, os gates do commit inicial, as regras locais e o rollback funcionam em repositórios temporários, e os gates passam. O aceite segue aberto, com oito achados no [parecer](handoffs/T008/4-reviewer.json). Os limites estão em [evidências](evidence/T008.md). Bloqueios novos: nenhum.

**Próximo passo.** O developer responde a todos os achados, nesta ordem sugerida:

1. Testes que faltam para perfis, `paths.progress` e seção de commits assinados (R6 e R7) e lugar do lock no guia (R5).
2. Ensaio em clones do Flexus e do Meeting Copilot, com gates reais (R1).
3. Configuração, checklist e protocolo de comparação em [PILOT.md](PILOT.md) (R2 e R3).
4. ADR 0010 e documentos de arquitetura, gates e README (R8).
5. Divisão com T012 e dependência de T009 (R4).

**Etapas.**

1. RED em `tests/worktrees/` para `run --project-dir`. Feito pelo tester, com o caso descrito acima.
2. Versão do runtime fixada em `flexus.yaml` do consumidor e ciclo executado na raiz dele, com seu catálogo e suas regras locais. A autorização de assinatura passa para os padrões locais do Flexus, com o mesmo texto.
3. Ensaio em clones temporários com agente simulado, gates reais, troca de versão e rollback.
4. Proposta de configuração, checklist de release e protocolo de comparação em [PILOT.md](PILOT.md).
5. Divisão da tarefa: T008 entrega a parte verificável, e a continuação T012 recebe o que depende de uma pessoa. T009 passa a depender de T012.

**Arquivos e gates.** Controlador, configuração, testes e documentos listados no handoff. Gates obrigatórios do runtime na etapa task.

**Dependem de uma pessoa, na continuação.** Promover a versão de T008, autorizar a escrita e a assinatura de commits no consumidor, decidir T038, autorizar o custo das execuções com modelo real e executar a comparação. O aceite físico segue nas tarefas do consumidor.

**Pontos em aberto de T007.**

- Parar em toda recusa, mesmo com resultado válido, pode interromper uma entrega em que o agente contornou a recusa por um caminho permitido. Avalie a frequência no piloto.
- A comparação de falhas ignora durações. Duas asserções que só diferem em um valor como `3 s` contam como a mesma falha e param o ciclo.
- O mascaramento por formato não reconhece nomes como `aws_secret_access_key` ou `DB_PASSPHRASE` quando o valor não está no ambiente do Runner. Revise o arquivo de `--logs` antes de compartilhar.
- O total de paradas que exigem uma pessoa não conta `DONE + ACEITE_PENDENTE`, que aparece nas pendências do ciclo.

Mantenha `scripts/run-codex-tasks.py` e sua suíte idênticos a `v0.1.0`, porque o piloto fixa o hash.
