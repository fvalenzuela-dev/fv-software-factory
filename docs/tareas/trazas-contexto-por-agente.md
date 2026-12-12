# trazas-contexto-por-agente

- Resultado: aceptada
- Rama: `feature/trazas-contexto-por-agente`
- Camino: `completo`
- SHA base: `d0252b44256398f15f419a37746481e9820f8ec3`
- HEAD: `c7b3a9150b4010f903fadf4dfd1b770e0e6e3463`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Trazas: % de contexto usado por cada agente`
- Descripción: ``## Qué Medir y exponer, por agente, el **% de la ventana de contexto** que tiene ocupado (en vivo mientras corre y el valor final al terminar). ## Por qué El visor nuevo muestra en la columna de cada agente una barra «CONTEXTO n %». Hoy solo guardamos tokens totales consumidos, que no equivalen al contexto ocupado. ## Alcance - El contexto ocupado es el uso del **último turno** del agente: `input_tokens + cache_read_input_tokens + cache_creation_input_tokens` del último mensaje del asistente en su transcript (lo lee `capture_trace.py`, que ya recorre el transcript para los tokens). - La ventana sale del modelo (por ejemplo 200 000, o 1 000 000 con `[1m]`), en una tabla con un respaldo conocido; si el modelo no se reconoce, se informa el número de tokens sin %. - La API devuelve por carril de agente `context_tokens`, `context_window` y `context_percent`.``
- Issue: #32
- Criterio 1: ``Cada agente de una corrida tiene `context_tokens` y `context_percent` en la API, actualizados mientras corre.``
- Criterio 2: ``Un modelo desconocido no rompe nada: `context_percent` es `null` y se muestran los tokens.``
- Criterio 3: ``Nada del contenido del transcript llega a `traces.db` más allá de las cifras (`S-01`).``
- Criterio 4: ``Pruebas nuevas en rojo antes del cambio; suite en verde; `AGENTS.md` y `README.md` al día (`R-09`).``

## Qué se hizo
- `test(trazas-contexto-por-agente-E1): 🔴 contexto por agente en el carril de trazas`
- `feat(trazas-contexto-por-agente-E1): 🟢 contexto ocupado por agente en el carril de trazas`
- `chore(trazas-contexto-por-agente-E1): versión 0.20.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/traces.js`
- cambiado: `board/traces_context.py`
- cambiado: `board/traces_query.py`
- cambiado: `board/traces_tokens.py`
- cambiado: `tests/test_capture_trace.py`
- cambiado: `tests/test_trace_server.py`
- cambiado: `tests/test_traces_context.py`
- cambiado: `tests/test_traces_query.py`
- cambiado: `tests/test_traces_tokens.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_tokens.py tests/test_traces_context.py tests/test_traces_query.py tests/test_capture_trace.py tests/test_trace_server.py tests/test_traces_web.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`

## Observaciones menores
- `reviewer`: ``El tooltip muestra `context_percent` tal cual llega en el JSON. En JS, un `50.0` de Python se ve como «50 %», sin el decimal, y el separador es el punto. Si se quiere un formato uniforme, se puede usar `toFixed(1)` o un formateador compartido — `board/traces.js:495`.``
- `reviewer`: `` `CHANGELOG.md` no tiene entrada en `## [Sin publicar]`, aunque los cambios recientes del repo la agregan en su commit 🟢. El plan no la pedía, así que no bloquea — `CHANGELOG.md:5`. ``
- `reviewer`: `` `_is_known` busca la familia como subcadena en todo el nombre (`"opus" in name`). Un nombre raro que empiece con `claude` y contenga esa palabra en otro lugar contaría como conocido. El riesgo es bajo — `board/traces_context.py:23`. ``
- `test-reviewer`: ``T-02: la prueba del tooltip en `tests/test_traces_web.py` solo busca cadenas en el JS (`context_tokens`, `context_percent`, las plantillas en español). Si cambiara la lógica de ramas de `laneTooltip` (con o sin porcentaje), no fallaría. El repo no tiene un runner de JS, así que es aceptable, pero queda como riesgo.``
- `test-reviewer`: ``El informe del implementer dice que no midió la cobertura de `board/traces_context.py` porque `diff-cover` no cuenta los archivos nuevos. Las 221 líneas del diff medidas por el coordinador dan 100 %, y sus ramas quedan cubiertas por las pruebas parametrizadas.``
- `test-reviewer`: ``No pude ver la mayor parte del bloque de evidencia (recortado) ni la línea del 🟢. Me apoyo en el hecho de que la suite en `HEAD` está verde y en el informe del implementer.``

## Costo
- Gasto: 3.35 USD de 20.00 USD
- Tiempo: 530 s
- Agentes: 5