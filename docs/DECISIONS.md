# Decisões técnicas

| ADR | Estado | Decisão |
| --- | --- | --- |
| [0001](adr/0001-baseline-local.md) | Aceito | Extração idêntica em Git independente, paridade e piloto opt-in antes de evoluir. |
| [0002](adr/0002-governanca-do-runner.md) | Aceito para as fases B–F | Runner controla transições, adaptadores normalizam sessões e gates usam evidência independente. |
| [0003](adr/0003-contrato-de-configuracao.md) | Aceito | Configuração estrita e versionada, inspeção independente da execução e detecção com evidência local. |
| [0004](adr/0004-runtime-dogfooding.md) | Aceito | Runtime de dogfooding em worktree de commit validado, com promoção serializada pelo Git. |
| [0005](adr/0005-adaptadores-de-harness.md) | Aceito | Ciclo independente de harness, adaptadores Codex e Claude Code e script da fase A congelado. |
| [0006](adr/0006-aceite-e-dependencias.md) | Aceito | Aceite manual em eixo próprio, dependências técnicas ou de aceite e migração por linha. |
| [0007](adr/0007-catalogo-e-executor-de-gates.md) | Aceito | Executor único de gates, base aprovada que a entrega não enfraquece e deduplicação de execuções idênticas. |
| [0008](adr/0008-papeis-tdd-e-revisao.md) | Aceito | Uma sessão por papel com handoff no Git, RED por gate fixado e conclusão pela revisão. |
| [0009](adr/0009-recuperacao-e-observabilidade.md) | Aceito | Recuperação autorizada por tarefa, parada por falha repetida ou permissão recusada e saída bruta somente a pedido. |
| [0010](adr/0010-execucao-em-consumidor.md) | Aceito | Ciclo por papéis em um consumidor com o mesmo runtime e lock, versão fixada em `flexus.yaml`, gates da base do ciclo e regras locais separadas. |
| [0011](adr/0011-estado-da-execucao.md) | Aceito | Estado da execução no diretório Git comum, gravado por troca atômica, sem texto de sessões e sem valor de prova. |
| [0012](adr/0012-causa-das-interrupcoes.md) | Aceito | Lista fechada de causas, classificação no adaptador e uso excedente pago só com autorização. |
| [0013](adr/0013-declaracao-de-testes-alterados.md) | Aceito | Testes alterados calculados pelo Git em cada etapa aceita, justificados pelo autor e avaliados pela revisão. |
| [0014](adr/0014-retomada-por-etapa.md) | Aceito | Retomada pelo mesmo fluxo, com conferência de commits, handoffs e evidências, sem autorizar custo ou captura pelo estado. |
| [0015](adr/0015-preservacao-da-tentativa.md) | Proposto | A tentativa preserva o trabalho parcial em ref Git e o harness mantém o lock enquanto estiver vivo. |
| [0016](adr/0016-espera-de-cota-e-provedor.md) | Proposto | Cota e provedor encerram o ciclo em espera com código 3, e a retomada respeita o horário sem trocar de modelo. |
| [0017](adr/0017-pausa-cancelamento-e-consulta.md) | Proposto | Pausa e cancelamento por pedido em arquivo próprio, aplicado por quem tem o lock, e consulta sem lock nem gravação. |
| [0018](adr/0018-retomada-agendada.md) | Proposto | `tick` continua só esperas vencidas, dentro do limite de `run --auto-resume` ou de `auto_resume` (padrão 5), com as conferências da retomada, no Flexus e nos projetos registrados. |
| [0019](adr/0019-versao-do-handoff.md) | Proposto | Handoff 0.2.0 ao lado do 0.1.0, escolhido pelo campo `version`, com achados classificados e gravidade `note` que não impede aprovação. |
| [0020](adr/0020-protocolo-do-experimento-de-contexto.md) | Aceito | O experimento compara A e B em cinco tarefas aceitas, A, B, B, A, com redução mínima de 15 % do custo por tarefa aceita acima da variação e qualidade mínima. |
| [0021](adr/0021-conhecimento-reutilizavel-no-handoff.md) | Proposto | Handoff 0.3.0 com arquivos, símbolos, decisões, cobertura e desvios em campos limitados; arquivos fora do plano sem desvio vão ao reviewer como fato. |
| [0022](adr/0022-pacote-de-contexto-por-papel.md) | Proposto | Pacote de contexto por papel lido do commit, com manifesto e limite de 40.000 bytes só para os itens do papel; regras inteiras fora do limite; ligado por `run --context-builder` e gravado no estado. |
| [0023](adr/0023-validade-e-isolamento-do-contexto.md) | Proposto | Identidade do item com projeto, commit, sha256, runtime e versão do pacote, invalidação por dependência, marca de mudança desde o plano e tentativas abandonadas fora do pacote, salvo `--previous-attempts`, que marca a tarefa como não comparável. |
| [0024](adr/0024-troca-autorizada-de-configuracao.md) | Proposto | `run --resume --accept-config` aceita commits posteriores à parada que mudam só `agents` de `flexus.yaml`, sem escopo da tarefa no título; o estado guarda cada configuração em `task.configurations`, conferida de novo no Git a cada retomada; `tick` nunca aceita. |
| [0025](adr/0025-retomada-nativa-da-sessao.md) | Proposto | Retomada nativa recusada nos dois harnesses: Claude Code não comprova esforço e regras na sessão retomada e só economiza abaixo de 1 h; Codex não aceita aprovação nem sandbox em `exec resume`. Sessão nova continua o único caminho. |
| [0026](adr/0026-tarefas-do-experimento-de-contexto.md) | Aceito | O experimento troca as tarefas do ADR 0020 por T053, T017, T046, T044 e T045, executadas após a promoção após T052, porque o gate `progress` recusa os commits iniciais antigos; o resto do protocolo não muda e a autorização vai até 188 USD. |
| [0027](adr/0027-decisao-do-experimento-de-contexto.md) | Aceito | O experimento aprova o pacote de contexto (redução de 21,9 % contra variação de 13,2 %, sem limite de qualidade violado) e não propõe reuso entre tarefas (0 % de bytes repetidos entre tarefas relacionadas); ligar o padrão fica para uma tarefa nova com promoção. |
| [0028](adr/0028-perfis-declarativos.md) | Proposto | Perfis `lightweight`, `standard` e `critical` como dados de `workflows`, ajustáveis campo a campo pelo projeto, com piso fixo no código, limites do perfil limitando `--recoveries` e perfil registrado em `task.workflow` para a retomada. |
| [0029](adr/0029-segunda-revisao-critical.md) | Proposto | `critical` exige a segunda revisão `second_reviewer`, com agente diferente e sem o primeiro parecer, a conclusão pelas duas aprovações, uma correção para os achados das duas e os gates de `feature` antes das revisões; altera a conclusão da decisão 0008. |
| [0030](adr/0030-escalonamento-autorizado.md) | Proposto | `workflows.<perfil>.escalation.<papel>` troca o agente das sessões já previstas por um alias ou esforço maiores depois de N falhas `delivery` ou N correções, no mesmo harness, com estado e evento `escalation` 0.9.0. |
| [0031](adr/0031-versao-explicita-do-modelo.md) | Proposto | `agents.<papel>.model` aceita alias ou versão exata. O adaptador recusa antes da primeira sessão o que a CLI trocaria em silêncio, e aceita versão fora do catálogo. |
| [0032](adr/0032-painel-local.md) | Proposto | Painel local em `panel/`, parte do runtime, um por máquina, alimentado por `runner.report`, pelos eventos e pelo estado registrado, restrito a `127.0.0.1`. Ações e assistente desligados por padrão. |
| [0033](adr/0033-agentes-por-perfil.md) | Proposto | `workflows.<perfil>.agents.<papel>` escolhe provider, modelo e esforço por perfil, campo a campo sobre `agents` e os defaults; os perfis das tarefas que o ciclo pode executar são conferidos antes da primeira sessão, e a retomada compara com os agentes do perfil registrado. |
| [0034](adr/0034-achados-em-backlog.md) | Proposto | Só achado `high` devolve a tarefa ao developer; `medium` e `low` vão para `docs/FINDINGS.md` na aprovação, onde uma pessoa decide. Handoff 0.4.0, evento `review` 0.10.0 e corte da regra no relatório e na calibração. |
| [0035](adr/0035-runtime-por-versao.md) | Proposto | Cada projeto executa na versão validada que declarou, num worktree por versão e com lock próprio; substitui em parte as decisões 0004 e 0010. |
| [0036](adr/0036-limites-da-maquina.md) | Proposto | Limites da máquina para execuções e rodadas de gates e `tick` geral que não espera o ciclo de um projeto para abrir outro. |
| [0037](adr/0037-notificacoes-locais.md) | Proposto | Avisos por comando local definido só em `~/.config/flexus/notifications.json`, lido no início do ciclo, com campos estruturados e limite de tempo. |
| [0038](adr/0038-varias-execucoes-por-projeto.md) | Proposto | Cada tarefa simultânea tem estado, refs, worktree e branch próprios, identificados por `<tarefa>-<tentativa>`; o worktree só sai quando nada se perde. |
| [0039](adr/0039-integracao-em-serie.md) | Proposto | A tarefa aprovada em worktree entra sozinha na branch de origem, uma por vez, em fast-forward e com os gates sobre o resultado; conflito ou gate reprovado volta ao developer. |
| [0040](adr/0040-projetos-sem-interferencia.md) | Proposto | A cota esgotada para só a execução que recebeu a recusa, e não há máximo de execuções sem configuração. |
| [0041](adr/0041-modelo-fora-do-plano.md) | Proposto | Modelo sem crédito ou acesso para a tarefa com causa própria, e as revisões não dependem do Fable. |
| [0042](adr/0042-pasta-de-dados-do-usuario.md) | Proposto | Versões do runtime, worktrees de tarefas e estado compartilhado ficam em `~/.flexus`, com migração repetível e links no lugar antigo; substitui em parte as decisões 0004, 0035 e 0038. |
| [0043](adr/0043-comando-flexus-e-versao-minima.md) | Proposto | Um comando `flexus` por máquina, instalado de um pacote com o commit inteiro, e projetos que declaram versão mínima ou fixa; substitui em parte a decisão 0035. |
