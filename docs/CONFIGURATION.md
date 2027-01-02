# Configuração de projeto

O Flexus lê `flexus.yaml` na raiz explícita do projeto consumidor. O arquivo é opcional. Use UTF-8 e um único mapeamento YAML. O [schema 0.1.0](../schemas/flexus-0.1.0.schema.json) valida campos e valores. Configurações com chave repetida, alias, âncora, tag insegura, campo desconhecido ou versão não suportada retornam erro.

## Configuração mínima

```yaml
project: meeting-copilot
```

O nome é opcional e usa letras ASCII minúsculas, números e hífens. Ao omitir `flexus_version`, vale a versão dos [defaults de configuração](../defaults/flexus-0.1.0.json) deste checkout. Para registrar a versão do contrato no consumidor, use `flexus_version: "0.1.0"`. Essa versão identifica o schema, mesmo se os defaults forem distribuídos por uma versão posterior do Flexus.

```yaml
flexus_version: "0.1.0"
project: example-project
profiles: [typescript, react]
paths:
  tasks: planning/backlog.md
agents:
  developer:
    provider: claude-code
    effort: medium
```

- **Retomada automática.** `auto_resume`, de 0 a 20, é o limite de [retomadas automáticas](DOGFOODING.md#retomada-agendada) dos ciclos do projeto. O padrão é 5, e 0 desliga. `run --auto-resume N` prevalece. Um `runtime` anterior à T084 recusa o campo.
- **Recuperação automática.** `recoveries`, de 0 a 3, é o número de [sessões extras por tarefa](DOGFOODING.md#recuperação-autorizada) para falhas corrigíveis nos ciclos novos do projeto. O padrão é 2, e 0 desliga. `run --recoveries N` prevalece. É diferente de `workflows.<perfil>.recoveries`, que só é o teto do perfil, vale também sobre `--recoveries` e continua 3 nos defaults. Um `runtime` anterior à T111 recusa o campo: declare-o somente depois de fixar o projeto numa versão que o conheça.
- **Perfis.** Use `auto` ou uma lista de `typescript`, `react`, `electron` e `swift`. Uma lista explícita substitui a detecção e mantém a ordem fornecida. `[]` declara um projeto sem perfis na saída.
- **Documentos.** `tasks`, `progress` e `architecture` são caminhos Markdown relativos, distintos e contidos na raiz. Um override troca somente o documento indicado. [Modelo de backlog](../templates/TASKS.md) · [Modelo de handoff](../templates/PROGRESS.md) · [Modelo de ADR](../templates/ADR.md).
- **Papéis.** `technical_planner`, `tester`, `developer`, `reviewer` e `second_reviewer` aceitam `provider` (`default`, `codex` ou `claude-code`), `model` (um alias, `frontier`, `reasoning`, `coding` ou `efficient`, ou uma [versão exata](#versão-exata)) e `effort` (`low`, `medium`, `high`, `xhigh` ou `max`). `provider` e `model` omitidos herdam o default do papel. Sem `effort`, vale o padrão da CLI do harness. `default` herda o harness informado em `--harness` na [execução](DOGFOODING.md). Um provider explícito vale somente para o papel indicado.
- **Workflow.** `feature-delivery` é o único identificador reconhecido e equivale ao perfil `standard`. Os gates têm [catálogo próprio](GATES.md). O ciclo de dogfooding executa esse fluxo com os papéis descritos no [workflow](WORKFLOW.md#entrega-por-papéis). A política de release entra na fase correspondente do [backlog](TASKS.md). A configuração atual aceita apenas os campos do schema e não concede permissões.
- **Pacote de contexto.** `context_builder`, `true` ou `false`, liga ou desliga o [Context Builder](#context-builder) nos ciclos novos do projeto. O padrão é `true`. Um `runtime` anterior à T124 recusa o campo: declare-o somente depois de fixar o projeto numa versão que o conheça.
- **Perfis.** `workflows` ajusta `lightweight`, `standard` ou `critical` campo a campo sobre os [defaults](../defaults/flexus-0.1.0.json): `roles`, `red`, `gates`, `corrections`, `recoveries` e `human_acceptance`, com listas substituídas inteiras. `workflows.<perfil>.agents` escolhe [agentes próprios do perfil](#agentes-por-perfil). O piso do runtime recusa perfil sem developer ou reviewer, sequência de papéis não suportada, `red` incoerente com o tester, `gates` sem `task` ou com `release`, `human_acceptance` falso, `corrections` acima de 2 e `recoveries` acima de 3, com erro que nomeia `workflows.<perfil>.<campo>`. `recoveries` do perfil limita o número do ciclo, venha ele de `--recoveries`, de `flexus.yaml` ou do padrão. O dry-run mostra perfil, sessões e agentes, e a retomada usa o perfil gravado em `task.workflow`. `minimum_profiles` lista regras `{path, profile}`: antes de cada revisão, se um arquivo alterado desde o commit inicial da tarefa casa `path` (`fnmatch`, em que `*` atravessa `/`) e `profile` é maior que o perfil da tarefa, o ciclo para sem abrir a revisão. Vale a regra do commit inicial da tarefa, e um `flexus.yaml` inválido nesse commit também para antes da revisão. Veja o [ADR 0028](adr/0028-perfis-declarativos.md).
- **Segunda revisão.** `critical` traz `second_reviewer` em `roles` e `gates` `[task, feature]`. `agents.second_reviewer` vale `{provider: default, model: frontier}` nos defaults. Um perfil com `second_reviewer` cujo agente tem o mesmo `provider` e `model` do reviewer é recusado com erro em `workflows.<perfil>.roles`, e o `Delivery` também recusa, antes da primeira sessão do ciclo, agentes resolvidos com o mesmo harness e modelo. As duas conferências usam os agentes efetivos do perfil. No Claude Code, uma revisão sem `model` declarado em `agents` nem em `workflows.<perfil>.agents` não usa o alias: num perfil com `second_reviewer`, a primeira roda `claude-opus-5-5` com `effort: high` e a segunda `claude-opus-5-6` com `effort: max`. Um `effort` declarado prevalece sobre o desse padrão. Como `frontier`, `reasoning` e `coding` resolvem o mesmo modelo, declarar só o `reviewer` como `reasoning` ou `coding` faz a tarefa `critical` ser recusada antes da primeira sessão: declare também um `second_reviewer` diferente. Como o padrão é uma versão exata, um passo de `escalation` com `model` numa revisão exige o `model` declarado. Com o Codex, `frontier` e `reasoning` resolvem o mesmo modelo: ajuste `agents.second_reviewer` ou `workflows.critical.agents.second_reviewer` para outro provider ou modelo antes de rodar uma tarefa `critical`. Um ciclo sem tarefa desse perfil não é afetado. Veja o [ADR 0029](adr/0029-segunda-revisao-critical.md).
- **Escalonamento.** `workflows.<perfil>.escalation.<papel>` lista passos com um gatilho, `failures: N` (falhas de entrega recuperadas do papel na tarefa) ou `corrections: N` (correções dirigidas feitas), e ao menos um de `model` e `effort`. A sessão aberta depois do gatilho usa o passo ativo de maior índice, com o harness do papel; o que o passo omite herda do passo declarado antes dele, atingido ou não, ou do agente base. A política só aumenta na ordem `efficient` < `coding` < `reasoning` < `frontier` e `low` < … < `max`, não aceita `provider`, exige `effort` no agente base para alterá-lo e recusa `failures` em revisões, com erro em `workflows.<perfil>.escalation.<papel>`. Não acrescenta sessões: vale dentro de `--recoveries` e do limite de correções. Só falhas com causa `delivery` contam. Estado (`task.failures`, `task.escalated`), evento `escalation` (0.9.0) e a tabela Escalonamentos do relatório registram agente original, usado e motivo. Com o Codex, `reasoning` e `frontier` resolvem o mesmo modelo. Veja o [ADR 0030](adr/0030-escalonamento-autorizado.md).
- **Calibração.** Os agentes padrão de cada perfil continuam os dos [defaults](../defaults/flexus-0.1.0.json) até uma pessoa decidir. A seção de calibração do [relatório](DOGFOODING.md#relatório-da-linha-de-base) propõe outro alias ou esforço só com `MINIMUM_TASKS` (5) tarefas aceitas na combinação atual e na alternativa; uma pessoa aprova ou recusa cada linha e, se aprovar, altera `agents`, `workflows.<perfil>.agents` ou os defaults num commit próprio. O relatório nunca grava configuração.

## Harness e aliases

| Alias | Codex | Claude Code |
| --- | --- | --- |
| `frontier` | `gpt-6.2-astra` | `claude-opus-5-6` |
| `reasoning` | `gpt-6.2-astra` | `claude-opus-5-6` |
| `coding` | `gpt-6.2-sol` | `claude-opus-5-6` |
| `efficient` | `gpt-6-luna` | `claude-haiku-5-5` |

`effort` vira `--effort` no Claude Code e `model_reasoning_effort` no Codex. A variável `CLAUDE_CODE_EFFORT_LEVEL` não chega às sessões, para que valha o esforço configurado.

### Versão exata

`model` também aceita o ID completo de uma versão, por exemplo `claude-opus-5-6`. A versão fica fixa, enquanto a de um alias muda numa promoção do Flexus.

```yaml
agents:
  developer: { model: claude-opus-5-6, effort: low }
  tester: { model: claude-haiku-5-5, effort: medium }
```

O ciclo recusa, antes da primeira sessão, versão de outro harness, esforço que a versão não aplica e versão que não roda no modo `auto`. As versões conferidas ficam em `versions`, em [claude_code.py](../providers/claude_code.py), e [T069.py](evidence/T069.py) repete a conferência com a CLI instalada, sem chamar modelo. Uma versão fora dessa lista é aceita sem a conferência. Nomes curtos, como `opus`, são recusados. Num papel com versão exata, um passo de `escalation` só pode alterar `effort`, e a versão precisa aplicar esse esforço. Essa política é conferida antes da primeira sessão do ciclo, para os [perfis em uso](#agentes-por-perfil).

### Agentes por perfil

`workflows.<perfil>.agents.<papel>` aceita os mesmos campos de `agents` em `lightweight`, `standard` e `critical`. Cada campo que faltar vem de `agents` do projeto e, depois, dos defaults.

```yaml
agents:
  developer: { model: coding, effort: low }
workflows:
  lightweight:
    agents:
      developer: { model: efficient }  # mantém effort: low
  critical:
    agents:
      developer: { model: reasoning, effort: high }
```

- **Recusas na leitura.** Um papel que o perfil não tem, já com o `roles` do projeto, é recusado com erro em `workflows.<perfil>.agents.<papel>`. A independência da segunda revisão e o escalonamento partem dos agentes do perfil.
- **Conferência antes do ciclo.** Antes da primeira sessão, o Runner resolve e confere os agentes, os harnesses e o escalonamento dos perfis das tarefas de `--tasks` ou, sem a opção, de todas as `TODO` do backlog, mesmo as que esperam dependência. Um perfil que nenhuma delas usa não bloqueia o ciclo. `agents` é resolvido por inteiro em todo ciclo. O dry-run não faz essa conferência: uma combinação inválida só é recusada ao iniciar o ciclo.
- **Dry-run.** Com `--harness`, as linhas `Papel` mostram os agentes de `agents`. A tarefa cujo perfil difere deles mostra também `Txxx: agente resolvido de <papel>`.
- **Limite.** `effort` é herdado como os outros campos e não pode ser removido no perfil. Um perfil que troca para uma versão sem esforço é recusado quando `agents` declara `effort` para o papel.

Veja o [ADR 0033](adr/0033-agentes-por-perfil.md).

### Troca durante a tarefa

O ciclo resolve os agentes da configuração lida no início e grava os de cada tarefa no estado. Para trocar `agents` ou `workflows.<perfil>.agents` numa tarefa em andamento, faça um commit só desses campos depois da parada e retome com `run --resume --accept-config`, conforme a [retomada](DOGFOODING.md#retomada). Uma sessão não pode alterar nenhum dos dois.

O Flexus declara modelo e esforço dos próprios papéis em [flexus.yaml](../flexus.yaml). Trocar o alias ou o esforço nesse arquivo exige apenas commit. Trocar para uma versão exata também. Trocar o modelo de um alias exige commit e promoção. Um campo novo do schema só pode entrar nesse arquivo depois de promovido, porque o runtime ativo valida o arquivo com o próprio schema. Pelo mesmo motivo, um rollback para uma versão sem o campo recusa o arquivo.

Os nomes ficam em [providers](../providers/). Harness não informado, harness ou modelo desconhecido e CLI sem as flags exigidas encerram a execução antes da primeira sessão. Um modelo sem crédito ou sem acesso para a conta para a tarefa com a causa `model_access` e pede a [troca do modelo](DOGFOODING.md#modelo-indisponível). Nenhum desses casos troca de modelo ou de harness sozinho. O Fable continua aceito por versão exata, por exemplo `claude-fable-5-2`. O ciclo de dogfooding resolve os papéis antes da primeira sessão e abre uma sessão por [papel](WORKFLOW.md#entrega-por-papéis).

## Limites da máquina

Valem para todos os projetos e versões, então não ficam em `flexus.yaml`. A pessoa os define pela CLI fixada, e eles são gravados em `flexus-limits/config.json` na [pasta de dados](DOGFOODING.md#pasta-de-dados), com link em `.git` do Flexus.

| Opção de `limits` | Padrão | Efeito |
| --- | --- | --- |
| `--executions N\|none` | sem máximo | Máximo de execuções simultâneas, a partir de 1. `none` o retira. |
| `--gates N` | 1 | Máximo de rodadas de gates simultâneas, a partir de 1. |
| `--excess wait\|refuse` | `wait` | A execução além do máximo espera ou é recusada. |

Sem opções, `limits` mostra os valores. Só o que foi informado muda, e um valor inválido é recusado sem gravar. A mudança vale para quem já está esperando. Reduzir um limite não encerra ninguém: ninguém novo entra até a contagem baixar. Um `executions` gravado por uma versão anterior continua valendo como máximo. [Operação](DOGFOODING.md#limites-da-máquina).

Quantas tarefas de um projeto executam juntas é opção do comando, não configuração: `run --parallel N`, de 1 a 35, sem `--resume` nem `--worktree`. Sem `--tasks`, `--max-tasks` vale N por padrão; com `--tasks`, o tamanho da lista. Cada tarefa ocupa uma vaga de `--executions`, e com o máximo menor que N as demais abrem quando uma vaga se libera. [Operação](DOGFOODING.md#tarefas-em-paralelo).

## Roteiro

O [roteiro](DOGFOODING.md#roteiro-de-ciclos) não tem campo em `flexus.yaml`. O harness vem de `runbook set --harness`. Cada ciclo lê `agents`, `recoveries`, `auto_resume` e `context_builder` de `flexus.yaml` como um `run` sem essas opções. Os avisos seguem a política abaixo.

## Notificações

Uma pessoa pode ser avisada por um comando local dela. A política fica em `~/.config/flexus/notifications.json`, no `HOME` de quem roda o Runner, e vale para todos os projetos. Ela não fica em `flexus.yaml`, em variável de ambiente nem em `.git`, onde uma entrega grava, e `flexus.yaml` recusa um campo `notifications`. Sem o arquivo, nada é notificado.

```json
{
  "version": "0.1.0",
  "command": ["/caminho/fora/do/projeto/avisar.sh"],
  "events": ["stop", "human", "quota", "resume", "end"]
}
```

| Campo | Regra |
| --- | --- |
| `version` | `0.1.0`. |
| `command` | Lista de textos, sem shell. O executável tem caminho absoluto. |
| `events` | Os [eventos](DOGFOODING.md#notificações) escolhidos. Lista vazia desliga. |

Os três campos são obrigatórios, e um campo ou evento desconhecido invalida o arquivo. O arquivo, o executável e os argumentos não podem resolver, inclusive por link, para dentro do projeto, do Git comum ou do Flexus. Um arquivo inválido ou um comando recusado desliga as notificações com um `AVISO`, e o ciclo segue. Ponha a lógica num script fora do projeto: um caminho escrito dentro do texto de `sh -c` não é detectado.

## Resolução

A precedência vai dos defaults versionados e do resultado da detecção aos campos explícitos do projeto e, por fim, aos parâmetros informados na inspeção. A CLI valida o YAML inteiro antes de aplicar overrides. Quando o projeto ou `--profiles` informa uma lista explícita, a inspeção usa essa lista sem abrir os manifests de detecção. Ao trocar apenas um caminho ou campo de papel, os demais herdam dos defaults.

A lista automática tem ordem fixa TypeScript, React, Electron e Swift. A origem primária de dependências diretas é `package.json` da raiz, incluindo dependências normais, de desenvolvimento, de pares e opcionais. Quando ele está ausente, o fallback usa os metadados do pacote raiz em `package-lock.json` v2/v3. O lock v1 e as entradas de dependências transitivas não determinam perfis. `tsconfig*.json` na raiz também indica TypeScript. `Package.swift` na raiz, em `native/` ou em um filho imediato de `native/` indica Swift. Para outros layouts, declare os perfis explicitamente.

## Inspeção

No checkout do Flexus:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-config.txt
.venv/bin/python -m flexus_config --project-dir /caminho/do/projeto
.venv/bin/python -m flexus_config --project-dir /caminho/do/projeto --profiles swift react
```

Para desenvolver o Flexus ou rodar o backlog dele, instale `requirements-dev.txt`, que inclui `requirements-config.txt` e a versão exata do Ruff do gate [`code-limits`](GATES.md#limites-do-código).

A CLI imprime JSON resolvido no sucesso. Configuração ou manifesto inválido retorna código 1, com o arquivo ou campo pertinente em stderr. Erros de sintaxe da CLI retornam 2. A inspeção lê os arquivos declarados e seus metadados locais, sem carregar `.env`, executar comandos do consumidor ou consultar provedores. A CLI legada `scripts/run-codex-tasks.py` continua usando seu contrato da fase A.

O campo opcional `flexus` diz a versão do Flexus que o projeto exige: uma mínima, como `">=0.12"`, que roda na versão ativa, ou uma fixa, como `"0.12.0"`. Use aspas. Sem o campo, o projeto roda na ativa. A [instalação](INSTALLATION.md) explica a escolha e a atualização. O campo antigo `runtime`, com o hash completo de um commit validado, continua aceito, com aviso, e não vale junto com `flexus`. O `flexus.yaml` do próprio Flexus não recebe nenhum dos dois.

## Context Builder

Um ciclo novo acrescenta ao prompt de cada papel, depois das regras, o bloco `Contexto inicial do Runner`, montado por `runner/context/context.py` a partir do HEAD do projeto. Vem ligado por padrão, conforme o [ADR 0027](adr/0027-decisao-do-experimento-de-contexto.md). `context_builder: false` em `flexus.yaml` desliga no projeto, e `run --context-builder` ou `run --no-context-builder` prevalece sobre o arquivo. O início e o `--dry-run` mostram a escolha e a origem (`padrão`, `flexus.yaml`, `--context-builder` ou `--no-context-builder`), por exemplo `Pacote de contexto: ligado (padrão).`.

O pacote ligado fica em `cycle.context_builder` do estado da execução, e desligado a chave é omitida. A retomada mantém o que o ciclo gravou, inclusive nos ciclos anteriores à T124, mostra a origem `ciclo registrado` e recusa as duas opções. Com o pacote desligado, o prompt traz só as regras e os fatos do Runner. Um consumidor fixado num runtime anterior mantém o pacote desligado daquela versão.

O bloco traz o commit, o `Manifesto`, os `Avisos` e os itens incluídos com caminho e intervalo de linhas. Cada linha do manifesto segue `- origem · caminho[#símbolo] · commit · sha256 <hash> · projeto <raiz> · runtime <revisão> · pacote <versão> · <n> bytes · motivo`, com ` · alterado desde o plano em <commit>, sha256 anterior <hash>` ou ` · ausente no plano em <commit>` para arquivo do plano que mudou, com ` · referência` quando o item não coube. A origem é `runtime`, `projeto` ou `Runner`. As regras obrigatórias aparecem com o motivo `regra obrigatória` e não contam no limite de 40.000 bytes (`runner.context.context.LIMIT`), somado só sobre o conteúdo incluído dos itens do papel. Caminhos recusados, ausentes ou sem leitura aparecem só em `Avisos`, sem hash.

O pacote é refeito do HEAD a cada prompt, inclusive na retomada, e o reviewer recebe também os arquivos do plano depois do diff e da evidência. Handoffs de tentativa abandonada e as linhas que os citam ou citam refs de outra tentativa ficam fora, com aviso. `run --context-builder --previous-attempts` autoriza a consulta às tentativas anteriores, grava `cycle.previous_attempts` e marca a tarefa como não comparável ([ADR 0023](adr/0023-validade-e-isolamento-do-contexto.md)).
