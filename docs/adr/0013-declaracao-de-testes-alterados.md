# ADR 0013 · Declaração de testes alterados

**Data** 2026-12-12. **Estado** aceito.

## Contexto

O Runner exigia em `test_changes` exatamente os testes existentes alterados na etapa, mas não informava ao agente onde ela começava. Na correção dirigida de T008, o developer repetiu um teste justificado na primeira entrega, e o ciclo parou sem que houvesse mudança omitida. A revisão recebia só os caminhos. Comparando o commit inicial da tarefa com o final, ela não via um teste do tester enfraquecido ou removido pelo developer.

## Decisão

**Três escopos, todos calculados pelo Git.**

| Escopo | Intervalo | Uso |
| --- | --- | --- |
| Sessão | Da abertura da sessão até o HEAD | Arquivos permitidos ao papel. |
| Etapa | De `Commit inicial do papel` até o HEAD, com as sessões recusadas | Justificativas exigidas do tester e do developer. |
| Tarefa | União das etapas aceitas | Testes que a revisão avalia. |

Teste existente é o que já existia no commit inicial da etapa.

**O agente só justifica.** O prompt informa o commit inicial do papel e, ao developer, os testes já justificados com seus handoffs. Teste sem justificativa ou declaração sem mudança correspondente é falha corrigível. O motivo separa os dois grupos e não cita o HEAD, que muda a cada sessão e impediria reconhecer a falha repetida.

**Excedente já justificado é aceito com aviso.** A repetição não esconde mudança, porque o conjunto exigido vem do Git. Ela também não justifica outra mudança: uma omissão na mesma declaração continua recusada.

**A revisão recebe o histórico.** Cada linha traz teste, papel, alteração ou remoção, intervalo e handoff. A função que o calcula recebe as etapas no formato de `roles` do [estado](0011-estado-da-execucao.md), para que a retomada o reconstrua sem outro registro.

## Alternativas e consequências

Recusar toda repetição gastaria uma sessão paga para apagar uma linha correta. Ignorar qualquer excedente aceitaria declarações sem relação com o Git. Usar o diff total da tarefa esconderia mudanças entre etapas.

Os schemas não mudam. O Runner não julga se um teste ficou mais fraco: ele garante que a mudança chegue à revisão. Uma mudança desfeita dentro da mesma etapa não aparece, porque o intervalo da etapa fica vazio.
