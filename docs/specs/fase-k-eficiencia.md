# Fase K · eficiência do ciclo

Reduz o tempo de gates repetidos e o contexto que todo papel lê, com base no relatório da linha de base.

## Ponto de partida

Medido nas 43 sessões completas desde a promoção após T030 e nos eventos do ciclo `20261216T010656-23429`.

- Cada rodada de gates leva cerca de 13 min: `worktrees` ~465 s e `runner` ~310 s, em sequência. O ciclo roda os gates após cada sessão do developer e no commit final.
- Em T033, o reviewer só gravou o handoff, e os gates rodaram outros 13,6 min. T047, só documentação, rodou 3 rodadas, cerca de 39 min. T031 teve 4 rodadas, 52 min.
- O developer roda `runner.gates --stage task` dentro da sessão. Em T033, isso tomou cerca de 20 dos 35 min, contando as esperas. O Runner repete os mesmos gates logo depois. A recuperação por gate reprovado informa só "Gate X falhou com código 1", então o developer não tem como abrir mão da execução própria.
- Do custo do Opus, 45% é escrita de cache, 29% leitura e 25% saída. A escrita acompanha tudo o que entra no contexto.
- `docs/PROGRESS.md` (70 KB, 21 seções de tarefas concluídas) foi lido em 30 de 43 sessões. Arquivos grandes lidos com frequência:

  | Arquivo | Tamanho | Sessões que leram | Observação |
  | --- | --- | --- | --- |
  | `tests/worktrees/test_worktree_runtime.py` | 131 KB | 14 | 92 testes em 1 classe |
  | `runner/delivery.py` | 60 KB | 17 | |
  | `tests/runner/test_delivery.py` | 60 KB | 15 | |

- As suítes leem handoffs reais apenas de tarefas concluídas. Os arquivos de acompanhamento da tarefa atual não são entrada de nenhuma suíte.
- Toda sessão do Claude Code registra `incremental_divergence` em `output_tokens`. O custo informado do tester Haiku em T030 e T034 é o dobro do estimado, com os mesmos tokens.

## Ordem e promoção

T051, T049, T050 e T052 entram logo após T034, antes de T035, e o runtime é promovido após T052. T053 e T054 ficam para depois, no início do bloco seguinte ao experimento.

A promoção após T052 corta a linha de base. As sessões anteriores leem o PROGRESS completo e rodam gates repetidos, e as seguintes não. Ao comparar uma tarefa de antes com uma de depois, considere essa diferença. A comparação A/B de T048 não muda, porque as duas condições partem do mesmo commit inicial e usam o mesmo runtime.

## T051

**PROGRESS só com o que está em andamento.** Tarefa concluída sai do arquivo que todo papel lê.

| Aceite | Verificação |
| --- | --- |
| `docs/PROGRESS.md` mantém o cabeçalho e só as seções de tarefas que não estão `DONE`. | Novo verificador `progress`, obrigatório na etapa task: falha se houver seção de tarefa `DONE`. |
| Ao aprovar, o reviewer move a seção da tarefa para `docs/history/progress/{tarefa}.md`, sem alterar o texto. O escopo do reviewer passa a incluir esse caminho e só ele. | Aprovação simulada. Arquivo fora desse caminho continua sendo recusado. |
| As seções concluídas atuais são movidas na mesma tarefa. Links e âncoras para elas continuam funcionando. | Busca por links para `PROGRESS.md#` e diff da migração, só com movimento. |
| AGENTS.md, WORKFLOW e os prompts dos papéis dizem onde fica o histórico e que ele não deve ser lido por padrão, só para investigar uma tarefa anterior. | Teste dos prompts. |

## T049

**Gates sem repetição.** Uma árvore já aprovada não roda as mesmas suítes de novo.

