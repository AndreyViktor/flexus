# ADR 0041 · Modelo fora do plano

**Estado:** proposto em T086, pendente de revisão.

Em 2026-12-25, o Claude Code recusou o Fable por falta de crédito junto de um limite com renovação em 2027-01-01. O Runner gravou uma espera de cota de uma semana, e o que resolvia era trocar o modelo.

## Decisão

- **Causa própria.** `model_access` para modelo sem crédito, inexistente ou sem acesso. A tarefa para com código 1, sem espera, retomada agendada nem recuperação. Falta de crédito da conta inteira, plano e autenticação continuam `configuration`.
- **Sinais no Claude Code.** Qualquer um basta: `api_error` em `model_requires_usage_credits` ou `long_context_credits_required`, `errorCode` `credits_required` no limite recusado, ou a mensagem de erro começando por `<modelo> requires usage credits`. `model_not_found` passa à causa nova. No Codex, as mensagens de modelo inexistente ou não suportado também.
- **Sem troca automática.** A pessoa troca o modelo, faz o commit e roda `run --resume --accept-config`.
- **Aliases.** No Claude Code, `frontier` resolve para `claude-opus-5-6`. O Fable continua no catálogo de versões e preços.
- **Padrão das revisões.** Em perfis com `second_reviewer`, a revisão sem `model` declarado usa o par do harness: `claude-opus-5-5` com `high` e `claude-opus-5-6` com `max`. O padrão fica no adaptador, porque uma versão `claude-` nos defaults quebraria o perfil no Codex. O painel lê o par do runtime promovido.

## Alternativas e consequências

`configuration` descreveria o ambiente, e a ação aqui é trocar o modelo. Um padrão nos [defaults](../../defaults/flexus-0.1.0.json) seria visível sem ler o adaptador, mas não vale para o Codex.

- Um projeto com `agents.reviewer` em `reasoning` ou `coding`, sem agente próprio para a segunda revisão, passa a ter a tarefa `critical` recusada no Claude Code.
- Um passo de `escalation` com `model` numa revisão exige o `model` declarado, porque o padrão é uma versão exata.
- O dry-run continua mostrando o alias configurado das revisões, e não a versão do padrão.
- O evento estruturado da recusa real não foi gravado. Os nomes dos campos vêm do contrato da CLI 2.1.346. Se a CLI mudar o texto e os campos, a causa volta a `quota`.
- Depois de um `rollback`, a versão anterior recusa um estado com a causa nova.
