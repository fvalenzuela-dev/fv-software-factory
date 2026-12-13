# visor-indicadores-encabezado

- Resultado: aceptada
- Rama: `feature/visor-indicadores-encabezado`
- Camino: `completo`
- SHA base: `92aad2a3e41b6bb7b6fa1861bbaf1d7e10a32be3`
- HEAD: `de7f27293cad7771c0258c880fd3b5acaa9342d1`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: indicadores de la corrida al lado de «Tablero del harness»`
- Descripción: `Agregar una barra de indicadores de la corrida seleccionada en el encabezado de la página, al lado del título «Tablero del harness» (<header> de board/dashboard.html), como cápsulas con borde suave, icono SVG en línea y valor en tipografía monoespaciada: título del pedido (recortado con «…», completo en el tooltip), estado (verde «aceptada» con enlace al PR solo si pr_url es https:, rojo «rechazada» si no fue aceptada, rojo «cortada» si fue cortada, azul «en curso» mientras corre), inicio («inició 12 dic 18:23:46»), costo en USD (con marca de parcial mientras corre), duración con reloj (avanza en vivo), caché leída (icono de ciclo), entrada (icono de libro) y salida (icono de lápiz), con números abreviados (k, M) y el valor completo en el tooltip; la escritura en caché (cache_creation) va solo en el tooltip de «Entrada». Para los tokens, board/traces_query.py job_summary suma tokens_detail {input, output, cache_read, cache_creation}, sumado por agente con los tokens del hook (ya se act…[recortado 489]`
- Issue: #64
- Criterio 1: `Con una corrida seleccionada, el <header> muestra al lado de «Tablero del harness» las cápsulas de título, estado, inicio, costo, duración, caché leída, entrada y salida, con los valores de /api/jobs.`
- Criterio 2: `/api/jobs trae tokens_detail con input, output, cache_read y cache_creation (cada uno null si no hay datos) y los valores cambian mientras la corrida está en curso; tokens no cambia.`
- Criterio 3: `La cápsula de estado es verde con enlace al PR (solo https:) si fue aceptada, roja si no fue aceptada o fue cortada y azul mientras corre; #traces-end ya no existe y el aviso de pérdida de conexión tras el fin se conserva.`
- Criterio 4: `La duración avanza en vivo mientras la corrida está en curso.`
- Criterio 5: `Los números se muestran abreviados (k, M) con el valor completo en el tooltip; cache_creation aparece en el tooltip de «Entrada».`
- Criterio 6: `Sin corrida seleccionada no hay cápsulas; un dato ausente muestra «—»; ningún texto ajeno se inserta como HTML.`
- Criterio 7: `Pruebas en tests/test_board_traces.py o tests/test_traces_costs.py (tokens_detail), tests/test_traces_web.py y tests/test_dashboard_html.py; la suite completa pasa.`
- Criterio 8: `docs/trazas.md y docs/tablero.md quedan al día (R-09).`

## Qué se hizo
- `test(visor-indicadores-encabezado-E1): 🔴 cápsulas de la corrida y tokens_detail`
- `feat(visor-indicadores-encabezado-E1): 🟢 cápsulas de la corrida en el encabezado y tokens_detail`
- `chore(visor-indicadores-encabezado-E1): versión 0.33.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `board/traces_query.py`
- cambiado: `docs/tablero.md`
- cambiado: `docs/trazas.md`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_traces_costs.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_costs.py tests/test_traces_query.py tests/test_traces_web.py tests/test_dashboard_html.py`
- `python -m pytest`
- `python -m pytest --cov --cov-branch --cov-report=xml && diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `grep -rn 'traces-end' board/ tests/ docs/trazas.md docs/tablero.md README.md (sin resultados)`

## Observaciones menores
- `reviewer`: ``R-10/R-07: la clase `"indicator-title"` está escrita a mano, mientras el resto se arma con `INDICATOR_CLASS + "-" + …`. Convendría una constante (`INDICATOR_TITLE_CLASS`) — `board/traces.js` (en `paintIndicators`, `title.classList.add("indicator-title")`).``
- `reviewer`: ``Se agregó la constante `LOCALE = "es"`, pero `formatCount`, que ya existía, sigue usando el literal `"es"`. Código existente que no se tocó — `board/traces.js:374`.``
- `reviewer`: ``PY-02/PY-03: los helpers de prueba nuevos no tienen todas las anotaciones. A `only_job(conn)` le faltan los tipos y el docstring, y a `run_js` el tipo de retorno. Siguen la costumbre de los helpers que ya existen en esos archivos — `tests/test_traces_costs.py:344`, `tests/test_traces_web.py:387`.``
- `test-reviewer`: `` `paintIndicators`, `statusCapsule` y el reloj en vivo se prueban inspeccionando el texto de `traces.js` (por ejemplo `setInterval`, `clearInterval`, `noopener noreferrer`). Un cambio de lógica como el «(parcial)» del costo mientras corre, los tooltips o el enlace al PR podría pasar sin que ninguna prueba falle — `tests/test_traces_web.py`. Conviene ejecutar con node `statusCapsule` o la construcción de cápsulas. ``
- `test-reviewer`: `` `tests/test_traces_web.py`: `needs_node` salta las pruebas de comportamiento si falta node. En ese caso el comportamiento de los helpers quedaría sin verificar. El coordinador reportó la suite verde, pero no confirma que node estuviera presente. ``
- `test-reviewer`: ``La lista de evidencia del rojo llegó recortada, así que no pude comprobar una por una las pruebas de `test_traces_costs.py` y `test_traces_web.py`.``

## Costo
- Gasto: 2.71 USD de 20.00 USD
- Tiempo: 940 s
- Agentes: 5