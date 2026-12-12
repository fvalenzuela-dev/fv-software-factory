# trazas-ventana-contexto-real

- Resultado: aceptada
- Rama: `fix/trazas-ventana-contexto-real`
- Camino: `completo`
- SHA base: `457c91e18bbf7718a735f8fe48fa6f0bf8cc4866`
- HEAD: `2d86b863e62442a6abeea67ef98be87310267bf7`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Trazas: ventana de contexto real por modelo`
- Descripción: ``board/traces_context.py supone una ventana de 200 000 tokens para todo modelo salvo que el nombre lleve [1m]. claude-opus-5-5 y claude-sonnet-5-5 tienen 1 000 000 de tokens de ventana sin marca, así que el visor muestra un porcentaje de contexto unas 5 veces más alto (en la corrida visor-fila-codigo-python-20261212-140558 el explorer aparece con 39 % —78 696 tokens— cuando lo real es 7,9 %, y el planner con 53 % —10,6 % real). Propuesta: (1) fuente principal, la ventana que informa Claude Code: si la salida de `claude -p --output-format json` trae modelUsage.<modelo>.contextWindow, claude_command.parse_result la lee, RunTrace.agent la guarda en el evento agent_run y traces_query la usa para context_window; (2) respaldo, la tabla de traces_context.py corregida (familia 5.x y otros modelos de 1M con ventana 1 000 000; 200 000 solo para los que la tienen, como claude-haiku-4-5). board/ no importa coordinator/ ni sandbox/ (R-10): la ventana llega por el evento.``
- Issue: #48
- Criterio 1: `Un carril de claude-opus-5-5 o claude-sonnet-5-5 sin [1m] informa context_window 1 000 000 y su context_percent correcto`
- Criterio 2: `parse_result lee modelUsage.<modelo>.contextWindow (entero positivo; un valor de otro tipo, bool, negativo o enorme se ignora) y el evento agent_run lo guarda`
- Criterio 3: `Si el agent_run trae la ventana, traces_query usa esa; si no, la tabla corregida de traces_context; un modelo desconocido sigue dando context_percent null`
- Criterio 4: `claude-haiku-4-5 y los modelos 4.x sin [1m] siguen en 200 000; con [1m] siguen en 1 000 000`
- Criterio 5: `Datos viejos sin ventana guardada se leen igual que hoy salvo la corrección de la tabla (prueba de regresión)`
- Criterio 6: `Pruebas en rojo antes del cambio (tests/test_traces_context.py, tests/test_sandbox_claude_command.py, tests/test_coordinator_run_trace.py y las de traces_query); suite en verde salvo fallas previas; AGENTS.md y README.md al día (R-09)`

## Qué se hizo
- `test(trazas-ventana-contexto-real-E1): 🔴 ventana de contexto real por modelo`
- `fix(trazas-ventana-contexto-real-E1): 🟢 ventana de contexto real por modelo`
- `test(trazas-ventana-contexto-real-E1): revisión 1: casos límite de la ventana (caracterización)`
- `refactor(trazas-ventana-contexto-real-E1): 🔵 revisión 1: claude_command reutiliza traces_context.valid_window (R-10)`
- `chore(trazas-ventana-contexto-real-E1): versión 0.28.2`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/traces_context.py`
- cambiado: `board/traces_query.py`
- cambiado: `coordinator/agent_runner.py`
- cambiado: `coordinator/run_trace.py`
- cambiado: `sandbox/claude_command.py`
- cambiado: `tests/test_coordinator_agent_runner.py`
- cambiado: `tests/test_coordinator_run_trace.py`
- cambiado: `tests/test_sandbox_claude_command.py`
- cambiado: `tests/test_traces_context.py`
- cambiado: `tests/test_traces_query.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_context.py tests/test_sandbox_claude_command.py tests/test_coordinator_agent_runner.py tests/test_coordinator_run_trace.py tests/test_traces_query.py tests/test_trace_server.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<SHA base> --fail-under=80`
- `python -m pytest tests/test_plugin_docs.py`

## Observaciones menores
- `reviewer`: ``Siguen dos líneas de más de 120 caracteres en `board/traces_query.py`, en `:405` y `:481`, y las pruebas nuevas tienen líneas largas en `tests/test_sandbox_claude_command.py:476-477`. No hay linter configurado, así que solo es una sugerencia de legibilidad.``
- `test-reviewer`: ``T-12: el rojo débil de `test_agent_records_the_context_window_of_the_run` (el `TypeError` no nombra `context_window`) sigue como estaba. El commit rojo no se reescribe y no bloquea.``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 5.57 USD de 20.00 USD
- Tiempo: 651 s
- Agentes: 8