| Aceite | Verificação |
| --- | --- |
| Antes de um gate de comando, o Runner procura o último `PASS` do mesmo gate na mesma tentativa da tarefa, com a mesma definição e o mesmo runtime. Se todo caminho alterado desde aquele commit está nos arquivos de acompanhamento da tarefa, o resultado é reaproveitado. Os arquivos de acompanhamento são `docs/TASKS.md`, `docs/PROGRESS.md`, `docs/history/progress/{tarefa}.md`, `docs/handoffs/{tarefa}/` e `docs/evidence/{tarefa}.md`. O evento `gate` traz `duration_seconds` `null` e `reused_from` com o commit. | Três casos. Reviewer que só altera arquivos de acompanhamento: nenhum gate de comando roda. Qualquer outro caminho alterado: tudo roda. Definição do gate alterada: tudo roda. |
| `FAIL` e `BLOCKED` nunca são reaproveitados. Há execução nova se a árvore estiver suja, se o HEAD não descender do commit reaproveitado ou se não houver evento do `PASS`. | Um caso por condição. |
| Verificadores sem comando, como `diff-check`, `task-evidence` e `progress`, rodam sempre. A etapa `release` nunca reaproveita. | Promoção com `PASS` recente na tarefa roda tudo. |
| Na retomada, só vale um `PASS` registrado nos eventos da mesma tentativa e com commit existente. | Retomada após parada no reviewer. |
| O prompt do developer manda rodar o teste do RED e os módulos de teste afetados, não `runner.gates` inteiro. A execução completa fica com o Runner. | Teste que lê `agents/developer.md`. Transcrição de uma sessão real na evidência. |
| A recuperação por gate reprovado traz até 20 identificadores de testes que falharam: as linhas `FAIL:` e `ERROR:` do unittest, com nome do teste e classe, já mascarados. Nenhuma outra linha da saída entra. | Gate com um teste que falha e um segredo fictício na saída: a nota traz o teste e não o segredo. |

- **Restrições.** Nenhuma redução de cobertura. O reaproveitamento depende só de Git e de eventos, sem confiar no handoff.
- **Fora do escopo.** Escolher gates pelos caminhos alterados no código de produto.

## T050

**Gates em paralelo.** Suítes independentes rodam ao mesmo tempo.

| Aceite | Verificação |
| --- | --- |
| Gates de comando aplicáveis rodam em paralelo, até um limite configurável no catálogo. A ordem dos resultados, dos eventos e do terminal continua a do catálogo. | Dois gates com `sleep` de duração conhecida: o tempo total fica perto do maior, não da soma. |
| A saída de cada gate é capturada separadamente. A verificação de alteração do projeto compara a árvore antes de todos e depois de todos; uma alteração descarta todos os resultados. | Gate que altera um arquivo, rodando ao lado de outro. |
| Tempo limite, interrupção e `SIGTERM` encerram o grupo de processos de cada gate. | Gate preso, enquanto outro termina. |
| Execuções idênticas continuam compartilhando um único resultado (`same_as`). | Caso atual mantido. |
| Cada evento `gate` traz o início, além do fim. O relatório calcula o tempo de gates pela união dos intervalos, sem somar os que se sobrepõem, então o restante do Runner não fica negativo. | Fixture com dois gates sobrepostos. |

- **Restrições.** As suítes rodam juntas sem estado compartilhado. A evidência mostra 3 rodadas paralelas seguidas aprovadas com o catálogo do Flexus.

## T052

**Arquivos grandes divididos por responsabilidade.** Ler a parte necessária em vez de 60–130 KB.

| Aceite | Verificação |
| --- | --- |
| `tests/worktrees/test_worktree_runtime.py`, `runner/delivery.py` e `tests/runner/test_delivery.py` são divididos por responsabilidade. Cada módulo de produto encapsula um comportamento, com dependências explícitas e sem lógica duplicada entre os módulos. Cada módulo de teste cobre um assunto e reutiliza fixtures compartilhadas, em vez de copiá-las. | Revisão da estrutura, com o mapa de módulo para responsabilidade na evidência. |
| Os testes são só movidos: o conjunto de IDs é o mesmo antes e depois, e o corpo de cada teste, sem os imports, é idêntico. | Comparação da lista do `unittest` e da AST normalizada de cada teste, registrada na evidência. |
| As importações públicas de `runner.delivery` continuam funcionando. O comportamento não muda. | Suítes inteiras sem alteração fora das importações. |
| O catálogo do Flexus divide o gate `worktrees` pelos novos módulos, para que rodem em paralelo pela T050. | Duração da rodada antes e depois, na evidência. |
| O handoff justifica o movimento dos testes existentes, conforme T043. | Recusa do Runner sem a justificativa. |

- **Fora do escopo.** `tests/runner/test_resume.py`, `tests/providers/test_adapters.py` e `scripts/flexus-worktree.py`, com 43 a 45 KB cada. Ficam para quando uma tarefa os alterar, pela regra de estrutura das [práticas de engenharia](../../methodology/ENGINEERING-STANDARDS.md).

