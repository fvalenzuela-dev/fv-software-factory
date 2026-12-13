# visor-cascada-10-mas-grande

- Resultado: aceptada
- Rama: `fix/visor-cascada-10-mas-grande`
- Camino: `directo`
- SHA base: `ff0ace7561d12df469f3e053b8ec0f21989a05a8`
- HEAD: `c021d66c2daa1ac263eb766e37a5ea505612aba7`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: agrandar la cascada un 10 %`
- Descripción: `Tras compactar la cascada un 25 % (issue #69), quedó demasiado pequeña. Agrandar un 10 % las medidas de la cascada en board/traces.js y board/dashboard.html, sin volver a escalar con el ancho de la ventana: las alturas y espaciados (ROW_BOX_HEIGHT 46, ROUND_HEIGHT 42, ROUND_PADDING 3, CODE_ROW_HEIGHT 33, ROW_HEIGHT 20, AXIS_HEIGHT 20 y las posiciones internas de las líneas de texto, encabezado y marcas), LABEL_WIDTH 172, LOGO_SIZE 12, el robot, la barra de contexto (CONTEXT_BAR_WIDTH 112, CONTEXT_BAR_HEIGHT 5) y las fuentes de la cascada (.cascade text 11 px, .axis text 10 px, .agent-name 12 px, .row-model/.row-context/.round-phrase 10 px, .round-title 11 px, .round-clock 10 px y los textos de la fila «Código»), redondeando a enteros y manteniendo las proporciones. Las cápsulas del encabezado, las tarjetas y la mini línea de tiempo no cambian. La documentación se actualiza solo en docs/tablero.md si menciona medidas; no tocar README.md (hay otra corrida reescribiéndolo).`
- Criterio 1: `Cada medida de la cascada listada en la descripción (alturas, espaciados, posiciones internas, LABEL_WIDTH, logo, robot, barra de contexto y fuentes) queda alrededor de un 10 % mayor que su valor actual, redondeada a entero.`
- Criterio 2: `La cascada sigue dibujándose al ancho real del contenedor, sin escalar con la ventana.`
- Criterio 3: `Las cápsulas del encabezado, las tarjetas de corrida y la mini línea de tiempo no cambian.`
- Criterio 4: `El texto no se sale de las cajas y las cajas siguen creciendo desde su inicio real.`
- Criterio 5: `Las pruebas que amarran las medidas en tests/test_traces_web.py y tests/test_dashboard_html.py se actualizan a los valores nuevos y la suite completa pasa.`
- Criterio 6: `README.md no cambia; docs/tablero.md queda al día si menciona medidas (R-09).`

## Qué se hizo
- `test(visor-cascada-10-mas-grande): 🔴 medidas y fuentes de la cascada un 10 % mayores`
- `feat(visor-cascada-10-mas-grande): 🟢 agrandar la cascada un 10 %`
- `chore(visor-cascada-10-mas-grande): versión 0.35.1`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `docs/tablero.md`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `Cada medida de la cascada listada en la descripción (alturas, espaciados, posiciones internas, LABEL_WIDTH, logo, robot, barra de contexto y fuentes) queda alrededor de un 10 % mayor que su valor actual, redondeada a entero.`
- `La cascada sigue dibujándose al ancho real del contenedor, sin escalar con la ventana.`
- `Las cápsulas del encabezado, las tarjetas de corrida y la mini línea de tiempo no cambian.`
- `El texto no se sale de las cajas y las cajas siguen creciendo desde su inicio real.`
- `Las pruebas que amarran las medidas en tests/test_traces_web.py y tests/test_dashboard_html.py se actualizan a los valores nuevos y la suite completa pasa.`
- `README.md no cambia; docs/tablero.md queda al día si menciona medidas (R-09).`

## Observaciones menores
- `reviewer`: ``Las posiciones horizontales del texto no se escalaron: `ROUND_TEXT_X` sigue en 6 (con 10 % sería 7) y `STEP_TEXT_X` sigue en 5 (5,5). Tampoco cambiaron los desplazamientos fijos de `traces.js` (`- 3`, `+ 3`, `- 2`, `+ 4`). El pedido nombra las posiciones internas de forma general, así que esto se puede leer como fuera de su alcance. No rompe nada — `board/traces.js:75,92`.``
- `reviewer`: ``El nombre `COMPACT_MEASURES` ya no describe lo que guarda: ahora son las medidas agrandadas. Convendría renombrarlo a algo como `CURRENT_MEASURES` — `tests/test_traces_web.py:1386`.``

## Costo
- Gasto: 0.69 USD de 20.00 USD
- Tiempo: 475 s
- Agentes: 2