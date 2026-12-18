# 0024 · troca autorizada de configuração na retomada

**Estado.** Proposto.

**Contexto.** A retomada ([ADR 0014](0014-retomada-por-etapa.md)) exige os mesmos agentes registrados. Trocar o modelo ou o esforço de um papel no meio da tarefa, por custo ou qualidade, impedia a retomada, conforme a [especificação de T017](../specs/fase-g-resiliencia.md#t017).

**Decisão.** Um commit de configuração tem um só pai, altera só `flexus.yaml`, com YAML válido nos dois lados, muda o campo `agents` e mantém os demais campos iguais depois do parse, e não traz `(Txxx)` da tarefa no título. `runner.resumption.configuration_commits` percorre os commits desde o início da tarefa: aceita como novos os commits de configuração posteriores a todos os commits de sessão, recusa um commit de sessão ou misto que mude `agents` e confere de novo cada commit registrado. Só `run --resume --accept-config` adota os novos; sem a opção, a retomada é recusada sem gravar. `tick` não recebe a opção. A troca entra no documento em memória e é gravada com a adoção: `task.agents` passa a ser a configuração vigente e `task.configurations` lista, a partir da primeira troca, a original desde a sessão 1 e cada troca com a primeira sessão em que vale e seus commits. `open_commits` e `check_record` ignoram os commits registrados, e a etapa seguinte a uma etapa aceita parte do commit dela. Na sessão, alterar `agents` é violação de escopo.

**Consequências.** O runtime não comprova a autoria do commit: a autorização é a opção explícita de uma pessoa. Um estado adulterado só pode causar recusa, porque o Git confere cada commit. Estados sem `task.configurations` continuam válidos no schema 0.1.0. Um runtime anterior recusa estado com o campo novo.
