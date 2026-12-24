# Fase J · Perfis de workflow

**Resultado.** Uma pessoa escolhe, antes da execução, quanto processo cada tarefa exige. Papéis, modelos, verificação e recuperação seguem essa escolha, e nenhum perfil reduz as proteções. Valem as [regras comuns](README.md#regras-comuns).

## Ponto de partida

- `workflow` em `flexus.yaml` aceita só `feature-delivery`. A ordem dos papéis está no código de `runner/delivery.py`.
- `[TRIVIAL] motivo`, escrito por uma pessoa no backlog, já reduz o fluxo a developer e reviewer, com os mesmos gates. O Runner recusa a sessão que incluir o marcador.
- Modelo, provider e esforço já são configuráveis por papel, para todas as tarefas do ciclo e para os dois fluxos.
- Correções (2) e teto de recuperações (3) são constantes.
- Na terceira tentativa de T008, o developer em `coding` com esforço `medium` entregou uma parte do plano, e a revisão registrou oito achados. É um caso isolado e não prova que o modelo foi a causa. A tarefa também era grande.

## Contratos da fase

| Perfil | Uso | Fluxo inicial |
| --- | --- | --- |
| `lightweight` | Documentação, correção pequena e refatoração de baixo risco já coberta por testes. | Developer → Reviewer |
| `standard` | Funcionalidade comum e mudança de comportamento. Padrão. | Planner → Tester → Developer → Reviewer |
| `critical` | Segurança, autenticação, pagamento, migração, concorrência e arquitetura. | O mesmo de `standard`, com verificação adicional e modelos ou esforços maiores quando justificado. |

**Piso fixo.** Fica no código do runtime e não pode ser configurado: ao menos developer e reviewer em sessões separadas, gates obrigatórios, parada em recusa de permissão, declaração de testes alterados, avaliação da dispensa de RED e aceite humano.

**Escolha por pessoa.** O perfil é definido no backlog antes da execução, com motivo. Nenhuma sessão o reduz. Um papel pode recomendar um perfil maior, e uma pessoa decide.

**Modelo.** Os defaults dos perfis usam aliases, e os nomes continuam nos adaptadores. O projeto pode fixar a versão exata por papel (T069) e por etapa de cada workflow (T070), por decisão de uma pessoa em 2026-12-23.

## Decisões em aberto

| Decisão | Recomendação | Decide |
| --- | --- | --- |
| Precedência entre perfil e `agents` do projeto | Defaults do Flexus, depois `agents` do projeto, depois o perfil declarado pelo projeto. | T070 |
| Segunda revisão em `critical` | Outro modelo ou provider, sem acesso ao primeiro parecer. | T040 |
| Modelos e esforços padrão de cada perfil | Começar iguais aos atuais e mudar só com dados de T031. | T042 |

## Conclusão da fase

1. O backlog atual roda em `standard` com as mesmas sessões, e `[TRIVIAL]` continua válido.
2. Toda execução registra perfil, origem, motivo e configuração efetiva.
3. Nenhuma combinação de configuração remove um item do piso fixo.
4. O escalonamento só atua dentro do limite autorizado, e seu efeito aparece no relatório.
5. Uma pessoa decidiu os padrões de cada perfil com base no relatório (aceite de T042).

## T069

**Versão exata por papel.** Escolher o modelo e a versão, e não só o alias.

| Aceite | Verificação |
| --- | --- |
| `agents.<papel>.model` aceita um alias ou o ID completo de uma versão. Nome curto, com espaço ou com outra forma é recusado. | Schema com casos válidos e inválidos. |
| A versão chega ao comando do harness e ao registro da sessão, com `alias` nulo. | Ciclo simulado com troca na retomada. |
| São recusados antes da primeira sessão: versão de outro harness, versão que não roda no modo `auto` e esforço que a CLI trocaria em silêncio. | Um caso por recusa, com causa `configuration`. |
| O catálogo de versões e esforços vem de medição com a CLI real, repetível e sem custo. | [T069.py](../evidence/T069.py) sai com 0. |
| Toda versão utilizável do catálogo tem preço na tabela. | Teste do catálogo contra a tabela. |

- **Restrições.** Versão fora do catálogo é aceita, porque a CLI já confere o modelo no início da sessão.
- **Documentação.** [ADR 0031](../adr/0031-versao-explicita-do-modelo.md) e configuração.
- **Fora do escopo.** Agentes diferentes por workflow.

## T070

**Agentes por perfil e papel.** Escolher provider, modelo e esforço de cada papel em cada perfil. Hoje o Runner resolve os papéis uma vez por ciclo, só com `agents`, e todos os perfis usam os mesmos agentes. Os perfis (T038), a seleção por tarefa (T039), a segunda revisão (T040) e o escalonamento (T041) já existem e continuam como estão.

| Aceite | Verificação |
| --- | --- |
| `flexus.yaml` aceita `workflows.<perfil>.agents.<papel>` nos três perfis, com `provider`, `model` (alias ou versão exata) e `effort`. Cada campo que faltar vem de `agents` do projeto e, depois, dos defaults. Papel que o perfil efetivo não tem é recusado com erro em `workflows.<perfil>.agents.<papel>`. | Precedência campo a campo e recusa. |
| Cada tarefa usa os agentes do próprio perfil, inclusive num ciclo com tarefas de perfis diferentes. | Ciclo simulado com uma tarefa `standard` e uma `lightweight`, com modelos diferentes no developer. |
| Os perfis das tarefas que o ciclo pode executar, as de `--tasks` ou, sem a opção, as `TODO` do backlog, são conferidos antes da primeira sessão do ciclo, com seus agentes e escalonamento. O dry-run mostra o agente resolvido de cada papel por tarefa. Um perfil que nenhuma dessas tarefas usa não bloqueia o ciclo. | Versão inválida só em `lightweight`, com a primeira tarefa em `standard`; e Codex com os defaults, em que `critical` é recusado, aceito com uma tarefa `standard`. |
| A independência da segunda revisão e a política de escalonamento são conferidas com os agentes efetivos do perfil. | `critical` com `second_reviewer` igual ao reviewer só no perfil, e escalonamento abaixo do agente do perfil. |
| A retomada compara com os agentes do perfil da tarefa registrada. `--accept-config` aceita um commit que mude só `agents` ou só `agents` de `workflows.<perfil>`, e uma sessão que mude qualquer um dos dois é recusada. Mudança em outro campo de `workflows` continua fora de `--accept-config`. | Interrupção, troca e retomada num perfil com agentes próprios, e as recusas. |
| Sem `workflows.<perfil>.agents`, sessões, estado e mensagens continuam iguais. | Suítes existentes sem mudança de asserção. |

- **Onde muda.** Schema, `effective` em `flexus_config/workflows.py`, resolução dos agentes em `scripts/flexus-worktree.py`, `Delivery`, `check_profile` por tarefa em `runner/cycle.py`, `Execution.agents` em `runner/state.py`, hoje fixo por ciclo, e `agents_changed` e `config_commit` em `runner/resumption.py`.
- **Experimento.** `experiment` usa os agentes do perfil da tarefa na execução, na configuração registrada e na revisão adicional.
- **Restrições.** Não criar outra forma de configurar agentes. Os defaults do Flexus não ganham agentes por perfil. Estado e eventos só mudam se um critério exigir.
- **Documentação.** ADR 0033 (o 0032 está reservado para o painel), configuração e dogfooding.
- **Fora do escopo.** Modelo por tarefa fora do perfil, edição pelo painel (fase L) e escalonar um papel com versão exata para outro modelo.

## T076

**Achados que não bloqueiam vão para um backlog.** Pedido de uma pessoa em 2026-12-24, para reduzir o retrabalho de revisões rígidas demais. Hoje qualquer achado acima de `note` impede a aprovação e devolve a tarefa ao developer. Em 2026-12-24, das 23 reprovações com severidade registrada, 3 tinham algum achado `high`, 14 tinham `medium` como o mais grave e 6, só `low`.

A severidade passa a ser decidida pela consequência:

| Severidade | Quando usar | Efeito |
| --- | --- | --- |
| `high` | Crítico ou bloqueante: critério de aceite não cumprido, resultado errado no uso previsto, regressão, risco de segurança, perda ou corrupção de dados, ou evidência falsa. | Volta ao developer. |
| `medium` | Defeito real fora do uso principal, ou comportamento correto com teste ausente ou fraco. | Backlog de achados. |
| `low` | Melhoria, documentação imprecisa ou código desnecessário. | Backlog de achados. |
| `note` | Observação sem ação. | Fica só no handoff. |

| Aceite | Verificação |
| --- | --- |
| Uma revisão só com achados `medium`, `low` ou `note` precisa aprovar, e `changes_requested` exige ao menos um `high`. | Um caso por combinação, no contrato do handoff. |
| O reviewer justifica cada `high` com a consequência concreta. Falta de teste só é `high` quando o reviewer não conseguiu comprovar o critério por conta própria; se comprovou, o critério fica `proven` com essa prova. | Instrução do reviewer e handoffs válidos e inválidos. |
| Ao aprovar, o reviewer acrescenta a `docs/FINDINGS.md` uma linha por achado `medium` ou `low`, com ID, tarefa, severidade, categoria, arquivo, problema, correção sugerida e estado `aberto`. O Runner recusa linha faltando, sobrando ou diferente do handoff. | Ciclo simulado com zero, um e vários achados, e as recusas. |
| Numa correção dirigida, o developer recebe só os achados `high`. Os demais da mesma revisão vão para o backlog na aprovação, salvo se a revisão seguinte os der por resolvidos. | Ciclo com `high` e `medium` na primeira rodada. |
| Só uma pessoa muda o estado de uma linha, para `virou Txxx` ou `descartado`, com motivo. O Runner recusa a sessão que altere linhas existentes. | Recusa por papel. |
| Com duas revisões, um `high` de qualquer uma bloqueia, e os achados das duas entram no backlog. | Combinações das duas revisões. |
| O relatório conta por tarefa e modelo os achados enviados ao backlog, separados do retrabalho. | Fixture com as duas formas. |
| Handoffs e registros anteriores continuam lidos, com a regra da versão deles. | Fixtures das versões anteriores. |

- **Restrições.** Não criar outro valor de severidade: `high` cobre crítico e bloqueante. O reviewer não rebaixa um achado para aprovar. Nenhum achado se perde.
- **Medição.** A aprovação na primeira revisão sobe pela mudança de regra, não por entregas melhores. O relatório precisa marcar o corte, e a calibração não deve comparar tarefas dos dois lados dele.
- **Documentação.** ADR 0034, instruções do reviewer, workflow e dogfooding.
- **Fora do escopo.** Transformar achados em tarefas automaticamente e edição pelo painel.

## T074

**Aliases do Claude Code na linha 5.6.** Pedido de uma pessoa em 2026-12-23.

| Aceite | Verificação |
| --- | --- |
| `reasoning` e `coding` resolvem para `claude-opus-5-6`. `frontier` e `efficient` continuam em `claude-fable-5-2` e `claude-haiku-5-5`. | Teste dos aliases do adaptador. |
| Todo modelo de alias está no catálogo de versões e tem preço. | Teste do catálogo e da tabela. |

- **Restrições.** Registros e fixtures com `claude-opus-5-5` não mudam. A troca vale depois da promoção, fora de uma tarefa em andamento.
- **Atenção.** A calibração agrupa por alias e esforço, então sessões de 5.5 e 5.6 caem na mesma linha, com os dois modelos listados.

## T038

**Perfis declarativos.** Transformar o fluxo fixo em dados validados, sem mudar o comportamento.

| Aceite | Verificação |
| --- | --- |
| Os três perfis existem como dados versionados. Cada um define papéis, agente por papel, exigência de RED, etapas de gates e limites de correção e recuperação. | Schema e leitura dos defaults. |
| `feature-delivery` equivale a `standard`, e `[TRIVIAL]`, a `lightweight`. Sessões, gates e mensagens continuam iguais. | Suítes de entrega, recuperação e worktrees sem mudança de asserção. |
| O projeto pode ajustar um perfil. Configuração sem developer ou reviewer, com gate dispensado, com aceite humano dispensado ou acima do teto do runtime é recusada antes da primeira sessão. | Uma configuração inválida por item do piso fixo. |
| O dry-run mostra o perfil, as sessões previstas e o agente de cada papel. | Saída conferida nos três perfis. |
| A retomada usa o perfil registrado no estado. | Interrupção e retomada em `lightweight` e `standard`. |

- **Restrições.** Uma lista de etapas em ordem. Não criar linguagem de workflow, condição ou paralelismo.
- **Documentação.** ADR, configuração e workflow.
- **Fora do escopo.** Escolha por tarefa e verificação adicional.

## T039

**Seleção explícita e auditável.** Escolher o perfil por tarefa, antes da execução.

| Aceite | Verificação |
| --- | --- |
| Uma pessoa declara o perfil com motivo na linha do backlog, por exemplo `[FLUXO:critical] motivo`. Sem marcador, vale `standard`. Marcador inválido, repetido, sem motivo ou combinado com `[TRIVIAL]` é recusado. | Parser com cada caso e linhas antigas sem mudança de significado. |
| Uma sessão que inclua, remova ou troque o marcador de qualquer tarefa para o ciclo. | Cada papel tentando cada mudança. |
| O perfil é lido do commit inicial da tarefa e registrado no estado, nos eventos e no relatório, com motivo e configuração efetiva. | Mudança durante a tarefa sem efeito. |
| O projeto pode exigir um perfil mínimo por caminho, por exemplo `critical` em autenticação. Uma entrega que altere esse caminho com perfil menor para antes da revisão. | Diff dentro e fora do padrão. A regra vale a do commit inicial. |
| O planner pode recomendar um perfil maior. A recomendação aparece nas pendências e não muda a execução. | Handoff com recomendação. |

- **Restrições.** O nível dos perfis tem ordem declarada. Um consumidor da fase A ignora o marcador, como texto comum.
- **Documentação.** Workflow e modelo de backlog.
- **Fora do escopo.** Classificação automática de risco por LLM.

## T040

**Verificação adicional do perfil `critical`.** Acrescentar controle onde o risco justifica.

| Aceite | Verificação |
| --- | --- |
| O perfil pode exigir uma segunda revisão em sessão nova, com outro modelo ou provider. O segundo reviewer não recebe o primeiro parecer. | Prompts conferidos e recusa de configuração com o mesmo agente. |
| A conclusão exige as duas aprovações. Achados das duas voltam em uma única correção dirigida, dentro do mesmo limite. | Combinações de aprovado e correção pedida. |
| Os gates da etapa `feature` rodam antes da conclusão, além dos da etapa task. | Gate só de `feature` reprovado impede `DONE`. |
| O custo da verificação adicional aparece separado no relatório. | Fixture com uma e duas revisões. |
| Interrupção entre as revisões retoma na segunda. | Parada após a primeira aprovação. |

- **Restrições.** Somente a última revisão aprovada marca `DONE`.
- **Documentação.** Workflow, papel do reviewer e ADR, porque muda a conclusão definida na [decisão 0008](../adr/0008-papeis-tdd-e-revisao.md).
- **Fora do escopo.** Varredura de segurança própria, que pode ser um gate do consumidor.

## T041

**Escalonamento autorizado.** Usar um agente mais forte depois de falhas comprovadas.

| Aceite | Verificação |
| --- | --- |
| O perfil pode indicar, por papel, o alias ou esforço usado após N falhas `delivery` ou após uma correção dirigida. Sem política, nada muda. | Sequência de agentes por sessão. |
| O escalonamento usa a autorização de `--recoveries` e o limite de correções. Não acrescenta sessões. | Limite atingido no meio da sequência. |
| A política só aumenta, na ordem declarada, e não troca de provider. | Configuração que reduz ou troca provider é recusada. |
| `quota`, `provider`, `configuration`, `permission`, `security`, `human` e `no_progress` não escalonam. | Teste por causa. |
| Estado, eventos e relatório mostram agente original, agente usado e motivo. | Tarefa escalonada e retomada depois de cota. |

- **Restrições.** A política vem do commit inicial e aparece no dry-run.
- **Documentação.** Guia de configuração.
- **Fora do escopo.** Redução automática de modelo.

## T042

**Calibração com evidência.** Escolher os padrões de cada perfil a partir das execuções reais. Conclusão técnica com aceite manual pendente.

| Aceite | Verificação |
| --- | --- |
| O relatório compara, por perfil, papel, modelo e esforço, custo total por tarefa aceita, aprovação na primeira revisão, retrabalho e escalonamentos, com o tamanho da amostra. | Saída do coletor. |
| A proposta de padrão cita os dados que a sustentam. Combinação sem amostra suficiente mantém o padrão atual. | Tabela de proposta com amostra por linha. |
| O guia traz critérios curtos para escolher cada perfil, derivados das tarefas executadas. | Revisão com exemplos reais do backlog. |

- **Aceite manual.** Uma pessoa aprova ou recusa cada mudança de padrão.
- **Restrições.** Sem benchmark dedicado. Experimentos e reinícios deliberados ficam separados.
- **Documentação.** Configuração e workflow.
- **Fora do escopo.** Escolha automática de perfil ou modelo.
