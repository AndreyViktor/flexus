# Fase P · qualidade do código e das entregas

**Resultado esperado.** Um erro de preenchimento não para um ciclo, o código novo nasce simples, o que já é grande diminui aos poucos e a revisão recebe pronto o que um programa consegue verificar. Pedidos de uma pessoa em 2026-12-28.

## Ponto de partida

- Em 2026-12-28, um ciclo parou em T109 porque o developer omitiu `test_changes` na terceira entrega, depois de preencher certo nas duas anteriores. O Runner só confere depois que a sessão termina.
- Medição aproximada do mesmo dia, sem testes: 194 de 1.225 funções Python com complexidade acima de 10, e 95 acima de 15. `run_cycle` tem 112 e `run`, em `runner/cycle.py`, tem 109.
- 8 de 116 arquivos passam de 500 linhas. O maior é `scripts/flexus-worktree.py`, com 1.616.
- De cerca de 176 achados distintos em 120 revisões, 76 são falta de teste ou teste fraco. A revisão costuma prová-los alterando uma linha à mão.

## Contratos da fase

**Não piorar.** Um limite vale para o que a tarefa mexeu, comparado com o commit inicial dela. O que já passa do limite e não foi tocado não reprova.

**Dividir por assunto.** O tamanho é um sinal. Cortar um arquivo ao meio para caber no limite não atende ao aceite.

**Refatorar não muda comportamento.** T115, T116, T117 e T120 usam o workflow Leve, por escolha de uma pessoa, e rodam uma por vez. Nenhuma asserção muda. Um teste só pode mudar o caminho de um import ou de uma substituição, com declaração em `test_changes`. Mensagens, códigos de saída, eventos e estado gravado continuam iguais. Se a revisão de T115 apontar problema na divisão, T116, T117 e T120 passam ao Padrão.

## Conclusão da fase

1. Uma entrega com declaração incompleta é corrigida na própria sessão.
2. Nenhum dos três arquivos refatorados passa de 500 linhas.
3. A revisão recebe a lista de mudanças que nenhum teste notou.

## Decisões em aberto

| Decisão | Recomendação | Decide |
| --- | --- | --- |
| Ferramenta de análise do Python | Ruff, com versão fixa e só no desenvolvimento do Flexus. A alternativa é código próprio com a biblioteca padrão. Instalar exige autorização. | Uma pessoa, antes de T114 |
| Tempo e quantidade máximos de T118 | Medir em entregas já concluídas antes de fixar. | T118 |

## T113

**Conferir a entrega antes de encerrar.** O agente roda um comando curto como último passo e corrige o que faltar na mesma sessão.

| Aceite | Verificação |
| --- | --- |
| O comando aplica à entrega as mesmas regras do Runner, pelo mesmo código: formato, `test_changes`, evidência inexistente e achado sem resposta. | Um caso por regra, com o mesmo motivo no comando e no Runner. |
| A resposta diz o que falta, com o caminho ou o ID. | Teste alterado sem declaração. |
| O comando roda na sandbox do papel, sem permissão nova, e não altera arquivo, Git nem estado. | Claude Code e Codex simulados, e comparação do checkout antes e depois. |
| As instruções de cada papel que entrega handoff pedem o comando como último passo. | Instruções dos papéis. |
| O Runner continua conferindo tudo depois da sessão, mesmo que o agente diga que conferiu. | Entrega inválida sem uso do comando. |

- **Restrições.** A exigência da declaração continua. Um handoff aprovado pelo comando não dispensa nenhum gate.

## T114

**Limite de complexidade e de tamanho.** Um gate entre o developer e a revisão, com os demais gates da tarefa.

| Aceite | Verificação |
| --- | --- |
| Uma função Python nova tem complexidade ciclomática de até 10. | Função com 10 e com 11. |
| Uma função que já passava de 10 e foi alterada sai menos complexa do que entrou. | Diminuiu, ficou igual e aumentou. |
| Um arquivo de código com mais de 500 linhas não cresce, e um novo tem até 500. Vale para Python e para o JavaScript do painel. | Um caso por regra e linguagem. |
| O que a tarefa não mexeu não reprova, e uma função só movida não conta como alterada. | Função acima do limite intocada e movida. |
| A falha diz arquivo, função, valor e limite. | Saída do gate. |
| Uma exceção exige motivo registrado na entrega, e a revisão recebe cada uma para avaliar. | Com e sem motivo. |
| A comparação usa o commit inicial da tarefa, e a entrega não consegue mudar o limite que a julga. | Entrega que altera a configuração do limite. |

