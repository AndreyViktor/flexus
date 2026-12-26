# ADR 0004 · Isolamento do runtime de dogfooding

**Data** 2026-12-11. **Estado** aceito.

**Substituído em parte** pelo [ADR 0035](0035-runtime-por-versao.md): o lock passou a ser um por projeto, e há um worktree por versão em uso.

O Flexus precisa executar tarefas que podem alterar seu próprio código e suas regras. Um único checkout permitiria que uma entrega alterasse as instruções ou os verificadores das sessões seguintes no mesmo ciclo. Um clone adicional exigiria outra cópia do histórico e sincronização entre remotos ou branches.

Adotamos dois worktrees do mesmo Git. O controlador usa refs locais de validação e o HEAD destacado do runtime como fonte da versão ativa. O lock fica no diretório Git comum e acompanha o processo do ciclo. A execução reutiliza os pontos de entrada do Runner e carrega os contratos de processo do commit fixado. O catálogo fixado define os comandos dos gates. Os testes e o código exercitados vêm do desenvolvimento.

Mudanças de runtime exigem uma ação explícita do operador e validação determinística. Os refs validados mantêm versões disponíveis para rollback. Os gates dessa etapa herdam a conclusão do Runner legado, que exige um commit do executor para verificar a entrega. Em caso de falha, a CLI preserva o trabalho e impede outra sessão com esse HEAD até o gate passar. O executor comum e os estados de aceite das fases seguintes permanecem no [backlog](../TASKS.md).

**Atualização de T087.** A localização do runtime mudou para a [pasta de dados do usuário](0042-pasta-de-dados-do-usuario.md).
