# probar-local-2

- Resultado: aceptada
- Rama: `feature/probar-local-2`
- Camino: `completo`
- SHA base: `9f52ba0e3c16f8ed2cc2d8ff2eb995dfa8ce5de3`
- HEAD: `33bfa1e96cda2c8e2c992c00833468fca716ffc0`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `/fabrica:probar local: levantar la rama en el equipo de la persona`
- Descripción: `` `/fabrica:probar` hoy levanta la rama en el sandbox (Docker), sin el archivo de entorno local de la persona (protegido por S-01) y con la red cerrada, así que la app no se puede ver funcionando de verdad antes de mergear. Se pide que `/fabrica:probar <n.º de PR | rama | run_id>` trabaje por defecto en el equipo de la persona, como al probar el PR de un compañero: exige árbol limpio, resuelve la rama (PR con `gh pr view <n> --json headRefName`, run_id con su resultado.json), hace `git fetch` y se cambia a ella en la misma carpeta guardando la rama anterior, lee el contrato (.fabrica/probar.json de la rama o el propuesto en .harness/probar/), corre `install`, deja `command` en segundo plano con log en .harness/probar/, espera `ready_path` en http://127.0.0.1:<port> e imprime la URL. `/fabrica:probar --terminar` apaga solo el proceso que levantó (PID y grupo) y vuelve a la rama anterior. La app lee su archivo de entorno por su cuenta; ningún comando lo nombra. El probar con Docker queda c…[recortado 57] ``
- Issue: #113
- Criterio 1: `Con cambios versionados sin commitear, la prueba local se detiene con un motivo claro y no cambia de rama, no hace stash ni descarta nada.`
- Criterio 2: `Acepta un número de PR (resuelto con gh pr view --json headRefName), una rama o un run_id (resuelto con su resultado.json); una rama inexistente sale con un motivo sin tocar el árbol.`
- Criterio 3: `Se cambia a la rama en la misma carpeta, guarda la rama anterior, el PID, el puerto y la ruta del log en .harness/probar/ (escritos solo por el script), corre install y deja command en segundo plano en su propio grupo de procesos, con salida al log.`
- Criterio 4: `Espera a que ready_path responda en http://127.0.0.1:<port> con reintentos y tope; si no responde, apaga el proceso, vuelve a la rama anterior y muestra las últimas líneas del log.`
- Criterio 5: `Si el puerto ya está ocupado o ya hay una prueba local en curso, lo dice y no arranca otra.`
- Criterio 6: `--terminar apaga solo el grupo de procesos que levantó (verificando el PID guardado) y vuelve a la rama anterior; sin prueba en curso lo dice y sale sin error.`
- Criterio 7: `Ningún comando armado por el script ni por commands/probar.md nombra un archivo protegido por S-01; una prueba lo verifica. Solo se cambia de rama: sin commits, merges ni push.`
- Criterio 8: `El probar con Docker existente sigue disponible como opción explícita y sus pruebas siguen pasando sin debilitarse.`
- Criterio 9: `Pruebas unitarias con git y procesos falsos cubren: árbol sucio, PR, rama, run_id, rama inexistente, contrato ausente o inválido, espera agotada, puerto ocupado, prueba en curso y terminar; una prueba de proceso con git real y un servidor HTTP mínimo levanta, responde y termina volviendo a la rama original.`
- Criterio 10: `commands/probar.md, docs/sandbox.md (o el documento que corresponda), README.md y AGENTS.md documentan el modo local, --terminar, la opción aislada y la advertencia de que el código de la rama corre sin aislamiento con las credenciales de la persona (R-09); CHANGELOG.md tiene la entrada.`

