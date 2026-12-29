# ADR 0047 · Mudanças que nenhum teste nota

**Data** 2026-12-29. **Estado** proposto.

## Contexto

Os gates mostram que os testes passam, não que eles falhariam com o código errado. Nas revisões de T107 e T108, a revisão alterou linhas à mão e registrou regras que nenhum teste exigia (`T107/6#R3`, `T108/4#R2`).

## Decisão

Antes de cada revisão do próprio Flexus, o Runner altera uma linha Python da tarefa por vez numa cópia, roda os testes que executam a linha e entrega à revisão o que passou. O resultado informa e não reprova. As regras e os limites estão em [mudanças que nenhum teste nota](../DOGFOODING.md#mudanças-que-nenhum-teste-nota).

- **Testes ligados por rastreio.** Vale o que executou a linha, inclusive em subprocesso. Rodar os módulos inteiros em cada alteração não cabe no tempo: só `test_runtime_gates.py` leva minutos.
- **Uma alteração por linha.** Limita a quantidade e evita vários avisos sobre a mesma linha.
- **Ferramenta própria, só com a biblioteca padrão.** As ferramentas de mutação rodam a suíte do projeto com o próprio runner de testes e não respeitam a vez da máquina, o limite de tempo nem a seleção por tarefa.
- **Clone, e não worktree.** Refs, índice e configuração ficam separados do Git da tarefa, e o commit de cada alteração não aparece no projeto.
- **Só o Flexus.** Um consumidor não declara como rodar um teste isolado, e rodar os dele de outro jeito poderia ter efeitos que os gates evitam.

## Alternativas e consequências

Guardar o resultado entre ciclos, um gate obrigatório e o JavaScript ficaram de fora. Virar gate depende de uma pessoa, com a [medição](../evidence/T118.md). Cada revisão pode ocupar uma vaga de gates por até dez minutos. O código alterado executa de verdade: o clone sem remoto, o `HOME` próprio e a falta de alteração em números e textos reduzem o efeito, sem isolar como uma sandbox.
