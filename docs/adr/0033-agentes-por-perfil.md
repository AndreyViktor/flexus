# 0033 · agentes por perfil e papel

**Estado.** Proposto.

**Contexto.** Os perfis ([ADR 0028](0028-perfis-declarativos.md)) mudam papéis, gates e limites, mas todos usavam os agentes de `agents`, resolvidos uma vez por ciclo. Não dava para usar um modelo mais barato só na tarefa simples ou um mais forte só na crítica. Em 2026-12-23, uma pessoa pediu modelo e versão por etapa de cada workflow.

**Decisão.** `workflows.<perfil>.agents.<papel>` aceita o mesmo contrato de `agents`. A precedência, campo a campo, é defaults, `agents` do projeto e perfil. Um papel fora do perfil efetivo é recusado.

- **Leitura e uso.** O que não depende do harness (schema, piso, papel fora do perfil, independência e escalonamento por alias) é recusado na leitura, em qualquer perfil. O que depende dele (versão, esforço, modelo coincidente e CLI) é conferido só nos perfis em uso: os das tarefas de `--tasks` ou, sem a opção, de todas as `TODO`. A conferência acontece antes da primeira sessão do ciclo.
- **Estado.** `task.agents` passa a ser o do perfil da tarefa. Os papéis que o perfil não tem ficam com o agente de `agents`, porque o schema exige os quatro. Formato e versão não mudam.
- **Retomada.** Estende o [ADR 0024](0024-troca-autorizada-de-configuracao.md): a comparação usa o perfil registrado, `--accept-config` aceita commits que mudam só agentes, do projeto ou de perfis, e uma sessão não altera nenhum deles. Um registro sem perfil, anterior ao T038, continua com `agents`.
- **Experimento.** Usa os agentes do perfil da tarefa no commit inicial do protocolo.

**Consequências.** Sem o campo novo, só muda o momento da conferência: uma tarefa `critical` no Codex com os defaults para o ciclo antes da primeira sessão, e não ao chegar nela. Quem quer rodar as outras usa `--tasks`. `schedule` resolve os agentes de todos os perfis, porque o agendamento pode encontrar qualquer um, e recusa um agente inválido em qualquer deles. `effort` herdado não pode ser removido no perfil. Como no [ADR 0031](0031-versao-explicita-do-modelo.md), o schema continua 0.1.0, o campo só vale depois de promovido, e um rollback para um runtime anterior recusa o arquivo que o usa. Os defaults do Flexus não ganham agentes por perfil.
