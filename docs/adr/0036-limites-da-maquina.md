# ADR 0036 · Limites da máquina

**Estado:** proposto em T078, pendente de revisão. O [ADR 0040](0040-projetos-sem-interferencia.md) substitui a parte de cota e o padrão de 2 execuções.

Desde o [ADR 0035](0035-runtime-por-versao.md), projetos diferentes executam ao mesmo tempo. Rodadas de gates concorrentes ficavam instáveis, cada execução descobria sozinha que a cota tinha acabado e o `tick` geral esperava o ciclo de um projeto para abrir o seguinte.

- **Onde ficam.** Configuração, vagas e cota em `flexus-limits`, no Git comum do Flexus, com o comando `limits`. São da máquina: não ficam em `flexus.yaml` nem em variável de ambiente, que o agendador instalado não declara.
- **Vagas.** Um arquivo por vaga, com `flock`. Um mutex curto conta as ocupadas antes de tomar uma, o que mantém o limite quando ele diminui. Padrões: 2 execuções, 1 rodada de gates e excedente em espera.
- **Ordem.** Lock do projeto, vaga de execução, vaga de gates, sem segurar o lock do projeto durante a espera pela vaga de execução: a integração de uma execução em worktree tem uma vaga e precisa desse lock ([ADR 0039](0039-integracao-em-serie.md), T080). Um `flock` no próprio diretório do Git continua recusando de imediato um segundo ciclo do checkout. Quem tem a de gates não espera mais nada. O controlador toma a de execução e a passa ao worker junto com o lock, então qualquer versão conta. A de gates nunca chega ao harness nem aos gates.
- **Cota.** A conta é o harness com o diretório de configuração efetivo, identificada sem ler credencial. O registro guarda harness, projeto e fim. Ele é conferido antes de cada sessão, na decisão do `tick` e antes de a retomada agendada adotar o estado. O limite de um só modelo também para as demais execuções da conta.
- **Tick.** O `tick` geral abre os projetos sem esperar, continua vivo enquanto houver ciclo aberto e refaz a passagem a cada 5 minutos, abaixo do intervalo de 15 do agendador. Isso substitui o atendimento um por vez do [ADR 0018](0018-retomada-agendada.md).

## Alternativas e consequências

Soltar os ciclos e encerrar o `tick` não serve: o launchd encerra o grupo do trabalho que termina, e um sinal no `tick` precisa alcançar os ciclos. Um processo central que distribuísse as vagas seria mais um estado a recuperar depois de uma queda, e o `flock` já libera sozinho.

Não há ordem de chegada entre quem espera. Um `tick` sem nada vencido ocupa uma vaga por cerca de um segundo, e um `run` com `excess refuse` nesse instante é recusado. Um consumidor fixado numa versão anterior conta no máximo de execuções, mas não espera vez de gates nem cota: é preciso atualizar o campo `runtime` dele. A [operação](../DOGFOODING.md#limites-da-máquina) e as [evidências](../evidence/T078.md) registram os limites.

**Atualização de T087.** O local dos limites mudou para a [pasta de dados do usuário](0042-pasta-de-dados-do-usuario.md).
