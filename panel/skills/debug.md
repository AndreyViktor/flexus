title: Investigar erro
hint: Encontra a causa de uma falha antes de propor correção
verbs: investig, depur, debug, corrija, conserte, diagnosti
words: erro, *error, *exception, bug, falh, quebr, trav, traceback, stack trace, nao funciona, nao abre, nao roda, nao aparece, deu errado, regress, reprov, recus, parou, sumiu, aconteceu, causa
model: reasoning
effort: high
---
Find the cause of the failure before proposing a fix. When dados_do_painel names a cycle, a gate or a task, start from it. State the observed symptom, trace it in the code from the message or the test to the first wrong value, and list the hypotheses you discarded with the evidence. If the cause is not proven, name the single check that would decide it. Then give the smallest fix and the test that fails before it.
