# Arquitetura do Flexus

## Fronteiras

| Flexus | Repositório consumidor |
| --- | --- |
| Runner determinístico, seleção, estados, sessões, Git, recuperação e eventos | Raiz de execução, autorização, árvore Git e tarefas reais |
| Metodologia, contratos de papéis, prompts e templates reutilizáveis | AGENTS.md, PRD, arquitetura, decisões, roadmap, backlog, handoff e aceite do produto |
| Perfis por stack, executor e catálogo de qualidade | Código, testes, comandos e evidências dos gates locais |
| Adaptadores de harness e schemas versionados | flexus.yaml, seleção de versão, overrides explícitos e checklist de release |

A entrada de compatibilidade da fase A é `scripts/run-codex-tasks.py` com a suite legada em `tests/runner/`. O supervisor chama a CLI com a raiz do consumidor. O Runner lê `docs/TASKS.md`, verifica bloqueios, seleciona uma tarefa e, fora de dry-run, valida Git e abre uma sessão Codex com entrada por stdin. O agente aplica regras locais, executa os gates e atualiza a tarefa. O Runner verifica a saída, o estado, o commit e a árvore limpa. O [inventário](history/EXTRACTION.md) detalha casos e limites.

A primeira parte da fase B expõe o [contrato de configuração](CONFIGURATION.md) no módulo `flexus_config`. Ele resolve defaults, perfis e overrides no checkout consumidor e pode ser chamado sem iniciar uma tarefa.

