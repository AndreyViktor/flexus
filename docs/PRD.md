# Flexus · PRD v0.1

Flexus é uma plataforma local e compartilhada para transformar requisitos aprovados em entregas verificáveis. O desenvolvedor conversa com uma LLM supervisora no repositório consumidor. Um Runner determinístico seleciona tarefas e controla sessões, gates, transições e evidências, com contexto delimitado e portabilidade entre harnesses.

O Meeting Copilot possui um Runner em Python que já seleciona e ordena tarefas, verifica Git e abre sessões independentes. O mesmo agente executa o trabalho e relata a qualidade. Flexus deve preservar esse comportamento como baseline, reduzir acoplamentos por etapas e transferir controles determinísticos ao Runner.

| ID | Requisito | Aceite |
| --- | --- | --- |
| RF01 | Extração local do Runner e dos testes antes da modernização | Mesmas saídas, seleção, dependências, condições Git, sessões e esperas humanas. Originais preservados e integração reversível. |
| RF02 | Compartilhar metodologia, papéis, templates, perfis, gates e adaptadores | Regras genéricas versionadas no Flexus. Requisitos, código, testes e gates específicos permanecem no consumidor. |
| RF03 | Configuração declarativa mínima | Defaults versionados, perfis detectados deterministicamente e overrides explícitos. Schema rejeita ambiguidades, conflitos e segredos fora do contrato. |
| RF04 | Codex e Claude Code | Supervisor informa o harness. Default o herda e o override só afeta o papel indicado. Aliases reasoning/coding/efficient resolvidos sem fallback silencioso. Troca de harness sem editar YAML. |
| RF05 | TDD preferencial e revisão independente | Plano e aceite antecedem teste mínimo, RED pela causa esperada, GREEN, regressão e revisão. Exceções motivadas e mudanças de testes de aceite revisadas. |
| RF06 | Gates independentes em tarefa, feature e release | Executor comum para metodologia e projeto. Evidência ausente e qualquer gate obrigatório reprovado impedem conclusão técnica. |
| RF07 | Aceite humano separado do estado técnico | Pendência humana adiável permite trabalho independente. Dependências que exigem aceite seguem impedidas até a evidência real. |
| RF08 | Recuperação, handoffs e observabilidade | Recuperar falha autorizada, interromper repetição sem progresso e medir tokens, duração, repetições e intervenções. Logs sob demanda e contexto mínimo. |
| RF09 | Segurança e autoria | Preservar mudanças humanas, sandbox e trilha Git. Custos, push e deploy somente autorizados. |
| RF10 | Retomada persistente | Uma execução interrompida continua da última etapa aceita, depois de conferir repositório, runtime e evidências. Trocar modelo ou esforço com autorização não invalida o que já foi aceito. |
| RF11 | Espera de cota e agendamento | Cota esgotada é uma restrição temporária, não uma falha de implementação. O backlog atravessa janelas de cota sem uma pessoa na rotina, dentro da autorização dada. Pausa, permissão, segurança e aceite humano nunca são contornados. |
| RF12 | Telemetria e qualidade | Medir recursos totais por tarefa entregue e aceita, com tentativas falhas e retrabalho. Distinguir medido, informado, estimado e ausente. Classificar achados por gravidade e origem. |
| RF13 | Supervisão determinística | Andamento, avisos e relatórios saem de eventos estruturados. A rotina não exige chamada a modelo. |
| RF14 | Contexto por papel | Cada papel recebe requisito, fatos verificados e referências pertinentes, sem conteúdo desatualizado e com as regras obrigatórias. O ganho é medido no custo total. |
| RF15 | Perfis de workflow | Uma pessoa escolhe antes da execução quanto processo a tarefa exige. Nenhum perfil reduz gates, proteções, revisão independente ou aceite humano. |

Os RF01 a RF09 orientam as fases A a F. Os RF10 e RF11 correspondem à fase G, os RF12 e RF13 à H, o RF14 à I e o RF15 à J.

Tokens e preço equivalente de API são os indicadores econômicos. Eles não representam o consumo da cota de uma assinatura. A avaliação de modelos e processos usa as execuções reais do backlog, e um benchmark dedicado exige justificativa e autorização.

Medições do piloto devem comparar tarefas equivalentes, condições e ferramentas documentadas. Metas quantitativas serão definidas depois da medição. A primeira entrega exclui interface gráfica, execução distribuída, outros provedores e migração de código do produto. O aceite de release preserva exigências de hardware e UX reais dos consumidores.

A [arquitetura](ARCHITECTURE.md) descreve a fronteira e o [roadmap](ROADMAP.md) dá a sequência de entrega.
