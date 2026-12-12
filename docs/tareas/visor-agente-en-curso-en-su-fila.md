# visor-agente-en-curso-en-su-fila

- Resultado: aceptada
- Rama: `fix/visor-agente-en-curso-en-su-fila`
- Camino: `completo`
- SHA base: `aa97ab26a9e81af41420d2b586aebd6db92e27a0`
- HEAD: `c7c059a9c8a59ad56b9ea21daa4ee792def569aa`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: un agente en curso aparece en su fila desde que arranca`
- Descripción: ``Mientras un agente trabaja (por ejemplo el implementer), el visor de trazas dibuja su sesión en la fila «Orquestador», deja vacía la fila del agente y la fila «Código (Python)» rellena ese tramo con «Python (otro) · en curso». Recién al terminar, la caja pasa a la fila correcta. Causa: traces_query.session_agents (board/traces_query.py) asocia una sesión principal (main:<session_id>) a su agente solo con el evento agent_run, que el coordinador escribe al terminar el agente (coordinator/launcher.py → RunTrace.agent). Propuesta: (1) para una sesión nueva el coordinador fija el id con `claude -p --session-id <uuid>` (sandbox/claude_command.claude_args); en una reanudación ya lo conoce por --resume; (2) antes de lanzar, el Launcher deja un evento agent_start (actor orchestrator) con agent, session_id, etapa e iteración (RunTrace, constante TRACE_KIND_AGENT_START en board/board.py); (3) session_agents usa agent_start para asignar la sesión a su fila desde el inicio y el agent_run final sigu…[recortado 87]``
- Issue: #53
- Criterio 1: ``claude_command.claude_args acepta un id de sesión nuevo y arma `--session-id <uuid>` (nunca junto con --resume); un id que no es UUID se rechaza con ValueError``
- Criterio 2: `Launcher.launch genera el UUID para una sesión nueva (o usa el de --resume) y deja un evento agent_start con agent, session_id, stage e iteration antes de lanzar el proceso`
- Criterio 3: `board/board.py define TRACE_KIND_AGENT_START y coordinator/run_trace.py lo reutiliza; el evento pasa por traces_redact como los demás`
- Criterio 4: `traces_query.session_agents asigna una sesión con solo agent_start a su agente; si hay agent_run, gana el agent_run`
- Criterio 5: `Con un agente en curso, la API de la cascada devuelve su carril como lane_kind agent con su agent_type (no orchestrator) y el carril code no cuenta ese tramo como hueco de Python`
- Criterio 6: `Una reanudación con --resume del implementer sigue en la misma fila como una nueva ronda`
- Criterio 7: `Trazas viejas sin agent_start dan el mismo resultado que hoy (prueba de regresión)`
- Criterio 8: `Pruebas de claude_command, launcher, run_trace y traces_query en TDD; suite completa en verde; README.md y AGENTS.md al día (R-09)`

## Qué se hizo
- `test(visor-agente-en-curso-en-su-fila-E1): 🔴 agent_start, --session-id y session_agents con agentes en curso`
- `feat(visor-agente-en-curso-en-su-fila-E1): 🟢 el agente en curso aparece en su fila desde que arranca`
- `chore(visor-agente-en-curso-en-su-fila-E1): versión 0.26.1`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/board.py`
- cambiado: `board/traces.js`
- cambiado: `board/traces_query.py`
- cambiado: `coordinator/agent_runner.py`
- cambiado: `coordinator/launcher.py`
- cambiado: `coordinator/run_trace.py`
- cambiado: `sandbox/claude_command.py`
- cambiado: `tests/review_support.py`
- cambiado: `tests/test_coordinator_agent_runner.py`
- cambiado: `tests/test_coordinator_launcher.py`
- cambiado: `tests/test_coordinator_run_trace.py`
- cambiado: `tests/test_sandbox_claude_command.py`
- cambiado: `tests/test_traces_query.py`

## Cómo verificarlo
- `python -m pytest tests/test_sandbox_claude_command.py tests/test_coordinator_agent_runner.py tests/test_coordinator_launcher.py tests/test_coordinator_run_trace.py tests/test_traces_query.py tests/test_traces_web.py`
- `python -m pytest --cov --cov-branch`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `ruff check board coordinator sandbox tests`

## Observaciones menores
- `reviewer`: ``R-04: dos docstrings que no se tocaron quedaron desactualizados. Siguen diciendo que una sesión sin `agent_run` es el carril del orquestador, pero ahora también basta un `agent_start` — `board/traces_query.py:447` (`_agent_lane`) y `board/traces_query.py:592` (`job_timeline`). Conviene cambiar «`agent_run`» por «`agent_start` o `agent_run`».``
- `reviewer`: `` `board/traces.js` no figuraba en `stage.files`; la compuerta `paths` lo marcó como fricción. El cambio es una sola etiqueta en `KIND_LABELS`, que exige la prueba `test_every_known_value_has_a_spanish_label`, y no toca el dibujo, así que respeta `out_of_scope` — `board/traces.js:127`. ``
- `reviewer`: `` `agent_start` se registra antes de que `claude_args` valide los argumentos. Si la validación falla, queda un `agent_start` sin `agent_run`. El plan ya cubre este riesgo: sin una fila en `sessions` no aparece ningún carril. Lo dejo anotado como contexto — `coordinator/launcher.py` (en `launch`). ``
- `test-reviewer`: `` `tests/test_coordinator_launcher.py::test_default_session_id_is_a_fresh_uuid_each_launch` falla en el 🔴 por un `ValueError` al desempaquetar una lista vacía, no por una aserción. Es válido porque la causa es que `agent_start` aún no se invoca, pero una aserción previa del tipo `len(starts) == 2` daría un mensaje de rojo más claro. ``
- `test-reviewer`: ``El bloque de evidencia del coordinador vino recortado (`[recortado 25748]`), así que no verifiqué la clasificación mecánica de las pruebas de `claude_args`, `run_trace` y `traces_query`. Las juzgué por el diff.``
- `test-reviewer`: `` `board/traces.js` quedó fuera de `stage.files` (fricción de la compuerta `paths`). El cambio es una etiqueta, que exige `test_every_known_value_has_a_spanish_label`, y está justificado. ``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 3.45 USD de 20.00 USD
- Tiempo: 620 s
- Agentes: 5