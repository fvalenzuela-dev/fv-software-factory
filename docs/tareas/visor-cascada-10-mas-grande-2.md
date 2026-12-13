# visor-cascada-10-mas-grande-2

- Resultado: aceptada
- Rama: `fix/visor-cascada-10-mas-grande-2`
- Camino: `directo`
- SHA base: `31149ec1cfd4cae66edb585149a44ad1b7aa5f7c`
- HEAD: `bc753a8bfc5a6c923e4d30f0980ae56883dc59cd`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: agrandar la cascada otro 10 %`
- Descripción: `La cascada sigue viéndose pequeña tras el ajuste anterior (+10 %, PR #73). Agrandar otro 10 % las medidas de la cascada en board/traces.js y board/dashboard.html, sin volver a escalar con el ancho de la ventana: las alturas y espaciados (ROW_BOX_HEIGHT 51, ROUND_HEIGHT 46, ROUND_PADDING 3, CODE_ROW_HEIGHT 36, ROW_HEIGHT 22, AXIS_HEIGHT 22 y las posiciones internas de las líneas de texto, encabezado y marcas), LABEL_WIDTH 189, LOGO_SIZE 13, el robot, la barra de contexto (CONTEXT_BAR_WIDTH 123, CONTEXT_BAR_HEIGHT 6) y las fuentes de la cascada (.cascade text 12 px, .agent-name 13 px, .round-title 12 px y las secundarias de .axis text, .row-model, .row-context, .round-phrase, .round-clock y los textos de la fila «Código»), redondeando a enteros y manteniendo las proporciones. Las cápsulas del encabezado, las tarjetas y la mini línea de tiempo no cambian.`
- Criterio 1: `Cada medida de la cascada listada en la descripción (alturas, espaciados, posiciones internas, LABEL_WIDTH, logo, robot, barra de contexto y fuentes) queda alrededor de un 10 % mayor que su valor actual, redondeada a entero.`
- Criterio 2: `La cascada sigue dibujándose al ancho real del contenedor, sin escalar con la ventana.`
- Criterio 3: `Las cápsulas del encabezado, las tarjetas de corrida y la mini línea de tiempo no cambian.`
- Criterio 4: `El texto no se sale de las cajas y las cajas siguen creciendo desde su inicio real.`
- Criterio 5: `Las pruebas que amarran las medidas en tests/test_traces_web.py y tests/test_dashboard_html.py se actualizan a los valores nuevos y la suite completa pasa.`
- Criterio 6: `docs/tablero.md queda al día si menciona medidas (R-09).`

## Qué se hizo
- `test(visor-cascada-10-mas-grande-2): 🔴 cascada otro 10 % más grande`
- `feat(visor-cascada-10-mas-grande-2): 🟢 agrandar la cascada otro 10 %`
- `chore(visor-cascada-10-mas-grande-2): versión 0.35.2`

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
- `docs/tablero.md queda al día si menciona medidas (R-09).`

## Observaciones menores
- `reviewer`: `` `ROUND_TEXT_X` (6) y `STEP_TEXT_X` (5) son márgenes horizontales del texto y no se agrandaron (darían 7 y 6). El encargo hablaba de las posiciones internas de las líneas, así que no lo bloqueo. Sí conviene revisarlo para que las proporciones queden parejas — `board/traces.js:72,91` ``
- `reviewer`: `` Las constantes de `COMPACT_MEASURES` ya no son las de la compactación sino las actuales. Un nombre como `CURRENT_MEASURES` sería más claro — `tests/test_traces_web.py:1386` ``
- `reviewer`: ``No pude correr `ruff`, porque no está instalado. Los cambios en Python son solo literales de pruebas.``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 0.64 USD de 20.00 USD
- Tiempo: 504 s
- Agentes: 2