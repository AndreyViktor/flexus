# ADR 0037 · Notificações locais

**Estado:** proposto em T029, pendente de revisão.

Uma pessoa precisa saber que o ciclo parou, espera ou terminou sem acompanhar o terminal. O aviso executa um comando, e quem escolhe o comando executa código fora da sandbox. Uma sessão grava no projeto, inclusive em `.git`.

## Decisão

- **Onde fica o comando.** Só em `~/.config/flexus/notifications.json`. Não há opção em `flexus.yaml`, em variável de ambiente nem em `.git`. O agendador já declara `HOME`.
- **Leitura única.** A política é lida no início do comando, antes de qualquer sessão. Arquivo, executável e argumentos que resolvem para o projeto, o Git comum ou o Flexus são recusados.
- **Execução.** Sem shell, em `/`, com `HOME` e `PATH` fixo, JSON na entrada e saídas descartadas. Limite de 10 s, grupo encerrado, sem repetição.
- **Conteúdo.** Campos estruturados e mascarados, com `reason` de lista fechada.
- **Origem.** Os eventos da telemetria, depois de gravados, e as decisões novas do `tick`. A telemetria, o estado, o relatório e o painel não mudam.

## Alternativas e consequências

Um campo em `flexus.yaml` deixaria uma entrega executar código pelo Runner. Integrações prontas trariam credenciais e rede para o Runner: quem quiser um serviço externo o chama no próprio script. Uma fila com repetição não se justifica para um aviso.

Os gates rodam código da entrega fora da sandbox, com os direitos da pessoa, e poderiam alterar o arquivo para o ciclo seguinte, como qualquer arquivo dela. A leitura única protege só o ciclo em curso. O envio síncrono pode atrasar o ciclo em até 10 s por aviso.
