# Práticas de engenharia compartilhadas

- Preserve fronteiras claras, direção das dependências, composição explícita e uma fonte de verdade para cada estado. Extraia abstrações quando existir responsabilidade separada ou reuso comprovado.
- Valide dados nas fronteiras de processo, arquivo e rede. Versões de contrato devem ter testes de compatibilidade e erros claros. Normalize mensagens antes de registrar evidências e trate dados privados e segredos fora dos logs.
- Implemente a menor fatia que satisfaz o aceite. Preserve alterações humanas. Use dependências com propósito explícito e versões reprodutíveis. Mantenha testes e gates verificáveis localmente, sem depender de publicação.
- Mapeie testes a requisitos, contratos e riscos. Reutilize casos existentes. Teste transições, fronteiras e falhas observáveis. Use fixtures e mocks determinísticos, registrando que a evidência é simulada quando aplicável. Quando aceite exige hardware, serviços ou experiência real, registre as verificações pertinentes com autorizações.
- Registre resultado dos gates, evidências, limitações e commit local. Resolva gates falhos ou registre o bloqueio com ação concreta. Mudanças de arquitetura, contratos e políticas de segurança merecem ADR curto.
- Na evolução do Runner, adote TDD preferencial com RED que corresponda ao comportamento ausente, GREEN e regressão. Test Engineer e Reviewer avaliam redundância, fragilidade, lacunas e qualidade de asserções. Exceções e mudanças de testes de aceite precisam de justificativa registrada e revisão conforme o risco.
