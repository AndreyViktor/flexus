# ADR 0005 · Adaptadores de harness e ciclo independente

**Data** 2026-12-11. **Estado** aceito.

## Contexto

O Runner da fase A chama o Codex diretamente, e o piloto recusa esse script se o hash mudar. O dogfooding substituía funções do módulo legado, o que não alcança a chamada ao Codex nem as mensagens que o citam. Codex e Claude Code diferem em flags, permissões, eventos e métricas.

## Decisão

Manter o script da fase A congelado e criar um ciclo próprio em `runner/`, que importa dele o parser, a seleção e as verificações Git. Executar a suíte legada também contra o novo ciclo, para detectar divergência entre os dois laços.

Cada adaptador em `providers/` declara comando, capacidades exigidas, aliases e leitura dos eventos. O harness de origem é sempre explícito. Sucesso exige retorno zero e evento final de sucesso.

O Claude Code usa modo `auto`, o equivalente mais próximo da revisão automática do Codex, com sandbox de Bash obrigatória. Três diferenças exigiram controles próprios. A CLI inicia em modo Manual sem falhar quando `auto` está indisponível, então o adaptador confere o modo efetivo no evento inicial. O modo `auto` aceita push no repositório de trabalho, então uma regra o nega. Sessões sem supervisão não carregam servidores MCP nem a identidade da sessão Claude Code que iniciou o Runner.

## Alternativas e consequências

Alterar o script legado quebraria o piloto. Interceptar `subprocess` dentro dele manteria mensagens incorretas e dependeria de detalhes internos. O laço duplicado é o custo até o piloto mudar de versão. A regra de push compara o comando como escrito, portanto reduz o risco sem ser uma fronteira de segurança. Nomes de modelo são fixados por versão do Flexus e mudam por commit e promoção. O arquivo `agents/codex-executor.md` mantém o nome porque o runtime anterior exige esse caminho ao promover um candidato.
