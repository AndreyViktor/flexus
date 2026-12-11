# Piloto · Meeting Copilot

A entrada original `python3 scripts/run-codex-tasks.py` permanece disponível no consumidor. Após comprovar a paridade, a primeira integração oferece `python3 scripts/run-flexus-tasks.py` no checkout do Meeting Copilot. O Flexus fica em `side-prj/flexus`, com Git próprio. A partir da raiz do consumidor, o wrapper procura o Runner em `../flexus` e depois em `../../flexus`. No checkout local `side-prj/meeting-copilot/meeting-copilot-codex`, o segundo caminho aponta para o Flexus. A variável `FLEXUS_DIR` permite indicar outro checkout. O wrapper verifica o hash do script da fase A e encaminha flags, saída e status. O projeto de execução continua o checkout do Meeting Copilot por padrão.

```sh
python3 scripts/run-flexus-tasks.py --dry-run
FLEXUS_DIR=/caminho/do/flexus python3 scripts/run-flexus-tasks.py --dry-run
python3 scripts/run-flexus-tasks.py --tasks Tnnn --dry-run
```

Substitua Tnnn por um ID válido e elegível. Enquanto T038 estiver bloqueada sem espera humana, a CLI encerra a seleção pelo contrato legado. Para voltar à entrada anterior, use `scripts/run-codex-tasks.py`. Para avançar de versão, valide a alteração de pin em conjunto com a configuração do projeto e a regressão da CLI.

`npm run verify` continua a referência de compatibilidade. Na fase F, compare um conjunto equivalente de tarefas, com os mesmos critérios e condições documentados. Registre tarefa, provedores/modelos, duração, tokens quando disponíveis, repetição, intervenções, resultado e motivos de exclusão. Distinga simulação de execução real. Checklist de release deve incluir gates do npm, Swift, Electron e ensaios físicos de mic/sistema, STT e UX quando aplicáveis, com registro e autorização no consumidor.
