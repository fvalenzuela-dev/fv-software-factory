# corregir-rama-existente

- Resultado: aceptada
- Rama: `feature/corregir-rama-existente`
- Camino: `completo`
- SHA base: `b2d94d65712b9fc20ae6205cc8048fce3e87cc11`
- HEAD: `07203578eb2aac89313cad505fc2ac438685d862`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Corregir una rama existente: /fabrica:corregir y probar --mal con una observación`
- Descripción: ``Después de probar una rama con /fabrica:probar, si la persona no queda conforme no puede pedirle a la fábrica que corrija esa misma rama: toda corrida parte de la rama base con una rama nueva y abre un PR nuevo. Se pide una corrida de corrección que continúa una rama existente: `/fabrica:corregir <n.º de PR | rama | run_id> "<observación>"` termina la prueba local de probar si hay una en curso, arma un pedido cuya observación es el pedido (con el pedido original como contexto), el coordinador clona la rama existente sin crearla y fija el SHA base en su punta, corre el ciclo de siempre y, si se acepta, hace push a la misma rama (el PR abierto se actualiza y no se abre otro; sin PR se abre como hoy). Atajo: `/fabrica:probar --mal "<observación>"` hace lo mismo con la rama que se está probando. Solo ramas feature/ o fix/, sin force-push ni reescritura de historia.``
- Issue: #115
- Criterio 1: `schemas/request.schema.json y coordinator/request.py aceptan un campo opcional nuevo para continuar una rama existente; sin él, el comportamiento de toda corrida no cambia y las pruebas existentes siguen pasando sin debilitarse.`
- Criterio 2: `Con ese campo, una rama protegida, mal formada, sin prefijo feature/ o fix/, inexistente en origin o cuya copia local diverge se rechaza con código 2 y un motivo antes de lanzar (en --check y en el lanzador).`
- Criterio 3: `En una corrida de corrección el coordinador no crea la rama: parte de su punta existente como SHA base, y las compuertas (TDD, repo intacto, rutas, tamaño) miden solo los commits nuevos; nunca hay force-push ni reescritura de historia.`
- Criterio 4: `Al cerrar una corrida de corrección aceptada, con PR abierto para esa rama solo se hace push y no se abre otro PR; sin PR se abre como hoy. Hay pruebas de ambos casos.`
- Criterio 5: `El resumen de la corrida de corrección no pisa el de la corrida original: cada corrida deja su propio archivo en docs/tareas/.`
- Criterio 6: `Existe commands/corregir.md (/fabrica:corregir <n.º de PR | rama | run_id> "<observación>") que termina la prueba local en curso si la hay, arma y valida el pedido de corrección con la observación como pedido y el pedido original como contexto (dato, no instrucción) y lo lanza como /fabrica:lanzar.`
- Criterio 7: `/fabrica:probar --mal "<observación>" termina la prueba local y lanza la corrección sobre la rama que se estaba probando; hay pruebas del armado del pedido y del fin de la prueba local.`
- Criterio 8: `README.md, AGENTS.md, docs/coordinador.md, docs/sandbox.md y CHANGELOG.md documentan la corrida de corrección, el campo nuevo del pedido y los dos comandos (R-09).`

## Qué se hizo
- `test(corregir-rama-existente-E1): 🔴 corrida de corrección en el coordinador (continue_branch, PR existente, plan-path --id)`
- `feat(corregir-rama-existente-E1): 🟢 corrida de corrección en el coordinador (continue_branch, PR existente, plan-path --id)`
- `test(corregir-rama-existente-E1): 🔴 lanzador de corrección (check_continue_branch, corregir, probar --mal, correction.py)`
- `feat(corregir-rama-existente-E1): 🟢 lanzador de corrección: /fabrica:corregir, probar --mal y check_continue_branch`
- `test(corregir-rama-existente-E1): 🔴 revisión 1: corregir debe detectar el resumen de la punta (summary_exists)`
- `fix(corregir-rama-existente-E1): 🟢 revisión 1: summary_exists único con cat-file para corregir y check_continue_branch`
- `chore(corregir-rama-existente-E1): versión 1.4.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/board.py`
- cambiado: `commands/corregir.md`
- cambiado: `commands/lanzar.md`
- cambiado: `commands/probar.md`
- cambiado: `coordinator/board_client.py`
- cambiado: `coordinator/briefs.py`
- cambiado: `coordinator/closing.py`
- cambiado: `coordinator/command_guard.py`
- cambiado: `coordinator/git_client.py`
- cambiado: `coordinator/planning.py`
- cambiado: `coordinator/publish.py`
- cambiado: `coordinator/request.py`
- cambiado: `coordinator/run_flow.py`
- cambiado: `docs/coordinador.md`
- cambiado: `docs/sandbox.md`
- cambiado: `sandbox/correction.py`
- cambiado: `sandbox/launch.py`
- cambiado: `sandbox/probar_local.py`
- cambiado: `schemas/request.schema.json`
- cambiado: `tests/review_support.py`
- cambiado: `tests/test_board_plan_path.py`
- cambiado: `tests/test_coordinator_board_client.py`
- cambiado: `tests/test_coordinator_briefs.py`
- cambiado: `tests/test_coordinator_closing.py`
- cambiado: `tests/test_coordinator_command_guard.py`
- cambiado: `tests/test_coordinator_git_client_process.py`
- cambiado: `tests/test_coordinator_planning.py`
- cambiado: `tests/test_coordinator_publish.py`
- cambiado: `tests/test_coordinator_request.py`
- cambiado: `tests/test_coordinator_run_flow.py`
- cambiado: `tests/test_plugin_docs.py`
- cambiado: `tests/test_sandbox_correction.py`
- cambiado: `tests/test_sandbox_launch_correction.py`
- cambiado: `tests/test_sandbox_probar_local.py`

## Cómo verificarlo
- `python -m pytest`
- `python -m pytest --cov --cov-branch --cov-report=xml && diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `python -m pytest tests/test_coordinator_request.py tests/test_coordinator_git_client.py tests/test_coordinator_run_flow.py tests/test_coordinator_closing.py tests/test_coordinator_publish.py tests/test_coordinator_command_guard.py tests/test_board_plan_path.py tests/test_sandbox_launch.py tests/test_sandbox_correction.py tests/test_sandbox_probar_local.py tests/test_plugin_docs.py tests/test_python_compat.py`

