# ADR 0044 · Tarefas sem correlação em paralelo

**Data** 2026-12-27. **Estado** proposto em T081, pendente de revisão.

## Contexto

`run --worktree` ([ADR 0038](0038-varias-execucoes-por-projeto.md)) e a integração em série ([ADR 0039](0039-integracao-em-serie.md)) permitem várias tarefas ao mesmo tempo, mas uma pessoa escolhe quais e abre um comando para cada. Duas tarefas que mexem nos mesmos arquivos gastam uma correção por conflito.

## Decisão

- **Opção.** `run --parallel N`, de 1 a 35, executa até N tarefas, cada uma em uma execução em worktree, e abre a seguinte quando uma termina. Vale só em `run`, sem `--resume` nem `--worktree`. Sem `--tasks`, `--max-tasks` vale N por padrão. A versão do runtime do projeto precisa ter `runner/parallel.py`. Sem a opção, comandos, estado e mensagens continuam iguais.
- **Antes de abrir.** Não abrem juntas as tarefas ligadas por dependência, direta ou não, também através de tarefas `DONE`; as separadas por uma pessoa; e as de perfil sem `technical_planner`, que não têm arquivos previstos e executam sozinhas.
- **Marcador.** `[SEPARAR:Txxx] motivo`, em qualquer das duas linhas, um por tarefa separada. Só uma pessoa o inclui, remove ou altera.
- **Depois do plano.** Cada execução grava os arquivos do plano em `files.json`. `null` é planejando e não bloqueia, uma lista vale até a execução encerrar, e a falta do arquivo bloqueia todas, porque não há prova de que não há correlação. Dois caminhos coincidem quando são iguais ou um é pasta do outro. `TASKS.md`, `PROGRESS.md` e `FINDINGS.md` não contam. Quem coincide espera, antes do papel seguinte ao planner. A decisão e a gravação ficam sob o mesmo lock, e quem já tem lista não volta a esperar, então não há espera circular.
- **Atualização.** Depois da reserva, se a origem andou, ela entra na branch da execução por um commit de merge, com ref do Runner em `integration/Txxx/` nomeada pelo handoff do plano. A mudança da tarefa passa a ser medida contra essa origem. Um conflito aqui para o ciclo para uma pessoa.
- **Detentora parada.** Em espera de cota ou de provedor, quem espera entra na mesma espera. Em outro estado não encerrado sem processo, o ciclo para, retomável, e indica a execução a continuar ou cancelar.
- **Fim do conjunto.** Depois de uma tarefa com falha ou espera, nenhuma outra abre, e as abertas seguem. Um sinal encerra todas com o estado preservado. O código é 130 por sinal, 1 se alguma falhou, 3 se alguma espera, 2 se há pendência ou tarefa não aberta, senão 0.
- **Vagas.** O controlador só espera vaga da máquina quando não tem tarefa aberta, porque a própria vaga pode ser a que falta.
- **Registro.** Os eventos 0.14.0 `files_wait` e `integration` alimentam a seção `Execuções simultâneas` do relatório e a linha do tempo da tarefa no painel.

## Alternativas e consequências

Prever os arquivos antes do plano exigiria outra sessão e erraria mais. Refazer o plano depois da espera custaria uma sessão por colisão. Os papéis seguintes leem o código atual, e o developer declara os desvios.

Arquivos diferentes não provam ausência de correlação: a prova continua nos gates da integração. O arquivo alterado fora do plano e em uso por outra tarefa só é informado. A fila de tarefas não abertas não sobrevive ao controlador.

**Atualização de T082.** `files_wait` e `integration` só são gravados no fim, e um lock não diz quem o segura. Para o [painel](../PAINEL.md) mostrar a espera em curso, os eventos 0.15.0 `files_waiting`, `integration_waiting` e `integration_open` registram o começo. Eles só informam o andamento e ficam fora das medidas, como os das rodadas de gates.
