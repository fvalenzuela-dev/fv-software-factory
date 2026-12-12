# visor-cajas-crecen-en-vivo

- Resultado: aceptada
- Rama: `fix/visor-cajas-crecen-en-vivo`
- Camino: `completo`
- SHA base: `fa90c0c97ac3174ec91b39c74e06c27ae63666a2`
- HEAD: `2f24e1c3196f61f9ec490459103f9be71a538d1e`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: cajas que crecen desde su inicio real y modelo y contexto en vivo`
- Descripción: `En la cascada del visor de trazas (board/traces.js: buildRoundBox, stepBoxes, buildCodeRow, uncoveredGaps, buildScale y buildRowHeader; board/dashboard.html) hay tres problemas mientras una corrida está en curso. (1) Las cajas de ronda de agente y las de la fila «Código» tienen un ancho mínimo (ROUND_MIN_WIDTH y el de los pasos) y, si no caben antes del borde derecho, se empujan a la izquierda (x = min(inicio, borde − ancho)): una caja recién empezada aparece pegada al borde, se desplaza sin crecer con cada actualización y tapa a la caja anterior (por ejemplo el paso en curso «Python (otro)» queda encima del paso «repo intacto» anterior). Además los pasos de Python de milisegundos (untouched, tdd, paths, size, repo_untouched) reciben el ancho mínimo y se tapan entre sí. (2) En una caja angosta se pierde el titular (estado y fase) y solo queda el reloj y la descripción cortada. (3) El encabezado de la fila del agente que está corriendo muestra «—» en modelo y contexto y un logo de model…[recortado 1093]`
- Criterio 1: `Mientras una ronda o un paso está en curso, su caja empieza en la x de su inicio real y su ancho es proporcional a su duración real; ninguna caja se dibuja a la izquierda de su inicio real ni se superpone a la caja anterior de su misma fila.`
- Criterio 2: `En la fila «Código», pasos terminados consecutivos cuyo ancho real es menor que el necesario para su propia caja se muestran como una sola caja agrupada con la cantidad de pasos y ✓ o ✗ según el peor resultado; el clic en ella muestra cada paso con su resultado y duración.`
- Criterio 3: `En una caja angosta el texto se muestra por prioridad: icono de estado primero, luego el titular de la fase, luego la duración con reloj y por último la descripción; nunca se muestra la duración o la descripción sin el titular, y el texto no se dibuja fuera de la caja.`
- Criterio 4: `Con una corrida en curso, el encabezado de la fila del agente que está corriendo muestra su modelo (el que el coordinador deja en agent_start) en lugar de «—».`
- Criterio 5: `capture_trace.py actualiza context_tokens del agente en PostToolUse leyendo el transcript, sin duplicar tokens ni eventos al volver a leerlo en Stop o SessionEnd, siempre con salida 0 y dentro de su timeout; el porcentaje de contexto del agente en curso se ve en vivo en el visor.`
- Criterio 6: `Las pruebas (tests/test_traces_web.py, tests/test_dashboard_html.py, las del hook de trazas y las de run_trace/launcher) cubren el crecimiento sin ancho mínimo, la ausencia de solapamiento, la agrupación de pasos cortos, la prioridad del texto, el modelo en agent_start y la lectura de tokens en PostToolUse; la suite completa pasa.`
- Criterio 7: `La documentación del visor y de las trazas (docs/tablero.md, docs/trazas.md, docs/coordinador.md o donde corresponda, y AGENTS.md solo si cambia algo esencial) queda al día (R-09).`

## Qué se hizo
- `test(visor-cajas-crecen-en-vivo-E1): 🔴 cajas del visor que crecen desde su inicio real, texto por prioridad y pasos agrupados`
- `test(visor-cajas-crecen-en-vivo-E1): 🔴 modelo en agent_start y lectura del transcript en PostToolUse`
- `feat(visor-cajas-crecen-en-vivo-E1): 🟢 modelo del agente en agent_start y uso del transcript en vivo en PostToolUse`
- `feat(visor-cajas-crecen-en-vivo-E1): 🟢 cajas que crecen desde su inicio real, texto por prioridad y pasos cortos agrupados`
- `docs(visor-cajas-crecen-en-vivo-E1): cajas que crecen en vivo, modelo en agent_start y lectura del transcript en PostToolUse`
- `chore(visor-cajas-crecen-en-vivo-E1): versión 0.31.1`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `coordinator/launcher.py`
- cambiado: `coordinator/run_trace.py`
- cambiado: `docs/coordinador.md`
- cambiado: `docs/tablero.md`
- cambiado: `docs/trazas.md`
- cambiado: `hooks/scripts/capture_trace.py`
- cambiado: `tests/review_support.py`
- cambiado: `tests/test_capture_trace.py`
- cambiado: `tests/test_capture_trace_process.py`
- cambiado: `tests/test_coordinator_launcher.py`
- cambiado: `tests/test_coordinator_run_trace.py`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_web.py tests/test_dashboard_html.py tests/test_capture_trace.py tests/test_capture_trace_process.py tests/test_coordinator_run_trace.py tests/test_coordinator_launcher.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `node --check board/traces.js`

## Observaciones menores
- `reviewer`: `` `TEXT_GROUP_TOOLTIP` y `TEXT_GROUP_STEP_LINE` tienen el mismo valor (`"{name}: {status}, {duration}"`). Tienen usos distintos (tooltip y línea del detalle), así que no lo trato como duplicado de `R-07`, pero se podría usar una sola constante. Están en `board/traces.js:205-206`. ``
- `reviewer`: ``El contexto del plan habla de que «el hash acepta ese id» del grupo, pero hoy el hash solo guarda la corrida (`board/traces.js:1390-1413`). No falta nada; es un dato viejo del plan.``
- `test-reviewer`: ``T-12: 5 pruebas nuevas pasan en el rojo `e9f35f9` (casos negativos). Confirmar que el informe del `implementer` las justifica como caracterización. El texto que recibí venía recortado — `tests/test_capture_trace.py`, `tests/test_coordinator_launcher.py` y `tests/test_coordinator_run_trace.py`.``
- `test-reviewer`: ``T-01: `hooks/scripts/capture_trace.py:336,339,340` sin cubrir, probablemente las ramas de salida temprana de `read_live_usage`. Añadir una prueba de `session_id is None` y asegurar que la de `OSError` llegue al `except`.``
- `test-reviewer`: ``T-03: el dibujo con DOM del visor solo tiene pruebas estructurales y de funciones puras, sin navegador. El propio `implementer` lo declara. Es un riesgo aceptado, no una falta de prueba exigida.``

## Costo
- Gasto: 3.40 USD de 20.00 USD
- Tiempo: 1084 s
- Agentes: 5