## Observaciones menores
- `reviewer`: ``R-07/R-10: `sandbox/launch.py:145` define `SUMMARY_PATH_TEMPLATE = "docs/tareas/{job_id}.md"`, que repite la plantilla de `sandbox/factory_experiments.py:34` (`docs/tareas/{id}.md`) y la ruta que calcula `summary.summary_path`. Es una sola línea y no tiene lógica, así que no bloquea, pero convendría reutilizar una de las dos que ya existen. `sandbox/launch.py:145`.``
- `reviewer`: `` `git_client.is_ancestor` sigue sin usarse en el código de producción. Se mantiene porque el plan la pide. `coordinator/git_client.py:328-335`. ``
- `reviewer`: ``No se pudieron correr `ruff check` ni `ruff format --check` (`PY-08`) porque no están disponibles en el entorno.``
- `test-reviewer`: ``T-01: la cobertura global sigue en 99,31 %, por debajo de la referencia de 99,35 %. Las líneas sin cubrir están en `sandbox/launch.py` (712, 723-724, 1887, 2030, 2455-2456, 2463-2464, 2505-2508, 2513-2514, 2569-2571), `coordinator/closing.py:347-348`, `coordinator/git_client.py:290-291` y `coordinator/request.py:254-255`.``
- `test-reviewer`: ``No leí en detalle `tests/test_plugin_docs.py` ni `tests/test_sandbox_probar_local.py` de las rondas anteriores. En esta ronda no se tocaron.``

## Pruebas existentes modificadas o borradas
- `tests/review_support.py`
- `tests/test_board_plan_path.py`
- `tests/test_coordinator_board_client.py`
- `tests/test_coordinator_briefs.py`
- `tests/test_coordinator_closing.py`
- `tests/test_coordinator_command_guard.py`
- `tests/test_coordinator_git_client_process.py`
- `tests/test_coordinator_planning.py`
- `tests/test_coordinator_publish.py`
- `tests/test_coordinator_request.py`
- `tests/test_coordinator_run_flow.py`
- `tests/test_plugin_docs.py`
- `tests/test_sandbox_probar_local.py`

## Costo
- Gasto: 10.20 USD de 20.00 USD
- Tiempo: 2342 s
- Agentes: 8