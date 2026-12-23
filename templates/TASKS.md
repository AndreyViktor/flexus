# Backlog

Os IDs `TNNN` são únicos no projeto. Liste dependências por ID, ou use `—` para uma tarefa sem pré-requisitos. Inclua critérios verificáveis e vincule as evidências duráveis com `[Evidências](caminho)`.

| ID | Estado | Depende de | Entrega | Critério verificável |
| --- | --- | --- | --- | --- |
| T001 | TODO | — | Descreva uma entrega verificável | Informe o comportamento observável e as verificações necessárias. |

Estados da CLI legada: TODO, IN_PROGRESS, DONE, BLOCKED e DEFERRED. Use a coluna de aceite para marcadores e ações humanas quando se aplicar o workflow legado. No ciclo do Flexus, o estado também aceita `+ ACEITE_PENDENTE` ou `+ ACEITO`, a dependência aceita `TNNN:tecnica` ou `TNNN:aceite`, e uma pessoa pode escrever `[TRIVIAL] motivo` no critério para pedir o fluxo simplificado ou `[FLUXO:<perfil>] motivo`, com `lightweight`, `standard` ou `critical`, para escolher o perfil da tarefa. Os dois marcadores não se combinam, e nenhuma sessão pode incluir, remover ou trocar `[FLUXO]`. Preserve a primeira parte de cada linha no formato da tabela.
