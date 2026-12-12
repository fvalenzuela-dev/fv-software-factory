# visor-quitar-resumen-cascada

- Resultado: aceptada
- Rama: `feature/visor-quitar-resumen-cascada`
- Camino: `directo`
- SHA base: `aa97ab26a9e81af41420d2b586aebd6db92e27a0`
- HEAD: `9172797787c35a03f9244892af7a9f2b79c185df`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Visor: quitar el bloque de resumen sobre la cascada`
- Descripción: `En el visor de trazas, encima de la cascada, renderSummary (board/traces.js) pinta en #run-summary tres líneas: el título «Cascada de …» (TEXT_JOB_TITLE), la línea de estado, duración, tokens, agentes y costo (TEXT_JOB_META) y el reparto «Python: … · Agentes: …» (TEXT_TIME_SPLIT). Es información repetida: el costo y los tokens ya están en la tarjeta de la corrida y el reparto Python/Agentes en la fila «Código (Python)». Se quiere dejar solo el encabezado de la cascada que arma buildCascadeHeader («<proyecto> › <corrida> › <fase>» con la marca «en vivo» mientras la corrida sigue en curso) y quitar ese bloque de resumen.`
- Criterio 1: `Al elegir una corrida, #run-summary queda vacío (o se elimina del HTML junto con renderSummary y sus llamadas) y ya no muestra «Cascada de …», la línea de estado/duración/tokens/agentes/costo ni «Python: … · Agentes: …»`
- Criterio 2: `El encabezado de buildCascadeHeader («proyecto › corrida › fase» con «en vivo» solo mientras la corrida está en curso) sigue igual`
- Criterio 3: `La fila «Código (Python)» sigue mostrando su reparto Python/Agentes y la tarjeta de la corrida su costo y tokens, sin cambios`
- Criterio 4: `Las constantes que queden sin uso en traces.js (por ejemplo TEXT_JOB_TITLE, TEXT_JOB_META o TEXT_TIME_SPLIT) se borran, salvo las que usa board/stats.js o exporta window.harnessShared`
- Criterio 5: `Pruebas en tests/test_traces_web.py y/o tests/test_dashboard_html.py que amarran que el bloque de resumen ya no se pinta y que el encabezado con «en vivo» sigue; suite completa en verde`
- Criterio 6: `README.md y AGENTS.md se actualizan si describen ese bloque de resumen (R-09)`

## Qué se hizo
- `test(visor-quitar-resumen-cascada): 🔴 el bloque de resumen sobre la cascada ya no se pinta`
- `feat(visor-quitar-resumen-cascada): 🟢 quitar el bloque de resumen sobre la cascada`
- `docs(visor-quitar-resumen-cascada): revisión 1: el costo solo está en la tarjeta y el detalle`
- `chore(visor-quitar-resumen-cascada): versión 0.27.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `Al elegir una corrida, #run-summary queda vacío (o se elimina del HTML junto con renderSummary y sus llamadas) y ya no muestra «Cascada de …», la línea de estado/duración/tokens/agentes/costo ni «Python: … · Agentes: …»`
- `El encabezado de buildCascadeHeader («proyecto › corrida › fase» con «en vivo» solo mientras la corrida está en curso) sigue igual`
- `La fila «Código (Python)» sigue mostrando su reparto Python/Agentes y la tarjeta de la corrida su costo y tokens, sin cambios`
- `Las constantes que queden sin uso en traces.js (por ejemplo TEXT_JOB_TITLE, TEXT_JOB_META o TEXT_TIME_SPLIT) se borran, salvo las que usa board/stats.js o exporta window.harnessShared`
- `Pruebas en tests/test_traces_web.py y/o tests/test_dashboard_html.py que amarran que el bloque de resumen ya no se pinta y que el encabezado con «en vivo» sigue; suite completa en verde`
- `README.md y AGENTS.md se actualizan si describen ese bloque de resumen (R-09)`

## Observaciones menores
- `reviewer`: `` `timeSplitOf` (`board/traces.js:860`) sigue sin llamadas en el código de producción; solo la usan las pruebas. Además, `AGENTS.md:100` la cita entre las piezas que pintan la fila «Código (Python)», pero esa fila no la usa. Conviene borrarla o usarla en otro pedido, y ajustar esa mención. ``
- `reviewer`: `El reparto «Python: … · Agentes: …» ya no se ve en ningún lugar del visor, porque la fila «Código (Python)» nunca lo mostró. Una persona debería decidir si se agrega a esa fila en un pedido aparte.`

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 3.08 USD de 20.00 USD
- Tiempo: 570 s
- Agentes: 4