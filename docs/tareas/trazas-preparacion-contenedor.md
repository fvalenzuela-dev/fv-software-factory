# trazas-preparacion-contenedor

- Resultado: aceptada
- Rama: `feature/trazas-preparacion-contenedor`
- Camino: `completo`
- SHA base: `af9a70f03a42c7e5c785d4904c77434d4a447db5`
- HEAD: `70037dcb5540ae032fbe3ef7a63f9bb07335da08`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Lanzador: registrar en las trazas la preparación del contenedor`
- Descripción: ``Segunda parte de #31. ## Qué El primer minuto de una corrida (instantánea del plugin, `docker run`, cortafuegos, clonado y arranque del visor) ocurre en `sandbox/launch.py` antes de que exista `traces.db`, y es invisible. El lanzador debe medir esos tramos y entregarlos al coordinador, que los registra como el primer paso de la corrida. ## Alcance - `launch.py` mide inicio y fin de cada tramo de preparación con su reloj inyectable. - Se los entrega a `run.py` (por ejemplo, una opción o un archivo dentro del contenedor, fuera del repo) y el coordinador los registra con actor `launcher` usando el mismo evento de paso con duración de #39 (ya en main: evento `step` de `coordinator/run_trace.py`). - Sin tokens ni rutas del host en el detalle (`S-01`, `S-02`).``
- Issue: #40
- Criterio 1: ``Una corrida deja en `traces.db` la preparación del contenedor con su duración, desglosada por tramo.``
- Criterio 2: `Si la entrega falla o los datos son inválidos, la corrida sigue igual (es visibilidad, no un control).`
- Criterio 3: `Los experimentos E13 y E14 siguen funcionando.`
- Criterio 4: ``Pruebas nuevas en rojo antes del cambio; suite en verde; `docs/sandbox.md`, `AGENTS.md` y `README.md` al día (`R-09`).``

## Qué se hizo
- `test(trazas-preparacion-contenedor-E1): 🔴 tramos de preparación del lanzador en las trazas`
- `test(trazas-preparacion-contenedor-E1): 🔴 corregir dos pruebas del rojo (código de la falla simulada y literal del filtro)`
- `feat(trazas-preparacion-contenedor-E1): 🟢 registrar en las trazas los tramos de preparación del contenedor`
- `chore(trazas-preparacion-contenedor-E1): versión 0.22.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/traces_query.py`
- cambiado: `coordinator/run.py`
- cambiado: `coordinator/run_trace.py`
- cambiado: `docs/sandbox.md`
- cambiado: `sandbox/experiments.py`
- cambiado: `sandbox/factory_experiments.py`
- cambiado: `sandbox/launch.py`
- cambiado: `sandbox/launch_steps.py`
- cambiado: `tests/test_coordinator_run.py`
- cambiado: `tests/test_coordinator_run_process.py`
- cambiado: `tests/test_coordinator_run_trace.py`
- cambiado: `tests/test_sandbox_experiments.py`
- cambiado: `tests/test_sandbox_factory_experiments.py`
- cambiado: `tests/test_sandbox_launch.py`
- cambiado: `tests/test_sandbox_launch_steps.py`
- cambiado: `tests/test_traces_query.py`

## Cómo verificarlo
- `python -m pytest tests/test_sandbox_experiments.py tests/test_sandbox_launch.py tests/test_sandbox_factory_experiments.py tests/test_coordinator_run_trace.py tests/test_coordinator_run.py tests/test_coordinator_run_process.py tests/test_traces_query.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `python -m pytest tests/test_plugin_docs.py`

## Observaciones menores
- `reviewer`: `` `R-10`/`R-07`: las etiquetas `"docker run"`, `"firewall"`, `"clone"` y `"mkdir"` aparecen como literal en dos lugares: en las claves de `STEP_BY_LABEL` y en la lista de pasos de `start_container`. Si alguien cambia una etiqueta y no la otra, el tramo se registra con la etiqueta cruda y `read_steps` lo descarta. Conviene definir las etiquetas como constantes compartidas. — `sandbox/experiments.py:114-119`, `sandbox/experiments.py:796-800` ``
- `reviewer`: `` El docstring de `code_lane` sigue diciendo «the Python coordinator's `phase`, `gate` and `step` events» y no menciona los `step` del lanzador. — `board/traces_query.py:552` ``
- `reviewer`: `` `RunTrace.launcher_step` no valida `name` ni `result`: confía en que `run.py` le pasa tramos ya filtrados por `read_steps`. Hoy no es un problema, pero conviene dejarlo escrito en el docstring. — `coordinator/run_trace.py:214` ``
- `reviewer`: `` Los eventos del lanzador se graban al arrancar `run.py`, así que la columna `at` (con la que `code_lane` calcula el inicio del carril) es posterior al tramo real. El plan ya lo lista como riesgo aceptado. — `board/traces_query.py:579` ``
- `test-reviewer`: `Cobertura global 99.61 % → 99.60 %: baja 0.01 puntos (ruido de redondeo, con el diff en 99 %). No bloquea.`
- `test-reviewer`: `` `sandbox/launch_steps.py:210` (rama de lectura que supera el tope tras `lstat`) no tiene prueba. Se puede cubrir con un doble de `os.open` o `fdopen`, o dejar como está. ``
- `test-reviewer`: `` `launch_steps.py:141` y `153`: el coordinador las reporta sin cubrir, pero las pruebas `test_parse_steps_rejects_each_invalid_field` deberían ejercitarlas. Conviene revisar por qué el reporte difiere. ``
- `test-reviewer`: ``No pude comprobar tramo por tramo el orden de nombres (`snapshot`, `docker_run`, `firewall`, `clone`, `mkdir`, `viewer`) en `launch_run`, ni la ausencia del tramo `viewer` con `--no-viewer`, más allá de lo que cubren `tests/test_sandbox_launch.py` y `tests/test_sandbox_experiments.py`.``

## Costo
- Gasto: 4.72 USD de 20.00 USD
- Tiempo: 774 s
- Agentes: 5