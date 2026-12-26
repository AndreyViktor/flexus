# Fase M · execução simultânea

**Resultado esperado.** Vários projetos executam ciclos ao mesmo tempo, cada um na versão do runtime que declarou, e um projeto executa ao mesmo tempo tarefas sem correlação, cada uma no próprio worktree. Pedido de uma pessoa em 2026-12-24.

## Ponto de partida

- Um só worktree de runtime e um só lock exclusivo, `flexus-runtime.lock`, serializam os ciclos de todos os projetos, a promoção e o rollback ([ADR 0010](../adr/0010-execucao-em-consumidor.md)). O próprio ADR previa rever isso se atrapalhasse no uso. Em 2026-12-24, um ciclo do Flexus esperou horas por outro projeto.
- Promover outra versão recusa o consumidor até alguém trocar o campo `runtime`.
- Cada repositório tem uma só execução: `.git/flexus-state/current.json`, `request.json` e o ref `refs/flexus/cycle-base`. Os worktrees de um repositório compartilham esse diretório.
- O ciclo faz commits na branch do checkout principal, e cada tarefa parte do commit da anterior.
- `docs/TASKS.md` e `docs/PROGRESS.md` mudam em toda tarefa, então duas tarefas sempre conflitam neles.
- No próprio Flexus, 33 das 55 tarefas com código alteraram `scripts/flexus-worktree.py`, e 24, `runner/delivery.py`. O ganho aqui depende de escolher tarefas que não se tocam.

## Contratos da fase

**Isolamento.** Uma execução nunca lê nem grava estado, pedido, refs ou arquivos de outra.

**Integração em série.** As tarefas executam ao mesmo tempo, mas entram na branch principal uma por vez, com os gates aprovados sobre o resultado já integrado. Aprovação no próprio worktree não basta.

**Na dúvida, em série.** Sem prova de que não há correlação, as tarefas executam uma depois da outra.

**Recursos compartilhados.** Cota da conta e CPU são da máquina, não do projeto. Mais execuções não podem deixar os gates instáveis nem repetir tentativas sem cota.

