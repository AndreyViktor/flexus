# Piloto · Meeting Copilot

A entrada original `python3 scripts/run-codex-tasks.py` permanece disponível no consumidor. Após comprovar a paridade, a primeira integração oferece `python3 scripts/run-flexus-tasks.py` no checkout do Meeting Copilot. O wrapper usa o checkout Flexus irmão ou o caminho informado em `FLEXUS_DIR`, verifica o hash do script da fase A e encaminha flags, saída e status. O projeto de execução continua o checkout do Meeting Copilot por padrão.

```sh
python3 scripts/run-flexus-tasks.py --dry-run
FLEXUS_DIR=/caminho/do/flexus python3 scripts/run-flexus-tasks.py --dry-run
python3 scripts/run-flexus-tasks.py --tasks Tnnn --dry-run
```

Substitua Tnnn por um ID válido e elegível. Enquanto T038 estiver bloqueada sem espera humana, a CLI encerra a seleção pelo contrato legado. Para voltar à entrada anterior, use `scripts/run-codex-tasks.py`. Para avançar de versão, valide a alteração de pin em conjunto com a configuração do projeto e a regressão da CLI.

`npm run verify` continua a referência de compatibilidade. Na fase F, compare um conjunto equivalente de tarefas, com os mesmos critérios e condições documentados. Registre tarefa, provedores/modelos, duração, tokens quando disponíveis, repetição, intervenções, resultado e motivos de exclusão. Distinga simulação de execução real. Checklist de release deve incluir gates do npm, Swift, Electron e ensaios físicos de mic/sistema, STT e UX quando aplicáveis, com registro e autorização no consumidor.
