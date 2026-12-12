# acotar-prompt-test-reviewer

- Resultado: aceptada
- Rama: `feature/acotar-prompt-test-reviewer`
- Camino: `completo`
- SHA base: `555cae500895d7deeba0dc0411cadf2464df8af5`
- HEAD: `b35b71d9b6cdc8689f937c184e2c22d415aaa295`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Test-reviewer: sacar la medición manual a un archivo aparte y acotar el prompt`
- Descripción: `Acotar el prompt del test-reviewer (agents/test-reviewer.md, unas 205 líneas y ~24 KB: hoy es lo más pesado que carga un agente, después de adelgazar AGENTS.md). (1) Mover el procedimiento de medición manual (sección 0, paso 3: extracción, principio de origen del código resuelto dentro de la copia extraída, tabla de dependencias de Python, Node, .NET, Java y Go, limpieza y alternativa de worktree) a un archivo aparte, por ejemplo una referencia dentro de skills/testing-standards/ (la ubicación la decide el plan); el prompt indica leerlo solo cuando el encargo dice «no medida» o no trae la suite o la evidencia del rojo y del verde. (2) No repetir la compuerta TDD: quitar los pasos 1 y 2 de la sección 0 (orden de commits, base ancestro de HEAD, 🔴 solo con pruebas) y sus bloqueantes, que ya cubren gates.check_tdd y check_untouched; conservar el juicio del rojo (pasos 3 y 5 con la evidencia del encargo). (3) Quitar restos: «Usar en paralelo con el reviewer» en description (van en serie des…[recortado 1023]`
- Issue: #10
- Criterio 1: `agents/test-reviewer.md queda entre 90 y 125 líneas.`
- Criterio 2: `El procedimiento de medición manual (extracción, origen del código, tabla de dependencias, limpieza, worktree) vive en un archivo aparte enlazado desde el prompt, y el prompt indica leerlo solo cuando la suite o la evidencia vienen «no medida» o no vienen.`
- Criterio 3: `El prompt ya no pide verificar el orden de los commits, que el 🔴 tenga solo pruebas ni que la base sea ancestro de HEAD.`
- Criterio 4: `El prompt ya no dice «en paralelo», «pídelo», «etapa anterior» ni «una vez por plan», y no trae la sección «## Tiempos» ni la medición con date +%s.`
- Criterio 5: `Conserva las secciones T-01 a T-09, mutación, carga solo local, re-revisión, calibración de confianza y contrato de veredicto; las pruebas de tests/test_plugin_docs.py que amarran frases con coordinator/briefs.py siguen pasando sin debilitarse.`
- Criterio 6: `La suite completa pasa.`
- Criterio 7: `AGENTS.md (catálogo y skills compartidas), README.md y el detalle en docs/ quedan al día (R-09).`

## Qué se hizo
- `test(acotar-prompt-test-reviewer-E1): 🔴 fijar el tope y el contenido del prompt del test-reviewer y su referencia de medición`
- `feat(acotar-prompt-test-reviewer-E1): 🟢 acotar el prompt del test-reviewer y mover la medición manual a una referencia`
- `docs(acotar-prompt-test-reviewer-E1): revisión 1: corregir la referencia al paso del verde del test-reviewer`
- `chore(acotar-prompt-test-reviewer-E1): versión 0.32.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `agents/test-reviewer.md`
- cambiado: `docs/coordinador.md`
- cambiado: `skills/testing-standards/SKILL.md`
- cambiado: `skills/testing-standards/medicion-manual.md`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `python -m pytest tests/test_plugin_docs.py`
- `python -m pytest`
- `wc -l agents/test-reviewer.md`
- `grep -nE 'en paralelo|pídelo|etapa anterior|una vez por plan|## Tiempos|date \+%s|is-ancestor' agents/test-reviewer.md (sin resultados)`

## Observaciones menores
- `reviewer`: ``Siguen sin cambios las observaciones menores de la ronda anterior: el recorte «preguntas, explicaciones, git» en `AGENTS.md:37`, las tres frases de la re-revisión que no quedaron en `agents/test-reviewer.md:66-73`, la falta de remisión a la referencia para el build en `agents/test-reviewer.md:50` y el literal repetido de `MANUAL_MEASUREMENT_FILE` en `tests/test_plugin_docs.py`. Las respuestas del `implementer` son razonables y ninguna de estas observaciones bloquea.``
- `test-reviewer`: ``T-12: las pruebas `test_test_reviewer_prompt_keeps_the_required_phrases[no medida]`, `[no viene]` y `[git stash]` pasan en el rojo. El `implementer` las justificó como pruebas de caracterización de frases que el prompt ya tenía. Acepto la justificación — `tests/test_plugin_docs.py`.``
- `test-reviewer`: ``T-02: las pruebas verifican con `in` y `not in` que haya o no ciertas frases. Fijan el contrato del prompt, pero no detectan que el contenido movido a `medicion-manual.md` cambie de sentido — `tests/test_plugin_docs.py`.``
- `test-reviewer`: ``El tope `TEST_REVIEWER_MAX_LINES = 125` deja solo 1 línea de margen sobre las 124 actuales, así que cualquier ajuste futuro del prompt romperá la prueba.``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 4.12 USD de 20.00 USD
- Tiempo: 968 s
- Agentes: 8