## T053

**Correções do relatório da linha de base.**

| Aceite | Verificação |
| --- | --- |
| Uma tentativa sem `task_end` aparece como "em andamento". O total vai até o último evento ou até o fim da última linha de sessão, o que vier depois, e o restante do Runner não fica negativo. Hoje T034 mostra −373 s. | Fixture de tentativa aberta com sessão parcial. |
| Cada sessão entra só na linha da sua tentativa. Hoje o tempo soma, em cada tentativa, todas as sessões da tarefa no ciclo. | Tarefa com duas tentativas no mesmo ciclo. |
| Nos agrupamentos por modelo e esforço, o retrabalho conta só as sessões do grupo. Correções e primeira revisão aparecem por configuração de papel (papel, modelo, esforço). Hoje o retrabalho conta a tarefa inteira, e o Haiku aparece com 35 sessões de retrabalho para 23 registros. | Fixture com tester Haiku, developer Opus e uma correção: o grupo Haiku fica com 0 sessão de retrabalho. |
| O tamanho da entrega aceita também o título antigo `Txxx Descrição`. Hoje T018 a T024 e T032 ficam sem tamanho, e T032 conta um único commit de 1 linha. | Repositório de fixture com os dois padrões. |

## T054

**Divergências na contagem de tokens.**

| Aceite | Verificação |
| --- | --- |
| A saída por resposta vem da contagem final de cada mensagem. Hoje a soma por resposta é 1–2% do total. Em T033, o developer tem 467 de 29.821, porque o evento `assistant` do `stream-json` traz o uso do início da mensagem. Se o harness não der a contagem final, a saída por resposta fica ausente, não errada. | Stream simulado com uso inicial 3 e final 1.200: registra 1.200. Sessão real com `incremental_divergence` `{}` na evidência. |
| Uma sessão interrompida, que fica só com a soma incremental, marca a saída e o custo estimado como aproximados. | Sessão com `SIGKILL` simulada. |
| O registro e o relatório mostram a diferença entre custo informado e estimado acima de 5%. | Fixture com as duas sessões abaixo. |
| A evidência investiga o custo informado do tester Haiku em T030 (US$ 0,107, estimado 0,057) e T034 (US$ 0,133, estimado 0,058). A transcrição tem os mesmos tokens do registro, um único modelo e só escrita de 1 h, e uma faixa de contexto longo não explica a diferença. O resultado é a causa, com a tabela de preços corrigida se for preço, ou "não explicada". | Cálculo registrado na evidência. |

## T055

**Interrupção dos gates em segundo plano.** Um processo iniciado em segundo plano por um shell não interativo herda SIGINT ignorado, e o `runner.gates` só instala tratamento para SIGTERM. Em 2026-12-17, a promoção após T048, iniciada por um script com `nohup … &`, falhou três vezes: em `test_signals_stop_every_running_gate` (sinal 2), o processo dos gates não saiu em 10 s. Iniciada por um shell em primeiro plano, a mesma promoção passou.

| Aceite | Verificação |
| --- | --- |
| `runner.gates` trata SIGINT como SIGTERM, mesmo quando foi iniciado com SIGINT ignorado: encerra o grupo de processos de cada gate em andamento e sai com código diferente de zero. | Variante do teste atual com o processo iniciado com SIGINT ignorado. Falha por tempo antes da correção. |
| Os demais pontos de entrada do Runner que param por SIGINT não dependem do tratamento herdado. | Lista na evidência, com o tratamento de cada um. |

- **Promoção.** Entra no bloco seguinte ao experimento, antes de T053. Até a promoção após o experimento, a promoção é feita por um shell em primeiro plano.

## T056

**Compatibilidade de versões dos registros declarada em um só lugar.** Em 2026-12-21, `python -m runner.report --project-dir .` no checkout de desenvolvimento parou com `Evento desconhecido ... 'gate', versão '0.6.0'` sobre 8 arquivos reais de eventos. T036 escreveu em `load_events` a condição `version not in (EVENT_VERSION, "0.5.0")` quando `EVENT_VERSION` era 0.6.0. T044 subiu `EVENT_VERSION` para 0.7.0 sem mudar a tupla. O gate 0.6.0, que tem o mesmo formato do 0.5.0, passou a ser lido como anterior a 0.4.0, sem `definition` e `reused_from`, e é recusado. Nenhum teste lia um gate gravado em 0.6.0. O runtime promovido, ainda em 0.6.0, lê os mesmos arquivos.

