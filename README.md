# Flexus

An autonomous software factory. A deterministic runner coordinates tasks, roles and validation gates, while an LLM supervises as the conversational interface and coding agents (Codex CLI, Claude Code) execute. Work only moves forward when the gates pass.

Flexus grew out of the AI assisted methodology I used to build LocalLoop, and it built the Meeting Copilot (shade-assistant), a real time desktop meeting assistant.

Built by Andrey Viktor Kandauroff, Senior Mobile Engineer (Android/Kotlin, React Native), Curitiba, Brazil, remote. Profile: https://github.com/AndreyViktor

---

Detailed working documentation below is in Portuguese.

Plataforma local de engenharia e automação de desenvolvimento de software. O Runner determinístico coordena tarefas, e uma LLM supervisora é a interface conversacional. O Meeting Copilot é o primeiro consumidor.

## Executar a fase A

Requer Python 3.9 ou posterior para a CLI e os testes, e Git para os testes e a execução. Uma execução com agente também requer Codex CLI autenticado com suporte a `codex exec --approve-for-me`, além das autorizações aplicáveis.

```sh
python3 scripts/run-codex-tasks.py --dry-run
python3 scripts/run-codex-tasks.py --project-dir /caminho/do/consumidor --dry-run
```

O modo dry-run avalia o backlog e retorna o código do Runner sem iniciar o Codex. A fase A usa o contrato legado de Markdown. Os gates do consumidor continuam sendo executados pelo agente nessa versão.

## Executar o backlog do Flexus

Use o [workflow de dogfooding](docs/DOGFOODING.md) para executar o backlog em um checkout de desenvolvimento com um runtime fixado, usando Codex ou Claude Code.

Com `run --project-dir`, o mesmo runtime executa o ciclo por papéis no backlog de outro repositório, que fixa a versão em `flexus.yaml` e traz seu catálogo de gates. A [proposta para o Meeting Copilot](docs/PILOT.md) descreve a configuração e o checklist de release.

## Inspecionar a configuração

A CLI `python -m flexus_config --project-dir /caminho/do/consumidor` resolve e valida o contrato de configuração da fase B. Veja a instalação, as opções e o schema no [guia da configuração](docs/CONFIGURATION.md).

## Executar gates

O [guia de gates](docs/GATES.md) mostra como declarar o catálogo de um projeto e verificar uma entrega nas etapas task, feature e release.

## Documentação de trabalho

- [PRD](docs/PRD.md) e [arquitetura](docs/ARCHITECTURE.md)
- [Roadmap](docs/ROADMAP.md), [backlog](docs/TASKS.md), [especificações](docs/specs/README.md) e [handoff](docs/HANDOFF.md)
- [Workflow](docs/WORKFLOW.md), [metodologia](methodology/ENGINEERING-STANDARDS.md) e [playbook do piloto](docs/PILOT.md)

## Referência e histórico

- [Índice de decisões](docs/DECISIONS.md), [inventário da extração](docs/history/EXTRACTION.md) e [evidências da extração](docs/history/evidence/README.md)
- [Referências de mercado](docs/research/README.md)
