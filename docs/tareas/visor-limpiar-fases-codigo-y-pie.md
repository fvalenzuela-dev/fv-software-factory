# visor-limpiar-fases-codigo-y-pie

- Resultado: aceptada
- Rama: `feature/visor-limpiar-fases-codigo-y-pie`
- Camino: `completo`
- SHA base: `1d6c96618c2e8de8ff9973eaa77f58228e0e60ce`
- HEAD: `2315bbe09955461d4ac5fdad67653c63a79a9184`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Visor: quitar la fila de fases, renombrar la fila de código y quitar el pie`
- Descripción: `Limpieza visual del visor de trazas (board/traces.js, board/dashboard.html). (1) Quitar la fila de fases de la cascada (grupo «Fases», TEXT_GROUP_PHASES, buildPhaseBlock): los bloques «Planificación · terminada · …», «Implementación · en curso · …»; la cascada empieza directamente con la fila de código. (2) Renombrar la fila de código: el título «Código (Python)» (TEXT_CODE_TITLE) pasa a «Código» y el subtítulo «pasos del coordinador» (TEXT_CODE_SUBTITLE) pasa a «orquestador». (3) Quitar el pie del visor: el botón «Activar avisos» (#traces-notify, setupNotifyButton) y la línea «Actualizado a las HH:MM:SS» (TEXT_STATUS_ONLINE, en traces.js y dashboard.html). Sin el botón no hay forma de pedir permiso de notificaciones, así que se quita también el aviso del navegador (notifyRunEnd, #traces-notify-denied y su estado); el aviso de fin dentro de la página (#traces-end) se mantiene. El aviso de pérdida de conexión («reintentando» / «La corrida terminó y el visor se apagó») se mantiene: solo …[recortado 286]`
- Issue: #54
- Criterio 1: `La cascada no dibuja la fila «Fases» ni sus bloques; el eje de tiempo y las filas de código y de agentes siguen alineados`
- Criterio 2: `La fila de código dice «Código» y debajo «orquestador»; sus cajas de pasos y sus huecos «Python (otro)» no cambian`
- Criterio 3: `El visor no muestra el botón «Activar avisos» ni la línea «Actualizado a las…»; el aviso de pérdida de conexión y el aviso de fin #traces-end siguen funcionando`
- Criterio 4: `No queda código muerto de notificaciones del navegador (notifyRunEnd, setupNotifyButton, #traces-notify, #traces-notify-denied, state.notifiedJobs, state.runningSeen si ya no se usa) ni de la fila de fases`
- Criterio 5: `Se borran las constantes y funciones que queden sin uso, salvo las que usa board/stats.js o exporta window.harnessShared`
- Criterio 6: `Pruebas en tests/test_traces_web.py y tests/test_dashboard_html.py que amarran lo anterior; la suite completa queda en verde salvo la falla previa del CHANGELOG`
- Criterio 7: `README.md y AGENTS.md al día (R-09): hoy describen la fila de fases, «Código (Python)», el botón de avisos y notifyRunEnd`

## Qué se hizo
- `test(visor-limpiar-fases-codigo-y-pie-E1): 🔴 el visor sin fila de fases, con fila de código renombrada y sin pie`
- `feat(visor-limpiar-fases-codigo-y-pie-E1): 🟢 visor sin fila de fases, con fila «Código» y sin pie`
- `docs(visor-limpiar-fases-codigo-y-pie-E1): revisión 1: README sin costo por agente en el detalle ni vista por fase`
- `chore(visor-limpiar-fases-codigo-y-pie-E1): versión 0.28.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python3 -m pytest tests/test_traces_web.py tests/test_dashboard_html.py tests/test_plugin_docs.py -q`
- `python3 -m pytest -q`
- `grep -nE 'notifyRunEnd|setupNotifyButton|traces-notify|notifiedJobs|runningSeen|buildPhaseBlock|selectPhase|phaseId|TEXT_GROUP_PHASES|TEXT_STATUS_ONLINE' board/traces.js (no debe imprimir nada)`

## Observaciones menores
- `reviewer`: `` `stats.js` sigue publicando `costRows`, `buildTable` y `COST_COLUMNS` en `window.harnessShared`, aunque `traces.js` ya no los usa. Se dejó así a propósito, porque el plan pide no tocar `harnessShared` — `board/stats.js:447`. ``
- `reviewer`: `El visor ya no muestra veredictos ni costo por tramo en el detalle. Es un riesgo que el plan ya había declarado; lo dejo anotado para el resumen.`
- `reviewer`: ``El `implementer` también quitó `refreshCosts` y `SUFFIX_STATS`, algo más de lo que pedía el plan. Lo justificó porque esos datos quedaron sin uso, y la documentación ya describe ese alcance.``
- `test-reviewer`: ``Siguen vigentes mis tres observaciones anteriores. Las pruebas son sobre todo estructurales, buscan subcadenas del fuente y no ejecutan `renderCascade` con un DOM falso. No bloquean la aprobación.``
- `test-reviewer`: ``El borrado de `refreshCosts` y `SUFFIX_STATS` fue un alcance mayor que el del plan. El `implementer` lo justificó y hay una prueba que lo ata.``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 6.31 USD de 20.00 USD
- Tiempo: 664 s
- Agentes: 8