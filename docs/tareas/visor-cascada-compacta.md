# visor-cascada-compacta

- Resultado: aceptada
- Rama: `feature/visor-cascada-compacta`
- Camino: `completo`
- SHA base: `b4a36b22dbbb61137c05683c9bd2b2ff32261047`
- HEAD: `21d1fad70977d013c8e0900e7040aab8a8268611`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Visor: cascada más compacta (−25 %) y sin escalar con el ancho de la ventana`
- Descripción: `La cascada del visor se ve grande y tosca, sobre todo en pantallas anchas. Causa principal: el SVG de la cascada usa viewBox="0 0 1000 <alto>" (CHART_WIDTH = 1000, board/traces.js) con width: 100%; height: auto (.cascade, board/dashboard.html), así que el dibujo se escala con el ancho de la ventana: en una pantalla de ~2 400 px todo se multiplica por ~2,4 y un texto de 12 px se ve de ~28 px. Además las medidas base son generosas (ROW_BOX_HEIGHT 62, ROUND_HEIGHT 56, CODE_ROW_HEIGHT 44, ROW_HEIGHT 26, AXIS_HEIGHT 26, LABEL_WIDTH 230, LOGO_SIZE 16, CONTEXT_BAR_WIDTH 150; fuentes 11 a 13 px). Se pide: (1) dibujar la cascada en píxeles reales: el ancho del gráfico es el ancho real del contenedor (medido al pintar y al cambiar el tamaño de la ventana) y el alto la suma de las filas, de modo que una fuente de 12 px mida 12 px en cualquier pantalla; el tiempo se reparte en el ancho disponible. (2) Compactar ~25 % las alturas de fila, los espaciados internos, LABEL_WIDTH, el robot, el logo y la…[recortado 289]`
- Issue: #69
- Criterio 1: `El tamaño en pantalla de las fuentes y las filas de la cascada no depende del ancho de la ventana: el SVG de la cascada se dibuja con el ancho real de su contenedor, sin un viewBox fijo que lo escale.`
- Criterio 2: `Al cambiar el tamaño de la ventana la cascada se vuelve a dibujar al nuevo ancho sin escalar el texto, sin perder la corrida seleccionada ni el desplazamiento.`
- Criterio 3: `ROW_BOX_HEIGHT, ROUND_HEIGHT, CODE_ROW_HEIGHT, ROW_HEIGHT, AXIS_HEIGHT, los espaciados internos, LABEL_WIDTH, el robot, el logo y la barra de contexto bajan alrededor de un 25 % respecto a sus valores actuales; ninguna fuente de la cascada queda por debajo de 10 px.`
- Criterio 4: `Las cajas siguen creciendo desde su inicio real, la agrupación «Compuertas (n)», la prioridad del texto, las marcas de herramientas, el clic y el tooltip funcionan igual, y el texto no se sale de su caja.`
- Criterio 5: `La mini línea de tiempo de las tarjetas y las cápsulas del encabezado no cambian.`
- Criterio 6: `Pruebas en tests/test_traces_web.py y tests/test_dashboard_html.py cubren el ancho real sin escalado, las medidas nuevas y el redibujo al cambiar el tamaño; la suite completa pasa.`
- Criterio 7: `docs/tablero.md y el README quedan al día (R-09).`

## Qué se hizo
- `test(visor-cascada-compacta-E1): 🔴 cascada en píxeles reales, medidas compactas y redibujo por resize`
- `test(visor-cascada-compacta-E1): 🔴 lee las constantes STEP_* en la prueba de medidas compactas`
- `feat(visor-cascada-compacta-E1): 🟢 cascada en píxeles reales, compacta y con redibujo por resize`
- `test(visor-cascada-compacta-E1): 🔴 revisión 1: el contenedor de la cascada se desplaza en horizontal`
- `feat(visor-cascada-compacta-E1): 🟢 revisión 1: #run-cascade con overflow-x auto y tipo de retorno de la auxiliar de prueba`
- `chore(visor-cascada-compacta-E1): versión 0.34.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `docs/tablero.md`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_web.py tests/test_dashboard_html.py`
- `python -m pytest`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `node --check board/traces.js`
- `grep -n "CHART_WIDTH" board/traces.js (no debe encontrar nada)`

## Observaciones menores
- `reviewer`: ``El rojo de la revisión 1 (`4f9c5d9`) falló con `KeyError: '#run-cascade'` y no con un fallo de aserción. El `implementer` lo informa como desvío. Le toca al `test-reviewer` decidir si eso cumple `T-12` — `tests/test_dashboard_html.py:368`.``
- `reviewer`: ``Siguen sin atender estas observaciones de la ronda anterior: - `AXIS_TEXT_RISE` deja la línea base del texto del eje en 7 px — `board/traces.js:778`. - `.stats-chart` hereda el cambio de la clase `cascade` — `board/stats.js:238`. Ninguna de las dos bloquea, pero conviene revisarlas a ojo en un navegador.``
- `reviewer`: ``Con `overflow-x: auto`, el navegador también cambia `overflow-y` a `auto` en `#run-cascade`. Si algún elemento de la cascada se dibuja fuera de la caja (un tooltip posicionado, por ejemplo), podría quedar recortado o mostrar una barra vertical. No lo pude comprobar sin un navegador.``
- `test-reviewer`: ``T-02: la prueba hace `"overflow-x: auto" in rules["#run-cascade"]`. Detecta la ausencia de la regla o de la propiedad. `dict(css_rules(...))` conserva la última regla por selector, así que otra regla `#run-cascade` posterior sin la propiedad la haría fallar. Es suficiente para este cambio — `tests/test_dashboard_html.py`.``
- `test-reviewer`: ``T-12: el rojo falló por `KeyError` y no por aserción. Es válido porque nombra la clave nueva, pero un `rules.get("#run-cascade", "")` habría dado un fallo de aserción más claro.``
- `test-reviewer`: ``Siguen sin atender las observaciones menores de la ronda anterior, que no bloquean: la guarda `resizePending`, `measureChartWidth` y las pruebas de texto fuente del escalado del logo y del eje.``

## Costo
- Gasto: 3.17 USD de 20.00 USD
- Tiempo: 1025 s
- Agentes: 8