# visor-filas-agentes-compactas

- Resultado: aceptada
- Rama: `feature/visor-filas-agentes-compactas`
- Camino: `directo`
- SHA base: `7818e69a6fa411b19512cf1621580183e4a86c90`
- HEAD: `cded570caba7830a2f8d7ada58ceaf5cb93974a1`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: filas de agentes 30 % más bajas`
- Descripción: `Mejora visual del visor de trazas (board/traces.js y, si hace falta, board/dashboard.html): achicar alrededor de un 30 % la altura de las cinco filas fijas de agentes de la cascada (explorer, planner, implementer, reviewer, test-reviewer) para que la cascada completa quepa en la pantalla sin desplazarse. Hoy la fila mide ROW_BOX_HEIGHT = 88 y cada caja de ronda ROUND_HEIGHT = 80; las medidas internas que dependen de esas alturas (encabezado de la fila, «CONTEXTO n %» con su barra, textos de las cajas de ronda) deben reajustarse para que nada se solape ni se corte.`
- Criterio 1: `ROW_BOX_HEIGHT y ROUND_HEIGHT de board/traces.js bajan cerca de un 30 % (por ejemplo 88 → 62 y 80 → 56), manteniendo la proporción entre la fila y su caja de ronda`
- Criterio 2: `La etiqueta del agente, «CONTEXTO n %» con su barra y el texto de cada caja de ronda siguen dentro de su fila, sin solaparse ni cortarse (las posiciones internas se recalculan desde las constantes, no con números sueltos)`
- Criterio 3: `La fila «Código (Python)» y los carriles simples (Orquestador) no cambian de altura`
- Criterio 4: `Una prueba automatizada (las de tests/test_traces_web.py o tests/test_dashboard_html.py) amarra las nuevas alturas y que el contenido de la fila cabe dentro de ROW_BOX_HEIGHT`
- Criterio 5: `La suite completa queda en verde y README.md/AGENTS.md se actualizan si mencionan esas alturas (R-09)`

## Qué se hizo
- `test(visor-filas-agentes-compactas): 🔴 alturas compactas de las filas de agentes`
- `feat(visor-filas-agentes-compactas): 🟢 filas de agentes 30 % más bajas`
- `chore(visor-filas-agentes-compactas): versión 0.25.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `board/traces.js`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `ROW_BOX_HEIGHT y ROUND_HEIGHT de board/traces.js bajan cerca de un 30 % (por ejemplo 88 → 62 y 80 → 56), manteniendo la proporción entre la fila y su caja de ronda`
- `La etiqueta del agente, «CONTEXTO n %» con su barra y el texto de cada caja de ronda siguen dentro de su fila, sin solaparse ni cortarse (las posiciones internas se recalculan desde las constantes, no con números sueltos)`
- `La fila «Código (Python)» y los carriles simples (Orquestador) no cambian de altura`
- `Una prueba automatizada (las de tests/test_traces_web.py o tests/test_dashboard_html.py) amarra las nuevas alturas y que el contenido de la fila cabe dentro de ROW_BOX_HEIGHT`
- `La suite completa queda en verde y README.md/AGENTS.md se actualizan si mencionan esas alturas (R-09)`

## Observaciones menores
- `reviewer`: ``Las marcas de herramientas ocupan de y=36 a y=56 dentro de la caja, y la línea de duración tiene su base en y=36. Las letras de 11 px que bajan de la línea (como la "p" o la "g") pueden rozar unos 3 px con las marcas. Las marcas miden 2 px de ancho y tienen opacidad 0.7, así que el efecto es mínimo. Antes no se tocaban: las marcas empezaban en 60 y la duración estaba en 50. Para separarlas del todo se podrían subir las líneas a 13, 23 y 33 — `board/traces.js:80-83`.``
- `reviewer`: ``La prueba repite el `-2` y el `+4` que `buildToolMark` usa para dibujar cada marca. Si `buildToolMark` cambia, la prueba no lo detecta — `tests/test_traces_web.py:1370`, `board/traces.js:619`.``
- `reviewer`: ``El implementer dice que no cargó `coding-standards` ni `lang-python`. Revisé el diff contra `R-01` a `R-10` y no encontré incumplimientos.``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 1.31 USD de 20.00 USD
- Tiempo: 351 s
- Agentes: 2