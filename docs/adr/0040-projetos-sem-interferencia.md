# ADR 0040 · Projetos sem interferência

**Estado:** proposto em T085, pendente de revisão.

O [ADR 0036](0036-limites-da-maquina.md) fazia a cota esgotada em uma execução parar as demais da mesma conta e limitava a máquina a 2 execuções por padrão. Em 2026-12-25, um projeto parou por causa do modelo pedido por outro. Este ADR substitui essas duas partes do 0036. Gates, vagas, ordem dos locks e `tick` continuam como estavam.

- **Cota.** Cada execução responde só pela própria recusa. O Runner não grava, não lê e não apaga mais o registro comum por conta. Retirar o registro, em vez de desligá-lo, deixa sem efeito um `quota-*.json` antigo e não resta estado compartilhado de cota.
- **Execuções.** Sem configuração, não há máximo. Cada execução continua ocupando uma vaga, então um máximo definido com ciclos abertos já os conta.
- **Configuração.** Sem máximo é a ausência de `executions` em `config.json`, e não `null`, que uma versão anterior recusa. `limits --executions none` retira o máximo.

## Alternativas e consequências

Manter o registro e restringi-lo por modelo ainda deixaria a recusa de um projeto decidir por outro, e o harness não informa o alcance do limite. Várias execuções podem agora receber a mesma recusa, cada uma com uma sessão que falha, e esgotar a cota mais cedo ou disputar CPU. O máximo opcional continua disponível.

Limites das versões anteriores, cujo código não muda:

- Um consumidor fixado numa versão anterior ainda grava e lê o registro comum de cota, entre projetos nessas versões. Atualize o campo `runtime` dele. O máximo de execuções dele é o da versão ativa, cujo controlador toma a vaga.
- Depois de um `rollback` para uma versão anterior, o padrão de 2 execuções volta a valer.
- A versão anterior gravava os três campos em qualquer mudança. Quem só alterou gates ficou com `executions` 2 no arquivo, que não se distingue de um 2 escolhido e continua valendo até `limits --executions none`.
- Uma espera que uma versão anterior já gravou por causa de outra execução não se distingue da própria. `run --resume --now` a continua.
