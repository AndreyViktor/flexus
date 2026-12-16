# 0019 · versão 0.2.0 do handoff

**Estado.** Proposto.

**Contexto.** O parecer 0.1.0 descreve um achado só por arquivo, problema e correção, e não avalia cada critério. A qualidade da revisão não é mensurável.

**Decisão.** Criar `schemas/handoff-0.2.0.schema.json` ao lado do `0.1.0`, sem alterá-lo. `read_handoff` escolhe o schema pelo campo `version`, e o histórico `0.1.0` continua legível. A gravidade `note` registra observação que não impede a aprovação; qualquer achado acima de `note` exige `changes_requested`.

**Consequências.** Uma sessão nova passa a gravar `0.2.0` após a promoção de um runtime com esta versão, e uma sessão que grava `0.1.0` é recusada. Um plano `0.1.0` aceito antes da promoção recebe `C1`, `C2`... pela posição. O Runner confere os critérios e os achados anteriores contra o plano e a revisão anterior, mas valida só forma e coerência, não o mérito da classificação. O evento `review` guarda só contagens, e os eventos passam à versão `0.2.0`.
