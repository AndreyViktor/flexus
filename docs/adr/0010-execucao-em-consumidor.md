# ADR 0010 · Execução do ciclo em um consumidor

**Data** 2026-12-12. **Estado** aceito.

**Substituído em parte** pelo [ADR 0035](0035-runtime-por-versao.md): o lock único e a exigência de o consumidor declarar a versão ativa.

## Contexto

O ciclo por papéis só atendia ao próprio Flexus. O piloto no Meeting Copilot usava a entrada da fase A, sem papéis, gates nem métricas. Executar em outro repositório muda a fronteira entre runtime e projeto: o código do Runner e o catálogo da metodologia vêm do Flexus, enquanto o backlog, os gates do produto e as regras locais vêm do consumidor. Uma entrega do consumidor também não pode enfraquecer os gates das tarefas seguintes, e uma autorização dada ao Flexus não vale para outro repositório.

## Decisão

**Um runtime para dogfooding e piloto.** `run --project-dir CAMINHO` usa o mesmo worktree de runtime, o mesmo controlador e o mesmo lock do Flexus. Não há segundo controlador. O lock fica no repositório do Flexus e serializa ciclos de qualquer projeto, promoção e rollback.

**Versão fixada pelo consumidor.** O campo `runtime` de `flexus.yaml` guarda o hash completo do runtime ativo. Campo ausente ou diferente é recusado, inclusive em dry-run, e a mensagem traz os dois commits. Promover outra versão interrompe o consumidor até alguém atualizar o campo ou reativar a anterior com `rollback`. É uma parada segura, e um runtime por consumidor só se justifica se isso atrapalhar no uso.

**Runtimes anteriores recusam o campo.** Eles validam `flexus.yaml` com o próprio schema, e o schema não tem `runtime`. Para voltar a um deles, o consumidor usa a entrada da fase A. O `flexus.yaml` do próprio Flexus não recebe o campo.

**Base dos gates no commit inicial do ciclo.** O catálogo `quality-gates/project.json`, os perfis e as regras locais são lidos do HEAD do consumidor quando o ciclo começa. O commit inicial precisa passar nos gates antes da primeira sessão, porque nenhuma promoção o validou. Uma mudança de catálogo entregue em um ciclo só vale no seguinte, então uma pessoa revisa os commits entre os ciclos.

**Regras locais separadas das do runtime.** O prompt leva executor, papel, workflow e metodologia do runtime e `AGENTS.md` e `docs/ENGINEERING-STANDARDS.md` do consumidor. As regras do Flexus não chegam a ele. A autorização para assinar commits fora da sandbox foi dada ao Flexus. Por isso a seção passou de `docs/WORKFLOW.md` para `docs/ENGINEERING-STANDARDS.md`, sem mudar o texto, e no consumidor só vale se as regras dele a registrarem.

**Limites.** O alvo é a raiz Git de outro repositório, com árvore limpa e HEAD em branch. Os caminhos de tarefas e progresso precisam ser os padrões. O ciclo não grava fora do alvo, e a promoção e a configuração real do consumidor ficam com uma pessoa.

## Alternativas e consequências

Um runtime por consumidor evitaria que a promoção do Flexus interrompesse o piloto, ao custo de outro worktree, outro lock e versões divergentes para sincronizar. Ler o catálogo do HEAD atual deixaria uma entrega enfraquecer os gates das tarefas seguintes. Copiar as regras do Flexus para o prompt do consumidor levaria autorizações sem dono.

O piloto real exige promover antes a versão que traz `--project-dir`, e o consumidor só pode declarar o campo depois disso. Esses passos e a medição com modelo real dependem de uma pessoa e estão em T012.
