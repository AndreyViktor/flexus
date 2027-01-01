# Fase P · qualidade do código e das entregas

**Resultado esperado.** Um erro de preenchimento não para um ciclo, o código novo nasce simples, o que já é grande diminui aos poucos e a revisão recebe pronto o que um programa consegue verificar. Pedidos de uma pessoa em 2026-12-28.

## Ponto de partida

- Em 2026-12-28, um ciclo parou em T109 porque o developer omitiu `test_changes` na terceira entrega, depois de preencher certo nas duas anteriores. O Runner só confere depois que a sessão termina.
- Medição aproximada do mesmo dia, sem testes: 194 de 1.225 funções Python com complexidade acima de 10, e 95 acima de 15. `run_cycle` tem 112 e `run`, em `runner/cycle.py`, tem 109.
- 8 de 116 arquivos passam de 500 linhas. O maior é `scripts/flexus-worktree.py`, com 1.616.
- De cerca de 176 achados distintos em 120 revisões, 76 são falta de teste ou teste fraco. A revisão costuma prová-los alterando uma linha à mão.
- Em 2026-12-30, depois das refatorações, 18 de 125 módulos Python estão em 6 grupos de imports circulares, contando os imports dentro de funções. Em `54f5406` eram 14 de 90, em 5 grupos. T114 e T119 criaram um grupo, e T120 fez `runner` importar `panel`. A orientação de separar por responsabilidade existe desde 2026-12-16 e não segurou o crescimento.

## Contratos da fase

**Não piorar.** Um limite vale para o que a tarefa mexeu, comparado com o commit inicial dela. O que já passa do limite e não foi tocado não reprova.

**Dividir por assunto.** O tamanho é um sinal. Cortar um arquivo ao meio para caber no limite não atende ao aceite.

**Refatorar não muda comportamento.** T115, T116, T117 e T120 usam o workflow Leve, por escolha de uma pessoa, e rodam uma por vez. Nenhuma asserção muda. Um teste só pode mudar o caminho de um import ou de uma substituição, com declaração em `test_changes`. Mensagens, códigos de saída, eventos e estado gravado continuam iguais. Se a revisão de T115 apontar problema na divisão, T116, T117 e T120 passam ao Padrão. T130 segue as mesmas regras no Leve. T131 as segue no Padrão, porque faltam testes das proteções que ela move.

**Impedir antes de corrigir.** T128 vem antes de T130 e T131, para que nenhum ciclo novo entre enquanto os atuais são desfeitos. As decisões de T128 a T131 foram aprovadas por uma pessoa em 2026-12-30.

**Pasta por assunto.** T132 a T134 vêm depois de T131, porque uma pasta não desfaz um ciclo: ele só passaria a atravessar pastas. Pedidos de uma pessoa em 2026-12-31.

## Conclusão da fase

1. Uma entrega com declaração incompleta é corrigida na própria sessão.
2. Nenhum dos três arquivos refatorados passa de 500 linhas.
3. A revisão recebe a lista de mudanças que nenhum teste notou.
4. Nenhuma entrega cria dependência circular, e restam no máximo três pares de módulos em ciclo.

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

## T128

**Impedir ciclos de imports e o crescimento de classes.** Amplia o gate de T114, sempre comparando com o commit inicial da tarefa.

| Aceite | Verificação |
| --- | --- |
| Reprova um ciclo novo de imports entre módulos do projeto e um módulo novo em um ciclo existente. | Ciclo de dois e de três módulos, e grupo que ganha um módulo. |
| Um import dentro de função conta como os do topo. | Ciclo fechado só por ele. |
| Um ciclo fechado só por imports de anotação de tipos avisa a revisão e não reprova. | Import em `TYPE_CHECKING`. |
| A falha mostra o caminho completo, como `a → b → a`, com o arquivo e a linha do import que o fecha. | Saída do gate. |
| Uma classe com mais de 300 linhas não cresce, e uma nova tem até 300. | Classe com 300 e com 301, e classe grande que diminui, fica igual e cresce. |
| O tamanho da classe aceita exceção com motivo, avaliada pela revisão. Um ciclo não aceita exceção. | Com e sem motivo, e exceção pedida para um ciclo. |
| A revisão recebe avisos de arquivo alterado com mais de 400 linhas e de módulo que passou a importar mais módulos do projeto, com o número antes e depois. | Um caso por aviso, sem reprovação. |
| O que já existia e não piorou não reprova. Renomear um módulo de um ciclo antigo não o torna novo. | Ciclo antigo intocado, reduzido e com módulo renomeado. |

