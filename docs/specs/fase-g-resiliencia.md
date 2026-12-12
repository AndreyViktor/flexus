# Fase G · Resiliência operacional

**Resultado.** Um ciclo interrompido continua da etapa em que parou, inclusive depois de esgotar a cota da assinatura, sem repetir etapas aceitas e sem uma pessoa na rotina. Valem as [regras comuns](README.md#regras-comuns).

## Ponto de partida

| Hoje | Consequência |
| --- | --- |
| `Flow`, em `runner/delivery.py`, guarda etapa, handoffs aceitos, recuperações e achados só em memória. | Uma parada perde a posição. Commits, handoffs e uma linha de métricas por sessão encerrada sobrevivem. |
| `check_pending_tasks` recusa qualquer tarefa `IN_PROGRESS`. | Uma pessoa devolve a tarefa a `TODO`, e o fluxo recomeça pelo plano. As tentativas 1 e 2 de T008 refizeram planos já aceitos. |
| `HarnessError` é uma classe única. | Cota esgotada, rede, modelo inexistente e autenticação param do mesmo jeito. Resolvido em T014. |
| O lock é um `flock`, liberado pelo sistema quando o processo termina. O harness não o herda. | Não existe lock abandonado. Em compensação, uma sessão pode sobreviver ao Runner e fazer commit depois que outro ciclo começou. |
| `SIGTERM` encerra o Runner sem passar por `stop()`. | O harness pode ficar órfão. |
| `status` disputa o lock do ciclo. | O comando falha enquanto um ciclo roda. |
| As sessões escrevem em `.git`, conforme a [decisão 0009](../adr/0009-recuperacao-e-observabilidade.md). | Um arquivo de estado nesse diretório pode ser alterado por uma sessão. |

**Sinais de cota verificados em 2026-12-12, sem usar modelo.**

- Claude Code 2.1.345 contém o evento `rate_limit_event`, com `status`, `resetsAt` em segundos UTC e a indicação de uso excedente pago. Segundo o próprio contrato, ele só existe em contas de assinatura. A sessão supervisora registrou um 429 real, "You've hit your 5-hour limit", em 2026-12-12 01:42 UTC.
- Uma sessão do Runner esgotou a cota em 2026-12-12 06:29 UTC. O histórico dela confirma `error: rate_limit` e `rate_limit_info` com `status`, `resetsAt`, `rateLimitType` e `isUsingOverage`. A forma exata do evento em `stream-json` não foi gravada.
- codex-cli 0.166.0 contém a mensagem "You’ve hit your usage limit", com apóstrofo tipográfico, e um campo interno `resets_at`. O horário só aparece no texto do erro, em hora local, com data quando a renovação não é no mesmo dia. Sem rede, `codex exec` pode continuar tentando sem terminar.
- `claude` aceita `--resume`, `--session-id` e `--fork-session`. `codex exec resume` não lista `--approve-for-me` nem `--sandbox`, exigidos pelo adaptador atual.

## Contratos da fase

**Dois estados separados.** O backlog continua com os estados atuais, e a tarefa interrompida permanece `IN_PROGRESS`. O estado da execução fica fora do backlog:

| Estado da execução | Quem continua |
| --- | --- |
| `running` | O próprio ciclo. |
| `waiting_quota`, `waiting_provider` | Uma pessoa ou o agendador, depois do horário. |
| `interrupted` | Uma pessoa, depois de queda do Runner ou do computador. |
| `paused` | Uma pessoa. |
| `stopped` | Uma pessoa resolve a causa. |
| `cancelled`, `finished` | Ninguém. |

**O estado orienta, o Git comprova.** A retomada relê commits, handoffs e gates com o código do runtime. Um estado adulterado pode causar recusa ou repetição, nunca uma aprovação.

**Causa e consequência.** A lista é fechada, e uma causa desconhecida para o ciclo:

| Causa | Consequência | Consome recuperação |
| --- | --- | --- |
| `quota` | Espera até a renovação. | Não |
| `provider` | Espera com intervalo crescente e limite de tentativas. | Não |
| `delivery` | Volta ao papel, como hoje com `--recoveries`. | Sim |
| `configuration` | Para. Inclui modelo, flag e autenticação. | Não |
| `permission` | Para. Inclui uso excedente pago sem autorização. | Não |
| `security` | Para. Inclui arquivo fora do papel, gate que altera o projeto e modo de permissão divergente. | Não |
| `human` | Segue o contrato atual de espera e aceite. | Não |
| `no_progress` | Para. Inclui limite de recuperações ou de correções atingido. | Não |
| `interrupted` | Retomada explícita. | Não |
| `unknown` | Para. | Não |

## Decisões em aberto

| Decisão | Recomendação | Decide |
| --- | --- | --- |
| Local do arquivo de estado | Diretório Git comum do projeto, ao lado de `flexus-runs`, porque a retomada revalida tudo. A alternativa é um diretório do usuário fora do alcance da sandbox. | Decidido em T013: [ADR 0011](../adr/0011-estado-da-execucao.md) |
| Commits de uma sessão sem resultado confirmado | Não aceitar por si, porque uma recusa de permissão pode ter passado sem registro. A nova sessão do papel parte deles. | T015 |
| Retomada nativa da sessão | Manter sessão nova como padrão. Depois de uma janela de cota, o cache já expirou, e retomar pode reescrever todo o contexto. | T022 |

## Conclusão da fase

1. Com o Runner encerrado à força em qualquer etapa, a retomada termina a tarefa sem repetir plano, RED ou implementação já aceitos.
2. Três tarefas atravessam duas janelas simuladas de cota até `DONE`, sem uma pessoa.
3. Nenhuma causa que exige uma pessoa é retomada pelo agendador.
4. A versão está promovida, e uma pessoa confirmou a passagem por uma janela real de cota (aceite de T021).

## T013

**Estado persistente da execução.** Gravar, a cada transição, o que é necessário para retomar e validar um ciclo.

| Aceite | Verificação |
| --- | --- |
| Um schema versionado descreve o ciclo (projeto, branch, commit inicial, runtime, seleção, fila restante, limite de tarefas, harness e autorizações) e a tarefa (tentativa, etapa, commit inicial de cada papel, handoffs aceitos com commit, RED, último commit com gates aprovados, recuperações e correções restantes, agente por papel, sessão do harness e causa da interrupção). | Teste compara o estado gravado em cada transição do fluxo completo, da correção dirigida, da recuperação, da tarefa trivial e da espera humana. |
| A gravação é atômica. Um encerramento forçado deixa o estado anterior ou o novo, sempre válido. | Falha injetada entre a escrita e a troca do arquivo, e `SIGKILL` em um subprocesso real durante gravações sucessivas. |
| Uma nova tentativa da mesma tarefa recebe o número seguinte, e o estado anterior fica arquivado. | Teste interrompe, devolve a tarefa a `TODO` e executa de novo. |
| O arquivo tem modo 0600, fica fora das árvores de trabalho e não contém texto de agente nem segredo. | Segredo fictício emitido por agente, gate e erro de API não aparece no arquivo. |
| Sem interrupção, sessões, saídas e códigos de retorno continuam iguais. | Suítes atuais sem mudança de asserção. |

- **Restrições.** Um módulo em `runner/`, chamado pelo fluxo em pontos únicos. O estado não vira fonte do backlog. A escrita usa arquivo temporário no mesmo diretório, `fsync` e troca atômica.
- **Documentação.** ADR sobre local, confiança e versão do estado. Arquitetura e guia de operação.
- **Fora do escopo.** Ler o estado para retomar.

## T014

**Causa das interrupções.** Classificar o que o harness informa, para que cota esgotada não pareça falha de implementação.

| Aceite | Verificação |
| --- | --- |
| Cada adaptador devolve uma causa da lista da fase e, quando informados, o horário de renovação em UTC e o limite atingido. | Eventos simulados de cota com e sem horário, sobrecarga, rede, modelo inexistente, autenticação e erro desconhecido, nos dois harnesses. |
| A classificação usa campos estruturados. Texto só é comparado dentro do adaptador, em mensagens de erro do harness. | Mensagem do agente, comando ou arquivo que cite "usage limit" não muda a causa. |
| Recusa de permissão na mesma sessão prevalece sobre qualquer outra causa. | Sessão com recusa e cota esgotada para como `permission`. |
| Uso excedente pago informado pelo harness é registrado, e o Runner não abre outra sessão sem autorização explícita. | Evento simulado de uso excedente após uma sessão aceita para antes da seguinte. |
| A causa aparece no registro da sessão. As causas de `RecoverableError`, `GateFailure`, `DeliveryError`, `PermissionDenied` e `HumanWait` seguem a mesma lista. | Teste parametrizado cobre cada parada atual. Uma causa desconhecida nunca vira espera. |

- **Restrições.** Regras de cada provedor ficam em `providers/`. O Runner conhece apenas a lista.
- **Verificação adicional.** Quando possível, gerar as amostras com as CLIs reais contra um servidor local, como em [T003](../evidence/T003.md). O evento de cota do Claude Code pode não aparecer com chave fictícia. Nesse caso, registre o limite e a origem da amostra.
- **Documentação.** Tabela de paradas no guia de operação.
- **Fora do escopo.** Esperar, repetir ou agendar.

## T015

**Retomada explícita por etapa.** `run --resume` continua o ciclo registrado em uma sessão nova do papel interrompido.

| Aceite | Verificação |
| --- | --- |
| Interrompido em cada papel e na correção dirigida, o ciclo reabre somente o papel pendente. Plano e RED aceitos não são repetidos, e a numeração dos handoffs continua. | Teste encerra o fluxo em cada etapa, retoma e confere a lista completa de sessões. |
| Antes de qualquer sessão, o Runner confere versão do estado, projeto, branch, árvore limpa, runtime ativo, presença e conteúdo dos handoffs aceitos e descendência do HEAD. Cada divergência recusa com a causa. | Casos parametrizados, todos sem sessão aberta. |
| Evidência aceita é conferida sem LLM. O RED é repetido quando o HEAD ainda é o commit do tester, e os gates da etapa task, quando o HEAD não é o último aprovado. | Estado adulterado que declara gate aprovado em commit reprovado não avança. |
| Commits feitos pela sessão interrompida são aceitos como ponto de partida somente se respeitam o escopo do papel e têm o ID no título. Não contam como entrega. | Commit válido, commit fora do escopo e commit alheio à tarefa. |
| Recuperações, correções, seleção e fila continuam do valor registrado. A interrupção não consome recuperação. | Ciclo com duas tarefas interrompido na primeira termina as duas com o limite original. |
| `run` sem a opção continua recusando `IN_PROGRESS` e informa que existe execução retomável. `--resume --dry-run` mostra a etapa e o motivo sem gravar. | Testes da CLI no worktree. |

- **Restrições.** Exigir o mesmo runtime. Somente a tarefa do estado pode estar `IN_PROGRESS`. O prompt recebe a causa e os commits, sem histórico da conversa.
- **Documentação.** Guia de operação e parágrafo de parada no workflow.
- **Fora do escopo.** Árvore com alterações locais, troca de modelo, cota e retomada nativa.

## T016

**Trabalho parcial e sessão órfã.** Preservar o que a sessão interrompida não commitou e impedir duas sessões no mesmo projeto.

| Aceite | Verificação |
| --- | --- |
| Antes de limpar a árvore, o Runner grava alterações rastreadas e arquivos novos não ignorados em `refs/flexus/attempts/`, confere o conteúdo e só então volta ao commit. Se a gravação falhar, nada é descartado. | Teste compara a árvore original com a ref, inclusive arquivo novo, removido, binário e executável. Falha injetada mantém a árvore. |
| Arquivo modificado depois do horário da interrupção, ou interrupção sem horário conhecido, exige confirmação de uma pessoa. | Alteração posterior à parada é recusada, com a lista de arquivos. |
| `SIGINT` e `SIGTERM` encerram o harness antes do Runner e registram a causa. | Processo real sinalizado em sessão simulada longa não deixa filho ativo. |
| O estado identifica o processo do harness. Se ele continuar ativo após a queda do Runner, a retomada é recusada. O Runner não encerra processo que não consegue identificar. | `SIGKILL` no Runner com harness vivo, e PID reutilizado por outro processo. |
| A nova sessão do mesmo papel e da mesma tentativa recebe a ref como consulta. Outros papéis e novas tentativas não a recebem. | Conferência dos prompts. |

- **Restrições.** A ref já usada à mão em T008 vira o formato comum. Nenhuma ref é apagada pelo Runner.
- **Documentação.** Guia de operação, com a forma de consultar e remover uma ref.
- **Fora do escopo.** Reaplicar o trabalho parcial na árvore.

## T017

**Troca autorizada de modelo ou esforço.** Permitir a mudança entre sessões sem invalidar etapas aceitas.

| Aceite | Verificação |
| --- | --- |
| `run --resume --accept-config` aceita commits posteriores à interrupção que mudem somente `agents` em `flexus.yaml`, e mostra a diferença. Plano, RED e limites continuam válidos. | Troca de alias, esforço e provider do papel pendente, com a lista de sessões conferida. |
| Sem a opção, ou com qualquer outro arquivo ou campo alterado, a retomada é recusada. | Casos para outro campo do YAML, outro arquivo e mudança mista. |
| Uma alteração de `agents` feita por commit de sessão da tarefa é recusada. | Commit do developer que troca o próprio modelo. |
| O estado guarda qual configuração valeu em cada sessão. | Estado e registro da sessão após duas trocas. |

- **Restrições.** O runtime não comprova autoria do commit. A autorização é a opção explícita, que o agendador nunca usa.
- **Documentação.** Guia de configuração e de operação.
- **Fora do escopo.** Troca automática, tratada em [T041](fase-j-perfis.md#t041).

## T018

**Espera de cota e de provedor.** Registrar a espera, liberar o lock e continuar quando houver recurso.

| Aceite | Verificação |
| --- | --- |
| Na causa `quota`, o ciclo grava `waiting_quota` com provedor, causa e renovação, encerra, libera o lock e devolve um código de saída próprio e documentado. | Processo real com cota simulada. Outro comando obtém o lock em seguida. |
| A espera não conta como recuperação, falha repetida nem parada humana, em qualquer número de ocorrências. | Três esgotamentos na mesma etapa com `--recoveries 0` terminam em `DONE`. |
| A retomada antes do horário é recusada com o tempo restante. `--now` permite a tentativa. | Relógio simulado antes, no limite e depois. |
| Na causa `provider`, as esperas crescem até um máximo e param após o limite de tentativas. | Sequência de horários conferida sem espera real. |
| O Runner não troca de modelo nem de provedor por falta de cota. | Papéis e modelos iguais antes e depois. |

- **Restrições.** O relógio é injetado nos testes. O processo não dorme à espera da cota.
- **Documentação.** Códigos de saída e tabela de causas no guia de operação.
- **Fora do escopo.** Iniciar a retomada sem uma pessoa.

## T019

**Pausa, cancelamento e consulta.** Dar à pessoa controle sobre a execução, mesmo com o ciclo ativo.

| Aceite | Verificação |
| --- | --- |
| `pause` pedido durante um ciclo vale antes da próxima sessão. `pause --now` encerra a sessão atual e preserva o trabalho parcial. | Processo real com sessão simulada longa nos dois modos. |
| Execução pausada só continua com `run --resume`. | Tentativa automática recusada. |
| `cancel` encerra a execução registrada, preserva commits, refs e backlog e mostra o que a pessoa precisa decidir. | Estado, HEAD e backlog conferidos. |
| `status` funciona durante um ciclo, sem disputar o lock nem gravar, e mostra estado, tarefa, etapa, causa e horário de retomada. | Consulta simultânea a um ciclo real. |

- **Restrições.** O pedido usa um arquivo próprio, gravado de forma atômica, porque o estado pertence ao ciclo.
- **Documentação.** Guia de operação.
- **Fora do escopo.** Métricas e acompanhamento contínuo, em [T028](fase-h-telemetria.md#t028).

## T020

**Comando de retomada agendada.** `tick` decide, sem LLM, se existe uma execução a continuar.

| Aceite | Verificação |
| --- | --- |
| A decisão usa somente o estado e o relógio. Sem execução elegível, o comando termina com 0, sem abrir sessão nem chamar a CLI do provedor. | Harness simulado que falha se for chamado. |
| Uma execução vencida passa pelas mesmas validações de `run --resume`. | Divergências de T015 e T016 recusadas pelo `tick`. |
| A retomada automática depende de `run --auto-resume N`, gravado no estado. O padrão é 0. Atingido o limite, só uma pessoa continua. | Limite 0, limite consumido e limite disponível. |
| Sem horário de renovação, o intervalo cresce entre um mínimo e um máximo, com total de tentativas limitado. Cada tentativa é a própria sessão pendente, sem sonda separada. | Sequência de horários e número de sessões. |
| Dois `tick` simultâneos, ou um `tick` durante um ciclo, abrem no máximo uma sessão. O que perde o lock termina sem esperar. | Processos reais concorrentes. |
| `permission`, `security`, `configuration`, `human`, `no_progress`, `unknown`, `paused`, `cancelled`, `interrupted` e uso excedente pago nunca são retomados. | Teste parametrizado por causa. |
| Retomada, recusa, espera e limite geram um evento na transição. Consultas repetidas sem mudança não geram. | Conteúdo do registro após várias chamadas. |
| Três tarefas atravessam dois esgotamentos em papéis diferentes até `DONE`, somente com chamadas de `tick`. | Ensaio em `tests/worktrees/` com relógio simulado. |

- **Restrições.** Aceita `--project-dir`, como `run`. Um trabalho agendado por projeto. Horários em UTC, com margem após a renovação. Um limite semanal, com renovação dias depois, é uma espera comum.
- **Documentação.** Guia de operação. ADR se a autorização automática mudar a [decisão 0009](../adr/0009-recuperacao-e-observabilidade.md).
- **Fora do escopo.** Instalar o agendador.

## T021

**Agendador do sistema.** Preparar launchd e cron para chamar `tick`. Conclusão técnica com aceite manual pendente.

| Aceite | Verificação |
| --- | --- |
| Um comando imprime a definição do launchd e a linha do cron para o projeto, com caminhos absolutos, `PATH`, diretório e log privado. Nada é instalado. | `plutil -lint` quando disponível e comparação com o esperado, inclusive caminho com espaço. |
| Uma verificação de ambiente informa, sem usar modelo, se Python, Git, harness e versão do Node estão acessíveis e se a assinatura de commits pode funcionar sem pessoa. | Execução com ambiente mínimo e um item ausente por vez. |
| A definição gerada executa o `tick` com ambiente mínimo e harness simulado. | Subprocesso com ambiente vazio, exceto o declarado. |
| O guia explica suspensão do computador, diferença entre launchd e cron ao acordar, desinstalação e local do log. | Revisão do guia. |

- **Aceite manual.** Uma pessoa instala o agendador e confirma, com o registro de eventos, que um ciclo atravessou uma janela real de cota sem intervenção.
- **Restrições.** No macOS, launchd é a recomendação. `claude` não está no `PATH` quando só a extensão do VS Code está instalada. A assinatura usa chave SSH, e o agendador pode não ter acesso ao agente de chaves.
- **Documentação.** Guia de operação.
- **Fora do escopo.** Instalação automática e outros sistemas operacionais.

## T022

**Retomada nativa da sessão.** Avaliar se continuar a conversa do harness compensa e é seguro.

| Aceite | Verificação |
| --- | --- |
| Com as CLIs reais e API simulada, a evidência mostra se modo de permissão, sandbox, regras, modelo, esforço e diretório da sessão retomada são iguais aos exigidos. | Execução pelos adaptadores, com o resultado por harness. |
| O custo esperado das duas formas é calculado com os registros existentes, considerando a validade do cache e o tamanho do contexto. | Cálculo reproduzível na evidência, com origem de cada número. |
| Um ADR registra a decisão por harness. | Revisão. |
| Se aprovada, a retomada nativa é opcional, vale para interrupção curta da mesma sessão e papel e volta para sessão nova quando qualquer verificação falha. | Testes do adaptador e do fluxo para sucesso, sessão inexistente e modo divergente. |

- **Restrições.** Não retomar entre papéis, provedores ou tentativas. No Codex 0.166.0, `exec resume` não lista as opções de aprovação exigidas, então o esperado é manter sessão nova.
- **Documentação.** ADR e guia de operação.
- **Fora do escopo.** Modelo real sem autorização.
