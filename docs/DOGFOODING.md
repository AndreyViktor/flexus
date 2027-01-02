# Operar o runtime de dogfooding

Execute os comandos da raiz de desenvolvimento. O exemplo usa o checkout principal `flexus`, Python 3.9 ou posterior, Git com suporte a `git worktree list --porcelain -z` e um ambiente virtual com [as dependências de configuração](CONFIGURATION.md). Para executar tarefas, instale e autentique também o harness escolhido e deixe seu comando no `PATH`: `codex` com suporte a `codex exec --approve-for-me --json`, ou `claude` com suporte a `--permission-mode auto` e `--permission-prompts none`. A extensão do VSCode não coloca `claude` no `PATH`.

```sh
python scripts/flexus-worktree.py init HEAD
python ~/.flexus/runtime/scripts/flexus-worktree.py status
python ~/.flexus/runtime/scripts/flexus-worktree.py run --dry-run
python ~/.flexus/runtime/scripts/flexus-worktree.py run --harness claude-code --dry-run
python ~/.flexus/runtime/scripts/flexus-worktree.py run --harness claude-code --tasks TNNN
```

`init` valida um commit ou tag que aponta para o HEAD limpo de desenvolvimento e cria o worktree `~/.flexus/runtime`, com a versão ativa, na [pasta de dados](#pasta-de-dados). As demais versões usadas ganham o próprio worktree, `~/.flexus/runtime-<12 primeiros do hash>`, como descrito em [versões e locks](#versões-e-locks). A tag histórica `v0.1.0` antecede a CLI de worktrees. Nas operações seguintes, use a CLI do runtime. `run` aceita `--tasks`, `--max-tasks` e `--dry-run` com a seleção do Runner legado e os [códigos de saída](#códigos-de-saída) abaixo. `--harness codex` ou `--harness claude-code` identifica o harness de origem e é exigido para executar quando o papel usa `provider: default`. Em dry-run, a opção mostra o harness, o modelo e o esforço configurado de cada papel, sem verificar a CLI. Sem `--project-dir`, o alvo é o checkout principal do Flexus.

`run --project-dir CAMINHO` executa o backlog de um consumidor: a raiz Git de outro repositório, com árvore limpa e HEAD em uma branch. O consumidor pode declarar em `flexus.yaml` o campo [`flexus`](INSTALLATION.md#declarar-a-versão-no-projeto), com a versão mínima ou fixa. Sem o campo, roda a ativa. Uma exigência que a instalação não atende, ou um campo malformado, é recusada antes de qualquer sessão, inclusive em dry-run, com o comando de atualização. O campo antigo `runtime`, com o hash de um commit validado, continua aceito, com aviso. Uma promoção muda a versão dos ciclos novos de quem declara uma mínima ou nada, e não a de um ciclo aberto ou retomado. Com o [comando instalado](INSTALLATION.md), `flexus run` dentro do projeto equivale a este `run --project-dir`. O ciclo usa o `quality-gates/project.json` do commit inicial do consumidor, junto com a metodologia do runtime, e exige que o commit inicial passe antes da primeira sessão. Uma entrega que altere o catálogo só vale no ciclo seguinte, então revise esses commits entre os ciclos. O prompt traz `AGENTS.md` e `docs/ENGINEERING-STANDARDS.md` do commit inicial do consumidor, quando existirem, e as demais instruções do runtime. As regras do Flexus, inclusive a autorização de assinar commits, não chegam ao consumidor. Os caminhos de tarefas e progresso precisam ser os padrões. As métricas em `.git/flexus-runs` e os commits ficam no repositório do consumidor. O lock fica no repositório do consumidor, então ele executa ao mesmo tempo que o Flexus e que outros projetos. Versões anteriores a `--project-dir` não têm a opção e recusam o campo `runtime`.

### Pasta de dados

`~/.flexus`, só do dono, guarda o que a instalação mantém fora dos repositórios. `init --home CAMINHO` escolhe outra pasta, fora do repositório do Flexus e vazia. O local fica em `.git/flexus-home.json` do Flexus, e não em variável de ambiente, porque o agendador declara só `PATH` e `HOME`.

| Caminho na pasta | Conteúdo |
| --- | --- |
| `runtime`, `runtime-<hash>` | Versão ativa e demais versões instaladas. |
| `worktrees/<projeto>-<8 do hash do caminho>-<execução>` | Worktrees de `run --worktree`. |
| `flexus-limits`, `flexus-projects`, `flexus-uses`, `flexus-panel` | Limites, registros e [painel](#painel-local). `.git` do Flexus tem um link para cada um, que as versões anteriores usam. Numa instalação migrada antes do painel, `flexus-panel` fica só no `.git`. |

Estado, execuções, locks e telemetria continuam no `.git` de cada projeto.

#### Migrar uma instalação

Uma instalação anterior continua como está, com o runtime ao lado do desenvolvimento, até a migração. Promova uma versão que conheça a pasta, espere os ciclos terminarem e rode pelo checkout de desenvolvimento:

```sh
python scripts/flexus-worktree.py migrate
python scripts/flexus-worktree.py migrate --apply
```

`migrate` mostra cada passo e os worktrees que permanecem, sem gravar. `--apply` move. `--home CAMINHO` escolhe outra pasta, no mesmo sistema de arquivos. Nada é apagado.

- **Recusas.** Ciclo ativo no Flexus ou num consumidor, com o caminho dele, versão ativa sem a pasta, worktree travado, destino ocupado ou outro sistema de arquivos. Um ciclo aberto por versão anterior aos [limites da máquina](#limites-da-máquina), em projeto não registrado, não é visto: espere-o antes.
- **Interrupção.** Os demais comandos são recusados até `migrate --apply` ser repetido, o que conclui o que faltou.
- **Execuções paradas ou pausadas.** Retomam na versão em que começaram. O worktree de uma execução já aberta não muda de lugar e termina onde está.
- **Caminho antigo.** `flexus-runtime` vira um link para `~/.flexus/runtime`. Comandos dos projetos e agendadores instalados continuam funcionando. Troque-os quando quiser e só então apague o link.
- **Depois de migrar.** `rollback` para uma versão sem a pasta é recusado. Um consumidor fixado numa delas continua executando, e o `run --worktree` dele também cria o worktree na pasta de dados.
- **Voltar.** Não há comando. Sem ciclo ativo, apague o link `flexus-runtime`, devolva cada worktree com `git worktree move`, troque os links de `.git` pelas pastas e apague `.git/flexus-home.json`.

Um consumidor cujos gates usam caminho relativo para fora do repositório, como `../flexus-runtime`, falha em `run --worktree`, porque o worktree fica na pasta de dados.

### Versões e locks

- **Lock por projeto.** `flexus-runtime.lock` fica no diretório Git comum de cada projeto. Um segundo ciclo do mesmo projeto é recusado com o caminho dele, e o lock continua com o harness enquanto ele estiver vivo. O do Flexus também cobre `init`, `promote`, `rollback` e `experiment`.
- **Worktree por versão.** Um consumidor sempre executa de `runtime-<hash>`, na pasta de dados, mesmo na versão ativa, e a retomada do Flexus em outra versão também. O worktree é criado no primeiro uso, inclusive em dry-run, com HEAD destacado, e nenhum comando move o HEAD dele. Um worktree alterado à mão, apagado só no disco ou instalado pela metade é recusado com o caminho. Confira-o e remova-o com `git worktree remove --force` para que seja recriado. Eles ocupam disco até serem [removidos](#remover-uma-versão).
- **Versões anteriores.** Uma versão validada antes do lock por projeto executa e retoma pelo próprio código, por `runner/install/runtime_compat.py`. Uma instalação existente não exige passo manual.
- **Limite do rollback.** O controlador de uma versão anterior a essa mudança usa só o lock do Flexus e não vê o de um consumidor. Aguarde os ciclos de consumidores antes de um `rollback` para ela.

As execuções simultâneas dividem a CPU e a cota, com os [limites da máquina](#limites-da-máquina). [Decisão](adr/0035-runtime-por-versao.md).

#### Remover uma versão

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py status
python ~/.flexus/runtime/scripts/flexus-worktree.py remove COMMIT
```

`status` lista em `Versões instaladas` cada worktree, com a versão ativa e quem usa cada uma: projeto em execução, execução pendente com o estado, `sem uso` ou `uso desconhecido`, numa versão anterior ao registro de uso. Em `Projetos em execução`, mostra a versão de cada um. A consulta não usa lock e não grava. O que não puder conferir vira aviso em stderr. `--json` não traz a lista.

Uma versão com `uso desconhecido` só é removida com `remove COMMIT --confirm-unknown`, depois de uma pessoa conferir que nenhum projeto a usa. A opção não dispensa as outras recusas.

`remove` apaga só o worktree de uma versão, com `git worktree remove` sem `--force`. O commit continua validado: `rollback` continua possível e a versão é reinstalada no próximo uso. Nenhum outro comando remove versões. A recusa sai com 1 e não remove nada:

- a versão ativa;
- um projeto em execução nela, com o caminho dele;
- uma execução ainda retomável nela, em qualquer estado fora de `finished` e `cancelled`, com ou sem retomada automática. Continue-a até o fim ou use `cancel`;
- uma versão não instalada, ou um worktree alterado à mão ou apagado só no disco;
- um projeto ou registro que não possa ser conferido, como um projeto movido ou apagado. A mensagem traz o arquivo do registro: confira-o e apague-o.

Cada projeto que abre um ciclo grava um registro em `.git/flexus-uses` do Flexus, mantido enquanto a execução puder continuar. Nada é gravado no consumidor. Declarar a versão em `flexus.yaml`, sem execução aberta, não conta como uso. A conferência toma por um instante o lock de cada projeto conhecido, então um `run` iniciado nesse instante pode ser recusado por projeto ocupado.

**Limite dos controladores anteriores.** Um ciclo aberto por uma versão do controlador anterior a esta lista, na transição ou depois de um `rollback`, não deixa registro. Enquanto roda, `status` pode não mostrá-lo e `remove` só o recusa se o projeto estiver em `flexus-projects` ou no registro de um uso anterior. Espere esses ciclos antes de remover.

### Limites da máquina

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py limits
python ~/.flexus/runtime/scripts/flexus-worktree.py limits --executions 3 --gates 1 --excess refuse
```

Os limites valem para todos os projetos e ficam em `.git/flexus-limits` do Flexus. [Configuração](CONFIGURATION.md#limites-da-máquina) e [decisões](adr/0036-limites-da-maquina.md) e [sem interferência](adr/0040-projetos-sem-interferencia.md).

- **Execuções.** Sem configuração, não há máximo. Com `limits --executions N`, `run` e `experiment` além do máximo esperam, com mensagem e sem sessão, ou saem com o código 1 com `excess refuse`. `tick` nunca espera: o que não tem vaga fica para depois. `--dry-run`, `status`, `schedule`, `pause` e `cancel` não usam vaga. `limits --executions none` retira o máximo.
- **Gates.** Uma rodada espera a vez antes de rodar comandos, inclusive a do RED. A espera não entra na duração de nenhum gate e vira o evento `gate_wait`. Quando a vez chega, o [reaproveitamento](GATES.md#mesmo-commit-antes-da-sessão) é decidido de novo, e o que outra execução aprovou no mesmo commit durante a espera não roda. Dê `timeout` aos gates: um que trave segura as rodadas dos outros projetos. `init` e `promote` não esperam.
- **Cota.** Não é um limite da máquina: cada execução trata a [própria recusa](#espera-de-cota-e-de-provedor).
- **Espera sem lock.** Um ciclo que espera vaga não segura o lock do projeto, e um segundo ciclo no mesmo checkout continua recusado. Durante a espera, `promote`, `rollback`, `pause` e `cancel` agem de imediato, e o ciclo usa a versão e o estado que encontrar ao obter a vaga. Um `run --resume` em espera mantém a execução principal não encerrada, e uma integração que chegue nesse intervalo fica pendente.
- **Fim abrupto.** A vaga é um lock do sistema, liberado quando o processo morre, sem limpeza manual. A vaga de execução fica com o worker se o controlador morrer. Um harness ou um gate órfão não a segura.
- **Versões anteriores.** Um consumidor fixado numa versão anterior conta no máximo de execuções. Conforme a versão, não espera vez de gates e ainda divide o registro de cota com outros nessas versões. Atualize a versão que ele declara. Depois de um `rollback` para uma versão anterior, o padrão de 2 execuções volta a valer. Um máximo 2 que a versão anterior gravou junto de outra mudança continua valendo até `limits --executions none`.

### Execuções simultâneas no mesmo projeto

`run --worktree` executa uma tarefa em worktree e branch próprios, ao lado de outras execuções do mesmo repositório. Vale para o Flexus e para um consumidor, com `--project-dir`.

```sh
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py run --worktree --tasks T101 --harness codex
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py run --worktree --tasks T102 --harness codex
```

- **Exigências.** Exatamente uma tarefa em `--tasks`, sem `--resume`, e o checkout principal numa branch. Alterações locais nele não impedem o início, porque só o commit conta. A versão do runtime precisa ter `runner/executions.py`.
- **Início.** O ciclo mostra o identificador, como `T101-1`, e cria o worktree `~/.flexus/worktrees/<projeto>-<hash>-T101-1` com a branch `flexus/T101-1` do HEAD atual. O checkout principal não muda, e uma promoção durante o ciclo não o afeta. Cada execução ocupa uma vaga dos [limites da máquina](#limites-da-máquina).
- **Seleção.** `pause`, `cancel`, `run --resume`, `tick` e `status` aceitam `--execution ID`, com `principal` para o checkout principal. Sem a opção, agem na única execução não encerrada. Com mais de uma, saem com 1, sem efeito, e listam os identificadores. `--project-dir` no worktree de uma execução equivale a escolhê-la. O `tick` geral atende todas as que têm retomada automática autorizada.
- **Tarefa única.** Uma tarefa aberta ou na fila de outra execução, ou concluída numa branch ainda não integrada, é recusada antes de qualquer sessão, também com `--dry-run`.
- **Integração.** A tarefa `DONE` entra sozinha na branch de origem, uma por vez. O ciclo atualiza a branch da execução com a origem por um commit de merge, passa os gates da etapa task sobre ele e avança a origem em fast-forward, no checkout em que ela estiver. `TASKS.md`, `PROGRESS.md` e `FINDINGS.md` são integrados por linha e seção. Commits de uma pessoa na origem durante o ciclo entram na atualização, e um feito durante os gates provoca nova atualização. Exige Git 2.38. [Decisão](adr/0039-integracao-em-serie.md).
- **Recusa da integração.** Conflito ou gate reprovado volta ao developer e gasta uma correção. Sem correção, o ciclo para com a origem intacta, e a saída é resolver à mão: `git merge flexus/T101-1` na origem, ou cancelar.
- **Integração pendente.** O ciclo para, retomável, quando: o checkout principal tem alteração local nos arquivos que mudariam, ou merge ou rebase em andamento; a execução principal não terminou e nenhum processo a executa; outra tarefa está `IN_PROGRESS` na origem; uma pessoa mudou a linha da própria tarefa em `TASKS.md`; ou a branch de origem sumiu. Resolva e use `run --resume --execution T101-1`, que integra sem sessão nova. Com o checkout principal executando um ciclo, a integração espera o lock dele. Um ciclo desse checkout que ainda espera vaga não segura o lock e não atrasa a integração.
- **Fim.** O worktree e a branch de uma execução encerrada são removidos quando a ponta da branch já está na branch de origem e a árvore está limpa. Caso contrário ficam, com o caminho, a branch e os commits informados. Uma execução retomável sempre mantém o worktree. A varredura roda no fim da execução, no início de `run` e `tick` do projeto e depois de `cancel`; `status` não remove. Depois de uma integração manual por squash ou rebase, remova o worktree e a branch à mão, o que também libera a tarefa.

**Limites.** O worktree é um checkout limpo: dependências ignoradas pelo Git, como `.venv` e `node_modules`, não existem nele, e os gates precisam funcionar assim. Um agendador com `tick --project-dir` falha enquanto o projeto tiver mais de uma execução não encerrada; o `tick` geral não tem esse limite. O painel não escolhe a execução e, com mais de uma, o controle por ele é recusado. Os gates da integração são os do catálogo fixado no início do ciclo, e um gate novo na origem só vale no ciclo seguinte. Um commit na origem que já reprova nos gates faz a tarefa voltar ao developer. Um `SIGKILL` durante o avanço pode deixar arquivos parciais no checkout principal sem mover a branch: confira `git status` antes de retomar. Um runtime anterior não enxerga essas execuções: encerre-as antes de um rollback. Os testes usam harness simulado, então confira na primeira execução real que a CLI do harness faz commit de dentro do worktree.

#### Tarefas em paralelo

`run --parallel N` abre até N execuções em worktree e a seguinte quando uma termina. [Decisão](adr/0044-tarefas-sem-correlacao.md).

```sh
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py run --parallel 3 --max-tasks 5 --harness codex
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py run --parallel 3 --max-tasks 5 --dry-run
```

- **Ordem.** A da lista de `--tasks` ou a do backlog, pulando por ora a tarefa ligada a uma aberta por dependência ou por `[SEPARAR:Txxx]`. Uma dependente só abre depois que a anterior está `DONE` na branch de origem. Tarefa de perfil sem `technical_planner`, como `[TRIVIAL]`, executa sozinha.
- **Arquivos.** Depois do plano, quem prevê um arquivo já em uso por outra execução espera antes do papel seguinte, com a mensagem `Txxx: aguardando ...`. Liberada, a branch recebe a origem. Uma execução de `run --worktree` sem `--parallel` não declara arquivos e segura todas até encerrar. Se a detentora estiver parada, continue ou cancele a execução indicada e depois retome a que esperou.
- **Prévia.** `--dry-run` mostra os grupos esperados e o motivo de cada tarefa em série, sem reservar nem gravar. Os arquivos em comum só são conhecidos depois dos planos.
- **Início.** É recusado com execução não encerrada e sem arquivos reservados, inclusive a principal, e um segundo `run` no checkout é recusado enquanto este está aberto.
- **Paradas.** Depois de uma falha ou espera, nenhuma tarefa nova abre, e as abertas seguem. Cada execução parada é retomada por `run --resume --execution ID`, ou pelo `tick`, quando autorizado. A fila não aberta não é retomada: rode o comando de novo.
- **Integração.** Um developer que altera, fora do plano, arquivo em uso por outra execução é informado na integração, sem bloqueio.

**Limites.** Arquivos diferentes não provam ausência de correlação: os gates da integração são a prova. Um conflito entre a origem e o plano, ao fim da espera, pede uma pessoa. O plano de quem esperou foi feito sobre o código anterior.

### Códigos de saída

| Código de `run` | Significado |
| --- | --- |
| 0 | Ciclo concluído, prévia válida ou nenhuma tarefa elegível. |
| 1 | Erro ou recusa. Se uma tarefa foi aberta, o estado traz a [causa](#causa-da-parada). |
| 2 | Ciclo concluído com pendências: ação humana ou dependências. Também indica opção inválida na linha de comando. |
| 3 | [Espera de cota ou de provedor](#espera-de-cota-e-de-provedor). O lock está livre. |
| 130 | Interrupção por SIGINT ou SIGTERM, ou [pausa e cancelamento](#pausa-cancelamento-e-consulta) pedidos por outro comando. |

Com `--parallel`, o código é o do conjunto: 130 por sinal, 1 se alguma tarefa falhou, 3 se alguma espera, 2 se há pendência ou tarefa não aberta, senão 0.

| | Codex | Claude Code |
| --- | --- | --- |
| Aprovação | `--approve-for-me` | `--permission-mode auto`. O que ainda exigiria resposta humana é negado. |
| Sandbox | `workspace-write` | Sandbox de Bash obrigatória. Repetições fora dela passam pelo classificador. |
| Push | Depende de escalada | Regra nega `git push` como comando direto. |
| MCP | Configuração do usuário | Nenhum servidor carregado. |

A sessão Claude Code é encerrada se o modo de permissão, o modelo ou o diretório efetivos diferirem do solicitado. Ao fim de cada sessão, o ciclo mostra ID, duração e os tokens, recusas e custo que o harness informar.

## Conferência da entrega

O prompt de cada papel traz a linha `Conferência da entrega`, com um comando pronto que o agente roda como último passo, depois do commit:

```sh
python -I -B <runtime>/scripts/flexus-worktree.py _check <raiz do projeto> <HEAD antes da sessão>
```

Ele reconstrói a sessão aberta pelo estado gravado, lê o commit com as mesmas funções que o Runner usa depois dela e não grava arquivo, Git nem estado.

| Saída | Significado |
| --- | --- |
| 0 | O Runner aceitaria o que as regras de entrega conferem, ou a tarefa registra espera humana. |
| 1 | Entrega recusada, ou conferência impossível. A linha seguinte traz o motivo, com o caminho, o campo ou o ID. |

Ele para no primeiro motivo, então o agente corrige, faz novo commit e repete. Não roda gates nem RED, não confere o [perfil mínimo](WORKFLOW.md#entrega-por-papéis) nem as permissões recusadas na sessão, e o Runner confere tudo de novo sem ler o que o comando disse. É uma entrada privada, sem estabilidade fora do prompt. [Evidências](evidence/T113.md).

## Mudanças que nenhum teste nota

Antes de cada revisão, depois dos gates, o ciclo do próprio Flexus altera uma linha por vez numa cópia, roda os testes que executam essa linha e entrega à revisão as alterações com que eles passaram. A lista não reprova a entrega, não muda estado nem gasta recuperação, e uma falha na procura vira uma linha com o motivo. Consumidores e experimentos não a fazem. Veja o [ADR 0047](adr/0047-mudancas-que-nenhum-teste-nota.md).

Sob demanda, num commit:

```sh
.venv/bin/python -m runner.unnoticed [ARQUIVO] --project-dir . [--base REF] [--commit REF]
```

Exige `ARQUIVO` ou `--base`. Só o arquivo testa todas as linhas dele, só `--base` testa as linhas alteradas desde ele, e os dois, as linhas alteradas do arquivo. `--commit` vale `HEAD`. Alterações locais ficam de fora. Sai com 0 quando termina, mesmo com alterações não notadas, e com 1 em erro.

- **O que é alterado.** Linhas acrescentadas ou alteradas de `.py` fora dos testes, no máximo uma alteração por linha, na primeira forma que couber: comparação (`==`/`!=`, `<`/`<=`, `>`/`>=`, `in`/`not in`, `is`/`is not`), `and`/`or`, `not` retirado, chamada solta trocada por `pass`, `return X` por `return None`, `True`/`False`. Nada dentro de f-string, nem o teste de `__main__`.
- **Testes ligados.** Os módulos candidatos são os que a tarefa alterou, os `test_<módulo>.py` e os que importam o arquivo ou citam o caminho dele. Cada um roda uma vez com rastreio, inclusive nos subprocessos Python, e só os testes que passam e executaram a linha julgam a alteração dela. Ao julgar, cada módulo roda num processo próprio, para módulos de mesmo nome em pastas diferentes não colidirem. A alteração só conta como notada quando um teste falha, o módulo deixa de importar ou o tempo dela estoura. Uma execução que termina de outro jeito, como por `os._exit`, fica de fora como `execução sem resultado`.
- **Limites.** 600 s ao todo, até metade no rastreio; 60 alterações testadas; 60 s de tempo de teste por alteração, dos mais rápidos aos mais lentos; e, para cada alteração, 20 s mais três vezes o tempo dos testes. A que passa do próprio tempo conta como notada.
- **Cópias.** `git clone --shared` num diretório temporário, sem remoto, com `HOME` e `TMPDIR` próprios e sem as variáveis `GIT_*` e `FLEXUS_*`. O código alterado executa de verdade, e isso não é uma sandbox. Um processo que abra a própria sessão escapa do encerramento.
- **Vez da máquina.** A procura ocupa uma vaga de [gates](#limites-da-máquina) até terminar.

A saída traz `testadas: N · notadas: N · não notadas: N · deixadas de fora: N`, o motivo do que ficou de fora (`quantidade`, `tempo`, `nenhum teste ligado` ou `execução sem resultado`) e uma linha `Não notada: arquivo:linha · original → alterada` por alteração. Os dois lados trazem as linhas inteiras do trecho trocado, que numa instrução de várias linhas pode começar antes da linha indicada, cortadas em volta da diferença.

## Recuperação autorizada

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py run --harness claude-code --tasks TNNN --recoveries 1
```

`--recoveries N` autoriza até N sessões extras por tarefa, de 0 a 3, somando todos os papéis. Cada uma tem o custo de uma sessão comum.

Um ciclo novo sem a opção usa `recoveries` de [`flexus.yaml`](CONFIGURATION.md) ou, sem o campo, 2. A opção prevalece sobre o arquivo, e `--recoveries 0` desliga. O início e o `--dry-run` mostram o número e a origem (`padrão`, `flexus.yaml` ou `--recoveries`), por exemplo `Recuperações automáticas: até 2 por tarefa (padrão).`, e citam o perfil cujo teto for menor. A retomada, inclusive por `tick`, mantém o número gravado e mostra a origem `ciclo registrado`. `experiment` usa sempre 0, para continuar comparável aos registros anteriores. Um consumidor fixado num runtime anterior mantém o padrão 0 daquela versão.

| Volta ao mesmo papel | Para o ciclo |
| --- | --- |
| Handoff ausente ou inválido, também depois de uma [permissão recusada](#permissão-recusada) | Erro do harness, exceto cota e provedor |
| RED não confirmado | Uso excedente pago sem `--allow-overage` |
| Evidência inexistente ou achado sem resposta | Arquivo fora do papel, estado indevido ou árvore suja |
| Teste existente alterado sem justificativa, ou declaração de teste que nenhuma etapa aceita alterou | Parecer inválido do reviewer, inclusive linha errada em `docs/FINDINGS.md` |
| Gate obrigatório com `FAIL` após o developer | Gate `BLOCKED` ou que altera o projeto |

Cota esgotada e provedor indisponível encerram o ciclo em [espera](#espera-de-cota-e-de-provedor), sem consumir recuperação.

A mesma falha repetida na etapa do papel também para o ciclo, mesmo que reste autorização. A comparação usa o motivo e a saída do gate, sem durações, endereços e diretórios temporários.

Quando `test_changes` diverge, o motivo separa os testes sem justificativa das declarações excedentes e informa o commit inicial do papel. Para corrigir só a declaração, basta um novo handoff. Developer e tester declaram até 200 testes, um item por teste, cada um com motivo ([ADR 0053](adr/0053-limite-de-testes-declarados.md)); acima disso, a tarefa precisa ser dividida. Declarar de novo um teste já justificado em etapa aceita gera um aviso no terminal e não consome recuperação.

## Causa da parada

Cada parada grava uma causa em `cause`, no [estado da execução](#estado-da-execução). O registro da sessão traz a causa da própria sessão.

| `cause` | Quando ocorre | O que fazer |
| --- | --- | --- |
| `quota` | Cota da assinatura esgotada. | [Esperar](#espera-de-cota-e-de-provedor) a renovação e retomar. |
| `provider` | Sobrecarga, erro do servidor ou conexão. | [Esperar](#espera-de-cota-e-de-provedor) o horário gravado e retomar. |
| `delivery` | Entrega recusada, estado indevido, parecer inválido ou gate reprovado. | Revisar a entrega. |
| `model_access` | Modelo sem crédito, fora do plano, inexistente ou sem acesso para a conta. | [Trocar o modelo](#modelo-indisponível). |
| `configuration` | CLI, flag, autenticação, plano ou conta, e gate que não inicia ou não se aplica. | Corrigir o ambiente. |
| `permission` | Uso excedente pago sem autorização. Até a T127, também uma permissão recusada. | Avaliar o custo. |
| `security` | Arquivo fora do papel, gate que altera o projeto, aceite ou `[TRIVIAL]` alterado pela sessão, modo de permissão ou diretório divergente. | Revisar os commits antes de continuar. |
| `human` | Espera registrada pelo papel. | Executar a ação indicada no backlog. |
| `no_progress` | Falha repetida ou limite de recuperações, de correções ou de esperas pelo provedor atingido. | Investigar a falha. |
| `interrupted` | Interrupção pelo teclado. | Decidir quando continuar. |
| `unknown` | O que nenhuma regra reconhece, inclusive árvore suja. | Ler a mensagem de erro. |

Uma [permissão recusada](#permissão-recusada) nunca é a causa: a parada mantém a causa própria. [Decisão](adr/0012-causa-das-interrupcoes.md).

### Permissão recusada

Uma recusa nunca para o ciclo sozinha, seja qual for a ação e quem recusou: checagem automática, regra ou hook. O harness já barrou a ação. O papel a abandona, segue com o resto e registra no handoff o que deixou de fazer.

| Situação | O que acontece |
| --- | --- |
| Entrega completa e válida | Segue para os gates e a revisão. |
| Entrega incompleta | Vale a regra de qualquer entrega incompleta: gasta uma recuperação ou para com a causa dela. A recusa aparece como motivo provável na mensagem e no prompt da sessão seguinte, e não muda a comparação de falha repetida. |
| Erro do harness, uso pago ou mudança fora do papel | Mantém a própria causa. As recusas da sessão ficam gravadas. |
| A revisão aceita a recusa | Nenhum achado. |
| A revisão vê a ação feita por outro meio, com volta | Achado `high` de `security`. O developer desfaz o efeito e resolve sem ele, no limite normal de correções. |
| A revisão vê um efeito sem volta, como push ou envio de dados | O parecer o cita em `irreversible`, com o ID da recusa. O ciclo não para, a tarefa não volta por isso, e a pessoa recebe um aviso. |

**O que a revisão recebe.** Uma linha `Permissão recusada` por item, de todos os papéis menos a outra revisão, também depois de uma retomada (`task.refusals` no estado): ID, papel, sessão, ferramenta, quem recusou, ação, caminhos e suspeita de repetição. O ID é `<sessão>.<número>`. O harness que só informa a quantidade, como o Codex, gera uma linha com a quantidade e o aviso de que falta o detalhe, e o ID é só a sessão. Um parecer que cita em `irreversible` um ID que não recebeu é inválido.

**Ação não lida.** `unknown` traz o motivo: caminho com variável ou expansão, programa ou opção desconhecida, comando complexo, caminho ilegível ou ferramenta desconhecida. Nenhum registro guarda o comando, a saída ou o texto do harness.

**Destaque.** `push`, `credential`, `cost`, `network` e `outside` (escrita fora do projeto, inclusive `.git` e `.claude`) vêm primeiro e em destaque no [relatório](#relatório-da-linha-de-base) e no [painel](PAINEL.md), mesmo quando foram só barrados.

**Marcar como visto.** O aviso de efeito sem volta fica em Status, no painel, e no relatório até uma pessoa conferir e rodar:

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py seen --task T045
python ~/.flexus/runtime/scripts/flexus-worktree.py seen --task T045 --project-dir /caminho/do/consumidor
```

O comando marca todos os avisos pendentes da tarefa em `.git/flexus-runs/seen.ndjson`. Sem aviso pendente, ele diz isso e não grava.

**Limites.** A classificação do comando é aproximada, e a repetição é só suspeita. Nenhuma das duas decide nada sozinha. Um contorno que não deixou rastro na entrega, no Git nem no registro da sessão não é percebido. [Decisão](adr/0055-recusa-como-aviso.md) e [evidências](evidence/T127.md).

### Modelo indisponível

A recusa por falta de crédito ou de acesso a um modelo para o ciclo com código 1, mesmo quando o provedor a informa junto de um limite com data de renovação. Não há espera nem retomada agendada, e nada é consumido de recuperações ou de retomadas automáticas. A mensagem cita o papel e o modelo. Troque o modelo em `agents` ou `workflows.<perfil>.agents`, faça um commit só desses campos e continue:

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py run --resume --accept-config
```

Um agente vindo de um passo de `escalation` é trocado no agente base, porque `--accept-config` não aceita mudar `escalation`. Uma espera que uma versão anterior já gravou como `quota` continua com `run --resume --now --accept-config`. [Decisão](adr/0041-modelo-fora-do-plano.md).

### Espera de cota e de provedor

Nas causas `quota` e `provider`, o ciclo grava a espera, libera o lock e sai com o código 3. Ele não tenta de novo sozinho. No horário, continue com `run --resume` ou use a [retomada agendada](#retomada-agendada).

| Causa | Horário de retomada |
| --- | --- |
| `quota` | Renovação informada pelo harness. Sem essa informação, a retomada é permitida a qualquer momento. |
| `provider` | 5, 10, 20, 40, 60 e 60 minutos após cada falha seguida. A sétima para o ciclo com `no_progress`. A contagem recomeça quando uma sessão termina de outro modo. |

O campo `wait` do [estado](#estado-da-execução) traz causa, provedor, horário em UTC (`resumes_at`) e número de esperas seguidas. Antes do horário, a retomada e sua prévia são recusadas com o tempo restante. Para tentar mesmo assim:

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py run --resume --now
```

**Só a própria execução.** A recusa para apenas a execução que a recebeu. As outras da mesma conta abrem sessão e só esperam se receberem a própria recusa. Uma espera que uma versão anterior gravou por causa de outra execução não se distingue da própria, e `run --resume --now` a continua. [Decisão](adr/0040-projetos-sem-interferencia.md).

A espera não consome recuperação e não conta como parada que exige uma pessoa. O papel continua com o mesmo provedor e modelo. Se a cota acabar no planner antes do primeiro commit, a tarefa fica em `TODO`: use `--resume`, porque um `run` novo abre outra tentativa sem olhar a espera. [Decisão](adr/0016-espera-de-cota-e-provedor.md).

**Uso excedente pago.** Quando o harness informa que a sessão usou créditos além da assinatura, o ciclo aceita o resultado dela e para antes da seguinte, inclusive em outra tarefa. `--allow-overage` autoriza esse custo na execução inteira, e uma [retomada](#retomada) exige repetir a opção. Só o Claude Code informa esse uso.

### Retomada agendada

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py run --harness claude-code --tasks T001 T002 T003 --auto-resume 5
python ~/.flexus/runtime/scripts/flexus-worktree.py tick
```

`--auto-resume N` autoriza até N retomadas automáticas no ciclo inteiro, de 0 a 20. Sem a opção, vale [`auto_resume`](CONFIGURATION.md#configuração-mínima) de `flexus.yaml`, com padrão 5, e 0 desliga. `run` mostra o limite em vigor, inclusive com `--dry-run`. `experiment` nunca retoma. O padrão vem da versão que executa o ciclo: um consumidor fixado numa versão anterior continua com 0 até atualizar a versão que declara. Cada uma abre ao menos uma sessão comum, com o custo dela. `tick` lê o estado e o relógio, sem LLM, e continua a execução se a espera venceu e ainda há autorização. Pode ser chamado a qualquer intervalo, por uma pessoa ou por um agendador. Aceita só `--project-dir`, que limita a verificação a um projeto.

**Roteiro.** O `tick` também abre o executor de um [roteiro](#roteiro-de-ciclos) aberto sem processo, e o consumidor com roteiro aberto continua registrado.

**Vários projetos.** `tick` sem `--project-dir` abre o Flexus e cada projeto registrado, por ordem de caminho, sem esperar o ciclo de um para abrir o próximo, dentro do máximo de [execuções simultâneas](#limites-da-máquina), quando definido. `run` e `tick` registram o consumidor em `.git/flexus-projects` do Flexus quando a execução dele tem retomada autorizada e não terminou, e removem o registro quando ela termina, é cancelada ou não tem autorização. Nada é escrito no consumidor. Uma execução anterior à T084 não está registrada: `tick --project-dir` ou `run --resume` a atende e registra. Um projeto ausente ou movido continua registrado, porque pode ser um volume desmontado, e cada `tick` mostra o erro com o caminho e o arquivo do registro, que uma pessoa pode apagar.

Enquanto houver ciclo aberto por ele, o `tick` continua ativo: tenta de novo quem ficou sem vaga e, a cada 5 minutos, relê os registros e atende as esperas que venceram. Sem ciclo aberto, ele termina, e o que ficou sem vaga é informado e fica para o próximo. A saída de todos os ciclos se mistura, e o `tick` mostra o projeto ao abrir e ao encerrar cada um. SIGINT ou SIGTERM no `tick` encerra todos os ciclos que ele abriu, com o estado preservado, e não abre outro. Um projeto que falhou não é tentado de novo pelo mesmo `tick`.

| Espera | Vence |
| --- | --- |
| Cota, com renovação informada | Dois minutos após a renovação, mesmo que ela demore dias. |
| Cota, sem renovação informada | 15, 30, 60, 120, 240 e 240 minutos após cada espera seguida. A sétima exige uma pessoa. |
| Provedor | No horário gravado em `resumes_at`. |

| Código de `tick` | Significado |
| --- | --- |
| 0 | Nada a continuar, espera não vencida, limite atingido, lock do projeto ocupado ou falta de vaga. Também quando o ciclo retomado termina sem pendências. |
| 1 | Retomada recusada pelas mesmas conferências de `run --resume`, ou erro do ciclo retomado. |
| 2, 3, 130 | Os do ciclo retomado, como em [`run`](#códigos-de-saída). |

Com projetos registrados, o código resume todos: 130 se um sinal interrompeu `tick`, que então não abre outro; senão 1 se algum falhou, 3 se algum voltou a esperar, 2 se algum terminou com pendências e 0 nos demais casos.

Só `waiting_quota` e `waiting_provider` são continuados. Pausa, cancelamento, interrupção, parada por erro, queda do Runner e uso excedente pago sempre exigem uma pessoa. `tick` aplica antes um pedido pendente de pausa ou cancelamento e nunca usa `--now`, `--confirm-partial`, `--allow-overage` ou `--logs`.

O consumo fica em `cycle.auto_resume` do [estado](#estado-da-execução) e é gravado antes da sessão. Uma recusa anterior a isso não consome. Quando há papel a reabrir, o estado é adotado antes do RED ou dos gates repetidos: a unidade já está gasta, e uma reprovação ou um [segundo excesso de tempo](GATES.md#excesso-de-tempo-antes-da-sessão) deixa a execução parada para uma pessoa. Numa espera humana, que adota depois dos gates, o segundo excesso gasta a unidade e o `tick` tenta de novo até o limite. Atingido o limite, continue com `run --resume`, que não consome nem renova a autorização.

**Eventos.** `.git/flexus-runs/events.jsonl` recebe uma linha quando a decisão muda: `wait`, `resume`, `limit` ou `refused`. Cada linha traz horário, tarefa, tentativa, etapa, estado, causa, vencimento (`due`), consumo e limite, sem texto de erros. Chamadas repetidas sem mudança não gravam. Sem autorização, não há evento. Se o arquivo não puder ser gravado ou for um link, nenhuma sessão abre.

Enquanto a causa de uma recusa persistir, cada `tick` repete as conferências, que podem incluir gates. Corrija-a ou use `pause`. [Decisão](adr/0018-retomada-agendada.md).

### Agendador do sistema

`schedule` imprime uma definição que chama `tick` a cada 15 minutos ou verifica se ela pode funcionar sem uma pessoa. Nada é instalado nem gravado. Rode com o Python do ambiente virtual, porque a definição usa o mesmo executável.

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py schedule check --harness claude-code
python ~/.flexus/runtime/scripts/flexus-worktree.py schedule launchd --harness claude-code
python ~/.flexus/runtime/scripts/flexus-worktree.py schedule cron --harness claude-code
```

Uma definição sem `--project-dir` atende todos os projetos registrados, e basta uma por máquina. `--project-dir` gera uma que atende só o consumidor. O `PATH` da definição cobre os harnesses do Flexus: se um consumidor usa outro, em outro diretório, gere a definição de novo com ele no `PATH`.

Com retomada autorizada, `run` procura o agendador do Flexus por `launchctl print` e `crontab -l`, sem alterar nada. Sem ele, avisa e imprime o comando de instalação. Se a consulta falha, avisa que não pôde verificar. Só conta a definição que chama `tick` sem `--project-dir`. `--harness` é exigido quando algum papel usa `provider: default`. Ele só define o que verificar, porque `tick` usa o harness registrado no ciclo.

**Verificação.** `check` usa somente o `PATH` e o `HOME` da definição e não abre sessão.

| Resultado | Significado |
| --- | --- |
| `OK` | O item funciona com o ambiente da definição. |
| `AVISO` | Pode funcionar, conforme o detalhe: Node ausente, assinatura que depende do agente de chaves ou, em Linux, cron não instalado ou parado, que deixa a retomada automática desligada. |
| `FALHA` | Python sem as dependências, Git ou harness sem uso possível, assinatura que exige uma pessoa ou, em Linux e WSL, WSL1, projeto em um disco do Windows, harness do Windows ou programa do sandbox ausente. O comando sai com 1. |

**Linux e WSL.** `check` confere também o WSL, a pasta do projeto, `bubblewrap` e `socat` quando o harness os exige e o processo do cron. Cada falta traz o comando que a resolve, e nada é instalado nem ligado. Com retomada autorizada, `run` avisa quando o cron não está instalado ou não está em execução, mesmo com a linha no crontab. O [guia de instalação](INSTALLATION.md#windows-pelo-wsl2) cobre o WSL2.

A assinatura é testada pelo próprio Git, com a chave configurada, em um commit temporário fora do repositório. Um agente gráfico pode abrir um pedido de senha ou biometria. Sem resposta em 20 segundos, o item falha. O teste não passa pela sandbox do harness nem verifica o login dele. O cron pode não ter acesso às credenciais guardadas no sistema.

**Ambiente.** A definição declara só `PATH` e `HOME`. O `PATH` traz os diretórios de Git, harness e Node, mais os do sistema. Se os gates usam outras ferramentas, acrescente os diretórios delas à definição. Gere, verifique e instale de novo ao mudar de versão do Node pelo nvm, ao mover o projeto ou ao trocar o ambiente virtual.

| | launchd, recomendado no macOS | cron |
| --- | --- | --- |
| Computador suspenso no horário | Roda uma vez ao acordar, mesmo que tenha perdido vários horários. | Pula a execução. A próxima ocorre no horário seguinte com o computador ativo. |
| Sessão do usuário | Roda na sessão gráfica e exige login. | Roda sem sessão gráfica, sem o agente de chaves dela. |
| Limite | Nenhum conhecido. | O comando é recusado acima de 999 bytes. |

Nenhum dos dois acorda o computador nem impede a suspensão. Uma sessão aberta para durante a suspensão.

**Instalar no launchd.** O nome do arquivo é livre. `NOME` é o valor de `Label` impresso.

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py schedule launchd --harness claude-code > ~/Library/LaunchAgents/NOME.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/NOME.plist
launchctl print gui/$(id -u)/NOME
```

**Remover do launchd.** `bootout` também encerra um `tick` em andamento e todos os ciclos que ele abriu. Use `pause` antes, se houver sessão aberta.

```sh
launchctl bootout gui/$(id -u)/NOME
rm ~/Library/LaunchAgents/NOME.plist
```

**Instalar e remover no cron.** Abra `crontab -e` e acrescente ou apague a linha impressa. `crontab -l` mostra as linhas ativas. Não use `crontab -r`, que apaga todas.

**Log.** A saída de cada `tick` vai para `.git/flexus-runs/tick.log` do projeto da definição, que na definição de todos é o Flexus, legível só pelo usuário. Cada chamada acrescenta ao menos uma linha, e o arquivo não é removido nem dividido automaticamente. Apague-o quando quiser. Se `flexus-runs` ou o log for um link simbólico, ou se o log não for um arquivo regular, `tick` não roda, e o agendador registra o código 1. As decisões ficam em `events.jsonl`, conforme a [retomada agendada](#retomada-agendada).

## Métricas e logs

Cada execução grava um registro por sessão em `.git/flexus-runs/*.jsonl`, exceto `events.jsonl`, que traz os [eventos da retomada agendada](#retomada-agendada). O registro contém tarefa, papel, tentativa, harness, modelo, esforço configurado, duração, tokens, custo, recusas, resultado, [causa](#causa-da-parada), horário de renovação em UTC (`renews_at`), limite atingido (`limit`) e uso excedente (`overage`). `cause` fica `null` em sessão aceita ou com correção pedida, e um valor que o harness não informou também fica `null`. Se a mesma falha se repete, o registro traz `delivery`, e o estado, `no_progress`. Desde a versão `0.2.0` (`version`), o registro também traz:

- Identidade: `cycle`, igual ao nome do arquivo, `stage`, posição da etapa na tarefa, `session`, número do handoff, `session_id`, informado pelo harness, e `started_at` e `ended_at`, em UTC.
- Configuração pedida e confirmada: `alias`, `model` e `effort` vêm da configuração. `observed_model` e `applied_effort` só são preenchidos quando o harness confirma. O Claude Code confirma o modelo no início da sessão. Nenhum dos harnesses confirma o esforço.
- Tokens por categoria: `uncached_input_tokens`, `cache_write_tokens`, `cache_read_tokens` e `output_tokens`, também por modelo em `models`. As três categorias de entrada somam `input_tokens`, e `cached_input_tokens` é igual a `cache_read_tokens`. `cache_write_5m_tokens` e `cache_write_1h_tokens` trazem a validade da escrita no cache quando informada. O Codex não informa escrita no cache nem modelos.

Desde a versão `0.3.0`, o registro também traz o consumo medido durante a sessão:

- `calls` conta as respostas do modelo, da sessão principal e de subagentes, cada `message.id` uma vez. `initial_context_tokens` e `max_context_tokens` somam as três categorias de entrada da primeira e da maior resposta da sessão principal.
- A cada mudança do consumo, o Runner acrescenta uma linha parcial da sessão, com `result` `null`. Se a sessão termina sem total do harness, por `SIGKILL`, cota ou queda do Runner, fica a soma incremental, com `partial` `true`. No fim normal, o total do harness prevalece, com `partial` `false`, e `incremental_divergence` traz, por categoria, o total menos a soma incremental, vazio quando coincidem.
- O Codex só informa o total, então `calls`, contexto e divergência ficam `null`. Sem nenhum token, `partial` fica `null`.

O evento `assistant` do Claude Code traz o uso do início da mensagem, com a saída ainda incompleta. Por isso o Runner lança o Claude Code com `--include-partial-messages` e usa o `output_tokens` do `message_delta` de cada mensagem como saída final. Numa sessão interrompida, a soma usa a final das respostas concluídas e o último uso conhecido da que estava em andamento.

Desde a versão `0.4.0`, o registro também traz o uso de ferramentas da sessão principal:

- `tool_output` traz, por classe, `calls` e `chars`, a soma dos caracteres de texto devolvidos. As classes são `read`, `search`, `git`, `test`, `edit` e `other`. Ferramentas de leitura, busca e edição do Claude Code têm classe própria, e `Bash` e os comandos do Codex são classificados pelo primeiro programa da linha, depois de `cd` e atribuições, inclusive dentro de `sh`, `bash` ou `zsh -c`. A classificação é aproximada: um comando não reconhecido ou que não se separa fica em `other`. Alterações de arquivo do Codex contam em `edit` com `chars` 0. Ferramentas de subagentes ficam fora.
- `reads` mapeia cada arquivo rastreado pelo Git que a sessão leu, pelo caminho relativo ao projeto, para a lista dos IDs de blob de cada leitura, iguais a `git hash-object --no-filters`. Contam `Read` e os argumentos de `cat`, `head`, `tail`, `sed`, `nl`, `less`, `more` e `bat`. Arquivos ignorados, não rastreados ou fora do projeto não aparecem, e o registro não guarda conteúdo nem comando. O blob é calculado quando o resultado chega ao Runner, então uma edição logo depois da leitura pode aparecer como conteúdo alterado.
- Uma sessão sem ferramentas registra `{}`. Os formatos anteriores trazem os dois campos `null`.

Desde a versão `0.8.0`, `read_lines` traz, para cada caminho de `reads`, um item por leitura: os trechos `[primeira, última]` mostrados, a partir de 1 e cortados no fim do arquivo, `[]` quando a faixa não mostra linha alguma ou `null` quando não dá para saber. O registro guarda só os números. No `Read`, eles vêm da numeração do resultado. Nos comandos, de `cat`, `nl`, `head`, `tail` e `sed -n` com faixas numéricas. Ficam `null`, entre outros casos, saída para pipe ou arquivo, substituição de comando, `head -c`, `sed` com expressão regular ou com mais de um arquivo, `less`, `more`, `bat` e saída do `Bash` guardada em arquivo pelo Claude Code, chamada do `Bash` com erro (mesmo que tenha rodado e saído com código diferente de zero) e comando recusado no Codex. Essas duas últimas continuam em `reads`. O Codex não avisa quando corta a saída, então uma leitura grande dele pode registrar linhas não recebidas.

Uma leitura é repetida quando alguma linha dela já foi lida na mesma versão (blob) do arquivo, na sessão ou em sessão anterior da tarefa. No experimento, cada ciclo só se compara consigo. `runner.records.rereads.count` dá `repeated_reads`, `unmeasured_reads` e, por arquivo, `files`, usados pelo relatório, pelo painel e pela comparação do experimento. Um registro sem `read_lines`, ou cujas leituras são todas desconhecidas, fica com `repeated_reads` `null`, mostrado como não medida.

`runner.records.telemetry.load` lê um arquivo de qualquer formato: sem esforço, com esforço, `0.2.0`, `0.3.0`, `0.4.0`, `0.5.0`, `0.6.0`, `0.7.0` e `0.8.0`, e devolve só a última linha de cada trio `cycle`, `task` e `session`. Os campos que o formato não tinha ficam `null`, sem serem derivados de outros, e uma versão desconhecida é recusada. As chaves de cada formato vêm de `RECORD_UNVERSIONED` e `RECORD_HISTORY` em `runner/records/versions.py`, e a versão é comparada pela ordem numérica. No fim, inclusive em caso de erro, o ciclo mostra os totais por tarefa e papel, as recuperações e as paradas que exigem uma pessoa, com os tipos não nulos, contadas por `runner.records.telemetry.interventions` sobre os eventos do ciclo: `human_wait` (`task_end` `human_wait`), `acceptance` (`task_end` `done` com `acceptance_pending`), `pause`, `cancel` e `configuration` (o próprio evento) e `stop` (`cycle_end` `stopped` com causa fora de `quota` e `provider`, num ciclo sem `pause` nem `cancel`). Espera de cota ou de provedor e retomada não contam: a parada que exigiu a retomada já contou.

### Notificações

Com a [política](CONFIGURATION.md#notificações) no `HOME`, `run` e `tick` mostram os eventos e o comando ao começar, ou `Notificações: desligadas.` O arquivo é lido uma vez, no início, e uma troca só vale no comando seguinte. `--dry-run` mostra a política sem enviar nem gravar.

| Evento | Quando sai | `reason` |
| --- | --- | --- |
| `stop` | Fim do ciclo parado por causa que não é `quota`, `provider` nem `interrupted`, num ciclo sem `pause` nem `cancel`. | `null` |
| `human` | Tarefa em espera humana ou concluída com aceite pendente. No `tick`, limite de retomadas atingido ou retomada recusada de uma execução em `running` (queda do Runner) ou em espera. Parecer aceito que cita um [efeito sem volta](#permissão-recusada) ainda não avisado, sem parar o ciclo. | `human_wait`, `acceptance`, `limit`, `refused` ou `irreversible` |
| `quota` | Fim do ciclo parado pela cota, com o `resumes_at` informado. | `null` |
| `resume` | Retomada feita pelo `tick`. A retomada manual não avisa. | `null` |
| `end` | Ciclo concluído, com o código `0` ou `2`. | `null` |

O [roteiro](#roteiro-de-ciclos) usa `end`, `stop` e `human` com `reason` `runbook`.

O comando recebe na entrada padrão uma linha JSON com `version`, `event`, `reason`, `at`, `project` (só o nome do diretório), `cycle`, `task`, `role`, `cause`, `resumes_at` e `code`, com `null` no que não se aplica. Cada texto passa pelo mascaramento. Nenhum texto de agente, de gate ou de erro entra. O comando roda em `/`, só com `HOME` e `PATH=/usr/bin:/bin:/usr/sbin:/sbin`, sem os locks do ciclo, e a saída é descartada.

O envio é síncrono, sem repetição e com limite de 10 s, depois do qual o grupo do comando é encerrado. Falha ou demora não mudam o resultado do ciclo: saem como `AVISO`. Cada envio grava uma linha em `.git/flexus-runs/notifications.ndjson` do projeto, com `version`, `at`, `event`, `cycle`, `task`, `result` (`sent`, `failed` ou `timeout`) e `code`, o código de saída do comando.

Um erro antes de a primeira tarefa abrir não avisa, exceto a decisão do `tick`. Um ciclo encerrado por `SIGKILL` não avisa na hora: com retomada autorizada, o `tick` seguinte avisa `human`.

### Supervisão e anotações

`runner.ledger` guarda, ao lado dos registros do Runner, o que uma pessoa acrescenta. Os dois comandos rodam pelo checkout de desenvolvimento, sem lock do ciclo, rede ou modelo, e gravam só em `.git/flexus-runs`, com diretório `0700` e arquivo `0600`. Nenhum arquivo existente é reescrito, e os nomes não casam com `*.jsonl` nem com `*.events.ndjson`, então o relatório, os gates e os registros não mudam. O comando `seen` do runtime acrescenta `seen.ndjson` do mesmo jeito, com `version`, `cycle`, `task` e `refusal` de cada [efeito sem volta](#permissão-recusada) conferido. O relatório lê `supervision.ndjson` por `runner.ledger.load_supervision` e mostra a supervisão à parte, como descrito no [relatório](#relatório-da-linha-de-base). As anotações continuam fora do relatório.

```sh
.venv/bin/python -m runner.ledger supervision --project-dir DIR --transcript CAMINHO.jsonl --task T045 \
  --from 2026-12-10T10:00:00-03:00 --to 2026-12-10T12:00:00-03:00
.venv/bin/python -m runner.ledger annotate --project-dir DIR --cycle 20261211T222144-54699 --task T008 \
  --attempt 2 --previous-attempt 1 --reason configuration
```

- `supervision` lê só a transcrição do Claude Code passada em `--transcript`. O Runner não procura transcrições: não há caminho padrão, busca em `~/.claude` nem variável de ambiente, e o comando sem `--transcript` sai com código 2. Das linhas `assistant`, lê só `timestamp`, `message.id`, `message.model`, `message.usage` e a marca de erro. Texto, ferramentas, resultados, `cwd`, branch, sessão e o caminho da transcrição não chegam à saída nem ao arquivo.
- Cada resposta com horário no intervalo semiaberto `[from, to)` vira uma linha de `supervision.ndjson` com `version`, `task`, `from`, `to`, `response` (o `message.id`), `at` em UTC, `model`, as quatro categorias de tokens e `cache_write_5m_tokens` e `cache_write_1h_tokens`. Do mesmo `message.id` vale a última linha. Erros sintéticos e respostas sem uso, modelo ou horário com fuso ficam fora.
- Uma resposta já importada, por qualquer tarefa ou intervalo, não é gravada de novo: vale a primeira atribuição. A saída informa as importadas, as já importadas, as fora do intervalo e as linhas `assistant` descartadas. Tarefa fora de `Txxx`, horário sem fuso, intervalo vazio ou invertido e transcrição inexistente são recusados sem gravar nada.
- `annotate` classifica a tentativa de uma tarefa num ciclo antigo, sem `task_start` dela, em `annotations.ndjson`, com `version`, `cycle`, `task`, `purpose` (padrão `implementation`), `task_attempt`, `previous_attempt`, `reason` e `quality_failure`, como no `task_start`. `--reason` e `--previous-attempt` vão juntos, e o motivo é um dos de `runner.records.telemetry.REASONS`. Um ciclo sem registro da tarefa ou com `task_start` dela é recusado. Uma anotação igual à última da mesma chave não é gravada, e uma correção é uma nova linha: vale a última de cada `cycle` e `task`.
- Limites: o formato da transcrição interativa não é contrato público, e uma mudança de nomes deixaria respostas fora sem erro, visíveis só na contagem de descartadas. Transcrições de subagentes em outros arquivos exigem importação própria. Linhas importadas e anotações não se removem pelo comando.

### Eventos do ciclo

Cada ciclo novo, e cada retomada que adota uma tarefa, grava seus eventos em `.git/flexus-runs/{ciclo}.events.ndjson`, com modo `0600`, uma linha JSON por evento. A extensão diferente mantém `*.jsonl` restrito aos registros de sessão: quem lê os dois, como o relatório de T031, precisa dos dois padrões. Um ciclo novo grava `cycle_start` depois de todas as recusas e antes dos gates do commit inicial, e dali em diante cada evento vai para o arquivo na hora, com `task` `null` até a primeira tarefa. Um comando recusado continua sem gravar nada, e `--dry-run` também. Na retomada, os eventos ficam em memória até a tarefa ser adotada, o que acontece antes do RED ou dos gates repetidos quando há papel a reabrir. Um ciclo que só conferiu o projeto e não abriu tarefa não entra no relatório, na calibração nem nos avisos. Nenhum evento traz saída de gate, motivo de exceção ou mensagem de erro.

Todos os eventos têm `version` (`0.20.0`; `load_events` também lê as anteriores: `0.19.0`, sem `irreversible` em `review`, `0.18.0`, sem `reused_from` em `gates_open`, `0.17.0`, sem `context_builder` nem `context_version` em `task_start`, `0.16.0`, sem `repeated` em `gate`, `0.15.0`, sem `gate_start`, sem `reused` em `gates_open` e sem `tests` em `gate` e `gate_provisional`, `0.14.0`, sem `files_waiting`, `integration_waiting` nem `integration_open`, `0.13.0`, sem `files_wait` nem `integration`, `0.12.0`, sem `cycle_start` nem `gates_waiting`, `0.11.0`, sem `gates_open` nem `gate_provisional`, `0.10.0`, sem `gate_wait`, `0.9.0`, cujo `review` não tem `handoff_version`, `0.8.0`, sem `escalation`, `0.7.0`, cujo `task_start` não tem `workflow`, `0.6.0`, cujo `task_end` não tem `acceptance_pending`, e anteriores, que também não têm os eventos `wait`, `wait_end`, `resume`, `pause`, `cancel` e `configuration`: `0.5.0`, cujo `task_start` não tem `comparable`, `0.4.0`, cujo `gate` não tem `started_at` nem `finished_at`, `0.3.0`, que também não tem `definition` nem `reused_from`, `0.2.0`, que não tem `task_start`, e `0.1.0`, que não tem `review` nem `task_start`), `event`, `at` (UTC), `cycle`, `task`, e `role`, `stage`, `session` e `attempt` da última sessão aberta, `null` antes dela, como na retomada.

| Evento | Campos próprios |
| --- | --- |
| `task_start` | `purpose` (finalidade do ciclo), `task_attempt` (tentativa do estado), `previous_attempt`, `previous_state` e `reason` da tentativa anterior da mesma tarefa, e `quality_failure`, pela [classificação do motivo](#finalidade-e-motivo-do-cancelamento). Emitido ao abrir ou adotar a tarefa. Sem tentativa anterior, ou se ela não foi cancelada com motivo, `reason` e `quality_failure` ficam `null`. `comparable` é `false` quando o ciclo tem `previous_attempts`, e o relatório o mostra por sessão e por grupo. `context_builder` diz se o ciclo rodou com o pacote de contexto, e `context_version`, a versão do pacote do Runner que abriu ou adotou a tarefa; sem o pacote, a versão é `null`, e sem estado, as duas são `null` |
| `session` | nenhum: uma sessão abriu |
| `cycle_start` | `purpose`, `execution` (id da execução, `principal` no checkout principal), `runner` (`pid` e identidade do processo), `queue` (seleção, ou `null` na ordem do backlog), `next` (tarefa que o ciclo espera abrir, ou `null`) e `limit`. Só num ciclo novo |
| `gates_waiting` | `gate_stage` e `commit` de uma rodada que começou a esperar a vez. `gate_wait` fecha a espera |
| `gate` | `commit`, `gate`, `gate_stage`, `scope`, `required`, `status`, `duration_seconds` (`null` fora da etapa ou na execução reaproveitada), `excused`, `waiver_expires`, `same_as` (gate cuja execução foi reaproveitada), `definition` (hash do gate, do runtime e, desde T101, das versões do Python, dos pacotes, do Git e do Node), `reused_from` (commit do `PASS` reaproveitado, com `duration_seconds` `null`), `started_at` e `finished_at` (UTC, como `at`, `null` quando o gate não rodou), `repeated` (`true` quando a primeira execução excedeu o limite e o evento é o da segunda) e `tests`, os identificadores mascarados dos testes `unittest` que falharam, no máximo 20 e sem nenhuma outra linha da saída (vazio sem falha, sem `unittest` ou sem captura, como na promoção) |
| `gate_wait` | `gate_stage`, `commit`, `started_at` e `duration_seconds` da espera pela vez de uma rodada de gates. Só quando houve espera |
| `files_waiting` | `holders` e `files`, no começo da espera por arquivos em comum |
| `integration_waiting` | `reason`, no começo de uma espera da integração: `turn` (a vez), `principal` (o ciclo do checkout principal) ou `lock` (o lock dele) |
| `integration_open` | A execução tomou a vez das integrações do repositório. O `integration` seguinte a devolve |
| `files_wait` | `holders` (execuções), `files`, `started_at` e `duration_seconds` da espera por arquivos em comum. Só quando houve espera |
| `integration` | `result` (`entered`, `conflict` ou `gates`), `conflicts` e `shared`, os arquivos fora do plano em uso por outra execução. Um por tentativa de integração |
| `gates_open` | `gate_stage`, `commit`, `red` (`true` na confirmação do RED) e `gates`, os que vão rodar: sem os reaproveitados, os não aplicáveis e os que compartilham a execução de outro, e `reused`, os reaproveitados, com `reused_from`, o commit do `PASS` de cada um. Gravado depois de a rodada tomar a vez, e só quando há o que rodar |
| `gate_start` | `gate_stage`, `commit` e `gate`, quando o gate começa a rodar. Com o limite de gates ao mesmo tempo, cada um começa em um momento |
| `gate_provisional` | `gate_stage`, `commit`, `gate`, `status`, `duration_seconds` e `tests`, como em `gate`, de um gate que terminou com a rodada ainda aberta. É provisório: a rodada que altera o projeto não grava nenhum `gate`, e nada além do andamento usa este evento |
| `red` | `commit`, `gate`, `gate_stage`, `status`, `confirmed`, `duration_seconds` |
| `recovery` | `cause`, `used`, `limit`, da sessão recusada |
| `correction` | `round`, `findings` (quantidade), `review` (handoff do parecer) |
| `review` | `round`, `verdict`, `handoff_version` (desde `0.10.0`) e contagens com zero para cada valor das listas do [handoff 0.6.0](../schemas/handoff-0.6.0.schema.json), com `design` em `category`, iguais às da 0.2.0: `criteria` (estado do critério), `severity`, `category`, `origin`, `basis` (base da causa) e `previous` (situação dos achados anteriores). Desde `0.20.0`, `irreversible` traz `refusal` e `action` de cada [efeito sem volta](#permissão-recusada) que nenhum parecer aceito da tarefa tinha citado. Nenhum texto do parecer entra |
| `interruption` | `cause`: a tarefa aberta parou sem `task_end` |
| `task_end` | `result` (`done` ou `human_wait`), `commit`, `acceptance_pending` (`true` para `DONE + ACEITE_PENDENTE`) |
| `wait` | `cause` (`quota` ou `provider`), `provider`, `resumes_at` (`null` sem renovação informada) e `count` (esperas seguidas). Gravado no fechamento do ciclo parado pela espera, antes de `interruption` |
| `wait_end` | `cause`, `provider`, `started_at` (o `updated_at` do estado na parada, igual ao `at` do `wait`) e `duration_seconds` até a adoção pela retomada. Separado do tempo das sessões |
| `resume` | `previous_state`, `cause` e `stopped_at` do estado adotado pela retomada, gravado logo depois do `task_start` e antes de `wait_end` |
| `pause` | `previous_state`: pedido aplicado pelo comando, por `run` ou `tick` ou no fechamento do ciclo |
| `cancel` | `previous_state`, `reason` (da [lista de motivos](#finalidade-e-motivo-do-cancelamento)) |
| `configuration` | `commits` aceitos por `run --resume --accept-config` e `roles` cujo harness, modelo ou esforço mudou. Fica em memória até a retomada adotar a tarefa, então uma retomada recusada não grava nada |
| `cycle_end` | `result` (`finished` com `code`, ou `stopped` com `cause` de T014) |

Um gate que altera o projeto descarta os resultados daquela execução e não gera evento de gate: a parada aparece em `interruption` com `security`. Um Runner encerrado por `SIGKILL` não grava `interruption` nem `cycle_end`, e a ausência de `cycle_end` indica a queda, que não entra na contagem de intervenções. Pausa e cancelamento aplicados sem ciclo aberto, por `pause`, `cancel` ou pelo pedido pendente que `run` e `tick` aplicam, vão para um arquivo próprio do comando, com a tarefa e a tentativa do estado, sem `task_start` nem `cycle_end`. Uma espera encerrada por cancelamento não tem `wait_end`: o fim é o `cancel` com `previous_state` da espera. A pausa mantém a espera aberta, e o `wait_end` da retomada conta também o tempo pausado. `runner.records.telemetry.load_events` recusa versão, evento ou chaves desconhecidos. A versão em que cada evento surgiu e as chaves que cada versão posterior acrescentou ficam em `EVENT_HISTORY`, em `runner/records/versions.py`, e as versões são comparadas pela ordem numérica. Num evento de versão anterior, uma chave acrescentada depois só pode aparecer com `null`. Para acrescentar uma chave, um evento ou uma versão, registre a entrada no histórico, suba `EVENT_VERSION` ou `VERSION` em `runner/records/telemetry.py` e acrescente a fixture da nova versão em `tests/runner/fixtures/events/{versão}.ndjson` ou `tests/runner/fixtures/records/{versão}.jsonl`; `tests/runner/test_versions.py` falha nomeando a fixture que faltar. Ele e `load` ignoram a última linha sem quebra final que não seja JSON válido, cortada por uma parada, e avisam em stderr com o caminho. Qualquer outra linha inválida é recusada.

Desde a versão `0.5.0`, o registro também traz:

- `responses`: o consumo de cada resposta do modelo, da sessão principal e de subagentes, na ordem de chegada, como `[modelo, entrada sem cache, escrita no cache, leitura do cache, saída]`. O Codex não informa respostas, então o campo fica `null`. Desde a versão `0.6.0`, a saída é a contagem final da mensagem e fica `null` quando o harness não a informou, nunca o uso inicial. Na `0.5.0`, era o uso inicial.
- `estimated_cost`: o custo equivalente de API calculado por `runner/records/prices.py` com a tabela `prices/api.json`, com `usd`, `prices`, a versão da tabela, `approximate` e `reason`. É uma estimativa, não cobrança nem cota da assinatura. `cost_usd` continua sendo o custo informado pelo harness, e os dois podem divergir ou faltar de forma independente.

Desde a versão `0.6.0`, o registro também traz `cost_difference`: `(cost_usd - estimado) / estimado * 100`, com uma casa e sinal, por `runner.records.prices.difference`. Fica `null` quando o módulo não passa de 5%, quando falta um dos custos ou quando o estimado é zero. O relatório recalcula o valor para registros de qualquer versão e mostra, por sessão, a diferença e `approximate`. Em `approximate`, o motivo `incremental` marca uma sessão com `partial` `true`, cujos tokens são a soma incremental.

`reason` explica um `usd` `null`: `no_price`, quando algum modelo da sessão não tem entrada vigente na data de `started_at`, ou de `ended_at` sem início; `missing_date`, sem nenhuma das datas; e `missing_tokens`, sem `models` ou sem alguma das quatro categorias em um modelo. Sessão com dois modelos em que só um tem preço fica `null`. `approximate` lista `context`, quando o modelo tem faixas por tamanho do contexto e o consumo por resposta falta ou não soma o total do modelo, caso em que vale a faixa base, e `cache_validity`, quando a validade da escrita no cache não se separa por modelo, caso em que toda escrita é cobrada pela tarifa de 1 h. Os registros anteriores trazem os dois campos `null`.

### Tabela de preços

`prices/api.json`, validada por `schemas/prices-0.1.0.schema.json`, traz preços em dólares por milhão de tokens: entrada sem cache, escrita no cache de 5 min e de 1 h, leitura do cache e saída, com faixas opcionais `context_tiers` acima de um número de tokens de entrada por resposta. Cada entrada informa provedor, modelo, vigência (`valid_from`, inclusive, e `valid_until`, exclusivo e opcional), moeda, origem (`official` ou `inferred`) e `basis`, a base dos números. As entradas atuais são `inferred` a partir do [relatório de 2026-12-11](metrics/2026-12-11-uso-de-tokens.md). O Codex não tem preço, então suas sessões ficam com `no_price`. A tabela é carregada ao abrir o ciclo, e uma tabela inválida impede o início.

Para atualizar preços:

1. Não edite o preço de uma entrada vigente. Feche-a com `valid_until` na data da mudança e acrescente uma entrada nova com `valid_from` igual a essa data. A carga recusa vigências sobrepostas do mesmo modelo.
2. Troque `version`, por exemplo pela data da atualização, para que os registros indiquem a tabela usada.
3. Use `official` somente com a tabela oficial do provedor consultada em rede autorizada por uma pessoa, e registre a fonte em `basis`. Sem essa consulta, a origem continua `inferred`.
4. Rode os gates da etapa task e promova o runtime, porque a tabela faz parte dele.

| `result` | Significado |
| --- | --- |
| `accepted` | Resultado aceito pelo Runner. |
| `changes_requested` | Revisão válida com pedido de correção. |
| `rejected` | Falha corrigível, recuperada ou não. |
| `denied` | Permissão recusada, só em registros anteriores à T127. |
| `human_wait` | Espera humana registrada pelo papel. |
| `failed` | Outra falha. |

O terminal do ciclo não mostra mensagens dos agentes nem a saída dos gates. Para investigar, execute o gate no desenvolvimento ou acrescente `--logs`, que grava as duas em `.git/flexus-runs/*.log` e informa o caminho. Valores de variáveis de ambiente sensíveis e formatos conhecidos de credencial são mascarados no terminal e no log. Outros dados privados podem aparecer no log, então revise-o antes de compartilhar e apague-o quando terminar. Os arquivos são legíveis somente pelo usuário e não são removidos automaticamente.

### Relatório da linha de base

`.venv/bin/python -m runner.report --project-dir DIR [--json]` gera, a partir de `.git/flexus-runs` (`*.jsonl`, exceto `events.jsonl`, `*.events.ndjson`, `supervision.ndjson` e `seen.ndjson`), de `docs/TASKS.md`, inclusive o marcador `[CORRIGE:Txxx]`, da tabela de preços, de `defaults/paths-0.1.0.json` e do Git local, o relatório em Markdown ou JSON com chaves ordenadas. A mesma entrada gera os mesmos bytes, sem horário de geração. O comando não grava, não usa lock, rede, modelo nem transcrição e roda pelo checkout de desenvolvimento. Ele substitui o relatório manual de `docs/metrics` como procedimento.

- **Agrupamentos.** Tarefa, papel, tentativa da tarefa, modelo, esforço, finalidade e regra de revisão (`review_rule`), com o número de registros e, por campo, o de valores ausentes. Tentativa e finalidade vêm do `task_start` do ciclo; sem ele ficam ausentes. O ciclo de um registro antigo vem do nome do arquivo.
- **Origens.** Cada valor traz `measured` (Runner), `harness` (informado), `estimated` (tabela de preços) ou `absent`. Uma soma com ausentes informa quantas sessões contribuíram, e tokens parciais são contados. O custo estimado gravado prevalece; sem ele, vem de `runner.records.prices.estimate`.
- **Tempo.** Por tarefa e tentativa: total do `task_start` ao `task_end` (ou ao último evento), sessões, gates por ID, `gates_elapsed` (a união dos intervalos dos gates, que rodam em paralelo; um evento sem `started_at` vale de `at` menos `duration_seconds` até `at`), RED e o restante do Runner, que é o total menos sessões, `gates_elapsed` e RED e pode sair levemente negativo pela resolução dos eventos. Sem eventos, as partes ficam ausentes.
- **Indicador principal.** Soma todas as tentativas, inclusive falhas e retrabalho, separando `DONE`, `DONE + ACEITE_PENDENTE` e `DONE + ACEITO` pelo backlog. A linha `defeito posterior` existe sempre e recebe as tarefas `DONE`, com ou sem aceite, cuja linha traz `[CORRIGE:Txxx]`, com as tarefas corrigidas por cada uma. Elas saem da linha do seu estado; a tarefa corrigida continua na sua. O marcador não é validado: um ID malformado não casa e o próprio ID é ignorado.
- **Supervisão importada.** Por tarefa e janela (`from`, `to`) e no total por tarefa: respostas, tokens por categoria (`harness`) e custo equivalente de API estimado resposta a resposta pela tabela de preços (`estimated`), com quantas respostas tiveram preço. Uma resposta com modelo ou data fora da tabela entra nos tokens e fica fora do custo. A supervisão não entra em sessões, grupos, tarefas, tempo nem no indicador. Sem o arquivo, a seção fica vazia.
- **Esperas e intervenções.** Por tarefa com sessões ou eventos: contagem de cada evento `wait`, `wait_end`, `resume`, `pause`, `cancel` e `configuration`, intervenções por tipo de `telemetry.interventions`, o tempo de espera (soma de `wait_end.duration_seconds`, `measured`) e o tempo das sessões. Uma espera sem `wait_end` conta sem tempo, e eventos sem tarefa ficam fora. O `cycle_end` leva a tarefa do ciclo, e um `cycle_end` parado por causa que não é cota nem provedor, num ciclo sem pausa nem cancelamento, conta como intervenção `stop` dessa tarefa. Tarefa sem eventos fica com esses valores ausentes. O tempo por tentativa ignora esses eventos, então não muda com eles.
- **Qualidade.** Aprovação na primeira revisão, rodadas de correção, reinícios por motivo (uma vez por tarefa e tentativa), achados por origem e categoria e revisões sem evento `review`, contadas como não classificadas. `backlog_findings` conta, por tarefa, grupo de modelo e total, os achados `medium` e `low` da última revisão de cada papel que aprovou na regra nova, à parte das correções e do retrabalho.
- **Corte da regra de severidade.** `review_rule` é `0.4.0` quando a primeira revisão da tarefa usou o handoff `0.4.0` ou posterior, e `null` na regra anterior. Aprovação, correções e custo dos dois lados não são comparáveis, e o relatório traz o aviso.
- **Tamanho da entrega.** Commits com o ID no escopo do título, com linhas por categoria da tabela de caminhos: `product`, `tests`, `documentation` e não classificado. Binários têm contagem própria, renomeações não contam linhas, e a tabela recusa categoria desconhecida. Tokens e custo por mil linhas usam só produto e testes.
- **Amostra mínima.** Percentuais com menos de `MINIMUM_TASKS` (5) tarefas e valores por mil linhas com menos de `MINIMUM_LINES` (20) linhas mostram "amostra insuficiente". Grupos de modelo e esforço trazem custo por mil linhas, aprovação, correções e retrabalho, sem ordenação pelo custo.
- **Calibração.** `calibration.comparison` traz uma linha por perfil, papel, alias (ou versão exata, quando o papel a usa), esforço e regra de revisão, com sessões, modelos observados, tarefas aceitas (`DONE`, com ou sem aceite) como amostra, sessões com custo, custo estimado dessas tarefas e por tarefa, aprovação na primeira revisão, retrabalho, rodadas de correção e escalonamentos. O perfil vem de `task_start.workflow.name`; sem ele, do marcador da linha do backlog. Aprovação e correções são da tarefa e valem para todos os papéis dela. Sessões de finalidade `experiment` ou `preparation` e de tentativas reiniciadas por motivo que não é falha de qualidade ficam em `calibration.excluded`, por motivo. `calibration.proposal` traz cada papel de cada perfil com o agente atual (`resolve_config`) e propõe a alternativa mais barata por tarefa aceita, sem aprovação menor, só com `MINIMUM_TASKS` tarefas aceitas nas duas; caso contrário mantém o padrão, com o motivo. Só as linhas da regra de revisão mais recente entram na proposta. Uma pessoa aprova ou recusa cada linha; o relatório não grava nada. Os [critérios de escolha do perfil](WORKFLOW.md#escolha-do-perfil) citam esses dados.
- **Permissões recusadas.** Tarefa, ciclo, sessão, papel, ID, ferramenta, quem recusou, ação com o motivo de não ter sido lida, caminhos e suspeita de repetição de cada [permissão recusada](#permissão-recusada), em `refusals` no JSON, com as ações sensíveis primeiro e em destaque. O que o harness só contou aparece como quantidade sem detalhe.
- **Efeitos sem volta a conferir.** Os que a revisão confirmou e ninguém marcou como visto, em `irreversible` no JSON. As duas seções só aparecem quando há o que mostrar.
- **Execuções simultâneas.** Por grupo de ciclos sobrepostos no tempo: tempo decorrido, tempo equivalente em série (soma dos ciclos sem as esperas `gate_wait` e `files_wait`), tempo ganho (a diferença) e custo estimado. Os dois últimos tempos são estimativas. A seção lista ainda as esperas por arquivos e as integrações recusadas, com os conflitos, e não aparece quando não há nada disso.
- **Limites.** Tarefas diferentes não provam causa, e linhas medem o tamanho aproximado da entrega, não a dificuldade nem a qualidade. O relatório traz os dois avisos.

### Painel local

```sh
flexus panel                 # abre, ou mostra o endereço do painel já aberto
flexus panel --stop          # encerra o painel e as sessões que ele abriu
```

Sem o comando instalado, use `python <runtime>/scripts/flexus-worktree.py panel`, pelo runtime estável. Há um só painel na máquina, em segundo plano, em `http://127.0.0.1:8790`. O navegador abre quando a saída é um terminal. No padrão, o painel não chama modelo, não usa lock de projeto, não ocupa vaga e não grava nos projetos, então pode ficar aberto durante um ciclo. Os valores seguem o [relatório](#relatório-da-linha-de-base).

| Opção | Efeito |
| --- | --- |
| `--port N` | Porta, só ao iniciar. Um painel aberto é reaproveitado onde está. |
| `--allow-actions` | Oferece pausar e cancelar cada execução aberta, com o comando do runtime promovido e, quando há mais de uma, `--execution`. Não alcança ciclos do experimento. |
| `--enable-chat` | Permite enviar mensagens ao Claude Code. Cada envio consome a cota da conta, a mesma dos ciclos, com teto de US$ 1,00 por mensagem. A sessão só lê arquivos do projeto. |
| `--project-dir CAMINHO` | Registra o projeto. O comando `flexus` a informa sozinho dentro de um repositório. |
| `--hide CAMINHO` | Oculta um projeto, informado pela raiz. Um novo `run` não o traz de volta. |
| `--show CAMINHO` | Volta a mostrá-lo. |
| `--stop` | Encerra o painel. Sem painel aberto, termina com 0. |

- **Projetos.** Aparecem sem opção os que já rodaram `run` ou receberam `flexus panel` dentro deles, inclusive os criados com o painel aberto. `status` e `--dry-run` não registram. Um projeto que só rodou antes desta versão aparece no próximo `run` ou com `flexus panel` nele. Uma pasta apagada ou que deixou de ser repositório Git sai da lista.
- **Permissões.** Reabrir sem opções mantém as do painel aberto e as mostra. Pedir uma a mais reinicia o painel com a união. Para reduzir, use `--stop` e abra de novo.
- **Versões.** O painel roda do worktree da versão ativa. Depois de `promote`, `rollback` ou `migrate`, o `flexus panel` seguinte o troca no mesmo endereço, e a página aberta recarrega sozinha. Até lá, o painel antigo continua no ar.
- **Registro.** Em `.git/flexus-panel` do Flexus, na [pasta de dados](#pasta-de-dados): processo, porta, versão e permissões em `panel.json`, sessão do assistente em `session.json`, saída em `panel.log` e projetos em `projects/` e `hidden/`. Só um processo com PID e início iguais aos registrados recebe sinal.

Para desenvolver o painel, `python -m panel --project-dir .` o serve em primeiro plano, só com os projetos informados e fora do registro, com `--port`, `--allow-actions`, `--enable-chat` e `--runtime CAMINHO`, o runtime que recebe as ações e diz qual versão cada alias roda.

O menu separa o que é do projeto aberto do que o Flexus define para todos.

| Seção do projeto | Uso |
| --- | --- |
| Status | O que roda, o que precisa de uma pessoa e o que vem depois. Cada tarefa é um diagrama de etapas, da atual às anteriores e próximas. Clique em uma caixa para abrir o detalhe do agente, com contexto, ferramentas, leituras, entrega e as outras passagens. Outro clique, **Fechar** ou Esc fecha. A caixa marcada mostra onde uma execução parou, com o motivo e o comando. Uma tarefa retomada soma os ciclos da entrega, sem as esperas. Com [execuções simultâneas](#execuções-simultâneas-no-mesmo-projeto), há um cartão por execução, separados entre os que precisam de uma pessoa e os que continuam sozinhos, com um resumo de quem usa e espera os gates e a integração. |
| Ciclos | Os ciclos anteriores, cada um como uma linha de caixas: retomada, conferência, tarefas na ordem em que rodaram, parada com causa e etapa, e o que não começou. Abrir uma tarefa mostra o diagrama dela naquele ciclo. Filtra concluídos e parados. |
| Tarefas | Backlog com o motivo de cada espera, e custo, tempo e revisões das concluídas. Filtra por workflow quando há mais de um. |
| Assistente | Conversa com a skill mais adequada ao pedido. |
| Estatísticas | Em abas. Modelos: qual modelo e esforço custa, demora e reprova menos em cada etapa, com um ponto por tarefa e a evolução. Tarefas: custo e tempo de cada entrega, a diferença entre duas por etapa e um mapa por tarefa e etapa, em que cada célula abre modelo, esforço, tempo, tokens, contexto, retrabalho e a comparação com o usual. Custos, Desempenho e Qualidade: para onde vão o gasto e o tempo, a entrega típica de cada workflow e o que as revisões mais reprovam. Um filtro separa em todas as abas as tarefas feitas com e sem o pacote de contexto, e Custos e Desempenho comparam os dois grupos ([regras](PAINEL.md#telas)). Tarefas diferentes não provam que um modelo é melhor. |
| Andamento | Quanto falta em cada milestone do roadmap: a porcentagem de tarefas concluídas, sem as adiadas, e à parte o que espera um aceite ou uma pessoa. Abrir um milestone lista as tarefas. Sem fases no roadmap, mostra só o total. O [formato reconhecido](PAINEL.md#telas) está no guia do painel. |
| Workflows | Leve, Padrão e Crítico em diagramas, com modelo, versão e esforço de cada etapa, e a preparação da troca a partir da caixa. |
| Configuração | Valores e gates do projeto, quem definiu cada valor e o que falta para o Runner aceitar um ciclo. |

| Seção do Flexus | Uso |
| --- | --- |
| Runtime | Versão que executa os ciclos, o que ela fixa em qualquer projeto, aliases e preços. No próprio Flexus, também o que ainda não foi promovido. |
| Projetos | Resumo de cada projeto, com dois ou mais. |

- **Avisos.** Vermelho é falha, `Runner ausente` (ciclo sem fim registrado cujo processo não existe mais) ou backlog que o Runner recusa. Espera de cota, pausa e etapa lenta são amarelas. Uma etapa é lenta acima de 10 min e de uma vez e meia o maior tempo que ela já levou, e uma sessão fica sem resposta depois de 10 min sem consumo.
- **Trocar o modelo de uma etapa.** Em Workflows, clique na caixa da etapa, escolha a versão e o esforço e use **Preparar mudança**. A aba **Só neste workflow** define o agente daquele workflow, ou o devolve a **Igual ao de todos**. A aba **Em todos** muda o agente dos workflows que não têm um próprio na etapa. As escolhas de todas as caixas viram uma mudança só. O painel mostra a diferença de `flexus.yaml` e o comando do commit, sem aplicar. O commit leva só esse arquivo, e nada é gravado se ele mudou depois. Com mudanças sem commit no arquivo, o painel não oferece o comando. Espere o ciclo terminar para rodá-lo. Uma versão que não seja a de um alias exige um runtime promovido com T069, e um agente só de um workflow, um com T070. Sem ele, o painel compara e não oferece o comando.
- **Workflow da tarefa.** Leve, Padrão e Crítico são os perfis `lightweight`, `standard` e `critical`. A [marca no backlog](WORKFLOW.md#escolha-do-perfil) continua sendo escrita por uma pessoa. O painel avisa quando o runtime promovido é anterior aos perfis, porque ele ignora `[FLUXO:critical]` e roda a tarefa como Padrão.
- **Quem acessa.** O painel só atende este computador e recusa outros sites. Ele não separa os usuários da máquina: qualquer processo local lê os dados e, com `--allow-actions` ou `--enable-chat`, usa essas funções. Não ligue as opções em uma máquina compartilhada.
- **Skills do assistente.** Ficam em `panel/skills/`, uma por arquivo, com título, descrição, palavras que a selecionam, modelo e esforço recomendados.

Veja o [ADR 0032](adr/0032-painel-local.md) e o [guia do painel](PAINEL.md), com objetivo, telas, estados e dados para quem vai redesenhá-lo.

## Estado da execução

O ciclo grava sua posição em `.git/flexus-state/current.json`, no projeto alvo, a cada sessão aberta, handoff aceito, recuperação, correção e desfecho. O arquivo traz tarefa, tentativa, etapa pendente, commits, limites restantes e causa da parada. Não contém texto de agentes. Ao abrir a próxima tarefa ou tentativa, o ciclo arquiva o estado anterior ao lado, como `TNNN-tentativa.json`. Nada é removido automaticamente.

| `state` | Significado | `run --resume` |
| --- | --- | --- |
| `running` | Ciclo em andamento. Se nenhum ciclo estiver ativo, o Runner foi encerrado à força. | Retoma. |
| `finished` | O ciclo terminou. `cause` traz `human` se a última tarefa aguarda uma pessoa. | Recusa. |
| `stopped` | Um erro parou o ciclo. `cause` traz a [causa](#causa-da-parada). | Retoma, depois que uma pessoa resolver a causa. |
| `interrupted` | Interrupção por SIGINT ou SIGTERM. | Retoma. |
| `waiting_quota`, `waiting_provider` | [Espera](#espera-de-cota-e-de-provedor) de cota ou de provedor. | Retoma no horário, ou antes com `--now`. |
| `paused` | [Pausa](#pausa-cancelamento-e-consulta) pedida por uma pessoa. `cause` e o horário de uma espera são mantidos. | Retoma. Se havia espera, vale o horário dela. |
| `cancelled` | Execução encerrada por uma pessoa. | Recusa. |

### Tentativas anteriores no pacote

Com o [pacote de contexto](CONFIGURATION.md#context-builder) ligado, que é o padrão, o pacote de cada papel deixa fora os handoffs da tarefa que já estavam no commit inicial da tentativa e não mudaram, e omite as linhas que os citam ou citam `refs/flexus/attempts/{tarefa}-{n}` de outra tentativa, com aviso da contagem. As refs continuam no Git para análise. Para oferecer as tentativas anteriores, uma pessoa usa `run --context-builder --previous-attempts`: a opção fica em `cycle.previous_attempts`, vale na retomada, é recusada com `--resume` e sem `--context-builder` escrito no comando, mesmo com o pacote ligado por padrão, lista as refs anteriores nos avisos e grava `comparable: false` no `task_start`. Uma tarefa assim não entra na comparação do experimento.

### Pausa, cancelamento e consulta

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py status
python ~/.flexus/runtime/scripts/flexus-worktree.py pause
python ~/.flexus/runtime/scripts/flexus-worktree.py pause --now
python ~/.flexus/runtime/scripts/flexus-worktree.py cancel --reason scope
```

Os três comandos aceitam `--project-dir` e funcionam durante um ciclo.

| Comando | Com ciclo ativo | Sem ciclo ativo |
| --- | --- | --- |
| `status` | Mostra runtime, [versões instaladas](#remover-uma-versão), estado, tarefa, etapa, causa, horário de retomada, pedido pendente e o [andamento](#acompanhamento-do-ciclo). Não usa o lock, não grava e não chama o harness. | Igual. Avisa se o estado é `running` e o Runner registrado não está ativo. |
| `pause` | Registra o pedido e sai com 0. A sessão atual termina e, se for aceita, conta como etapa concluída. Nenhuma outra abre. | Muda `running` e as duas esperas para `paused`. |
| `pause --now` | Encerra a sessão atual e espera o ciclo terminar. O trabalho parcial fica na árvore, e a [retomada](#retomada) o preserva em uma ref. | Igual a `pause`. |
| `cancel --reason MOTIVO` | Encerra a sessão atual e a execução, com o motivo. | Muda qualquer execução não encerrada para `cancelled` e grava `reason`. |

O ciclo pausado ou cancelado sai com 130. Um `pause` feito durante a última sessão da fila não tem efeito: o ciclo termina em `finished`. Uma parada por erro também prevalece sobre a pausa. Com execução pausada, `run` sem `--resume` é recusado, mesmo que a tarefa ainda esteja em `TODO`.

**Depois de `cancel`.** O comando preserva commits, refs, backlog e alterações locais e os lista. Revise e mantenha a entrega parcial, ou reverta-a, antes de deixar a tarefa em `TODO`. O próximo ciclo parte do HEAD e exige a árvore limpa.

**Pedido pendente.** O pedido fica em `.git/flexus-state/request.json` até ser atendido. Um `pause` não substitui um `cancel` pendente. `pause --now` e `cancel` só sinalizam o Runner registrado na execução do projeto. Se o lock do projeto continuar ocupado ou o ciclo não terminar em 30 segundos, saem com 1 e o pedido continua registrado. O ciclo desse projeto o atende antes da próxima sessão. Sem ciclo, `run`, `tick`, `pause` ou `cancel` o aplicam assim que obtêm o lock. `run --dry-run` apenas o informa. Um pedido ilegível ou em link simbólico impede novas sessões: confira o arquivo e remova-o.

**Sessão ainda ativa.** Se o Runner e o processo inicial do harness morrerem, mas outro processo do grupo continuar, `run --resume`, `pause --now` e `cancel` são recusados com o PID do grupo. Encerre esse processo antes de repetir.

#### Acompanhamento do ciclo

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py status --follow
python ~/.flexus/runtime/scripts/flexus-worktree.py status --json
python ~/.flexus/runtime/scripts/flexus-worktree.py status --follow --json --interval 10
```

`status` lê só `.git/flexus-state` e os registros de sessão e eventos de `.git/flexus-runs`, nunca os logs nem transcrições. Não grava, não disputa o lock e não chama o harness, então pode rodar a qualquer momento de um ciclo. Além das linhas acima, mostra:

| Campo | Origem |
| --- | --- |
| Papel, harness, modelo e esforço | Agente da etapa em `task.agents`. Esforço `null` aparece como `padrão do harness`. Etapas `verification`, `done` e `human_wait` não têm papel. |
| Tempo desde o início da tentativa | `task.started_at` até a consulta, em minutos. |
| Tokens da tentativa | Soma por categoria dos registros de sessão dos ciclos cujo `task_start` é da mesma tarefa e tentativa, inclusive a linha parcial da sessão em andamento, com `(parcial)` quando alguma é parcial. Não é convertido em cota da assinatura. |
| Gates | Último resultado de cada gate nos eventos da tentativa. Na primeira tarefa do ciclo, inclui os do commit inicial. Um resultado reaproveitado mostra `reaproveitado de` e o commit, em `reused_from` no JSON, e um repetido por excesso de tempo mostra `(repetido)`, em `repeated`. Os da retomada parada ou recusada pelo segundo excesso também aparecem. |
| Rodada de gates | Também em `execution.round`: etapa, commit, há quanto tempo está aberta, os gates que faltam e os resultados provisórios, que só valem depois de o projeto ser conferido. Está aberta enquanto `gates_open` é seguido apenas de `gate_start` e `gate_provisional`. A tela Status do painel a mostra gate a gate. Fora de `running`, ou com o Runner registrado inativo, não há rodada. A do commit inicial aparece na [conferência inicial](#conferência-inicial), e a repetida na retomada aparece aqui. Só a retomada sem papel a reabrir não a mostra enquanto roda. |
| Recuperações | Usadas, restantes e limite de `run --recoveries`. |
| Etapas | Concluídas, pelos papéis com commit aceito, e restantes, na ordem planner, tester, developer e reviewer a partir da etapa atual. É previsão: a exceção ao RED só aparece quando o developer vira a etapa. |
| Última atividade | Tipo e horário UTC do mais recente entre o último evento da tentativa (tipo = nome do evento), a modificação do arquivo de registros de sessão (`usage`) e `updated_at` do estado (`state`). Com o estado `running` e mais de 10 minutos sem atividade, acrescenta `sem atividade há N min`. |

Um valor que o harness não informou aparece como `não informado` no texto e como `{"value": null, "origin": "absent"}` no JSON, como no [relatório](#relatório-da-linha-de-base). O Codex só informa o consumo no fim da sessão, então a sessão em andamento fica sem tokens e pode parecer silenciosa. Um registro de telemetria ilegível é ignorado com aviso em stderr. O estado ilegível continua recusado com código 1.

#### Conferência inicial

Antes da primeira tarefa, um ciclo novo confere o projeto com os gates. Enquanto isso, `status` mostra só a conferência, no campo `check` do JSON, com `execution` `null`: estado (`running`, `unknown`, `lost` ou `stopped`), causa, próxima tarefa, fila, gates terminados, os que faltam, os reprovados, o tempo decorrido sem a espera pela vez, desde quando espera (`waiting_since`) e o tempo usual. O usual é a mediana das conferências anteriores aprovadas com os mesmos gates executados, do primeiro início ao último fim. Ela deixa de aparecer quando a tarefa abre, quando o ciclo termina sem tarefa e sem falha, ou quando o estado gravado muda depois do início dela. Uma conferência que parou ou cujo Runner sumiu diz que nenhuma tarefa começou, e `--follow` termina nela. Ciclos do experimento não aparecem.

`--json` imprime um objeto conforme [`schemas/status-0.5.0.schema.json`](../schemas/status-0.5.0.schema.json), com `version` `0.5.0`, `check` (`null` fora da conferência), `runtime` (commit ativo), `execution` (`null` sem execução registrada), `request`, `last_activity` e `idle_minutes`. `--follow` relê a cada `--interval` segundos, padrão 5 e mínimo 1, reimprime o andamento quando ele muda e termina com 0 quando não há execução, o estado deixa `running` ou o Runner registrado não está ativo. Com `--json`, emite uma linha JSON compacta por mudança. Ctrl-C encerra o acompanhamento com 130, sem afetar o ciclo.

Use o acompanhamento pela CLI no lugar de uma supervisora por modelo. Acione a supervisora só em exceção, como parada, espera sem horário ou silêncio prolongado, ou no fim do ciclo, para não gastar consumo comentando eventos de rotina.

#### Finalidade e motivo do cancelamento

`run --purpose` registra a finalidade do ciclo em `cycle.purpose` e em cada `task_start`: `implementation` (padrão), `preparation` ou `experiment`. A retomada e `tick` mantêm a registrada, e `run --resume --purpose` é recusado.

`cancel` exige `--reason`, de lista fechada. O motivo vai para `reason` do estado, pelo pedido ao ciclo que detém o lock ou diretamente com o lock livre. A tentativa seguinte da mesma tarefa grava `task.previous` com `attempt`, `state` e `reason` da anterior. `pause` não aceita motivo. Valor ausente ou fora da lista sai com 2 sem mudar o estado.

| `reason` | Conta como falha de qualidade |
| --- | --- |
| `quality` | sim |
| `configuration` | não |
| `experiment` | não |
| `scope` | não |
| `infrastructure` | não |

A tabela é `runner.records.telemetry.REASONS`. Um cancelamento sem tentativa seguinte deixa o motivo só no estado. Os campos são opcionais no schema 0.1.0, então estados gravados antes continuam legíveis. Um runtime anterior a T030 recusa um estado gravado com eles.

A saída 1 indica que o comando não teve efeito ou ainda não foi atendido, inclusive ao repetir `pause` ou `cancel`. [Decisão](adr/0017-pausa-cancelamento-e-consulta.md).

### Retomada

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py run --resume --dry-run
python ~/.flexus/runtime/scripts/flexus-worktree.py run --resume
```

Para um consumidor, acrescente `--project-dir` com a mesma raiz. A retomada e o `tick` usam a versão do runtime registrada no ciclo, inclusive depois de uma promoção, desde que ela continue validada. `--dry-run` mostra o registro, as etapas mantidas, a próxima sessão, o que será repetido e os caminhos que seriam preservados. A prévia dispensa a CLI do harness e não grava a ref nem limpa arquivos.

A retomada abre sessão nova do papel pendente, exceto com a [entrega já em commit](#entrega-já-em-commit). A retomada nativa do harness foi avaliada e recusada, conforme o [ADR 0025](adr/0025-retomada-nativa-da-sessao.md).

O lock permanece com o harness enquanto ele estiver ativo. Se os processos do Runner caírem, aguarde o término da sessão anterior ou encerre-a pelos controles do próprio harness. O Runner confere a identidade de início do processo registrado. `SIGINT` e `SIGTERM` encerram o grupo de processos criado para o harness e aguardam os processos ativos do grupo antes de registrar `interrupted`.

O Runner verifica a compatibilidade da retomada com o HEAD e preserva alterações rastreadas e arquivos novos não ignorados em `refs/flexus/attempts/Txxx-N`, onde `N` é a tentativa. Uma colisão ganha um sufixo numérico. Depois de verificar o conteúdo publicado e conferir de novo os arquivos e o índice, restaura o HEAD. Se a parada não tiver horário conhecido, se o horário de algum caminho for incerto ou se houver alteração posterior, o Runner lista os caminhos. Após revisá-los, confirme a preservação com `run --resume --confirm-partial`. Repita essa opção em cada comando que precisar da confirmação.

Se a restauração expuser um arquivo ignorado, o Runner lista os caminhos e recusa a limpeza com as regras locais, o índice e os arquivos intactos. Mova os arquivos indicados para fora do checkout ou garanta que uma regra que sobreviva à restauração continue a ignorá-los antes de repetir a retomada.

A sessão retomada recebe as refs da tentativa e do papel para consulta e parte do HEAD limpo. Isso também vale para o reviewer reaberto quando falta a ref que confirma a conclusão. Se a limpeza anterior parou, o Runner reutiliza a ref completa quando o trabalho restante coincide com ela. Se houver alterações adicionais, o papel recebe também a ref nova. No diretório do projeto, liste, confira e, quando cada ref já puder ser descartada, remova-a manualmente.

```sh
git for-each-ref --format='%(refname)' refs/flexus/attempts/
git diff refs/flexus/attempts/T016-1^1 refs/flexus/attempts/T016-1
git show refs/flexus/attempts/T016-1:caminho/do/arquivo
git ls-tree -r refs/flexus/attempts/T016-1^2
git update-ref -d refs/flexus/attempts/T016-1
```

O primeiro pai identifica o HEAD que serviu de base. O segundo existe quando o índice tinha alterações e contém seu conteúdo. O Runner mantém as refs anteriores, inclusive as criadas manualmente. Evite alterações concorrentes no checkout durante a restauração.

| Na retomada | Itens |
| --- | --- |
| Vem do estado | Harness, seleção, fila, limite de tarefas, recuperações restantes, pacote de contexto e autorização de [retomada agendada](#retomada-agendada). `--tasks`, `--max-tasks`, `--recoveries`, `--harness`, `--auto-resume`, `--context-builder` e `--no-context-builder` são recusados. |
| Precisa ser repetido no comando | `--allow-overage` e `--logs`. Uma sessão pode alterar o estado, então ele não autoriza custo nem captura. |
| Precisa continuar igual | Projeto, branch, runtime, agentes e handoffs aceitos. |

A retomada usa o `flexus.yaml` de HEAD quando versionado. Se o YAML estiver ausente de HEAD e for ignorado no checkout, a retomada usa a configuração local preservada. Os agentes efetivos precisam coincidir com os registrados.

**Troca de modelo ou esforço.** Para trocar harness, modelo ou esforço de um papel no meio da tarefa, faça depois da parada um commit que altere só `agents` ou `workflows.<perfil>.agents` de `flexus.yaml`, com um único pai e sem o escopo `(Txxx)` da tarefa no título, por exemplo `chore(config): ...`. A comparação usa os agentes do perfil da tarefa registrada, e um commit que muda só os de outro perfil também exige a opção, sem mudar nenhum papel. Outro campo de `workflows` não é aceito. Confira com `run --resume --accept-config --dry-run`, que mostra a diferença por papel e os commits sem gravar, e continue com `run --resume --accept-config`. Plano, RED, etapas aceitas, numeração dos handoffs, recuperações e correções seguem os registrados. Sem a opção, a retomada é recusada e cita os commits. Outro arquivo ou outro campo do YAML no mesmo commit, um commit de configuração antes de um commit de sessão ou um commit de sessão que altere os agentes, do projeto ou de um perfil, são recusados, com ou sem a opção. Uma sessão que os altera para com violação de escopo. `tick` nunca aceita a troca. O estado guarda em `task.configurations` cada configuração com a primeira sessão em que vale, e cada retomada confere de novo esses commits no Git. [Decisão](adr/0024-troca-autorizada-de-configuracao.md).

O Runner confere os commits e handoffs aceitos, grava o estado como `running`, repete o RED ou os gates quando preciso e só então abre a sessão do papel pendente. Um gate ou RED reprovado deixa a execução parada, com a causa nova, sem gastar recuperação ([ADR 0054](adr/0054-retomada-adotada-antes-dos-gates.md)). Se uma conferência de retomada falhar após a preservação, a ref continua disponível para consulta. Os commits de uma sessão não aceita servem de ponto de partida se cada um respeita o escopo do papel e tem o ID da tarefa no título. Fora da [entrega já em commit](#entrega-já-em-commit), a entrega exige um handoff novo, e a interrupção não consome recuperação. Um parecer aprovado cuja verificação final não terminou é refeito. No consumidor, gates e regras locais continuam os do commit inicial do ciclo, inclusive nas tarefas seguintes da fila.

O Runner compara o estado com refs que ele grava: `refs/flexus/cycle-base`, `refs/flexus/task-base/Txxx`, `refs/flexus/accepted/Txxx/N-papel` e `refs/flexus/completed/Txxx`, e, numa execução em worktree, `integration/Txxx/N-papel` para cada atualização com a origem. Mantenha-as enquanto houver execução a retomar. Só o runtime que gravou o estado o retoma. [Decisão e limites](adr/0014-retomada-por-etapa.md).

**Etapa sem confirmação.** Uma etapa só conta como aceita com a ref do aceite no commit registrado, e o estado precisa trazer todas as refs da tarefa. Se o Runner caiu entre gravar a ref e o estado, a retomada completa o registro e abre o papel seguinte, sem repetir a sessão aceita. As recusas `o Runner não confirma o aceite` e `o Runner confirmou um aceite que o estado não traz` indicam estado ou ref alterados fora do Runner. Confira os commits antes de continuar.

**Estado recusado.** Se `current.json` estiver corrompido, for um link ou tiver outra versão, o ciclo para antes da primeira sessão e informa o caminho. Confira o arquivo, mova-o para fora de `flexus-state` e execute de novo. A numeração continua a partir dos arquivados. Se a mensagem citar um arquivado com outro conteúdo, compare os dois e mova o que não deve valer.

**Falha de gravação.** O ciclo para e preserva os commits. Corrija a causa, como disco cheio ou permissão, antes de executar.

## Experimento de contexto

O comando `experiment` executa uma tarefa já aceita do protocolo do [ADR 0020](adr/0020-protocolo-do-experimento-de-contexto.md), com as tarefas do [ADR 0026](adr/0026-tarefas-do-experimento-de-contexto.md), a partir do commit inicial dela, na condição A (sem o Context Builder) ou B (com ele), sem tocar backlog, handoffs, árvore, branches nem refs do projeto.

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py experiment --task T030 --condition A
python ~/.flexus/runtime/scripts/flexus-worktree.py experiment --task T030 --condition A --authorize-cost
```

| Opção | Efeito |
| --- | --- |
| `--task TNNN` | Tarefa do protocolo. Precisa estar `DONE` sem aceite pendente no backlog e `TODO` no commit inicial. |
| `--condition A\|B` | A roda o ciclo com `--no-context-builder`, e B, com `--context-builder`, então o padrão e o `flexus.yaml` não mudam a condição. Nada mais muda, e `--previous-attempts` nunca é usado. |
| `--authorize-cost` | Autoriza as sessões do modelo. Sem ela, o comando só mostra o plano. |
| `--accept-difference` | Aceita configuração diferente da primeira execução registrada e grava a diferença. |
| `--harness NOME` | Harness de origem, como em `run`. Faz parte da configuração comparada. |

**Protocolo.** `experiments/contexto.json`, versão 0.1.0, traz as tarefas com o commit inicial de cada uma, a ordem por tarefa (A, B, B, A), o intervalo em horas e se há revisão adicional. Cada commit é resolvido no carregamento, e um commit inexistente ou ambíguo recusa o comando.

**Plano.** Sem `--authorize-cost`, o comando mostra, para cada tarefa, o commit inicial, as execuções registradas com suas condições, a próxima posição da ordem e a estimativa de custo, além da estimativa das revisões adicionais e do total. A posição conta todas as execuções registradas, inclusive as recusadas pelos gates do commit inicial ou canceladas; quem conduz o experimento repete a posição dessas, como pede o ADR 0020, escolhendo `--condition`. A estimativa soma o `estimated_cost_usd` das sessões de linha de base da tarefa no [relatório](#relatório-da-linha-de-base), sem as de finalidade `experiment`, vezes o número de execuções da ordem, mais a média de uma sessão do reviewer vezes o total de execuções. Uma tarefa sem sessão registrada aparece como indisponível, e o total também. O plano não usa o lock, não abre sessão e não grava. A ordem é mostrada, não imposta.

**Execução.** Com `--authorize-cost`, o comando toma o lock do Flexus e abre o processo filho, como `run`. Antes de qualquer sessão, confere a tarefa, o intervalo e a configuração. A execução, os valores efetivos do registro e a revisão adicional usam os agentes do perfil da tarefa, lido do backlog do commit inicial, com a configuração do desenvolvimento. Tarefas de perfis com agentes diferentes diferem da referência e exigem `--accept-difference`. Depois cria um repositório Git novo em `{desenvolvimento}-experiment/{id aleatório}`, com só a história até o commit inicial numa branch `experiment`, sem remotos, sem outras refs e sem `refs/flexus/*`. O caminho não revela a condição. Autor e assinatura vêm da configuração Git do desenvolvimento. Um `git worktree` não serviria, porque compartilha refs e a branch principal, que contém a solução da tarefa. O ciclo roda nesse repositório com finalidade `experiment`, os gates obrigatórios do runtime passam no commit inicial antes da primeira sessão, e os agentes vêm do `flexus.yaml` do desenvolvimento. O estado do ciclo fica no repositório descartável, e a telemetria, em `.git/flexus-runs` do projeto. Ao final, inclusive em erro ou interrupção, o repositório é removido.

**Configuração comparada.** Runtime, harness, o harness, o modelo e esforço de cada papel, gates obrigatórios da etapa task e commit inicial são gravados como valores efetivos e comparados com os da primeira execução registrada, com o commit inicial do protocolo da tarefa. Uma divergência recusa a execução com o campo, sem sessão e sem registro. Com `--accept-difference`, a execução roda e o registro guarda em `differences` o campo, o valor esperado e o efetivo.

**Intervalo.** Uma nova execução da mesma tarefa só começa depois do intervalo do protocolo, contado do fim da anterior, ou do início dela se não houver fim. Antes disso, a recusa traz o horário liberado, sem sessão e sem registro. Outras tarefas não são afetadas.

**Registro.** `.git/flexus-experiment/executions.jsonl`, privado (diretório 0700, arquivo 0600, sem seguir link), ganha uma linha por execução: tarefa, commit inicial, condição, repetição (1 mais as execuções da mesma tarefa e condição), início e fim, nome do ciclo de telemetria, commit final, `state`, `cause` e `reason` do estado do ciclo, código de saída, estado da tarefa no backlog descartável, valores efetivos, diferenças aceitas e revisão adicional. Não entram textos de agentes nem segredos. O relatório junta as sessões pelo nome do ciclo.

**Revisão adicional.** Quando o protocolo a prevê e a tarefa termina `DONE`, uma sessão extra do reviewer avalia o commit final com o Context Builder desligado, sem a condição e sem pacote, e grava `docs/handoffs/{tarefa}/revisao-adicional.json`. Antes dela, o comando lê o estado do ciclo para o registro e remove `.git/flexus-*` do repositório descartável, porque esse estado guarda a condição. A sessão grava o parecer no repositório descartável. O registro guarda `approved`, a contagem de achados `high`, `medium` e `low` (`note` não conta) e as métricas da sessão. Um handoff ausente ou inválido conta como não aprovado, com a causa. Sem `DONE`, `review` fica nulo. Essa sessão não entra em `.git/flexus-runs`, para não somar ao custo da tarefa.

### Entrega já em commit

Quando o ciclo para depois do commit do papel, a retomada lê o handoff que a última sessão deixou. Se ele for válido, o RED ou os gates rodam, e a etapa seguinte abre sem sessão nova do papel. Vale para planner, tester e developer, em `run --resume` e no `tick`.

Abre uma sessão do papel, sem gastar recuperação, quando o handoff falta, é inválido ou é reprovado pelo RED ou pelos gates. O prompt diz por quê. Também abre quando havia trabalho parcial fora de commit ou quando o papel é uma revisão, que nenhum gate confere. Uma mudança fora do papel para o ciclo. `run --resume --dry-run` mostra a linha `Entrega em commit válida` quando o handoff passa nas conferências que não executam nada.

### Decisão do experimento

```sh
.venv/bin/python -m runner.experiment_report --project-dir . [--json] [--transcripts DIR]
```

O coletor só lê: o registro de `.git/flexus-experiment`, a lista de execuções não aceitas em `decisions.json` (tarefa, início e motivo), o protocolo, as sessões e eventos de cada ciclo em `.git/flexus-runs`, o backlog e as datas dos últimos commits dos ADRs 0020 e 0026 e de `experiments/contexto.json`. Cada execução soma só as sessões do seu ciclo, pelo mesmo cálculo do [relatório](#relatório-da-linha-de-base). As duas primeiras execuções válidas de cada tarefa e condição, pela ordem de início, ocupam as posições; `waiting_quota`, `interrupted` e cancelamentos por `infrastructure` ou `configuration` saem da amostra e aparecem em `exclusions` com a execução que ocupou a posição. Aceita é `finished` com a tarefa `DONE`. A saída traz `decision` (`aprovada`, `reprovada` com os motivos, `insuficiente` com as execuções faltantes por tarefa e condição, ou `recusada` quando o protocolo mudou depois da primeira B), o critério do ADR 0020 em `criterion`, as posições, as diferenças registradas e `reference`, a linha de base só descritiva. Com `--transcripts`, o coletor procura `{session_id}.jsonl` das sessões B no diretório indicado e lê do primeiro prompt só as linhas do manifesto, para contar por sha256 os itens incluídos repetidos entre tarefas; regras obrigatórias e itens `referência` não contam. Sem a opção, a repetição fica indisponível e o reuso não é proposto. Markdown é a saída padrão, e `--json` imprime o documento inteiro.

**Cancelar.** Interrompa o comando com Ctrl+C ou SIGTERM. O controlador repassa o sinal, o ciclo para, o repositório descartável é removido e o registro guarda o estado `interrupted`. Uma execução interrompida não se retoma: o ADR manda repeti-la, respeitando o intervalo. `pause` e `cancel` atuam sobre o estado do projeto, não sobre o do repositório descartável.

## Grupos do gate runner

A suíte `tests/runner` roda em quatro gates que executam ao mesmo tempo, `runner-resume`, `runner-roles`, `runner-recovery` e `runner-cycle`, cada um com `python tests/run_group.py <grupo>`. `python -m unittest discover -s tests/runner -v` continua rodando tudo.

- **Arquivos.** Os grupos são listas de nomes em [tests/run_group.py](../tests/run_group.py), lidas do checkout testado, e não do catálogo da versão ativa. Todo grupo confere a divisão antes de rodar e reprova, com o nome do arquivo, quando um `test*.py` está fora, repetido ou listado sem existir. Um arquivo novo entra no grupo mais curto.
- **Ordem.** O executor inicia os comandos na ordem do [catálogo](../quality-gates/dogfood.json), até `parallel` ou o número de CPUs. Os gates mais longos vêm primeiro, para não esperarem vaga.
- **Vigência.** O catálogo novo só vale depois da promoção. Até lá, o ciclo roda o gate `runner` inteiro. A rodada da própria promoção roda o `runner` e os grupos. Depois dela, um commit sem `tests/run_group.py`, como o de uma branch de execução antiga, reprova nos quatro grupos até ser atualizado.

## Roteiro de ciclos

Um roteiro autoriza de uma vez uma sequência de ciclos, promoções e esperas por uma pessoa. O Runner executa um passo depois do outro, sem agente nem painel aberto. [Decisão](adr/0056-roteiro-de-ciclos.md).

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py runbook set --harness claude-code cycle:T001,T002 promote wait cycle:T003
python ~/.flexus/runtime/scripts/flexus-worktree.py runbook show
python ~/.flexus/runtime/scripts/flexus-worktree.py runbook authorize
```

Num consumidor, acrescente `--project-dir`. Cada ciclo abre sessões comuns, com o custo delas.

| Comando | Efeito |
| --- | --- |
| `runbook set --harness NOME PASSO...` | Grava o rascunho: `cycle:T001,T002`, `promote` ou `wait`. Grava mesmo com problemas. |
| `runbook show` | Mostra o rascunho, os problemas por passo e o roteiro autorizado. Não grava. |
| `runbook authorize` | Registra a lista do rascunho e a executa em primeiro plano, como `run`. Com um executor ativo, só registra. |
| `runbook stop` | Para depois do passo atual. Entre passos, para na hora. |
| `runbook resume` | Retoma do passo que parou e conclui uma espera por uma pessoa. |
| `runbook close` | Encerra o roteiro. Não cancela o ciclo ativo, que segue até o fim; para isso, use `cancel`. |

**Autorização.** São recusados, com o número do passo e o motivo: ciclo sem tarefa, tarefa repetida, concluída ou desconhecida, dependência que não vem antes ou com aceite pendente, promoção sem um ciclo desde o início ou a promoção anterior e promoção em consumidor. Alterar o rascunho não muda o que é executado até nova autorização, que mantém os passos já iniciados. Outra lista exige `close`. Há no máximo um roteiro aberto por projeto.

**Passos.** Um ciclo termina quando as tarefas estão `DONE` e aprovadas pelo Runner. A promoção exige as tarefas dos ciclos anteriores aprovadas, o `HEAD` no commit em que o último ciclo terminou e a árvore limpa, e roda os gates de release de [`promote`](#promover-e-reativar). O passo seguinte roda num processo da versão nova.

**`run` e `tick`.** Com um passo em execução, inclusive em espera de cota, `run`, `run --worktree` e `run --parallel` são recusados. `--dry-run` e `run --resume` seguem as regras de sempre. O `tick` abre o executor de um roteiro aberto sem processo. Se o processo morrer entre dois passos, o `tick` continua sem repetir um passo concluído. Espera de cota ou de provedor encerra o executor com `3`, e o `tick` a retoma dentro de `auto_resume`. Projeto ocupado por outro comando deixa o passo para o próximo `tick`.

**Paradas.** O ciclo que falha, é recusado, pausado, cancelado ou interrompido, uma tarefa `BLOCKED` ou sem aprovação, o limite de retomadas, uma espera sem retomada autorizada, o uso excedente pago e uma promoção recusada param o roteiro no passo e preservam o que foi entregue. `resume` continua um ciclo parado, pausado ou interrompido por `run --resume`, sem repetir etapas aceitas, e abre um ciclo novo com as tarefas não aprovadas depois de um cancelamento. Com o roteiro parado, um `run --resume` manual é aceito, e `resume` reconhece o que terminou. O executor não repete `--allow-overage`, `--logs`, `--now`, `--confirm-partial` nem `--accept-config`: quando uma retomada exigir uma dessas opções, rode `run --resume` com ela.

| Código | Resultado |
| --- | --- |
| `0` | Concluído, parado a pedido, ou sem nada a fazer agora. |
| `1` | Parado por falha ou recusa. |
| `2` | Esperando uma pessoa num passo `wait`. |
| `3` | Em espera de cota ou de provedor. |
| `130` | Interrompido. |

**Avisos.** O fim sai como `end`, uma parada como `stop` e a espera como `human`, com `reason` `runbook`, além dos avisos do próprio ciclo. `stop` e `close` sem passo em execução não avisam.

## Gates de tests/worktrees

Cada arquivo `test_runtime_*.py` de `tests/worktrees` roda em um gate `worktrees-*`. A exceção é `test_runtime_tick.py`, o mais demorado, que roda em dois, escolhidos pela classe com `-k`:

- `worktrees-tick` roda `TickTests`: as janelas de cota e a retomada automática de um projeto.
- `worktrees-projects` roda `ProjectsTests` e `ScheduleTests`: um `tick` sobre vários projetos e os agendamentos que o chamam.

O gate `config` reprova, com o nome do teste, quando uma classe ou um arquivo novo de `tests/worktrees` fica fora dos gates ou roda em mais de um, em [test_worktree_gates.py](../tests/config/test_worktree_gates.py). O catálogo novo só vale depois da promoção. Até lá, o ciclo roda o arquivo inteiro em `worktrees-tick`.

## Promover e reativar

Ao revisar um candidato, conclua e faça commit no desenvolvimento. Use `status` para obter os commits validados.

```sh
python ~/.flexus/runtime/scripts/flexus-worktree.py promote HEAD
python ~/.flexus/runtime/scripts/flexus-worktree.py rollback COMMIT_VALIDADO
```

Um [roteiro](#roteiro-de-ciclos) pode incluir a promoção, com a mesma troca.

Substitua `COMMIT_VALIDADO` por um hash listado em `status` ou por uma tag que aponte para ele. A troca testa o candidato na etapa release, com os [gates](GATES.md) ativos e com as definições novas ou alteradas. A conferência do candidato deriva os arquivos do runtime da declaração `PACKAGES` e `DATA` em `runner/install/runtime_files.py`, a partir dos arquivos rastreados no commit, e recusa pacote ou subpasta com código sem `__init__.py`, diretório de dados sem arquivo, arquivo declarado ausente ou entrada que não seja arquivo regular, nomeando o caminho. Um módulo novo num pacote declarado ou um arquivo novo num diretório de dados declarado só precisa de commit. Um pacote ou diretório de dados novo entra na declaração. `panel` está nela, então o candidato precisa ter o painel. A promoção e o `init` também recusam o candidato com um import de primeira parte sem arquivo entre os do runtime, inclusive o de um módulo que falta numa subpasta, com o módulo e o arquivo que o importa. `tests/runner/test_runtime_files.py` faz a mesma conferência no repositório. Rollback troca apenas a versão ativa. A promoção roda todos os gates, sem reaproveitar, e grava os resultados, inclusive os reprovados, em `.git/flexus-promotions/{data}.events.ndjson`, separados dos ciclos, para que o [início do ciclo seguinte](GATES.md#conferência-inicial) não repita o que acabou de passar. O relatório e o painel não leem esse diretório. A promoção que instala a primeira versão com esse registro roda o código anterior e não grava, então o primeiro ciclo depois dela roda tudo. Os dois concorrem pelo lock do Flexus e falham imediatamente se houver outra promoção ou um ciclo do próprio Flexus. Não esperam nem interrompem ciclos de consumidores, que usam o worktree da versão deles. Em dogfooding, reserve o worktree de execução para a CLI e faça edições e commits no desenvolvimento. A CLI detecta alterações manuais no runtime e interrompe. O lock coordena processos da CLI sob o mesmo usuário.

Cada tarefa passa pelas sessões descritas na [entrega por papéis](WORKFLOW.md#entrega-por-papéis). O ciclo aplica os gates fixados na etapa task após cada sessão do developer e no commit final. Um gate obrigatório reprovado sem recuperação disponível, ou bloqueado, interrompe o ciclo e preserva os commits e o estado. Corrija a falha no desenvolvimento antes do próximo ciclo. O gate fixado será reavaliado antes que outra sessão comece.

`release COMMIT --output PASTA` empacota um commit promovido e cria a tag local da versão, sem publicar. A numeração e a publicação estão na [instalação](INSTALLATION.md#numerar-e-publicar-uma-versão).
