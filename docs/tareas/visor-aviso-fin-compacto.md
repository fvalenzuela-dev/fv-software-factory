# visor-aviso-fin-compacto

- Resultado: aceptada
- Rama: `feature/visor-aviso-fin-compacto`
- Camino: `directo`
- SHA base: `d871c497a448c88522cc1e236b4a0ae4e423a517`
- HEAD: `f0668f61ea1f08bb57ab82b44d7dd77a94329cba`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Aviso de fin del visor compacto, verde o rojo`
- Descripción: `En el visor de trazas (board/dashboard.html y board/traces.js), el aviso de fin de corrida (#traces-end) hoy se muestra como un bloque amarillo grande y tosco (usa los colores --warn-bg/--warn-fg compartidos con #traces-notice) con mucho texto (resultado, rama, PR, comando /fabrica:tablero). Reemplazarlo por un recuadro pequeño y discreto: verde cuando la corrida fue aceptada, con el texto "Finalizado con éxito" y el enlace al PR (solo con protocolo https:); rojo cuando no fue aceptada o fue cortada, con el texto "Rechazado". Se quita el resto del texto del aviso. #traces-notice y #stats-notice no cambian.`
- Criterio 1: `Con una corrida aceptada, #traces-end muestra solo el texto "Finalizado con éxito" y, si hay pr_url con protocolo https:, un enlace al PR; con estilo de recuadro verde pequeño.`
- Criterio 2: `Con una corrida no aceptada o cortada, #traces-end muestra solo el texto "Rechazado" con estilo de recuadro rojo pequeño, sin enlace.`
- Criterio 3: `El aviso ya no muestra la rama, el run_id ni el comando /fabrica:tablero.`
- Criterio 4: `#traces-end ya no usa --warn-bg/--warn-fg; #traces-notice y #stats-notice conservan su estilo amarillo actual.`
- Criterio 5: `Un pr_url que no es https: nunca se muestra como enlace.`
- Criterio 6: `Mientras el trabajo está en running el aviso sigue oculto, y tras verlo la pérdida de conexión sigue diciendo «La corrida terminó y el visor se apagó».`
- Criterio 7: `Las pruebas de tests/test_traces_web.py y tests/test_dashboard_html.py cubren los dos colores y textos, y la suite completa pasa.`
- Criterio 8: `README.md y AGENTS.md describen el aviso nuevo (R-09).`

## Qué se hizo
- `test(visor-aviso-fin-compacto): 🔴 aviso de fin compacto verde o rojo`
- `feat(visor-aviso-fin-compacto): 🟢 aviso de fin compacto verde o rojo`
- `chore(visor-aviso-fin-compacto): versión 0.29.0`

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
- `Con una corrida aceptada, #traces-end muestra solo el texto "Finalizado con éxito" y, si hay pr_url con protocolo https:, un enlace al PR; con estilo de recuadro verde pequeño.`
- `Con una corrida no aceptada o cortada, #traces-end muestra solo el texto "Rechazado" con estilo de recuadro rojo pequeño, sin enlace.`
- `El aviso ya no muestra la rama, el run_id ni el comando /fabrica:tablero.`
- `#traces-end ya no usa --warn-bg/--warn-fg; #traces-notice y #stats-notice conservan su estilo amarillo actual.`
- `Un pr_url que no es https: nunca se muestra como enlace.`
- `Mientras el trabajo está en running el aviso sigue oculto, y tras verlo la pérdida de conexión sigue diciendo «La corrida terminó y el visor se apagó».`
- `Las pruebas de tests/test_traces_web.py y tests/test_dashboard_html.py cubren los dos colores y textos, y la suite completa pasa.`
- `README.md y AGENTS.md describen el aviso nuevo (R-09).`

## Observaciones menores
- `reviewer`: `` `END_RESULT_KEYS` y `END_RESULT_WORDS` quedaron sin uso tras reemplazar la prueba que los usaba. Conviene borrarlos — `tests/test_traces_web.py:374-379` ``
- `reviewer`: `` Las pruebas leen el texto de `traces.js` y `dashboard.html` sin ejecutar el JS, igual que las que ya había. No hay una prueba que ejecute `paintRunEnd` y confirme qué texto y qué clase quedan en el DOM. Comprobé ese comportamiento leyendo el código — `tests/test_traces_web.py:384-438` ``

## Costo
- Gasto: 1.49 USD de 20.00 USD
- Tiempo: 345 s
- Agentes: 2