## Qué se hizo
- `test(probar-local-2-E1): 🔴 probar local por defecto, --terminar y --aislado`
- `feat(probar-local-2-E1): 🟢 probar local por defecto, --terminar y --aislado`
- `chore(probar-local-2-E1): versión 1.3.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `commands/probar.md`
- cambiado: `docs/sandbox.md`
- cambiado: `docs/tablero.md`
- cambiado: `sandbox/launch.py`
- cambiado: `sandbox/probar.py`
- cambiado: `sandbox/probar_local.py`
- cambiado: `schemas/probar.schema.json`
- cambiado: `tests/test_plugin_docs.py`
- cambiado: `tests/test_sandbox_launch.py`
- cambiado: `tests/test_sandbox_probar.py`
- cambiado: `tests/test_sandbox_probar_local.py`
- cambiado: `tests/test_sandbox_probar_local_process.py`

## Cómo verificarlo
- `python -m pytest tests/test_sandbox_probar_local.py tests/test_sandbox_probar_local_process.py tests/test_sandbox_launch.py tests/test_sandbox_probar.py tests/test_sandbox_docker_command.py tests/test_plugin_docs.py`
- `python -m pytest`
- `python -m pytest --cov --cov-branch --cov-report=xml && diff-cover coverage.xml --compare-branch=<base> --fail-under=80`

## Observaciones menores
- `reviewer`: ``R-10: hay duplicación pequeña al armar la ruta del resultado de un run_id (`output_dir`, `result_path`, `is_safe_run_id` y `lexists`) — `sandbox/launch.py:2215` y `sandbox/launch.py:2240`. Conviene extraer un helper `stored_result_path(options, target)` y usarlo en `resolve_probe_branch` y en `stored_run_branch`.``
- `reviewer`: `` `sandbox/probar.py` no estaba en la lista `files` del plan, de ahí la fricción de la compuerta paths. El cambio es mínimo y compatible: agrega a `read_contract` el parámetro `reference_template` con valor por defecto, para poder leer el contrato de una rama que solo existe en origin. Se justifica — `sandbox/probar.py:97`. ``
- `reviewer`: ``Si `borders.spawn` lanza `OSError` (por ejemplo, si falta `sh`), la carpeta queda en la rama nueva, sin estado y sin volver a la rama anterior. Pasa lo mismo si el proceso muere entre `switch_to` y `write_state` — `sandbox/probar_local.py:555`.``
- `reviewer`: `` `BAD_BRANCH_MESSAGE = "{detail}"` no agrega contexto, y `STATE_UNREADABLE_MESSAGE` muestra la tupla `STATE_KEYS` como detalle, lo que se lee raro — `sandbox/probar_local.py:77` y `sandbox/probar_local.py:289`. ``
- `reviewer`: `` `docs/sandbox.md:230` dice «El comando muestra el contrato antes de lanzar». Quien lo muestra es `/fabrica:probar` (`commands/probar.md`), no `launch.py`. Conviene aclarar a cuál de los dos se refiere. ``
- `test-reviewer`: ``T-04: la rama de HEAD separado no tiene prueba. Es un comportamiento que pide el plan, y la validación de SHA con `check_name(..., detached=True)` también queda sin cubrir. Líneas sin cubrir: `sandbox/probar_local.py:300-302`, `:422` y `:432`. Falta un caso con `git switch --detach` y la restauración posterior.``
- `test-reviewer`: ``T-04: no hay prueba de los errores de `git switch` (`:439-440`), del fallo al escribir el estado con `undo_start` (`:569-571`), ni de los fallos de `git status` y `git remote` (`:358-359`, `:386-387`).``
- `test-reviewer`: ``T-04: la rama de `--terminar` con nombre previo inválido y con `switch_to` fallido no se prueba (`:638-640`, `:648-650`).``
- `test-reviewer`: `` `sandbox/launch.py:2245-2246` queda sin cubrir. ``
- `test-reviewer`: `` `tests/test_sandbox_probar_local_process.py:56`: es la rama de limpieza del `finally`. No es un problema. ``
- `test-reviewer`: `T-01: la cobertura global bajó de 99,47 % a 99,35 %. Añadir los casos anteriores lo recuperaría.`

## Pruebas existentes modificadas o borradas
- `tests/test_plugin_docs.py`
- `tests/test_sandbox_launch.py`
- `tests/test_sandbox_probar.py`

## Costo
- Gasto: 3.20 USD de 20.00 USD
- Tiempo: 993 s
- Agentes: 5