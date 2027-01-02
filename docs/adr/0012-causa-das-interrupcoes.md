# ADR 0012 · Causa das interrupções

**Data** 2026-12-12. **Estado** aceito. O item "Recusa prevalece" foi substituído pelo [ADR 0055](0055-recusa-como-aviso.md).

## Contexto

Cota esgotada, rede, modelo inexistente e autenticação paravam o ciclo do mesmo jeito. Para esperar a renovação da cota, a [fase G](../specs/fase-g-resiliencia.md) precisa distinguir essas causas sem confundir um texto citado pelo agente com um limite real. O uso excedente pago também podia continuar sem que alguém o autorizasse.

## Decisão

**Lista fechada no contrato.** `providers/contract.py` define as causas, e o schema do estado repete a lista. Cada exceção declara a sua. Uma única função a lê e troca valor ausente ou desconhecido por `unknown`, que para o ciclo.

**O adaptador classifica.** O Claude Code informa a categoria do erro e os dados do limite em campos estruturados. O Codex só informa texto, então o adaptador compara o início da última mensagem de erro. Mensagens do agente, avisos, comandos e stderr não entram na classificação. Uma resposta normal apaga o erro anterior. O Runner conhece apenas a lista.

**Dados validados.** A renovação é convertida para UTC, e o limite vem de uma lista do adaptador. Valor ilegível, fora da lista ou horário já passado fica `null`, sem mudar a causa. Os dois vão para o registro da sessão, e o estado guarda só a causa até T018.

**Recusa prevalece.** Uma permissão recusada define a causa, mesmo que a sessão também tenha esgotado a cota.

**Uso excedente exige autorização.** Depois que o harness informa uso excedente pago, nenhuma sessão é aberta sem `run --allow-overage`, nem em outra tarefa do ciclo. O resultado já obtido é aceito normalmente, e a parada usa `permission`, porque falta autorização para o custo. A verificação ocorre antes de contar a recuperação.

## Alternativas e consequências

Classificar pelo texto no Runner serviria aos dois harnesses, mas levaria regras de provedor para o ciclo e aceitaria texto do agente. Encerrar a sessão no primeiro aviso de uso excedente perderia trabalho já pago.

Uma versão nova das CLIs pode mudar textos e campos. O efeito esperado é `unknown`, ou overage `null`, que não barra a sessão seguinte. A conferência com uma cota real em uma sessão do Runner continua pendente.

**Nota (T086).** A causa `model_access` separa o modelo sem crédito ou sem acesso. No Claude Code, o início do texto da própria mensagem de erro da sessão principal é o último sinal, depois dos campos estruturados. [ADR 0041](0041-modelo-fora-do-plano.md).