- **Restrições.** Usa a leitura de imports que o verificador já tem, sem dependência nova. O próprio verificador não pode aumentar o ciclo de `gates`.
- **Fora do escopo.** JavaScript e projetos consumidores, que ficam para uma tarefa posterior. Limite para a quantidade de imports, que depende dos dados dos avisos.
- **Documentação.** Guia de gates, instruções do developer e do tester, e ADR.

## T129

**Instruções que não competem.** O planner deve planejar a menor entrega e o developer deve escrever o mínimo de código, enquanto as práticas gerais pedem para separar por assunto. O texto não diz o que vence, e acrescentar ao arquivo existente é o caminho mais curto.

| Aceite | Verificação |
| --- | --- |
| As práticas gerais dizem que a menor entrega é a que acrescenta menos comportamento, não a que mexe em menos arquivos. Separar um assunto em módulo próprio faz parte da entrega. Opção, configuração ou generalização que o aceite não pede continua fora. | Leitura das práticas e das instruções dos papéis, sem frase que as contrarie. |
| O plano traz, para cada arquivo novo, a responsabilidade em uma frase e quem vai usá-lo. | Plano com e sem os dados. |
| Quando a tarefa acrescenta outro assunto a um arquivo, ou mexe em um com mais de 400 linhas, o plano decide entre separar e manter, com o motivo. | Um caso por situação. |
| O developer segue a divisão do plano ou declara o desvio com o motivo. Ele separa só o que a tarefa toca. Uma limpeza maior vira sugestão no plano, para uma pessoa decidir. | Instruções dos papéis. |
| A revisão compara o código com a divisão do plano e tem a categoria `design`. Um módulo que só repassa chamadas, e cuja exclusão não espalharia complexidade, é um achado. | Handoff com a categoria, e versões anteriores ainda aceitas. |
| Um achado de `design` só bloqueia em dois casos: o código contraria a divisão do plano sem explicar, ou põe um assunto novo em arquivo ou classe acima do limite. | Instruções da revisão. |
| O Runner informa ao planner e à revisão o tamanho dos arquivos e das classes citados e quanto eles cresceram nas últimas tarefas. | Prompt dos dois papéis, com arquivo novo e com histórico curto. |
| No Leve, a divisão vem da especificação. Sem ela, o developer decide e escreve o motivo na entrega. | Instruções do developer. |