A entrada dos comandos é `scripts/flexus-worktree.py`, que encaminha cada um à sua função. As opções da linha de comando ficam em `runner/command_line.py`, o projeto e a execução de cada comando em `runner/machine/targets.py`, a consulta, a pausa e o cancelamento em `runner/machine/consult.py`, o comando do painel em `scripts/panel_command.py`, porque `runner` não importa `panel`, o de agendamento em `scripts/schedule_command.py`, o [roteiro](DOGFOODING.md#roteiro-de-ciclos) em `runner/machine/runbook*.py`, com um processo por passo que lança os mesmos `run`, `tick` e `promote`, a ativação de versões em `runner/install/activation.py` e o experimento em `runner/records/experiment_run.py`. O comando interno do ciclo, `run_cycle` em `scripts/flexus-worktree.py`, confere o lock e a versão ativa e segue os passos de `runner/cycle/cycle_start.py`: registros, retomada (`runner/cycle/cycle_resume.py`), configuração e agentes (`runner/cycle/cycle_agents.py`), gates (`runner/cycle/cycle_gates.py`) e prompt (`runner/context/pinned_prompt.py`). As recusas e os limites do ciclo ficam em `runner/cycle/options.py`. O ciclo em `runner/cycle/cycle.py` executa o backlog com qualquer harness. Nele, `run` só ordena os passos: a leitura do backlog fica em `runner/cycle/cycle_backlog.py`, os perfis das tarefas em `runner/cycle/cycle_profiles.py`, a prévia em `runner/cycle/cycle_preview.py`, a retomada da tarefa registrada em `runner/cycle/cycle_continuation.py`, a escolha e a abertura da próxima tarefa em `runner/cycle/cycle_sequence.py` e o fechamento, com a integração, em `runner/cycle/cycle_closing.py`. Ele reutiliza do script da fase A a seleção e as verificações Git e entrega cada tarefa a `runner/delivery/delivery.py`, que abre uma sessão por papel, valida os handoffs, comprova RED e GREEN e repete um papel dentro da autorização. A ordem dos papéis, as recuperações e as correções de uma tarefa ficam em `runner/delivery/flow.py`, cada sessão e seus números em `runner/delivery/stage_session.py`, as conferências do handoff em `runner/delivery/handoff_checks.py`, os fatos do prompt em `runner/context/prompt_facts.py`, a reabertura de um papel em `runner/delivery/reopening.py`, o que volta ao developer em `runner/delivery/corrections.py` e a espera por limite ou provedor em `runner/delivery/suspension.py`. [Decisão](adr/0008-papeis-tdd-e-revisao.md). `runner/records/telemetry.py` registra os números de cada sessão no diretório Git comum, grava a saída bruta somente a pedido e mascara segredos conhecidos. [Decisão](adr/0009-recuperacao-e-observabilidade.md). `runner/machine/state.py` grava a posição do ciclo a cada transição, no mesmo diretório, sem substituir o backlog nem comprovar aceite. [Decisão](adr/0011-estado-da-execucao.md). `runner/machine/scheduler.py` descreve os trabalhos de launchd e cron que chamam `tick`, verifica o ambiente deles e consulta se o agendador existe, sem instalar. `runner/machine/projects.py` guarda no Git do Flexus os projetos que `tick` atende. [Operação](DOGFOODING.md#agendador-do-sistema). `runner/cycle/backlog.py` lê o backlog com estado técnico e aceite manual em eixos separados e preserva o significado das linhas legadas. [Decisão](adr/0006-aceite-e-dependencias.md). O módulo `providers` contém o contrato de sessão, os adaptadores Codex e Claude Code e a resolução de papéis. Cada adaptador define comando, permissões, aliases de modelo e leitura dos eventos JSON, e devolve ID de sessão, métricas normalizadas e, em caso de falha, a causa de uma lista fechada. O Runner decide só pela causa. [Decisão](adr/0012-causa-das-interrupcoes.md). `runner/gates/gates.py` executa os gates de metodologia e de projeto nas etapas task, feature e release, e o dogfooding o usa no ciclo e na promoção. [Decisão](adr/0007-catalogo-e-executor-de-gates.md). `runner/gates/gate_base.py` guarda a leitura do Git e os erros que os verificadores dos gates usam, e `runner/records/moments.py`, a data e hora do estado e dos eventos. Nenhum dos dois importa outro módulo do Runner. A entrada legada permanece idêntica porque o piloto fixa seu hash. [Decisão](adr/0005-adaptadores-de-harness.md).

## Pastas do runner

Cada módulo de `runner` tem uma pasta pelo assunto ou um motivo para ficar na raiz. Um módulo novo entra nesta tabela, na pasta do assunto. [Decisão](adr/0052-pastas-por-assunto.md).

A coluna `Importa` lista as pastas que cada uma pode importar. Os outros pares são fronteiras em [code-rules.json](../quality-gates/code-rules.json), e o gate `code-limits` reprova um import novo que atravesse uma delas. Um import novo previsto entra na coluna e sai das fronteiras na mesma tarefa. Os módulos da raiz não têm fronteira, então uma pasta ainda alcança outra por meio deles.

| Pasta | Assunto | Arquivos | Importa |
| --- | --- | --- | --- |
| `runner/cycle/` | Ciclo: ordem das tarefas, retomada, prévia e fechamento | `attempts`, `backlog`, `checkouts`, `cycle`, `cycle_agents`, `cycle_backlog`, `cycle_closing`, `cycle_continuation`, `cycle_gates`, `cycle_preview`, `cycle_profiles`, `cycle_resume`, `cycle_sequence`, `cycle_start`, `options`, `reading`, `refs` | `context`, `delivery`, `gates`, `install`, `machine`, `records` |
| `runner/delivery/` | Entrega por papéis, handoffs e correções | `checking`, `committed`, `corrections`, `delivery`, `findings`, `flow`, `handoff_checks`, `handoffs`, `outcomes`, `refusals`, `reopening`, `resumption`, `roles`, `session`, `stage_session`, `suspension` | `context`, `cycle`, `gates`, `machine`, `records` |
| `runner/gates/` | Gates e verificadores do código | `changed_code`, `code_limits`, `code_rules`, `doc_links`, `duplicates`, `failures`, `file_sizes`, `gate_base`, `gates`, `import_cycles`, `inner_imports`, `leaked_secrets`, `line_probe`, `module_imports`, `mutations`, `reuse` | `context`, `cycle`, `delivery`, `records` |
| `runner/context/` | Pacote de contexto e prompt | `context`, `pinned_prompt`, `prompt`, `prompt_facts`, `validity` | `cycle`, `delivery`, `gates`, `machine`, `records` |
| `runner/machine/` | Execuções na máquina: controle, limites, agenda e estado | `consult`, `controller`, `integration`, `limits`, `linux`, `locks`, `projects`, `runbook`, `runbook_command`, `runbook_plan`, `runbook_run`, `scheduler`, `state`, `targets`, `tracking` | `context`, `cycle`, `delivery`, `gates`, `install`, `records` |
| `runner/install/` | Instalação, ativação e arquivos do runtime | `activation`, `data_folder`, `packaging`, `releases`, `runtime_compat`, `runtime_files` | `cycle`, `gates`, `machine`, `records` |
| `runner/records/` | Relatórios, eventos e registros | `calibration`, `context_package`, `experiment`, `experiment_run`, `moments`, `notices`, `opening`, `prices`, `refusal_report`, `report_sections`, `rereads`, `status`, `telemetry`, `versions` | `context`, `cycle`, `delivery`, `gates`, `machine` |
| `runner/` | Raiz: o pacote | `__init__` | qualquer pasta |
| `runner/` | Raiz: nome procurado no commit por versões instaladas | `executions`, `home`, `installations`, `parallel`, `runtimes` | qualquer pasta |
| `runner/` | Raiz: comando `python -m` documentado | `experiment_report`, `ledger`, `report`, `unnoticed` | qualquer pasta |
| `runner/` | Raiz: declara as opções de todos os comandos, sem um grupo dono | `command_line` | qualquer pasta |

## Runtime de dogfooding

O Flexus é simultaneamente runtime e consumidor, e `run --project-dir` aplica o mesmo ciclo ao backlog de outro repositório. [Decisão](adr/0010-execucao-em-consumidor.md). O checkout principal recebe tarefas, commits e evidências. O worktree `runtime`, na [pasta de dados](DOGFOODING.md#pasta-de-dados) do usuário, usa HEAD destacado na versão ativa, um commit validado do mesmo repositório. Todo consumidor, e a retomada do Flexus numa versão que não é a ativa, executa em outro worktree da pasta, `runtime-<12 primeiros do hash>`, criado sob demanda e que nenhum comando move. Decisões: [versão por projeto](adr/0035-runtime-por-versao.md) e [pasta de dados](adr/0042-pasta-de-dados-do-usuario.md). O controlador inicia o Runner a partir do worktree da versão. No ciclo do próprio Flexus, o desenvolvimento é o diretório de cada sessão. O backlog e o handoff vêm do desenvolvimento. O ciclo, os adaptadores, os defaults, o prompt, a metodologia, o workflow e o catálogo de gates vêm do commit estável. As instruções dos papéis e o schema de handoff também vêm desse commit. O `flexus.yaml` vem do desenvolvimento e é resolvido uma vez, antes da primeira sessão.

O lock de execução é por projeto e fica no diretório Git dele, então projetos diferentes executam ao mesmo tempo, dentro dos limites da máquina que `runner/machine/limits.py` mantém no Git do Flexus: vagas de execuções e de rodadas de gates. `runner/machine/controller.py` abre os workers com o lock e a vaga, repassa os sinais e percorre a fila do `tick`. Decisões: [limites](adr/0036-limites-da-maquina.md) e [sem interferência](adr/0040-projetos-sem-interferencia.md). O lock do Flexus serializa o ciclo dele, a instalação, a promoção e o rollback, que mudam só a versão ativa. O runtime aplica os gates fixados a cada HEAD de desenvolvimento ainda sem validação no ciclo. Na promoção, exige HEAD limpo e aplica os gates ativos e as definições novas ou alteradas na etapa release. As referências Git de validação guardam os commits que podem ser reativados. A CLI legada continua disponível no consumidor. No ciclo do consumidor, o backlog, o `flexus.yaml`, o catálogo `quality-gates/project.json` e as regras locais vêm do commit inicial dele, e a versão é a do campo `runtime`, desde que validada. [Operação](DOGFOODING.md) · [Decisões](adr/0004-runtime-dogfooding.md) e [versão por projeto](adr/0035-runtime-por-versao.md).

## Fluxo alvo · fases B–F

```mermaid
flowchart TD
  S[Supervisor e pessoa aprovam requisitos] --> R[Runner resolve configuração e dependências]
  R --> P[Technical Planner]
  P --> T[Test Engineer e RED registrado]
  P -->|Exceção justificada| D[Developer]
  T --> D
  D --> G[Runner executa GREEN, regressão e gates]
  G -->|Falha recuperável| D
  G -->|Gates aprovados| V[Reviewer independente]
  V -->|Correção dirigida| D
  V --> C[Runner valida evidências e conclusão técnica]
  C --> F[Gates integrados da feature]
  F --> A[Release candidata e aceite humano]
  F --> R
```

- **Configuração** combina defaults versionados → perfis detectados por manifests, lockfiles, tsconfigs e Package.swift → overrides do projeto → parâmetros autorizados de execução. Validação de schema rejeita conflitos e reduções de controles obrigatórios fora da política. `provider: default` depende da identidade de harness explícita. O adaptador resolve modelo, sessão nova, cwd, aprovação, capacidades, eventos, métricas e erros. Ausência de suporte encerra a execução.
- **Papéis** recebem tarefa, responsabilidade, contratos, arquivos e evidências mínimas. Os handoffs estruturados referenciam artefatos duráveis. Runner valida estrutura e controla estado. Reviewer independente avalia o significado da evidência, suficiência e redundância dos testes.
- **Gates** seguem o [contrato](GATES.md) de etapas, aplicabilidade, modo, evidência, limites e exceções. O executor devolve PASS, FAIL, NOT_APPLICABLE ou BLOCKED com motivo. Promoção de gates locais e mudança de obrigatoriedade exigem revisão e versão.
- **Aceite** usa um eixo distinto dos estados técnicos. Dependências declaram conclusão técnica ou validação humana. Releases candidatas agrupam verificações manuais adiáveis. A publicação requer aceite pertinente e autorização.
- **Recuperação** compara falhas e conta tentativas para limitar repetição. O Runner preserva estado em erros reais de permissão/segurança, separa métricas sem texto livre de logs sob demanda e mede por tarefa e papel. [Operação](DOGFOODING.md#recuperação-autorizada).

Diretórios alvo conforme a necessidade: `runner/` para a máquina de estados, `providers/` para harnesses, `profiles/` para detecção e regras de stack, `quality-gates/` para a execução, `agents/` e `methodology/` para instruções, `templates/` e `schemas/` para contratos. A [sequência](ROADMAP.md) define quando cada limite passa a ser executável.

## Evolução planejada · fases G a J

Esta seção descreve limites para tarefas ainda não entregues. O comportamento atual é o das seções anteriores. Contratos, decisões em aberto e aceites estão nas [especificações](specs/README.md).

```mermaid
flowchart LR
  O[Agendador do sistema] -->|chama| K[tick]
  P[Pessoa] -->|run, resume, pause, cancel, status| C[Controlador e lock]
  K --> C
  C --> F[Ciclo e entrega por papéis]
  F -->|grava a cada transição| E[(Estado da execução)]
  F -->|eventos e métricas| M[(flexus-runs)]
  F --> X[Context Builder] --> A[Adaptador do harness]
  A -->|causa, horário de renovação e consumo| F
  E --> K
  E --> S[status e avisos]
  M --> S
  M --> R[Relatório]
```

- **Estado da execução.** Fica separado do backlog, que mantém os estados atuais, e indica de onde continuar. O Git e os gates comprovam o que foi aceito, e a retomada confere tudo com o código do runtime antes de abrir uma sessão.
- **Agendamento.** O sistema operacional só chama um comando. A decisão usa estado e relógio, sem modelo, e passa pelo mesmo controlador, lock e validações de uma execução manual.
- **Adaptadores.** Traduzem limites, erros, consumo e retomada de cada provedor para um contrato comum. O Runner não conhece mensagens nem preços por provedor.
- **Registros.** `runner/records/telemetry.py` continua sendo a única escrita de métricas. Acompanhamento, avisos e relatórios somente leem.
- **Contexto.** O pacote de cada papel separa regras, requisito original, fatos verificados pelo Runner e alegações de papéis anteriores.
- **Perfis.** Dados validados escolhem papéis, agentes e verificação adicional. O piso de proteção fica no código do runtime.
