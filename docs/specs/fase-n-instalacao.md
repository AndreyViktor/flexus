# Fase N · isolamento, instalação única e portabilidade

**Resultado esperado.** Um projeto nunca para outro, cada máquina tem uma só instalação do Flexus fora da pasta de projetos, há um só painel aberto e quem usa Windows participa pelo WSL2. Pedido de uma pessoa em 2026-12-25.

## Ponto de partida

- Em 2026-12-25, a segunda revisão de um projeto pediu o Fable, que o plano da conta não inclui. O Runner registrou a conta inteira como esgotada até 2027-01-01 e parou o ciclo de outro projeto, que usava outro modelo.
- O padrão de 2 execuções simultâneas, criado em T078, impedia um terceiro projeto de rodar. Uma pessoa pediu para retirá-lo.
- Cada promoção cria uma pasta `flexus-runtime-<commit>` ao lado do repositório, e T079 cria ali também os worktrees das tarefas. Os projetos chamam o Flexus por caminho relativo a essas pastas.
- O painel não sabe se já existe outro aberto, continua com o código antigo depois de uma promoção e só mostra os projetos passados ao abrir.
- O código usa `fcntl`, grupos de processos, `pass_fds`, `/bin/sh` e launchd ou cron. O sandbox do Claude Code roda em macOS, Linux e WSL2, e [não no Windows nativo](https://code.claude.com/docs/en/sandboxing).

## Contratos da fase

**Sem interferência.** Cota, crédito, falha, pausa ou versão de um projeto não mudam a execução de outro. A única espera comum é a vez de rodar gates, porque a CPU é da máquina.

**Uma instalação, várias versões.** A pessoa vê um comando, `flexus`. As versões que ele guarda são detalhe interno. Um ciclo termina na versão em que começou.

**Compatibilidade.** Uma versão nova lê estado, eventos e configuração da anterior. Uma versão antiga recusa, com o comando de atualização, o projeto que exige uma mais nova.

**Nada na pasta de projetos.** O Flexus só escreve ao lado de um projeto se uma pessoa pedir.

## Conclusão da fase

1. Três projetos executam ao mesmo tempo, e a falta de cota ou de crédito em um não para os outros.
2. A pasta de projetos tem só `flexus` e os próprios projetos, e uma promoção não cria outra pasta nela.
3. Outra pessoa instala o Flexus e roda um ciclo, em macOS e em WSL2, seguindo só o guia.
4. Abrir o painel várias vezes deixa um só processo.

Trocar o comando em cada projeto existente e apagar as versões antigas são passos de uma pessoa, depois da promoção de T088.

## T085

**Projetos sem interferência.** Substitui dois aceites de [T078](fase-m-simultaneidade.md#t078): o máximo padrão de 2 execuções e a espera das outras execuções da conta quando uma encontra a cota esgotada.

| Aceite | Verificação |
| --- | --- |
| Uma cota esgotada para só a execução que recebeu a recusa. As outras seguem e só esperam se receberem a própria recusa. | Dois projetos na mesma conta, com a recusa em um. |
| Sem configuração, não há máximo de execuções simultâneas. Uma pessoa ainda pode definir um. | Três projetos ao mesmo tempo, sem e com máximo. |
| As rodadas de gates continuam uma por vez por padrão. | Suíte de T078 sobre gates. |
| Um registro de cota gravado por uma versão anterior não para nenhuma execução. | Registro no formato atual, com fim no futuro. |
| Cada execução em espera de cota retoma sozinha, sem depender de outra. | `tick` com duas esperas de horários diferentes. |

- **Documentação.** ADR que substitui parte do 0036, configuração e dogfooding.
- **Fora do escopo.** Prever a cota restante e escolher as tarefas do mesmo projeto que rodam juntas (T081).

## T086

**Modelo fora do plano.** Falta de crédito para um modelo não é cota esgotada, e os defaults não dependem do Fable.

| Aceite | Verificação |
| --- | --- |
| A recusa por falta de crédito ou de acesso ao modelo tem causa própria. A tarefa para, pede a troca do modelo e não agenda retomada nem gasta tentativa. | Resposta real de 2026-12-25, sem dados da conta, como fixture. |
| Depois da troca em `flexus.yaml`, `--resume --accept-config` continua o papel pendente. | Ciclo simulado. |
| No Claude Code, `frontier` resolve para `claude-opus-5-6`. | Resolução dos aliases. |
| Sem agente próprio, o `critical` no Claude Code usa `claude-opus-5-5` com esforço `high` na primeira revisão e `claude-opus-5-6` com esforço `max` na segunda. As duas continuam com modelos diferentes. | Configuração mínima resolvida e recusa de modelos iguais. |
| Um projeto que declara a versão exata do Fable continua aceito. | Configuração com versão exata. |

- **Documentação.** Configuração, ADR e aliases do painel.
- **Fora do escopo.** Trocar de modelo sozinho e mudar os aliases do Codex.

## T087

**Pasta de dados do Flexus.** Versões, estado compartilhado e worktrees saem da pasta de projetos.

| Aceite | Verificação |
| --- | --- |
| Versões do runtime, limites, registro de projetos e worktrees de tarefas ficam em uma pasta por usuário, `~/.flexus` por padrão, com permissão só do dono. | Promoção e `run --worktree` sem pasta nova ao lado do projeto. |
| Um comando migra a instalação atual, mostra antes o que vai mover e pode ser repetido depois de uma interrupção. | Migração a partir do formato atual, interrompida em cada ponto. |
| A migração recusa começar com ciclo ativo e preserva execuções pausadas, que retomam depois. | Um caso ativo e um pausado. |
| O caminho antigo do runtime funciona até a pessoa trocar o comando dos projetos, e o agendador instalado não para. | Consumidor e agendador no caminho antigo depois da migração. |
| Uma versão sem registro de uso aparece como `uso desconhecido`, e a remoção exige confirmação. Hoje aparece como `sem uso`. | Versão anterior a T083. |

- **Restrições.** Nada é apagado sem comando de uma pessoa.
- **Documentação.** ADR que substitui a localização definida nos ADRs 0004, 0035 e 0038, e dogfooding.
- **Fora do escopo.** Comando `flexus` e número de versão.

## T088

**Comando `flexus` e versão mínima.** Uma instalação por máquina, usada por todos os projetos.

| Aceite | Verificação |
| --- | --- |
| Uma pessoa instala por um comando documentado, sem clonar o repositório ao lado do projeto. `flexus --version` informa a versão numerada. | Instalação em ambiente limpo a partir do pacote local. |
| `flexus run`, `status`, `pause`, `cancel` e os demais comandos funcionam de dentro de qualquer projeto. | Cada comando em um projeto de teste. |
| O projeto declara a versão mínima, por exemplo `flexus: ">=0.12"`, ou fixa uma. Sem versão fixa, roda a mais nova instalada. | Mínima atendida, mínima não atendida e fixa. |
| Uma instalação antiga recusa o projeto antes de abrir sessão e mostra o comando de atualização. | Projeto que exige versão futura. |
| Atualizar não interrompe um ciclo, e a retomada usa a versão em que ele começou. | Atualização durante um ciclo e com execução pausada. |
| Uma versão só é publicada depois dos gates da promoção. O campo `runtime` com commit continua aceito, com aviso. | Recusa sem gates e projeto no formato atual. |

- **Decisão em aberto.** Forma de instalar. Recomendação: pacote Python instalado com `uv tool install` a partir de uma tag do GitHub. Executável dentro de cada projeto foi descartado: exige um arquivo por sistema e atualização projeto a projeto.
- **Restrições.** Publicar tag ou pacote é push e depende de autorização. A tarefa entrega e testa o pacote local.
- **Documentação.** ADR, guia de instalação, guia de migração de um projeto e regra de numeração das versões.
- **Fora do escopo.** Atualização automática.

## T089

**Painel único.** Um só painel por máquina, sempre na versão atual.

| Aceite | Verificação |
| --- | --- |
| `flexus panel` abre o painel existente em vez de iniciar outro. | Duas aberturas, em sequência e ao mesmo tempo. |
| Um painel com código anterior ao da versão instalada é trocado, no mesmo endereço. | Abertura depois de uma atualização. |
| `flexus panel --stop` encerra o painel e as sessões que ele abriu. O registro de um processo que já morreu não impede abrir outro. | Encerramento durante uma conversa e depois de `SIGKILL`. |
| Só é encerrado um processo confirmado como painel do Flexus. | PID reaproveitado por outro programa. |
| Os projetos registrados na máquina aparecem sem opção, inclusive um criado com o painel aberto. Uma pessoa pode ocultar um projeto. | Projeto novo durante a leitura e projeto oculto. |

- **Restrições.** Continua só em `127.0.0.1`, com ações e assistente desligados por padrão. Um painel aberto com menos permissões não ganha outras sem uma pessoa pedir.
- **Documentação.** ADR 0032, guia do painel e dogfooding.

## T090

**Detalhes de cada etapa no custo por tarefa.** Explicar por que uma etapa custou o que custou, sem abrir sessão por sessão.

| Aceite | Verificação |
| --- | --- |
| O detalhe de cada etapa começa por modelo, esforço, custo e parte do custo da tarefa. | Tarefa com dois modelos no mesmo papel, separados. |
| Mostra a comparação com o custo mediano da mesma etapa nas entregas do mesmo workflow, só com amostra suficiente. | Com e sem o mínimo de amostra. |
| Mostra duração, número de sessões e quanto foi refeito, com o motivo: correção, recuperação, continuação ou recomeço. | Tarefa com correção e com retomada. |
| Mostra tokens de entrada e saída, parte lida do cache, chamadas ao modelo e pico de contexto. | Comparação com o relatório. |
| Nas revisões, mostra o resultado e o número de achados. | Revisão aprovada e com correção pedida. |
| A soma das etapas é igual ao custo da tarefa, e o que não foi medido aparece como tal, nunca como zero. | Sessão sem custo e sem tokens. |
| O resumo cabe no detalhe do gráfico, e o restante abre com um clique, com link para as sessões da etapa. Funciona com teclado, toque e tela estreita. | Interação nas três formas. |

- **Restrições.** Usa só o que o Runner já registra. Os cálculos ficam em `panel/costs.py`, com teste.
- **Fora do escopo.** Mudar os gráficos, que ficam para T092, e gravar dado novo.

## T091

**Flexus no Windows pelo WSL2.** Quem usa Windows roda os mesmos ciclos.

| Aceite | Verificação |
| --- | --- |
| A suíte e os gates passam em Linux. | Execução em Linux limpo. |
| Um diagnóstico diz o que falta antes do primeiro ciclo: WSL1, `bubblewrap` e `socat` ausentes, Git, CLI do harness e projeto em `/mnt/c`. | Um caso por falta. |
| O agendador funciona no WSL2, ou o Flexus avisa que a retomada automática está desligada. | Com e sem cron ou systemd. |
| Fora do WSL2, o Windows recebe uma mensagem com o caminho a seguir, e não um erro de importação. | Importação simulada sem `fcntl`. |
| O guia cobre da instalação do WSL2 ao painel aberto no navegador do Windows. | [AGUARDA_HUMANO] Uma pessoa segue o guia em um Windows real. |

- **Fora do escopo.** Windows nativo. O Flexus exige sandbox, e o Claude Code não o oferece ali. Rodar sem sandbox contraria a regra 9 das [especificações](README.md#regras-comuns). Rever se isso mudar.

## T092

**Diagramas no painel.** Workflows e tarefas como diagramas, a partir do desenho feito com o [guia do painel](../PAINEL.md).

| Aceite | Verificação |
| --- | --- |
| Workflows mostra cada fluxo como diagrama, com papéis, gates, correções e escalonamento. | Os três perfis e um projeto com agentes próprios. |
| Status mostra o diagrama da tarefa atual, com a etapa em andamento, e permite ver as anteriores e as próximas. | Tarefa concluída, em andamento, com correção e a fazer. |
| Uma tarefa futura mostra só o que está previsto, sem parecer executada. | Tarefa com e sem perfil marcado. |
| O diagrama tem alternativa em texto e funciona com teclado e em tela estreita. | Leitor de tela e duas larguras. |

- **Restrições.** Só começa com o desenho aprovado por uma pessoa.
