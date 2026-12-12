# trazas-pasos-coordinador-con-duracion

- Resultado: aceptada
- Rama: `feature/trazas-pasos-coordinador-con-duracion`
- Camino: `completo`
- SHA base: `ad5fa93317e4fc8604a61edcbfe5bd7697790513`
- HEAD: `25b5916f268ad0e00b7ac5e28854b6372f45e27c`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Trazas: pasos del coordinador con inicio y fin (y su API)`
- Descripción: ``Primera parte de #31 (partida porque el plan completo tocaba 26 archivos y el `implementer` superó el tope de 15 minutos). ## Qué Que cada paso del coordinador en Python quede en `traces.db` con **inicio y fin**, no solo como instante, y que la API lo exponga. ## Alcance - Un evento de paso con duración (nombre, inicio, fin, resultado `ok|failed`, detalle corto), con actor `orchestrator`, para: crear la rama, medir la suite en la base, cada compuerta (TDD, rutas, tamaño, repo intacto), medir la suite y la evidencia rojo/verde en HEAD, `combine`, resumen, commit de versión, push y PR. - `traces_query` y `/api/jobs/<id>/timeline` (o una ruta ya existente) devuelven los pasos; `/api/jobs/<id>/stats` informa el tiempo de Python y el de agentes. - Fuera de alcance: la preparación del contenedor en el lanzador (va en otra issue).``
- Issue: #39
- Criterio 1: ``Cada paso listado deja un evento con inicio y fin en `traces.db`, con actor `orchestrator`, pasando por `traces_redact` (`S-01`).``
- Criterio 2: `La API devuelve los pasos con inicio, fin y resultado, sin rutas nuevas fuera de la lista blanca.`
- Criterio 3: `` `/api/jobs/<id>/stats` informa el tiempo de Python y el de agentes de la corrida. ``
- Criterio 4: ``Los eventos `phase` y `gate` actuales y los datos viejos se siguen leyendo igual.``
- Criterio 5: ``Pruebas nuevas en rojo antes del cambio; suite completa en verde; `AGENTS.md` y `README.md` al día (`R-09`).``

## Qué se hizo
- `test(trazas-pasos-coordinador-con-duracion-E1): 🔴 eventos step del coordinador, steps del carril code y time_split`
- `feat(trazas-pasos-coordinador-con-duracion-E1): 🟢 pasos del coordinador con inicio, fin y duración, y time_split en la API`
- `test(trazas-pasos-coordinador-con-duracion-E1): 🔴 revisión 1: detalle del paso pull_request y reloj que falla`
- `fix(trazas-pasos-coordinador-con-duracion-E1): 🟢 revisión 1: el paso pull_request guarda el motivo de gh`
- `chore(trazas-pasos-coordinador-con-duracion-E1): versión 0.21.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/board.py`
- cambiado: `board/stats.js`
- cambiado: `board/traces.js`
- cambiado: `board/traces_query.py`
- cambiado: `board/traces_stats.py`
- cambiado: `coordinator/closing.py`
- cambiado: `coordinator/review_cycle.py`
- cambiado: `coordinator/review_round.py`
- cambiado: `coordinator/run_flow.py`
- cambiado: `coordinator/run_trace.py`
- cambiado: `tests/review_support.py`
- cambiado: `tests/test_coordinator_closing.py`
- cambiado: `tests/test_coordinator_review_cycle.py`
- cambiado: `tests/test_coordinator_review_round.py`
- cambiado: `tests/test_coordinator_run_flow.py`
- cambiado: `tests/test_coordinator_run_trace.py`
- cambiado: `tests/test_trace_server.py`
- cambiado: `tests/test_traces_query.py`
- cambiado: `tests/test_traces_stats.py`

## Cómo verificarlo
- `python -m pytest tests/test_coordinator_run_trace.py tests/test_coordinator_review_cycle.py tests/test_coordinator_review_round.py tests/test_coordinator_closing.py tests/test_coordinator_run_flow.py tests/test_traces_query.py tests/test_traces_stats.py tests/test_trace_server.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `python -m pytest tests/test_plugin_docs.py`

## Observaciones menores
- `reviewer`: ``En la rama `opened is None`, la asignación `url, reasons = None, ()` no se usa, porque la función retorna antes en el `if opened is None` siguiente. No causa errores; se podría simplificar unificando los dos `if opened is None` — `coordinator/closing.py:543`.``
- `reviewer`: ``De la ronda anterior quedan dos puntos sin cambios, con la justificación del implementer, que acepto. Ninguno bloquea: - `board/stats.js` y `board/traces.js` siguen fuera de `stage.files`. - `red_green` sigue sin `note` de estado.``
- `reviewer`: ``La prueba de caracterización del reloj que falla (`tests/test_coordinator_run_trace.py:488`) cubre el `except Exception` de `_record_step` que pidió el `test-reviewer`.``
- `test-reviewer`: `` `tests/review_support.py:133` (rama `record_errors=False` de `FakeTrace`) sigue sin cubrir. Es un doble de pruebas, sin impacto en producción. ``
- `test-reviewer`: `` `ruff` no se pudo correr en el entorno del implementer. Queda sin verificar y lo cubre el `reviewer`. ``

## Costo
- Gasto: 7.89 USD de 20.00 USD
- Tiempo: 1090 s
- Agentes: 8