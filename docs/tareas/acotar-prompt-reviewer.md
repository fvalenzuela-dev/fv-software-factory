# acotar-prompt-reviewer

- Resultado: aceptada
- Rama: `feature/acotar-prompt-reviewer`
- Camino: `completo`
- SHA base: `31149ec1cfd4cae66edb585149a44ad1b7aa5f7c`
- HEAD: `5356740a2b4846ac26ecdd12592ef3b29073a8b3`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Reviewer: actualizar y acotar el prompt (revisores en serie, sin repetir la compuerta TDD, sin persona en el ciclo)`
- Descripción: `Actualizar y acotar el prompt del reviewer (agents/reviewer.md, 141 líneas, ~12 KB; es el agente más caro, opus). Tiene reglas del harness interactivo que ya no aplican en la fábrica y repite controles que el coordinador ya hace. Cambios: (1) Revisores en serie: el prompt dice que no corra las pruebas porque «chocarían» con el test-reviewer; desde D11 van en serie (coordinator/review_round.py); se mantiene la regla de no correr la suite cuando participa el test-reviewer, con la razón correcta: no duplicar trabajo. (2) No repetir la compuerta TDD: en la «Revisión liviana (camino directo)» quitar los controles 1 y 2 (🔴 antes del 🟢, 🔴 solo con pruebas), que ya verifica gates.check_tdd, y dejar solo lo que requiere criterio: que las pruebas ejerciten el comportamiento pedido con aserciones reales (T-02); lo mismo con el control de historia de la sección 1 (convención de commits, rama protegida, base ancestro de HEAD), que ya cubren check_tdd y check_untouched. (3) Sin persona en el ciclo: …[recortado 911]`
- Issue: #8
- Criterio 1: `agents/reviewer.md queda entre 80 y 105 líneas.`
- Criterio 2: `El prompt ya no dice que las pruebas «chocarían», no pide el número de etapa y no trae el caso «Si el proyecto no usa git» ni la mención a «D8».`
- Criterio 3: `Explica que en la fábrica REVISIÓN MANUAL termina la corrida como no aceptada (manual_review).`
- Criterio 4: `La revisión liviana y la sección 1 ya no repiten los controles de orden, contenido y convención de los commits, rama protegida ni base ancestro de HEAD que hacen check_tdd y check_untouched, y conserva el de aserciones reales (T-02).`
- Criterio 5: `Conserva las tres dimensiones, R-09 sin código, «no confíes en el reporte del implementer», la re-revisión incremental, los casos de REVISIÓN MANUAL, la tabla de confianza y el bloque del contrato de veredicto.`
- Criterio 6: `Las pruebas de tests/test_plugin_docs.py que dependan del texto se ajustan sin debilitarse y la suite completa pasa.`
- Criterio 7: `AGENTS.md, README.md y docs/ quedan al día si describen algo que cambió (R-09).`

## Qué se hizo
- `test(acotar-prompt-reviewer-E1): 🔴 pruebas de longitud y frases del prompt del reviewer`
- `feat(acotar-prompt-reviewer-E1): 🟢 acotar el prompt del reviewer`
- `chore(acotar-prompt-reviewer-E1): versión 0.36.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `agents/reviewer.md`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `python3 -m pytest tests/test_plugin_docs.py -q`
- `python3 -m pytest -q`
- `wc -l agents/reviewer.md`

## Observaciones menores
- `reviewer`: `` R-09: la entrada del CHANGELOG dice «de 141 a unas 95 líneas», pero el prompt quedó en 104. Se puede corregir escribiendo «de 141 a 104 líneas». — `CHANGELOG.md:9` ``
- `reviewer`: `` En el bloque del formato, los dos ejemplos (✅ y ❌) quedaron en una sola viñeta. Eso puede llevar a que el revisor junte varios criterios en una línea; con una viñeta por línea se lee mejor. — `agents/reviewer.md:90` ``
- `reviewer`: `` La revisión liviana ya no menciona los casos especiales de `T-12` (refactor puro y caracterización). Es un riesgo que el plan aceptó: su justificación queda a criterio del revisor dentro de «cumple lo pedido». — `agents/reviewer.md:44` ``
- `test-reviewer`: `` `tests/test_plugin_docs.py:1119` — El rango de longitud (80 a 105) deja un margen de solo un renglón sobre las 104 líneas actuales. Es un acoplamiento frágil, pero explícito y consistente con las pruebas del `test-reviewer`. ``
- `test-reviewer`: `` `tests/test_plugin_docs.py:1141` — Las frases requeridas `README.md`, `AGENTS.md`, `docs/` y `T-02` son tan cortas que pueden aparecer en otro contexto del prompt. Su poder de detección es débil si se borra solo la regla correspondiente. Conviene anclarlas a una frase más específica. ``
- `test-reviewer`: `` `tests/test_plugin_docs.py:1143` — `test_reviewer_prompt_keeps_the_required_phrases` y las pruebas de frases retiradas dependen de redacción literal, con el riesgo habitual de ser frágiles ante reformulaciones legítimas. ``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 1.70 USD de 20.00 USD
- Tiempo: 629 s
- Agentes: 5