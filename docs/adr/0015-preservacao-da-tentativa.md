# ADR 0015 · Preservação da tentativa interrompida

**Estado:** proposto em T016, pendente de revisão.

Na retomada, o HEAD e os refs de aceites continuam sendo a fonte para verificar a etapa. O Runner grava as alterações da árvore e do índice como objetos Git locais em `refs/flexus/attempts/Txxx-N`. Conflitos de nome recebem um sufixo. A ref é publicada sem sobrescrever outra, verificada e associada ao papel pendente antes de limpar a árvore. A associação é opcional no estado 0.1.0. Ela serve para consulta no prompt e nunca reaplica o conteúdo. Horário de parada incerto ou alteração posterior exige confirmação no comando.

O harness herda o descritor do lock do ciclo. Isso protege o intervalo entre o lançamento e a gravação do PID e de sua identidade de início. O estado aceita esses dados como campos opcionais. A retomada recusa um processo registrado que continua ativo. O tratamento de sinais encerra e aguarda somente o filho aberto pelo próprio Runner.

O [guia de operação](../DOGFOODING.md#retomada) cobre a confirmação e a remoção manual. As [evidências](../evidence/T016.md) registram os limites.