- **Restrições.** Refazer a medição do ponto de partida com a ferramenta escolhida antes de fixar o limite, porque cada uma conta de um jeito. Variável inexistente, import e variável local sem uso entram aqui, porque a ferramenta traz as três.
- **Ferramenta.** [Ruff](https://docs.astral.sh/ruff/) para o Python, aprovado por uma pessoa em 2026-12-29. A versão 0.17.8 está instalada no `.venv` do Flexus, e a tarefa declara a versão exata nas dependências. Com ele, 51 funções passam de complexidade 10 em `54f5406`. O tamanho dos arquivos e o JavaScript do painel ficam com um verificador próprio.
- **Fora do escopo.** Reduzir o que já existe, que é das tarefas de refatoração. Cada projeto consumidor escolhe a ferramenta da própria linguagem.

## T115

**`run_cycle` em partes.** A função tem 399 linhas em `scripts/flexus-worktree.py` e guarda o estado em funções internas. Mover nesta ordem, com um commit por passo e os testes afetados passando em cada um:

1. **Opções.** As combinações recusadas, os limites e as autorizações do ciclo viram funções sem efeito em um módulo de `runner/`.
2. **Gates do ciclo.** `gate_turn`, `round_progress`, `confirm_red`, `report_gate`, `recorded_events`, `reuse_pass`, `check_with_gates`, `check_feature` e `check_base` viram uma classe em um módulo de `runner/`. `verified_head` e `verified_feature` são atributos dela. `gate_context` e `run_gates` vão junto, porque `runner/` não importa o script.
3. **Prompt.** `pinned_prompt` vai para um módulo próprio e recebe as instruções já lidas.
4. **Retomada e agentes.** `prepare_resume` e a resolução de configuração, agentes e fatos do ciclo viram funções separadas.
5. **Sequência.** `run_cycle` fica só com a ordem dos passos.

| Aceite | Verificação |
| --- | --- |
| Nenhuma função resultante passa de complexidade 10. | Gate de T114. |
| As conferências do lock, da versão ativa e do HEAD continuam no mesmo momento. | Testes atuais e leitura do diff por passo. |
| Todos os gates passam sem mudança de asserção. | Catálogo completo e diff dos testes. |
| A promoção recusa um candidato sem um dos módulos novos. | Teste atual dos arquivos do runtime. |

## T116

**`run` em partes.** A função tem 352 linhas em `runner/cycle.py`. Mover nesta ordem, com um commit por passo:

1. **Fechamento da tarefa.** `verified_result`, `received`, `finish`, `integrate` e `correct` vão para um módulo próprio, com as listas de pendências em um objeto.
2. **Prévia.** Todo o caminho de `dry_run` vira uma função, separada do ciclo real.
3. **Retomada.** A leitura da tarefa registrada e a reconstrução da fila, das esperas e das dependências viram funções.
4. **Laço.** Escolher a próxima tarefa e abri-la são duas funções. `run` fica só com a ordem dos passos.

| Aceite | Verificação |
| --- | --- |
| Nenhuma função resultante passa de complexidade 10, e `runner/cycle.py` tem até 500 linhas. | Gate de T114. |
| A ordem entre conferência, gravação de estado, referência do Git e evento continua igual. | Testes atuais de retomada e interrupção, e leitura do diff por passo. |
| Todos os gates passam sem mudança de asserção. | Catálogo completo e diff dos testes. |

## T117

**`Flow` em partes.** A classe tem 745 linhas em `runner/delivery.py`. Mover nesta ordem, com um commit por passo:

1. **Conferências.** Os métodos `_check_*` que julgam um handoff vão para um módulo próprio, junto do que T113 já tiver separado. Eles recebem os fatos e não leem o estado de `Flow`.
2. **Fatos do prompt.** `_facts`, `_claims`, `_requirement`, `_visible`, `_marked` e `_unplanned` vão para outro módulo.
3. **Sessão.** `_stage`, `_session` e `_read_result` ficam em `Flow`, divididos por passo.

| Aceite | Verificação |
| --- | --- |
| Nenhuma função resultante passa de complexidade 10, e `runner/delivery.py` tem até 500 linhas. | Gate de T114. |
| Cada recusa mantém o tipo de erro e o texto, porque o texto identifica a falha repetida. | Testes atuais de recuperação. |
| Todos os gates passam sem mudança de asserção. | Catálogo completo e diff dos testes. |

## T118

**Mudanças que nenhum teste nota.** Depois dos gates e antes da revisão, o Flexus altera uma linha por vez em uma cópia, roda os testes ligados a ela e lista as alterações que passaram.

| Aceite | Verificação |
| --- | --- |
| Só as linhas de código alteradas pela tarefa são testadas, dentro de um limite de tempo e de quantidade. | Tarefa pequena, e tarefa que atinge o limite. |
| O resultado diz quantas alterações foram testadas, notadas, não notadas e deixadas de fora. | Um caso de cada. |
| A revisão recebe arquivo, linha e alteração das não notadas e decide. O resultado não reprova a entrega. | Prompt da revisão. |
| O checkout e o Git da tarefa não mudam, e uma alteração que trava é encerrada. | Laço infinito e comparação antes e depois. |
| O comando também roda sob demanda em um arquivo escolhido. | Um arquivo de `runner/`. |
| A evidência traz a duração e quantos avisos eram úteis em entregas já concluídas. | Medição em ao menos três tarefas. |

- **Restrições.** Espera a vez da máquina, como os gates. Virar gate obrigatório depende de uma pessoa, com a medição em mãos.
- **Fora do escopo.** JavaScript.

## T119

**Outras regras sem execução.** Amplia o gate de T114, sempre no que a tarefa mexeu.

| Aceite | Verificação |
| --- | --- |
| Função, import ou variável que ninguém usa reprova. Uma lista declarada cobre o que é chamado por nome ou por outro projeto. | Um caso de cada, e uma exceção. |
| Link quebrado ou caminho inexistente citado na documentação reprova. | Arquivo renomeado e âncora inexistente. |
| `except` que engole qualquer erro e nome inexistente reprovam. | Um caso de cada. |
| Um import que atravessa uma fronteira declarada entre módulos reprova. | Fronteira declarada e violada. |
| Um segredo gravado no código reprova sem aparecer na saída. | Segredo fictício. |
| Duplicação aparece só como aviso para a revisão. | Bloco copiado com nomes trocados. |

- **Restrições.** Sem rede. Se uma regra der muitos alarmes falsos no código atual, ela entra como aviso, e a evidência diz por quê.
- **Fora do escopo.** Conferência de tipos e vulnerabilidades em dependências.

## T120

**O restante de `scripts/flexus-worktree.py`.** Depois de T115. Mover nesta ordem, com um commit por passo:

1. **Opções da linha de comando.** As funções `add_*`, `maximum`, `interval` e a montagem do parser vão para um módulo.
2. **Consulta.** `show_*`, `panel_command`, `describe_schedule` e `control` vão para outro.
3. **Experimento.** `experiment_plan`, `check_experiment_task`, `additional_review` e `run_experiment` vão para outro.
4. **Entrada.** `main` só encaminha cada comando à sua função. O script mantém o caminho e os comandos, porque o launchd e os projetos o chamam.

| Aceite | Verificação |
| --- | --- |
| Nenhuma função resultante passa de complexidade 10, e o script tem até 500 linhas. | Gate de T114. |
| Cada comando mantém opções, ajuda, saída e código de saída. | Ajuda de cada comando antes e depois, e testes atuais. |
| O agendador e os projetos continuam funcionando pelo caminho atual. | Testes atuais de `tick` e de consumidor. |
| Todos os gates passam sem mudança de asserção. | Catálogo completo e diff dos testes. |