- **Restrições.** Substituir as frases que competem em vez de somar regras. Medir o tamanho das instruções antes e depois. Um handoff gravado em versão anterior continua válido.
- **Depois da entrega.** Comparar as dez tarefas seguintes com as dez anteriores em crescimento de arquivos, imports por módulo, achados de `design`, correções e custo. É um indício, porque as tarefas são diferentes. Se o custo subir sem melhora no código, rever o texto.
- **Referências.** Ideias de [codebase-design](https://github.com/mattpocock/skills/blob/main/skills/engineering/codebase-design/SKILL.md), [writing-plans](https://github.com/obra/superpowers/blob/main/skills/writing-plans/SKILL.md) e [clean-modules](https://github.com/epatel/agent-skills/blob/main/clean-modules/SKILL.md). Nenhuma é instalada.
- **Documentação.** ADR.

## T130

**Desfazer os ciclos simples.** Um commit por passo, sem mudar comportamento.

1. **Gates.** Mover a função `git` e o erro `GateUnavailable`, hoje em `runner/gates/gates.py`, para um módulo sem dependência de outros do Runner. Há mais quatro funções `git` em `attempts`, `checkouts`, `executions` e `reading`: juntar só as que fazem o mesmo, com os mesmos erros, e registrar por que as outras ficam.
2. **Painel.** Devolver ao script a parte de `panel_command`, em `runner/consult.py`, que usa `panel`, e proibir em `quality-gates/code-rules.json` que `runner` importe `panel`.
3. **Data e hora.** Mover `MOMENT`, `now` e `parse_moment`, hoje em `runner/state.py`, para um módulo próprio, usado também por `runner/telemetry.py`.

| Aceite | Verificação |
| --- | --- |
| `gates`, `code_limits`, `code_rules` e `runtime_files` não formam ciclo, nem `state` e `telemetry`. | Verificador de T128, antes e depois. |
| `runner` não importa `panel`, e a fronteira reprova se voltar. | Gate com o import de volta. |
| Mensagens, códigos de saída, eventos e estado gravado continuam iguais. | Testes atuais, sem mudança em asserções. |
| `scripts/flexus-worktree.py` continua com até 500 linhas. | Gate `code-limits`. |

- **Restrições.** O script tem 498 linhas. Se a volta do painel não couber, ela vai para um módulo fora de `runner` e de `panel`, não para um corte artificial. Um teste só muda o caminho de um import ou de uma substituição, com declaração em `test_changes`.
- **Fora do escopo.** Os pares `configuration` e `workflows`, `report` e `calibration`, `linux` e `scheduler`. Eles ficam para quando uma tarefa já mexer neles.

## T131

**Desfazer o ciclo da instalação.** `executions`, `home`, `installations`, `limits`, `releases` e `runtimes` dependem uns dos outros, com sete imports dentro de funções. Os locks moram em `runtimes`, e a localização da pasta de dados mora em `home`, junto com a migração.

| Aceite | Verificação |
| --- | --- |
| Antes de mover código, há testes que falham sem cada proteção que será movida: lock da versão, lock do projeto, versão ativa e pasta de dados trocada durante o comando. | Cada proteção desligada em uma cópia, com o teste que a nota. |
| Os locks, a localização da pasta de dados e o empacotamento de versões ficam em módulos separados, e os seis módulos não formam ciclo. | Verificador de T128. |
| Instalar, promover, voltar, migrar, adotar um pacote e remover uma versão continuam iguais, também com dois comandos ao mesmo tempo. | Testes atuais e os novos, sem mudança em asserções existentes. |
| Uma instalação e um lock criados pela versão anterior continuam valendo. | Comando novo com dados e lock da versão anterior. |

- **Restrições.** Não muda formato nem lugar de arquivo gravado. Nenhum teste toca a instalação real da máquina.
- **Achado ligado.** `T115/2#R1` mostra que nenhum teste de `tests/worktrees` nota a falta das conferências do lock, da versão ativa e do HEAD da retomada. As duas primeiras são cobertas aqui, e a terceira precisa ser coberta ou respondida.
- **Documentação.** Dogfooding, se os módulos citados mudarem.

## T132

**Imports no topo do arquivo.** Um import dentro de função esconde uma dependência e, às vezes, um ciclo. Em `feb294c`, a regra `PLC0415` do Ruff aponta 49 em `scripts/flexus-worktree.py` e 18 no resto do produto.

| Aceite | Verificação |
| --- | --- |
| Os imports internos sem motivo sobem para o topo. Os que ficam têm o motivo escrito ao lado. | `PLC0415` sobre `runner`, `panel`, `scripts`, `providers`, `flexus_config` e `launcher`. |
| O gate reprova um import interno novo sem motivo escrito e diz arquivo, linha e módulo. | Com motivo, sem motivo, só movido e já existente. |
| A revisão recebe cada motivo novo para avaliar. | Prompt da revisão. |
| O que cada comando carrega ao iniciar continua funcionando sem as dependências opcionais. | Testes atuais, e início sem `yaml` onde ele hoje não é exigido. |

- **Restrições.** Os 49 de `scripts/flexus-worktree.py` são propositais: o caminho dos módulos só é definido depois que o script começa. Ficam como estão, com um motivo único para o arquivo. O verificador roda o Ruff com `--ignore-noqa`, então o motivo precisa de outro lugar, e o plano o escolhe.
- **Fora do escopo.** Os 41 imports internos dos testes que já existem, e desfazer os três pares em ciclo.
- **Documentação.** Gates.

## T133

**Mapa de pastas do `runner` e a pasta dos gates.** Os 91 arquivos do `runner` estão soltos em uma pasta só, e nenhuma instrução diz onde um arquivo novo deve ficar.

| Grupo | Assunto | Exemplos |
| --- | --- | --- |
| Ciclo | Escolhe e encadeia as tarefas | `cycle`, `cycle_start`, `cycle_closing` |
| Entrega | Conduz os papéis em uma tarefa | `delivery`, `flow`, `handoffs` |
| Gates | Verifica o código | `gates`, `code_limits`, `import_cycles` |
| Contexto | Monta o que o agente recebe | `context`, `prompt`, `validity` |
| Execuções | Projetos, paralelismo e limites da máquina | `executions`, `parallel`, `limits` |
| Instalação | Instala e troca versões | `home`, `runtimes`, `releases` |
| Relatórios | Registra e mede | `telemetry`, `report`, `prices` |

| Aceite | Verificação |
| --- | --- |
| O plano dá uma pasta a cada arquivo do `runner`, ou o motivo para ele ficar na raiz, e o mapa entra na arquitetura. | Lista completa de arquivos comparada com o mapa. |
| Os módulos dos gates ficam na pasta deles, sem mudar comportamento. | Testes atuais, sem mudança em asserções. |
| `python -m runner.gates` e os comandos citados nos documentos em vigor continuam valendo. | Execução de cada comando citado. |
| A instalação, a promoção e o pacote incluem as subpastas. | Promoção e pacote de um commit com a pasta, e recusa quando falta um arquivo dela. |
| As práticas gerais dizem que um arquivo novo vai para a pasta do assunto, e o plano justifica quando nenhuma serve. Valem para qualquer projeto, sem citar as pastas do Flexus. | Leitura das práticas e das instruções dos papéis. |

- **Restrições.** Handoffs, evidências e históricos antigos continuam com os caminhos da época. O verificador de documentos não pode reprovar por isso.
- **Documentação.** Arquitetura, gates e ADR.

## T134

**Os outros grupos nas pastas deles.** Segue o mapa de T133, um commit por grupo, sem mudar comportamento.

| Aceite | Verificação |
| --- | --- |
| Cada arquivo do `runner` está na pasta do mapa. | Lista completa de arquivos comparada com o mapa. |
| `quality-gates/code-rules.json` proíbe os imports entre pastas que hoje não existem e que o mapa não prevê. | Gate com um import proibido por fronteira. |
| Mensagens, códigos de saída, eventos e estado gravado continuam iguais. | Testes atuais, sem mudança em asserções. |
| A versão instalada antes da mudança consegue promover a nova, e o rollback volta à anterior. | Promoção e rollback simulados entre as duas. |

- **Restrições.** As versões já instaladas procuram pelo nome `runner/home.py`, `runner/runtimes.py`, `runner/executions.py`, `runner/installations.py` e `runner/parallel.py` no commit para saber o que ele oferece. Esses cinco arquivos ficam na raiz do `runner` enquanto uma versão com essa conferência puder promover. Um teste só muda o caminho de um import ou de uma substituição, com declaração em `test_changes`.
- **Ponto de partida.** Uma primeira entrega, feita em 2026-12-31, está na branch local `backup/t134`, de `f6fe84c` a `a08b635`. Os testes dela passaram, e ela foi recusada pelo limite de `test_changes`, que T138 corrige. Reaproveite esses commits e confira o resultado. O gate `code-limits` reprovou o crescimento de quatro arquivos grandes: `panel/live.py` (511 linhas, limite 508), `runner/report.py` (644, 642), `tests/runner/test_report.py` (740, 739) e `tests/runner/test_resume.py` (886, 884).
- **Fora do escopo.** `panel` e as outras pastas do projeto.
- **Documentação.** Arquitetura e dogfooding.

## T135

**Plano e revisão de acordo.** Corrige os achados `T129/4#R2` e `T129/4#R3`.

| Aceite | Verificação |
| --- | --- |
| No painel, um arquivo novo do plano sem `reason` mostra a `responsibility`. Com `reason`, continua mostrando o `reason`. | Os dois casos em `tests/panel/test_session.py`. |
| Quando o plano escolhe `keep` com motivo, um assunto novo em arquivo acima de 400 linhas ou classe acima de 300 gera achado `design` no máximo `medium`. | Leitura de `agents/reviewer.md`. |
| Sem decisão do plano para o arquivo, o mesmo caso continua `high`. Ir contra a divisão do plano sem explicar também. | Leitura de `agents/reviewer.md`. |

- **Decisão.** O plano vence quando justifica o `keep`: a revisão pode comentar, mas não bloquear por isso. Aprovada por uma pessoa em 2026-12-31.
- **Onde.** `_item`, em `panel/session.py`, e o parágrafo sobre `design` em `agents/reviewer.md`.
- **Fora do escopo.** Os outros achados de T129.