A causa é estrutural. A compatibilidade está em quatro mecanismos mantidos à mão: `EVENT_EARLIER`, a exceção do `gate`, as exceções de `task_start` e `task_end` em `load_events`, e `ADDED` dos registros de sessão. Cada mudança de versão precisa lembrar de todos. `ADDED` tem a mesma armadilha: `VERSION` é 0.6.0 sem entrada para ela, e os registros 0.6.0 serão recusados quando `VERSION` subir sem que alguém a acrescente.

Versões gravadas em `.git/flexus-runs` em 2026-12-21: eventos 0.3.0, 0.5.0 e 0.6.0. A 0.7.0 existe só nos testes.

| Aceite | Verificação |
| --- | --- |
| Os eventos lidos e as chaves de cada um vêm de um único histórico declarado por evento: a versão em que ele surgiu e as chaves acrescentadas em cada versão posterior. `EVENT_KEYS`, `EVENT_EARLIER` e as exceções de `gate`, `task_start` e `task_end` em `load_events` são derivados dele ou removidos. | Leitura do código. Teste que confere, para cada evento e cada versão conhecida, as chaves derivadas contra uma tabela escrita no teste. |
| Versões são comparadas pela ordem numérica, nunca por pertencerem a uma lista. Subir `EVENT_VERSION` sem mudar o formato de nenhum evento não exige outra alteração para os registros anteriores continuarem legíveis. | Teste que monkeypatcha `EVENT_VERSION` para uma versão posterior e lê as fixtures de todas as versões. Falha antes da correção. |
| A tolerância a chaves acrescentadas depois da versão do evento, que hoje existe só para `acceptance_pending`, o tempo do gate e `comparable`, vira uma regra geral do histórico, não uma exceção por evento. O que as suítes atuais aceitam ou recusam continua igual. | Suítes de eventos existentes sem mudança de asserção. Evento de versão anterior com chave posterior `null` lido para cada evento do histórico. |
| Os registros de sessão seguem o mesmo modelo: `ADDED` e `EARLIER` passam a ser derivados de um histórico por versão, e os formatos sem versão continuam legíveis. | Registro de cada versão e dos três formatos sem versão lido pelo `normalize`. |
| Há uma fixture versionada por versão de evento e de registro de sessão, de 0.1.0 até a atual, com ao menos um exemplo de cada evento que existia na versão. As das versões gravadas (eventos 0.3.0, 0.5.0 e 0.6.0) partem de linhas reais de `.git/flexus-runs`, com identificadores, commits e caminhos substituídos por valores sintéticos. As demais são escritas a partir do histórico. | Teste que lê todas as fixtures com o código atual. O gate 0.6.0 real falha antes da correção. |
| Um teste exige a fixture da versão atual e de cada versão anterior. Subir `EVENT_VERSION` ou `VERSION` sem acrescentar a fixture da nova versão faz a suíte falhar com mensagem que nomeia o arquivo esperado. | Teste com `EVENT_VERSION` monkeypatchado para uma versão sem fixture. |
| `runner.report` do desenvolvimento gera o relatório sobre os registros reais do Flexus. | Comando sobre `.git/flexus-runs` registrado na evidência, com saída 0 e sem o conteúdo do relatório. |

- **Marcador.** A linha do backlog leva `[CORRIGE:T044]`.
- **Restrições.** A leitura continua estrita: evento, versão ou conjunto de chaves desconhecido continua recusado. O formato gravado não muda, `EVENT_VERSION` e `VERSION` continuam 0.7.0 e 0.6.0, e nenhum registro em `.git/flexus-runs` é alterado. Fixtures não trazem texto de agente, saída de comando, caminho fora do repositório nem identificador de sessão real.
- **Documentação.** `docs/DOGFOODING.md`, na parte de eventos e registros: como acrescentar uma chave, um evento ou uma versão.
- **Fora do escopo.** Gate que lê os registros reais no dogfooding. Informar ao developer arquivo e linha de uma falha do `diff-check`.
- **Promoção.** Até a promoção após o experimento, o relatório sobre registros com eventos 0.6.0 continua sendo gerado pelo runtime promovido. T037 precisa do relatório do desenvolvimento: T056 entra antes dela.

