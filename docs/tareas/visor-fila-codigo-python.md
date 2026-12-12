# visor-fila-codigo-python

- Resultado: aceptada
- Rama: `feature/visor-fila-codigo-python`
- Camino: `completo`
- SHA base: `09fd3cf6b54d4b6f15989a970d775eb77b11ffc7`
- HEAD: `e62460801ce9d25ccf34ccff6ce84c1566e7bda7`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Visor: fila «Código (Python)» con los pasos del coordinador y su tiempo`
- Descripción: ``## Qué Agregar en la grilla tipo calendario (#33) una fila **Código (Python)**, arriba de los agentes, con una caja chica por cada paso del coordinador y del lanzador. ## Diseño - Cada caja: ✓ / ✗, nombre corto del paso (preparar contenedor, rama, suite base, compuertas, suite HEAD, evidencia, combinar, versión, resumen, push, PR) y su duración; al pasar el mouse o hacer clic, qué verificó y por qué devolvió o falló. - Los tramos en que no corre ningún agente ni un paso medido se pintan como «Python (otro)», para que la suma cierre con la duración total. - En el encabezado: **tiempo de Python** y **tiempo de agentes**, con su % del total. - Reemplaza al carril sintético «Código» actual (`traces_query.code_lane`). Contexto actual en main: la grilla tipo calendario ya existe (#33, PR #47); los pasos del coordinador con inicio y fin son eventos `step` (#39, `coordinator/run_trace.py`) y la API trae `time_split` (tiempo de Python y de agentes) en `/api/jobs/<id>/stats`; la preparación de…[recortado 135]``
- Issue: #34
- Criterio 1: `La fila «Código (Python)» se ve desde el inicio de la corrida, arriba de los agentes.`
- Criterio 2: `Cada paso con inicio y fin se dibuja con su duración real; uno en curso se ve en curso.`
- Criterio 3: `El encabezado muestra tiempo de Python y de agentes, y su suma coincide con la duración de la corrida.`
- Criterio 4: `Datos viejos sin pasos con duración siguen mostrándose (como marcas puntuales).`
- Criterio 5: ``Pruebas en `tests/test_traces_web.py`; `README.md` y `AGENTS.md` al día (`R-09`).``

## Qué se hizo
- `test(visor-fila-codigo-python-E1): 🔴 fila «Código (Python)» del visor`
- `feat(visor-fila-codigo-python-E1): 🟢 fila «Código (Python)» en la grilla del visor`
- `test(visor-fila-codigo-python-E1): 🔴 revisión 1: elegir otra corrida limpia el paso elegido`
- `fix(visor-fila-codigo-python-E1): 🟢 revisión 1: limpiar el paso elegido al cambiar de corrida o de hash`
- `test(visor-fila-codigo-python-E1): revisión 1: pruebas con node de la lógica de la fila de código (caracterización)`
- `chore(visor-fila-codigo-python-E1): versión 0.24.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_web.py tests/test_dashboard_html.py tests/test_traces_query.py tests/test_trace_server.py tests/test_traces_stats.py tests/test_plugin_docs.py -q`
- `python -m pytest -q`

## Observaciones menores
- `reviewer`: ``Cuatro helpers de prueba nuevos no tienen docstring, aunque los demás sí: `summary`, `split`, `boxes` y `step`. Ver `tests/test_traces_web.py:1218`, `:1253`, `:1278` y `:1284`.``
- `reviewer`: `` `run_code_row` extrae cada constante con `re.search(...).group(0)`. Si se renombra una constante, la prueba fallará con un `AttributeError` poco claro en lugar de un mensaje que diga qué constante falta. Ver `tests/test_traces_web.py:1201`. ``
- `reviewer`: ``Siguen pendientes tres menores de la ronda anterior: - El tooltip de una caja de paso no muestra el `detail` (`board/traces.js:893-904`). - `String(detail.checked)` muestra mal un `checked` que no sea texto (`board/traces.js:~806`). - En una marca puntual, `TEXT_ARIA_STEP` anuncia `0 s` (`buildStepBox`).``
- `reviewer`: ``El linter (`ruff`) no se pudo verificar sobre el archivo de pruebas porque no está instalado.``
- `test-reviewer`: `` `mergeIntervals` no tiene prueba directa. La mutación `<=` → `<` sobrevive, y el `implementer` la justifica como equivalente: unir intervalos que solo se tocan no cambia ni los huecos ni los segundos. — `board/traces.js`. ``
- `test-reviewer`: `` `ruff` no está instalado en el entorno, así que el linter y el formato no se verificaron. Tampoco pude confirmarlo yo. ``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 6.45 USD de 20.00 USD
- Tiempo: 852 s
- Agentes: 8