**Exceção às regras comuns.** Esta fase pode mudar o alcance do lock e criar os locks dos recursos compartilhados, o que a regra 3 das [especificações](README.md#regras-comuns) proíbe. Continua valendo um só controlador e um só sistema de registros.

**Sem mudança por padrão.** Com uma execução só, comandos, estado, commits e mensagens continuam iguais.

## Conclusão da fase

1. Dois projetos com versões diferentes do runtime executam ao mesmo tempo, e uma promoção não interrompe nenhum deles.
2. Duas tarefas sem correlação do mesmo projeto executam ao mesmo tempo e terminam na branch principal, com os gates aprovados em cada integração.
3. Um conflito ou gate reprovado na integração para só aquela tarefa e preserva as demais.
4. O relatório mostra tempo total e custo com e sem simultaneidade.

## T077

**Runtime por versão e lock por projeto.** Ciclos de projetos diferentes deixam de se bloquear.

| Aceite | Verificação |
| --- | --- |
| Cada versão validada em uso tem o próprio worktree de runtime, imutável enquanto alguma execução a usa. | Dois projetos com versões diferentes ao mesmo tempo. |
| O consumidor executa com a versão do campo `runtime`, ativa ou não, desde que validada. Versão não validada é recusada. | Consumidor na versão anterior depois de uma promoção, e a recusa. |
| O lock de execução é por projeto: dois projetos executam ao mesmo tempo, e o segundo ciclo do mesmo projeto é recusado, com o projeto na mensagem. | Processos reais, com harness simulado. |
| Promoção e rollback mudam só a versão ativa, usada pelo próprio Flexus, e não esperam ciclos de consumidores. Duas promoções não se sobrepõem. | Promoção durante o ciclo de um consumidor. |
| Retomada e `tick` usam a versão em que a execução começou, inclusive depois de uma promoção. | Pausa, promoção e retomada, nos dois tipos de projeto. |
| Uma instalação atual, com o worktree `flexus-runtime`, continua válida sem passo manual, e uma execução pausada antes da mudança pode ser retomada. | Migração a partir do formato atual. |

- **Restrições.** O lock continua com o processo do harness enquanto ele estiver ativo. Nenhuma versão deixa de passar pelos gates da promoção.
- **Documentação.** ADR 0035, que substitui parte dos ADRs 0004 e 0010, e dogfooding.
- **Fora do escopo.** Duas execuções no mesmo projeto, remoção e listagem de versões (T083).

## T083

**Gestão das versões do runtime.** Ver e remover as versões instaladas.

| Aceite | Verificação |
| --- | --- |
| `status` lista as versões instaladas e os projetos em execução. | Saída com dois projetos. |
| Uma versão sem uso é removida só por comando explícito, que recusa versão ativa, em execução ou com execução pausada. | Um caso por recusa. |

- **Documentação.** Dogfooding.
- **Fora do escopo.** Remoção automática.

## T078

**Limites da máquina.** Cota e CPU compartilhadas entre execuções. O `tick` geral atende um projeto por vez e só passa ao seguinte quando o ciclo retomado termina ou para, e o agendador não abre outro `tick` enquanto o anterior roda. Se a cota acaba em dois projetos, o segundo pode esperar horas depois da renovação.

| Aceite | Verificação |
| --- | --- |
| As rodadas de gates de execuções diferentes esperam vez conforme um limite da máquina, com o tempo de espera medido à parte do tempo do gate. | Duas execuções com limite 1. |
| Quando uma sessão encontra a cota esgotada, as outras execuções da mesma conta e harness não abrem sessão nova antes da renovação, e gravam a espera sem gastar retomada. | Cota esgotada em uma de duas execuções. |
| Uma pessoa define o máximo de execuções simultâneas da máquina. O padrão é 2. A que excede espera ou é recusada, à escolha dela. | Terceira execução nos dois modos. |
| O fim abrupto de um processo libera a vez dele. | Processo encerrado durante a espera e durante o gate. |
| O `tick` geral retoma cada projeto com espera vencida sem aguardar o ciclo retomado de outro, dentro do máximo de execuções simultâneas. Uma espera que vence enquanto um ciclo retomado ainda roda é atendida em até um intervalo do agendador. | Dois projetos com a cota vencida, o primeiro com sessão presa, e uma espera que vence durante essa sessão. |
| Encerrar o `tick` por sinal encerra os ciclos que ele abriu, com o estado preservado, e não abre outro. A falha de um projeto não muda a dos demais. | Sinal com dois ciclos abertos, e um projeto com erro. |
| O agendador já instalado continua valendo, sem reinstalação. | Definições de launchd e cron sem mudança. |

- **Documentação.** ADR, configuração e dogfooding.
- **Fora do escopo.** Prever a cota restante.
- **Substituído.** [T085](fase-n-instalacao.md#t085) substitui o aceite das outras execuções da conta sem cota e o padrão de 2 execuções.

## T079

**Várias execuções por projeto.** Estado, pedidos e refs deixam de ser únicos no repositório.

| Aceite | Verificação |
| --- | --- |
| Cada execução tem o próprio estado, pedido e refs, identificados pelo ciclo. | Duas execuções no mesmo repositório sem interferência. |
| Uma tarefa simultânea executa em worktree e branch próprios, criados do commit da branch principal registrado no início. O checkout principal não muda durante a execução. | Conferência do Git antes, durante e depois. |
| `pause`, `cancel`, `--resume`, `tick` e `status` aceitam a execução. Sem indicação e com uma só, funcionam como hoje. Com mais de uma, pedem qual. | Cada comando com uma e com duas execuções. |
| A mesma tarefa nunca está em duas execuções. | Recusa na seleção. |
| O worktree é removido depois da integração. Um que tenha trabalho não integrado é preservado e informado. | Fim normal, parada e cancelamento. |
| O estado de uma execução anterior a esta tarefa continua legível e retomável. | Fixture do formato atual. |

- **Documentação.** ADR, workflow e dogfooding.
- **Fora do escopo.** Integrar na branch principal e escolher as tarefas.

## T080

**Integração em série.** Levar cada tarefa aprovada à branch principal.

| Aceite | Verificação |
| --- | --- |
| Uma tarefa por vez é atualizada com a branch principal, passa nos gates da etapa task sobre o resultado e só então entra. | Duas tarefas aprovadas quase juntas. |
| `docs/TASKS.md` e `docs/PROGRESS.md` são integrados pelo Runner a partir das linhas e seções de cada tarefa, sem conflito textual entre tarefas diferentes. | Duas tarefas que mudam linhas vizinhas. |
| Conflito em outro arquivo ou gate reprovado depois da atualização devolve a tarefa ao developer, dentro do limite de correções, e a revisão confere a mudança resultante. | Conflito de texto, e duas mudanças que só falham juntas. |
| A branch principal nunca recebe resultado sem gates aprovados, nem depois de uma interrupção na integração. | Interrupção em cada ponto. |
| Um commit de uma pessoa na branch principal durante a execução não a interrompe: entra na atualização seguinte. | Commit externo durante a tarefa. |

- **Documentação.** ADR, workflow e dogfooding.
- **Fora do escopo.** Push e pull request.

## T081

**Seleção de tarefas sem correlação.** Decidir o que pode executar junto.

| Aceite | Verificação |
| --- | --- |
| `run --parallel N` executa até N tarefas elegíveis ao mesmo tempo. Sem a opção, nada muda. | Ciclo simulado com 1 e com 2. |
| Tarefas ligadas por dependência, direta ou não, nunca executam juntas. | Cadeia de dependências. |
| Depois dos planos, tarefas cujos arquivos previstos coincidem executam em série. Os arquivos de acompanhamento não contam. | Planos com e sem arquivo em comum. |
| Uma pessoa pode proibir no backlog que duas tarefas executem juntas, com motivo. Uma sessão não altera isso. | Marcador e recusa por papel. |
| Um developer que muda arquivo fora do plano, já em uso por outra tarefa em execução, é informado na integração. | Desvio declarado. |
| O dry-run mostra os grupos e o motivo de cada tarefa em série. O relatório traz o tempo ganho e os conflitos de integração. | Saída com os dois casos. |

- **Restrições.** Arquivos diferentes não provam ausência de correlação: a prova final são os gates da integração.
- **Documentação.** ADR, workflow, configuração e dogfooding.
- **Fora do escopo.** Seleção por modelo e várias máquinas.

## T082

**Execuções simultâneas no painel.** Mostrar todas as execuções de um projeto e de todos os projetos, com o cartão e o diagrama de [T092](fase-n-instalacao.md#t092).

| Aceite | Verificação |
| --- | --- |
| O status mostra um cartão por execução, com tarefa, etapa, custo e espera, inclusive a espera por gate, cota ou integração. | Duas execuções no mesmo projeto e uma em outro. |
| As execuções que precisam de uma pessoa vêm primeiro, separadas das que continuam sozinhas. | Uma parada por falha e uma à espera de cota. |
| Um resumo mostra quem usa a vez dos gates e a integração, e quem espera. | Duas execuções esperando a mesma vez. |
| Os controles atuam só na execução escolhida, e o comando para copiar indica a execução. | Pausa de uma entre duas. |
| Com uma execução, a página continua como hoje. | Suíte do painel. |
