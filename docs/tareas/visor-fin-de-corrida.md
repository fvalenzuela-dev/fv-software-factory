# visor-fin-de-corrida

- Resultado: aceptada
- Rama: `feature/visor-fin-de-corrida`
- Camino: `completo`
- SHA base: `4e4fa7ae32a5281acaf15b1d5901d5a614ca3106`
- HEAD: `be33f3eaed1ebdc353833b2e3740a6021ccd19dc`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor en vivo: mostrar que la corrida terminó antes de apagar el sandbox`
- Descripción: ``Issue #12 de GitHub (https://github.com/kuroroluzbell/fv-software-factory/issues/12). ## Qué Que el visor en vivo (la página web de la corrida) muestre claramente que la corrida **terminó**, con su resultado, antes de que el lanzador detenga el contenedor y el visor se apague. ## Por qué - Hoy, al terminar, `finish_run` (`sandbox/launch.py`) trae la rama, publica, rescata `traces.db` y detiene el contenedor. El visor muere con el contenedor. - La página (`board/traces.js`, `pollTraces`, cada `POLL_INTERVAL_MS` = 3 s) solo pasa a «reintentando» (`TEXT_STATUS_RETRYING`) para siempre. Quien la mira no sabe si la corrida terminó, se cayó o sigue. ## Propuesta 1. **Aviso de fin en la página:** cuando el trabajo de la corrida queda cerrado (evento `close` / resultado distinto de `running`), la página muestra un aviso visible con el resultado (aceptada, no aceptada o cortada), la rama, el PR si lo hay y cómo ver la copia rescatada: `/fabrica:tablero <run_id>`. 2. **Gracia antes de apaga…[recortado 506]``
- Criterio 1: `Con un trabajo cerrado, la página del visor muestra un aviso de fin con el resultado en español (aceptada, no aceptada o cortada), la rama, el PR si lo hay y el comando /fabrica:tablero <run_id>; con un trabajo en curso no lo muestra.`
- Criterio 2: `Tras haber visto el fin, una pérdida de conexión muestra «La corrida terminó y el visor se apagó» (con el comando de la copia rescatada) y no «reintentando»; sin haber visto el fin, el comportamiento actual no cambia.`
- Criterio 3: `El lanzador espera una gracia constante (al menos 2 sondeos del visor, por ejemplo 10 s) solo si el visor está activo, después de rescatar traces.db y antes de detener el contenedor; con --no-viewer o sin visor no espera; un Ctrl-C o un corte la saltan.`
- Criterio 4: `La espera usa el reloj y el sleep inyectables de Services y las pruebas no duermen de verdad.`
- Criterio 5: `El subcomando rescatar no cambia.`
- Criterio 6: `La lista blanca de rutas y la seguridad del servidor del visor no cambian (S-01); si hace falta un dato nuevo en la API, sale de traces.db en solo lectura.`
- Criterio 7: `Hay pruebas nuevas en tests/test_traces_web.py o tests/test_dashboard_html.py (aviso de fin y texto de visor apagado) y en tests/test_sandbox_launch_rescue.py (gracia con y sin visor), y la suite completa pasa.`
- Criterio 8: `AGENTS.md, README.md y docs/sandbox.md (sección «Visor») quedan al día (R-09).`

## Qué se hizo
- `test(visor-fin-de-corrida-E1): 🔴 aviso de fin en el visor, run-end y gracia antes de apagar`
- `feat(visor-fin-de-corrida-E1): 🟢 aviso de fin en el visor y gracia antes de apagar el contenedor`
- `test(visor-fin-de-corrida-E1): prueba de caracterización de un error inesperado al dejar el aviso de fin`

## Archivos
- cambiado: `AGENTS.md`
- cambiado: `README.md`
- cambiado: `board/board.py`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `board/traces_query.py`
- cambiado: `docs/sandbox.md`
- cambiado: `sandbox/launch.py`
- cambiado: `tests/test_board_traces.py`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_sandbox_launch_publish.py`
- cambiado: `tests/test_sandbox_launch_rescue.py`
- cambiado: `tests/test_trace_server.py`
- cambiado: `tests/test_traces_query.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python -m pytest tests/test_board_traces.py tests/test_traces_web.py tests/test_dashboard_html.py tests/test_trace_server.py tests/test_sandbox_launch_rescue.py tests/test_sandbox_launch.py -q`
- `python -m pytest -q`
- `python -m pytest --cov=board --cov=sandbox --cov-branch --cov-report=xml && diff-cover coverage.xml --compare-branch=main --fail-under=80`
- `git diff main..HEAD -- board/trace_server.py (debe estar vacío: la lista blanca no cambia)`

## Observaciones menores
- `reviewer`: `` R-10: `board.PR_URL_PATTERN` valida la URL del PR de forma más laxa que `closing.PR_URL_PATTERN`. Se justifica porque `board/` no puede importar `coordinator/` (independencia por diseño, D131), y la URL ya llega validada por `read_publication`. — `board/board.py:41` ``
- `reviewer`: ``El bucle de `wait_viewer_grace` depende de que `ctx.clock` avance. Con el reloj real no hay problema, pero un doble de reloj fijo lo dejaría colgado. Conviene tenerlo presente en las pruebas futuras. — `sandbox/launch.py` (`wait_viewer_grace`)``
- `reviewer`: ``No corrí ningún linter porque `ruff` no está en el entorno; en su lugar compilé el código y revisé la sintaxis del JS.``
- `test-reviewer`: ``Las pruebas del front-end (`tests/test_traces_web.py`) son estructurales. Si se puede, convendría una prueba que ejecute `paintRunEnd` con un DOM simulado y compruebe que `pr_url` con `javascript:` no genera enlace — `tests/test_traces_web.py`.``
- `test-reviewer`: `` `test_the_grace_covers_at_least_two_polls_of_the_page` toma `POLL_INTERVAL_MS` de `traces.js` con una expresión regular. Si se renombra la constante, falla con `AttributeError`, no con un mensaje claro — `tests/test_sandbox_launch_rescue.py`. ``

## Costo
- Gasto: 4.21 USD de 5.00 USD
- Tiempo: 732 s
- Agentes: 5