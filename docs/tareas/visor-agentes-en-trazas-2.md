# visor-agentes-en-trazas-2

- Resultado: aceptada
- Rama: `feature/visor-agentes-en-trazas-2`
- Camino: `completo`
- SHA base: `df344f304d28c507f7f8292d1d1efd83b510c962`
- HEAD: `15d57ee21be7ed6f133b469e1d3952512279c02b`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: quitar la pestaña «Tablero» y mostrar los agentes en las trazas (coordinador como «Código»)`
- Descripción: `Issue #5 de GitHub (kuroroluzbell/fv-software-factory). Dos cambios en el visor web (board/trace_server.py, board/dashboard.html, board/traces.js, board/traces_query.py): 1) Quitar la pestaña «Tablero» (tab-board / panel-board), que lee board.json; quedan solo Trazas y Estadísticas, y «Trazas» pasa a ser la vista inicial. 2) Mostrar en la cascada de trazas a cada agente por su nombre (explorer, planner, implementer, reviewer, test-reviewer) y al coordinador como «Código», no como «Orquestador». Por qué: en la fábrica cada agente corre como sesión propia (claude -p --agent fabrica:<nombre>); el hook capture_trace.py ve cada una como sesión principal y la cascada muestra todo como carriles «Orquestador» bajo «Sesión principal». El orquestador ya no es un agente: es el coordinador en Python (coordinator/run_flow.py); su actividad (fases, compuertas, lanzamientos) debería aparecer como «Código». La pestaña «Tablero» no aporta en la fábrica. Pistas: el coordinador deja un evento agent_run p…[recortado 379]`
- Criterio 1: `El visor ya no muestra la pestaña «Tablero»; «Trazas» es la pestaña inicial y «Estadísticas» sigue funcionando.`
- Criterio 2: `En una corrida de la fábrica, la cascada muestra un carril por agente con su nombre (explorer, planner, implementer, reviewer, test-reviewer), con sus herramientas, tiempos y tokens, y no como «Orquestador».`
- Criterio 3: `La actividad del coordinador en Python (fases y compuertas) aparece en un carril o grupo llamado «Código».`
- Criterio 4: `Una sesión principal sin agent_run asociado (datos viejos o el harness interactivo) se sigue mostrando como hoy, sin romper el visor.`
- Criterio 5: `La lista blanca de rutas y la seguridad del servidor no cambian (S-01); si /board.json deja de servirse, las pruebas lo reflejan.`
- Criterio 6: `Hay pruebas nuevas para el mapeo sesión → agente y para el carril «Código», y la suite completa pasa.`
- Criterio 7: `AGENTS.md y README.md quedan al día (R-09).`

## Qué se hizo
- `test(visor-agentes-en-trazas-2-E1): 🔴 agentes por sesión, carril Código y visor sin pestaña Tablero`
- `feat(visor-agentes-en-trazas-2-E1): 🟢 agentes por sesión y carril Código en la cascada, visor sin pestaña Tablero`

## Archivos
- cambiado: `AGENTS.md`
- cambiado: `README.md`
- cambiado: `board/board.py`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `board/traces_query.py`
- cambiado: `board/traces_stats.py`
- cambiado: `coordinator/run_trace.py`
- cambiado: `tests/test_coordinator_run_trace.py`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_traces_query.py`
- cambiado: `tests/test_traces_stats.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_query.py tests/test_traces_stats.py tests/test_traces_web.py tests/test_dashboard_html.py tests/test_stats_web.py tests/test_trace_server.py tests/test_trace_server_traces.py tests/test_coordinator_run_trace.py tests/test_plugin_docs.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`

## Observaciones menores
- `reviewer`: `` PY-03: a la docstring de `_agent_lane`, que cambió de firma, le faltan las secciones `Args:` y `Returns:`; el nuevo parámetro `sessions` solo aparece descrito en prosa. — `board/traces_query.py:416-427` ``
- `reviewer`: `` R-05/R-07: la nueva `codeEventText` repite el literal `"es"` en `toLocaleTimeString`, en vez de una constante como `LOCALE` de `stats.js`. El mismo literal ya estaba en otras dos líneas de `traces.js`. — `board/traces.js:595` ``
- `reviewer`: `` R-10 (coincidencia trivial): `codeEventText` repite en una línea el armado del texto de etapa de `renderEvents`. Se podría sacar a un helper. — `board/traces.js:533` y `:597` ``
- `reviewer`: `` `paintCodeEvents` filtra los eventos solo por tipo (`phase`/`gate`), mientras que `code_lane` exige además el actor `orchestrator`. Hoy no se nota, porque solo el coordinador escribe esos eventos. — `board/traces.js:606` ``
- `reviewer`: `` El texto `TEXT_SHARED_NOTE` («Los tokens y la duración del orquestador…») sigue diciendo «orquestador», cuando el visor ya muestra «código» para ese actor. — `board/traces.js:125` ``
- `test-reviewer`: ``T-02: las pruebas de `traces.js` y `dashboard.html` en `tests/test_traces_web.py` y `tests/test_dashboard_html.py` verifican texto del código fuente con expresiones regulares, no comportamiento en un navegador. Detectan la ausencia de un símbolo, pero no un fallo de lógica en `paintCodeEvents` o `selectAgent`. Es la convención del proyecto.``
- `test-reviewer`: ``T-12: cinco pruebas nuevas o modificadas pasan en el rojo (listadas arriba). Conviene que el informe del `implementer` las declare como de caracterización.``
- `test-reviewer`: `` `ruff` no estaba instalado, así que no se corrió el linter ni el formato. ``

## Costo
- Gasto: 4.74 USD de 20.00 USD
- Tiempo: 774 s
- Agentes: 5