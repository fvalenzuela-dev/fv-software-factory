# visor-conservar-desplazamiento

- Resultado: aceptada
- Rama: `fix/visor-conservar-desplazamiento`
- Camino: `directo`
- SHA base: `843352102d379fd7b33bc80efc9651266115a634`
- HEAD: `3ab9acd2c8a42adf68d6b1f8826dfb6ad56d5fcf`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: el sondeo no devuelve la página arriba`
- Descripción: `Con una corrida elegida en el visor de trazas, al bajar en la página para leer el detalle (herramientas, compuertas, veredictos, eventos), el visor salta solo de vuelta arriba cada medio segundo. Causa: pollTraces (board/traces.js) corre cada POLL_INTERVAL_MS (500 ms) y en cada vuelta paintRun repinta todo: renderCascade hace tracesElements.chart.replaceChildren() y paintDetail hace replaceChildren() sobre #run-detail. Mientras se vacían y rellenan, la página se acorta un instante y el navegador recorta el desplazamiento a arriba; las listas internas con desplazamiento propio (pre con max-height y overflow: auto) también vuelven al inicio. paintRun ya conserva el foco (focusedKey/restoreFocus) pero no el desplazamiento. Arreglo: que un repintado por sondeo no mueva el desplazamiento (conservar window.scrollY y el scrollTop de los contenedores con desplazamiento, y/o no repintar si los datos no cambiaron).`
- Issue: #57
- Criterio 1: `Con la corrida en curso, si la persona bajó para ver el detalle, la página se queda donde está tras cada sondeo; no vuelve arriba`
- Criterio 2: `Las listas internas con desplazamiento propio del detalle conservan su posición entre repintados por sondeo`
- Criterio 3: `Elegir otra corrida, otro bloque, paso o agente sí puede llevar al inicio del detalle; un repintado por sondeo no`
- Criterio 4: `El foco se sigue conservando como hoy (focusedKey/restoreFocus)`
- Criterio 5: `Pruebas en tests/test_traces_web.py (con node, como las de la fila de código) que amarran que paintRun conserva window.scrollY y el scrollTop de los contenedores con desplazamiento, o que no repinta cuando los datos no cambiaron`
- Criterio 6: `Suite completa en verde y README.md/AGENTS.md al día si describen el repintado (R-09)`

## Qué se hizo
- `test(visor-conservar-desplazamiento): 🔴 paintRun conserva el desplazamiento de la página y de los paneles`
- `fix(visor-conservar-desplazamiento): 🟢 paintRun conserva el desplazamiento de la página y de los paneles`
- `chore(visor-conservar-desplazamiento): versión 0.28.1`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `board/traces.js`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `Con la corrida en curso, si la persona bajó para ver el detalle, la página se queda donde está tras cada sondeo; no vuelve arriba`
- `Las listas internas con desplazamiento propio del detalle conservan su posición entre repintados por sondeo`
- `Elegir otra corrida, otro bloque, paso o agente sí puede llevar al inicio del detalle; un repintado por sondeo no`
- `El foco se sigue conservando como hoy (focusedKey/restoreFocus)`
- `Pruebas en tests/test_traces_web.py (con node, como las de la fila de código) que amarran que paintRun conserva window.scrollY y el scrollTop de los contenedores con desplazamiento, o que no repinta cuando los datos no cambiaron`
- `Suite completa en verde y README.md/AGENTS.md al día si describen el repintado (R-09)`

## Observaciones menores
- `reviewer`: ``Al elegir otro agente o corrida, `restoreScroll` aplica los `scrollTop` guardados por posición a los `pre` de la nueva vista. Son paneles distintos, así que un panel de otro agente podría abrirse desplazado. El criterio lo tolera; si molesta, se puede capturar el desplazamiento solo en el repintado por sondeo, desde `refreshRun`. Ver `board/traces.js:1124-1131`.``
- `reviewer`: ``En la prueba, `SCROLL_CONSTANTS` y `SCROLL_SCENARIO` se definen después de `run_scroll_scenario`, que los usa. Funciona en tiempo de ejecución, pero se lee mejor con las constantes antes de la función. Ver `tests/test_traces_web.py:1328-1355`.``

## Costo
- Gasto: 1.34 USD de 20.00 USD
- Tiempo: 338 s
- Agentes: 2