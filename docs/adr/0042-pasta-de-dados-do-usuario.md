# ADR 0042 · Pasta de dados do usuário

**Estado:** proposto em T087, pendente de revisão. Substitui em parte os ADRs [0004](0004-runtime-dogfooding.md), [0035](0035-runtime-por-versao.md) e [0038](0038-varias-execucoes-por-projeto.md), só quanto à localização.

Cada promoção criava uma pasta `flexus-runtime-<hash>` ao lado do repositório, e cada execução em worktree, outra ao lado do projeto.

- **Local.** `~/.flexus`, ou `--home`, com modo 0700: `runtime`, `runtime-<hash>`, `worktrees/` e o estado compartilhado (`flexus-limits`, `flexus-projects`, `flexus-uses`).
- **Registro.** `.git/flexus-home.json` do Flexus, comum a todas as versões. Sem ele, vale o formato anterior. Ilegível ou incompleto é erro.
- **Compatibilidade.** Links em `.git` no lugar das três pastas mantêm as versões anteriores nas mesmas vagas. O caminho antigo do runtime vira link. Versões sem `runner/home.py` rodam por `runtime_compat.py` e não podem ser ativadas.
- **Migração.** Por comando de uma pessoa, em passos que olham o disco e fazem só o que falta, com o lock do Flexus, o das versões e a exclusão das vagas de execução. Incompleta, fecha a CLI.
- **Execuções abertas.** O worktree delas não é movido: o estado e a sessão do harness guardam o caminho.

## Alternativas e consequências

Passar a pasta por todos os módulos, sem links, daria às versões anteriores outro conjunto de vagas de gates. Uma variável de ambiente não chegaria a launchd e cron. Dois clones do Flexus não dividem a mesma pasta. A [operação](../DOGFOODING.md#pasta-de-dados) e as [evidências](../evidence/T087.md) registram os limites.
