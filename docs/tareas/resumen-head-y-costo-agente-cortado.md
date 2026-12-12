# resumen-head-y-costo-agente-cortado

- Resultado: aceptada
- Rama: `fix/resumen-head-y-costo-agente-cortado`
- Camino: `completo`
- SHA base: `ad5fa93317e4fc8604a61edcbfe5bd7697790513`
- HEAD: `91aa3953895dc89771008b156661a0b3313b271f`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Fábrica: resumen con HEAD equivocado y costo asumido de un agente cortado`
- Descripción: ``## Qué pasó En la corrida `trazas-pasos-coordinador-20261212-122631` (#31) el `implementer` llegó al tope de 900 s (`timeout` con código 124) después de hacer 3 commits 🔴. Aparecieron dos fallas del coordinador: 1. **HEAD equivocado en el resumen:** `docs/tareas/trazas-pasos-coordinador.md` dice `HEAD` = SHA base, aunque la rama tiene los 3 commits del `implementer`. El fin por `implementer_failed` usa el SHA base en vez de leer el `HEAD` real. 2. **Costo asumido igual al presupuesto restante:** sin salida legible, `spending.agent_cost` cae en `assumed` y cobra todo lo entregado (18,67 USD), así que la corrida queda en 20 de 20 USD aunque el gasto real fue probablemente menor; eso además impide cualquier reintento.``
- Issue: #41
- Criterio 1: ``Toda corrida que termina después de lanzar al `implementer` informa en el resumen y en `CloseOutcome` el `HEAD` real de la rama.``
- Criterio 2: ``Un agente cortado por tiempo sin salida legible estima su costo con lo que se pueda leer (por ejemplo, el uso del transcript de la sesión o los tokens que capturó `capture_trace.py`) y solo usa el tope entregado si no hay ningún dato; el resumen dice cuándo el costo es estimado o asumido.``
- Criterio 3: ``El resumen dice explícitamente «cortado por el tope de tiempo del agente» en vez de solo `unreadable_output` cuando el código es el del `timeout`.``
- Criterio 4: ``Pruebas nuevas en rojo antes del cambio; suite en verde; `AGENTS.md` al día (`R-09`).``

## Qué se hizo
- `test(resumen-head-y-costo-agente-cortado-E1): 🔴 HEAD real, código 124, costo por sesión y líneas de costo`
- `test(resumen-head-y-costo-agente-cortado-E1): 🔴 revisión del texto del timeout en pruebas existentes`
- `fix(resumen-head-y-costo-agente-cortado-E1): 🟢 HEAD real al terminar el ciclo y costo estimado de un agente cortado`
- `chore(resumen-head-y-costo-agente-cortado-E1): versión 0.20.2`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `coordinator/agent_runner.py`
- cambiado: `coordinator/launcher.py`
- cambiado: `coordinator/review_cycle.py`
- cambiado: `coordinator/session_usage.py`
- cambiado: `coordinator/spending.py`
- cambiado: `coordinator/summary.py`
- cambiado: `sandbox/claude_command.py`
- cambiado: `tests/test_coordinator_agent_runner.py`
- cambiado: `tests/test_coordinator_launcher.py`
- cambiado: `tests/test_coordinator_review_cycle.py`
- cambiado: `tests/test_coordinator_session_usage.py`
- cambiado: `tests/test_coordinator_spending.py`
- cambiado: `tests/test_coordinator_summary.py`

## Cómo verificarlo
- `python -m pytest tests/test_coordinator_agent_runner.py tests/test_coordinator_spending.py tests/test_coordinator_session_usage.py tests/test_coordinator_launcher.py tests/test_coordinator_review_cycle.py tests/test_coordinator_summary.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `mutmut sobre una copia de coordinator/spending.py y coordinator/session_usage.py con tests/test_coordinator_spending.py y tests/test_coordinator_session_usage.py como runner (PY-07)`

## Observaciones menores
- `reviewer`: `` `R-10`: `_connect` repite casi lo mismo que `trace_server.open_database`/`open_readonly`, que arman la URI `file:{path}?mode=ro` con `quote` y un timeout (`coordinator/session_usage.py:20,63-69` y `board/trace_server.py:50,242-262`). La diferencia, rechazar enlaces con `lstat`, está justificada y el bloque es corto. Se podría unificar en `board/` con una opción para no seguir enlaces. ``
- `reviewer`: ``Con `--resume`, el transcript de la sesión acumula los turnos de los lanzamientos anteriores, que ya se cobraron (`coordinator/session_usage.py:76-78` con `traces_tokens.read_usage` desde el offset 0). El costo `session` de un agente reanudado y cortado puede contar dos veces esos tokens. Es una sobreestimación, coherente con no subestimar, y casi siempre menor que el tope `assumed`. Se podría acotar con `min(session_cost, allowance)` o leer solo desde el tamaño del transcript al lanzar.``
- `reviewer`: `` `read_usage` se llama con `include_sidechain=False`, así que no cuenta los tokens de los sub-agentes que haya lanzado el agente cortado y la estimación puede quedar corta (`coordinator/session_usage.py:88`). La tarifa máxima lo compensa solo en parte. ``
- `test-reviewer`: ``T-02: sobreviven mutantes que cambian el `session_id` devuelto cuando se pasa `resume` y el índice del modelo en `_from_agent`. Faltan aserciones sobre `session_id` y `model` leídos del agente — `coordinator/session_usage.py:~76` y `~101`.``
- `test-reviewer`: ``T-04: falta una prueba que verifique que un `OSError` en `os.lstat` (archivo inexistente) devuelve `None`. Hoy sobrevive el mutante `return True` — `coordinator/session_usage.py:~56`.``
- `test-reviewer`: ``No hay una prueba que falle si la base se abre sin `uri=True`, así que la apertura en solo lectura queda sin verificar — `coordinator/session_usage.py:~65`.``

## Costo
- Gasto: 4.49 USD de 20.00 USD
- Tiempo: 859 s
- Agentes: 5