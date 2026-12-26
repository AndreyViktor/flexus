# 0032 · painel local

**Estado.** Proposto.

**Contexto.** Uma pessoa pediu em 2026-12-23 uma interface para acompanhar o ciclo, comparar custo, tempo e modelos e escolher o modelo de cada etapa. O [PRD](../PRD.md) excluiu interface gráfica só da primeira entrega. O relatório já calcula os valores, e `status` não mostra as execuções do experimento.

**Decisão.**

- **Leitor separado.** `panel/` é um servidor local da biblioteca padrão com uma página sem build nem recurso externo. O ciclo não o importa. Desde a T089, o pacote faz parte do runtime, em `PACKAGES`, e entra na conferência de promoção: um candidato sem `panel/__init__.py` é recusado, e `rollback` continua valendo.
- **Fontes.** Lê registros e estado em `.git`, backlog, handoffs, `flexus.yaml` e catálogo de gates dos projetos, e não grava neles. Consumo, custo e qualidade vêm de `runner.report`. Espera, pausa e cancelamento vêm do estado registrado, porque o fim do ciclo só diz `stopped`. As regras ficam em Python, com teste, e a página só desenha.
- **Perfis.** Vêm de `resolve_config` e do registro de cada ciclo, sem cópia no painel. Custos e tempos típicos comparam só entregas do mesmo perfil.
- **Fronteira.** O que o projeto registra e escolhe fica separado do que o runtime promovido fixa em todos. Um valor ou gate sempre diz de quem é.
- **Ciclo ativo.** Um ciclo sem `cycle_end` está ativo quando o processo que lhe deu nome existe e começou antes dele.
- **Avisos.** Cada etapa é comparada com o tempo que ela já levou, e não com um limite fixo. Só falha, Runner ausente e backlog que o Runner recusa são críticos.
- **Acesso.** Atende só em `127.0.0.1`, recusa outro `Host`, para que um site não leia os registros por DNS, e exige origem local, token da página e JSON em todo POST. Isso protege contra sites, e não contra outro processo ou usuário da mesma máquina, que recebe a página e o token. O painel foi feito para o computador de uma pessoa, e por isso as ações e o assistente vêm desligados.
- **Ações.** A troca de modelo só é preparada: a pessoa roda o comando, que só aplica no arquivo exato que o painel leu, grava só `flexus.yaml` e para no primeiro erro. Pausar e cancelar chamam o comando do runtime e exigem `--allow-actions`. O assistente exige `--enable-chat`, escolhe a skill sem modelo e abre sessões só de leitura, com teto de custo por mensagem.
- **Um painel por máquina.** `flexus panel` o deixa em segundo plano e termina. Aberturas e encerramentos esperam um lock, e a chamada seguinte reaproveita o painel registrado.
- **Versão.** O painel roda do worktree da versão ativa, que uma promoção não move. Se o commit ou a pasta do código registrados diferirem, a abertura o troca, na mesma porta, e a página recarrega quando `version` muda.
- **Processos.** Só recebe sinal o processo cujo PID e início conferem com o registro, para o painel e para a sessão do assistente. Um painel morto à força deixa a sessão registrada, e a próxima abertura ou `--stop` a encerra.
- **Permissões.** Reabrir sem opções mantém o que o painel aberto já tinha. Pedir mais reinicia com a união, que a troca de versão preserva. Para reduzir, encerre e abra de novo. Um painel que morreu não deixa permissões para o próximo.
- **Projetos.** Aparecem os que já rodaram `run` sem `--dry-run` ou receberam `flexus panel` dentro deles. O registro é permanente, ao contrário dos registros do `tick` e de uso, que somem no fim da execução. Ocultar é um registro à parte, pela linha de comando, que um ciclo simultâneo não desfaz.
- **Registro.** Tudo fica em `flexus-panel`, no `.git` do Flexus e, depois de `init` ou `migrate`, na pasta de dados com um link.

**Consequências.** Uma mudança no relatório, nos eventos ou no estado pode exigir mudança no painel. Os testes usam as classes do Runner, e o gate `panel` acusa. A qualidade exclui o experimento, que repete as mesmas tarefas e misturaria a primeira revisão. A decisão do experimento é a de `runner.experiment_report`, sem conta própria. O consumo do assistente fica fora da telemetria do Runner. Durante uma rodada de gates, o painel só sabe que ela está aberta, até T072.
