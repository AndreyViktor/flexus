# Fase J · Perfis de workflow

**Resultado.** Uma pessoa escolhe, antes da execução, quanto processo cada tarefa exige. Papéis, modelos, verificação e recuperação seguem essa escolha, e nenhum perfil reduz as proteções. Valem as [regras comuns](README.md#regras-comuns).

## Ponto de partida

- `workflow` em `flexus.yaml` aceita só `feature-delivery`. A ordem dos papéis está no código de `runner/delivery.py`.
- `[TRIVIAL] motivo`, escrito por uma pessoa no backlog, já reduz o fluxo a developer e reviewer, com os mesmos gates. O Runner recusa a sessão que incluir o marcador.
- Modelo por alias, provider e esforço já são configuráveis por papel, para todas as tarefas do ciclo.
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

**Sem nome de modelo.** Perfis usam aliases. Os nomes continuam nos adaptadores.

## Decisões em aberto

| Decisão | Recomendação | Decide |
| --- | --- | --- |
| Precedência entre perfil e `agents` do projeto | Defaults do Flexus, depois `agents` do projeto, depois o perfil declarado pelo projeto. | T038 |
| Segunda revisão em `critical` | Outro modelo ou provider, sem acesso ao primeiro parecer. | T040 |
| Modelos e esforços padrão de cada perfil | Começar iguais aos atuais e mudar só com dados de T031. | T042 |

## Conclusão da fase

1. O backlog atual roda em `standard` com as mesmas sessões, e `[TRIVIAL]` continua válido.
2. Toda execução registra perfil, origem, motivo e configuração efetiva.
3. Nenhuma combinação de configuração remove um item do piso fixo.
4. O escalonamento só atua dentro do limite autorizado, e seu efeito aparece no relatório.
5. Uma pessoa decidiu os padrões de cada perfil com base no relatório (aceite de T042).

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
