# 0028 · perfis declarativos de workflow

**Estado.** Proposto.

**Contexto.** O fluxo por papéis tinha duas formas fixas no código: a completa e a de `[TRIVIAL]`. A fase J prepara o rigor variável por tarefa ([especificação](../specs/fase-j-perfis.md#t038)) e precisa descrever os fluxos como dados sem afrouxar as proteções do runtime.

## Decisão

- **Dados.** `defaults/flexus-0.1.0.json` traz `workflows` com `lightweight` (developer e reviewer, sem RED), `standard` e `critical` (os quatro papéis, com RED). Cada perfil define `roles`, `red`, `gates`, `corrections`, `recoveries` e `human_acceptance`. `$defs.workflow` do schema valida o formato. `critical` é igual a `standard` até T039 e T040.
- **Seleção.** `feature-delivery` equivale a `standard` e `[TRIVIAL]` a `lightweight` (`flexus_config.workflows.select`). Sem ajuste, sessões, gates e mensagens são os de antes.
- **Precedência.** Defaults do Flexus, depois o ajuste de `workflows.<perfil>` em `flexus.yaml`, campo a campo, com listas substituídas inteiras. Os agentes do perfil são os de `agents` já resolvidos; o perfil não aceita `agents` próprios. Uma camada por perfil declarada pelo projeto fica por último quando T041 ou T042 a introduzirem.
- **Piso.** `check_floor`, no código e não nos dados, recusa com `ConfigError` que nomeia `workflows.<perfil>.<campo>`: perfil sem developer ou reviewer, sequência que o Flow não executa, `red` incoerente com o tester, `gates` sem `task` ou com etapa ainda não suportada (`feature` e `release`, até T040), `human_acceptance` falso, `corrections` acima de 2 e `recoveries` acima de 3. Sessões separadas, parada por permissão, declaração de testes e avaliação da dispensa de RED não têm campo. `resolve_config`, `cycle.run` e `Delivery` aplicam o piso antes da primeira sessão.
- **Limites.** `corrections` substitui `MAX_CORRECTIONS` no Flow. `recoveries` é o teto do que `--recoveries` autoriza: o limite da tarefa é o menor dos dois, também na retomada e no `status`.
- **Registro.** `task.workflow` do estado guarda o nome e os campos do perfil, sem agentes. A retomada usa o perfil registrado, não a configuração atual, e recusa um nome diferente do que o backlog do commit inicial seleciona ou um perfil abaixo do piso. Um registro anterior a T038, sem o campo, retoma como antes.
- **Seleção por tarefa (T039).** Uma pessoa declara `[FLUXO:<perfil>] motivo` na linha do backlog; `level` fixa a ordem `lightweight < standard < critical`. `task.workflow` e o `task_start` 0.8.0 guardam `origin` (`declared`, `trivial` ou `default`) e `reason`, e o relatório mostra a seção `Perfis`. `Flow._read_result` recusa a sessão que muda o marcador de qualquer tarefa (`validate_profiles`). `minimum_profiles` de `flexus.yaml` no commit inicial da tarefa para o ciclo antes de cada revisão. `profile_recommendation` do planner só informa as pendências; uma recomendação não maior que o perfil é falha corrigível do plano.
- **Dry-run.** Mostra, para a próxima tarefa elegível ou cada tarefa selecionada, o perfil, as sessões previstas e o agente de cada papel. A prévia da retomada mostra `Perfil: <nome>`.

## Limites

Não há verificação adicional de `critical` (T040) nem agentes por perfil (T041 e T042). Uma sessão ainda pode alterar `workflows` em `flexus.yaml`; o efeito só vale no ciclo seguinte e fica visível no commit. A recusa de `[FLUXO]` compara só o perfil, não o motivo. Um registro de T038 sem `origin` e `reason` retoma como antes. Um perfil registrado com limites menores que os padrões é aceito, porque só reduz recuperações ou correções.