## T057

**Arquivos do runtime derivados dos pacotes.** Em 2026-12-22, a execução A de T046 no experimento de contexto parou no gate `worktrees-consumer`, sem recuperação, com `cannot import name 'ledger' from 'runner'`. A execução original de T046 parou no mesmo ponto (`803c139`) e só passou com `8144848`, que acrescentou `runner/ledger.py` e `runner/report_sections.py` a duas listas. T056 repetiu o erro com `runner/versions.py` (`0b125b4`). Em 65 commits com esse gate registrados em `.git/flexus-runs`, as duas únicas reprovações são essas, e o teste passa de forma determinística no commit inicial e na correção: o gate não é instável.

A causa é estrutural. Os arquivos do runtime estão em duas listas mantidas à mão: `EXECUTION`, em `scripts/flexus-worktree.py`, que confere se o commit promovido tem os arquivos, e `RUNTIME_CODE`, em `tests/worktrees/worktree_case.py`, que monta o projeto das suítes de worktree. Um módulo novo precisa entrar nas duas, e nada avisa quem esquece: o runtime real é um worktree completo e funciona, e só as suítes de worktree falham, com um erro de import que não aponta a lista. As listas já divergem: `RUNTIME_CODE` tem `runner/__init__.py`, `providers/tools.py` e `flexus_config/__init__.py`, que `EXECUTION` não confere.

| Aceite | Verificação |
| --- | --- |
| Os arquivos do runtime vêm de uma só declaração: os pacotes Python (`runner`, `providers`, `flexus_config`) e os diretórios e arquivos de dados (`schemas`, `defaults`, `prices`, `quality-gates/methodology.json`). A lista de arquivos é derivada dos arquivos rastreados no commit sob essa declaração. `EXECUTION` e `RUNTIME_CODE` deixam de existir como listas de arquivos. | Leitura do código. Teste que acrescenta um módulo rastreado num pacote de um repositório de teste e o encontra na lista derivada sem outra alteração. |
| A conferência do commit no `promote`, no `rollback` e no catálogo continua recusando um commit sem os arquivos do runtime, agora pela declaração: pacote sem `__init__.py`, diretório de dados vazio ou arquivo que não seja regular. A mensagem nomeia o que falta. | Testes existentes da conferência sem mudança de asserção e caso novo para cada recusa. |
| As suítes de worktree montam o projeto com a mesma derivação, importada do código do runtime, sem cópia da lista. Instruções e papéis vêm de `INSTRUCTIONS` e `ROLE_INSTRUCTIONS`. | Leitura de `worktree_case.py`. Teste que compara os arquivos do projeto montado com a derivação. |
| Um teste lê, pela AST, os imports de `scripts/flexus-worktree.py` e de cada módulo dos pacotes, e exige que todo import de primeira parte, inclusive os feitos dentro de funções, resolva para um arquivo da lista derivada. Um import de pacote de primeira parte fora da declaração falha com o módulo e o arquivo que o importa. | Teste com um import de pacote não declarado num repositório de teste. Falha antes da correção com o pacote acrescentado sem declaração. |
| `docs/DOGFOODING.md`, na parte de promoção, diz o que acrescentar ao criar um módulo, um pacote ou um arquivo de dados. | Leitura. |

- **Restrições.** Só arquivos rastreados entram: um módulo novo sem commit continua fora. O comportamento de `promote`, `rollback`, `run` e `experiment` não muda, nem o conteúdo do runtime, que continua sendo um worktree do commit promovido. Nenhuma dependência nova.
- **Fora do escopo.** Informar ao developer o import que falhou num gate. O `summary` do reviewer fora do contrato, que parou a segunda execução A de T053 no experimento.
- **Promoção.** O Runner não é promovido até o fim do experimento. T057 roda depois de T037.

## Conclusão da fase

A fase termina com T051, T049, T050 e T052 em `DONE`, com o runtime promovido e com uma rodada de gates medida no relatório abaixo de 8 min, sem repetição após aprovação. T053 e T054 concluem as correções de medição, T055 corrige a interrupção dos gates em segundo plano, T056 declara em um só lugar a compatibilidade de versões dos registros, e T057 deriva dos pacotes os arquivos do runtime.
