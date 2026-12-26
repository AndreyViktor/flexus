# 0029 · segunda revisão do perfil critical

**Estado.** Proposto.

**Contexto.** A [decisão 0008](0008-papeis-tdd-e-revisao.md) conclui a tarefa pela aprovação de uma revisão. O perfil `critical` de [T039](0028-perfis-declarativos.md) era igual a `standard`, e a [especificação](../specs/fase-j-perfis.md#t040) pede controle adicional só onde o risco justifica.

## Decisão

- **Papel.** A segunda revisão é o papel `second_reviewer`, presente em `roles` depois do reviewer. Grava `N-second_reviewer.json` no schema do reviewer, segue `agents/reviewer.md` e usa `agents.second_reviewer`. A tupla `ROLES` continua com quatro papéis; `REVIEWERS` reúne os dois de revisão, com o mesmo escopo de arquivos.
- **Independência.** Mesmo agente é mesmo `provider` e `model` na configuração, e mesmo harness e modelo depois da resolução. `effective` e `Delivery.check_profile` recusam com `ConfigError` antes da primeira sessão. O prompt de cada revisão omite as etapas, o handoff e os achados da outra; o pacote de contexto termina o diff no último developer quando já houve uma revisão.
- **Conclusão.** As duas revisões rodam em toda rodada, sobre o mesmo commit. A regra única de `runner.resumption.concludes` diz que só a aprovação do `second_reviewer` depois da aprovação do reviewer da mesma rodada conclui. A primeira revisão deixa `IN_PROGRESS` e o `second_reviewer` marca `DONE` em toda aprovação, para que seu prompt não revele o primeiro veredito; uma aprovação dele que não conclui volta ao developer, que devolve a tarefa a `IN_PROGRESS`; toda aprovação que não conclui tem ref de aceite, como os pedidos de correção.
- **Correção.** Quando alguma pede correção, os achados das duas voltam ao developer como `<handoff>#<id>` numa única correção dirigida, que consome uma correção do perfil. Cada revisão avalia em `previous_findings` só os próprios achados. A conferência do registro conta uma correção por rodada.
- **Gates de feature.** `feature` passa a ser etapa aceita pelo piso; `release` continua recusada. Com `feature` em `gates`, `Delivery.check_feature` roda depois de `check_gates` na aceitação do developer e antes de uma revisão retomada. Um perfil com `feature` sem essa verificação é recusado antes da primeira sessão.
- **Relatório.** `report.build` traz `additional_verification` com sessões, custo informado e custo estimado das sessões de `second_reviewer` por tarefa, e o Markdown tem a seção `Verificação adicional`.

## Limites

A independência é de prompt, não de checkout: a segunda revisão poderia ler o handoff da primeira no Git, e o developer da rodada seguinte cita os achados das duas. Com o Codex, `frontier` e `reasoning` resolvem o mesmo modelo, e uma tarefa `critical` exige ajustar `agents.second_reviewer`. Um consumidor sem gate obrigatório na etapa `feature` para a tarefa `critical` antes da revisão. `runner/status.py`, o painel e o experimento não conhecem o papel novo.

**Nota (T086).** No Claude Code, revisões sem `model` declarado usam o padrão do adaptador, `claude-opus-5-5` com `high` e `claude-opus-5-6` com `max`. [ADR 0041](0041-modelo-fora-do-plano.md).
