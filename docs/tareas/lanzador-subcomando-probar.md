# lanzador-subcomando-probar

- Resultado: aceptada
- Rama: `feature/lanzador-subcomando-probar`
- Camino: `completo`
- SHA base: `4e0d7e4e1c18c2decef05098bc74f08e76a06e37`
- HEAD: `5de1649c5f97dbe8a870cac27375780149121a5d`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Lanzador: subcomando probar para ver funcionando la rama de una corrida`
- Descripción: ``Después de una corrida, la persona no tiene cómo ver funcionando lo que hizo la fábrica: el sandbox solo publica el visor, no la aplicación desarrollada. Se pide un subcomando del lanzador, separado de la corrida: `launch.py probar <run_id | rama>` crea un contenedor nuevo con la misma imagen y el mismo cortafuegos (fabrica-sandbox), clona la rama de trabajo, lee del proyecto un contrato explícito (`.fabrica/probar.json` con `install`, `command`, `port` y `ready_path`), instala dependencias, arranca la aplicación, espera a que `ready_path` responda e imprime `http://127.0.0.1:<puerto>` (puerto publicado solo en 127.0.0.1 del host, como el visor). `launch.py detener <id>` apaga y borra ese contenedor. Límites: la aplicación nunca recibe secretos ni tokens (S-01/S-02); la red es la lista permitida del sandbox, sin ampliarla; solo SQLite (S-03); el stack es el de la imagen (Python y Node). Fuera de alcance: que un agente pruebe la aplicación durante la corrida.``
- Issue: #108
- Criterio 1: `` `launch.py probar <run_id | rama>` crea un contenedor nuevo de la imagen del sandbox con el mismo cortafuegos y lista permitida, clona en él la rama indicada (o la rama de la corrida si recibe un run_id) e imprime un id para detenerlo y la URL `http://127.0.0.1:<puerto>`. ``
- Criterio 2: ``El comando de arranque sale solo de `.fabrica/probar.json` del proyecto, validado contra un esquema nuevo en schemas/ (`install` opcional, `command` y `port` obligatorios, `ready_path` opcional); si el archivo falta o es inválido, sale con código 2, explica qué falta y no crea ningún contenedor.``
- Criterio 3: ``El puerto se publica solo en `127.0.0.1` del host; nunca en 0.0.0.0 del host.``
- Criterio 4: ``El contenedor de `probar` no recibe CLAUDE_CODE_OAUTH_TOKEN, FABRICA_CLAUDE_TOKEN, GH_TOKEN ni FABRICA_GH_TOKEN; una prueba verifica que los argumentos de docker no los nombran.``
- Criterio 5: ``Espera a que `ready_path` responda (con reintentos y un tope de tiempo); si no responde, informa el error, muestra las últimas líneas del registro de la aplicación y deja el contenedor apagado y borrado.``
- Criterio 6: `` `launch.py detener <id>` apaga y borra solo un contenedor creado por `probar` (con su prefijo propio) y rechaza cualquier otro nombre. ``
- Criterio 7: `Pruebas unitarias con un docker falso cubren: contrato válido, contrato ausente o inválido, rama inexistente, puerto, ausencia de tokens, espera agotada y detener.`
- Criterio 8: ``docs/sandbox.md, README.md y AGENTS.md (si corresponde) describen el subcomando, el contrato `.fabrica/probar.json` y sus límites (R-09); CHANGELOG.md tiene la entrada.``

## Qué se hizo
- `test(lanzador-subcomando-probar-E1): 🔴 pruebas de probar y detener`
- `feat(lanzador-subcomando-probar-E1): 🟢 subcomandos probar y detener del lanzador`
- `chore(lanzador-subcomando-probar-E1): versión 1.1.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `docs/sandbox.md`
- cambiado: `sandbox/docker_command.py`
- cambiado: `sandbox/launch.py`
- cambiado: `sandbox/probar.py`
- cambiado: `schemas/probar.schema.json`
- cambiado: `tests/test_sandbox_docker_command.py`
- cambiado: `tests/test_sandbox_launch.py`
- cambiado: `tests/test_sandbox_probar.py`

## Cómo verificarlo
- `python -m pytest tests/test_sandbox_probar.py tests/test_sandbox_docker_command.py tests/test_sandbox_launch.py`
- `python -m pytest`
- `python -m pytest --cov --cov-branch --cov-report=xml && diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `python3 board/schema_check.py --schema schemas/probar.schema.json --file <un contrato de ejemplo> (el esquema es aceptado por schema_check)`

## Observaciones menores
- `reviewer`: `` `R-09`: la fila de `AGENTS.md` «`sandbox/`: lanzador, `probar`, experimentos» no menciona `detener`, aunque el plan lo pedía. Lo explica el tope de 20 000 bytes de `AGENTS.md`, y el enlace lleva a `docs/sandbox.md`, que describe ambos subcomandos — `AGENTS.md:197`. ``
- `reviewer`: ``Hay una constante sin uso: `BRANCH_REF_TEMPLATE` — `sandbox/probar.py:42`.``
- `reviewer`: `` `R-07`: `read_contract` usa el literal `"ready_path"` aunque existe `READY_PATH_KEY` — `sandbox/probar.py` (función `read_contract`). ``
- `reviewer`: `` `R-10`, repetición trivial: - Se repite el paso del cortafuegos `exec_args(config, [CONTAINER_PYTHON, FIREWALL_SCRIPT], user=ROOT_USER)`, que ya existe en `experiments.start_container` — `sandbox/probar.py:start_probe` y `sandbox/experiments.py:start_container`. - El par `repo.resolve()` / `options.output_dir or repo / RESCUE_SUBDIR` aparece tres veces en el código nuevo — `sandbox/launch.py:2173,2201,2216`. ``
- `reviewer`: ``Choque de nombres posible si se prueba la misma rama dos veces en el mismo segundo. - El `docker run` falla por nombre repetido, y `fail_and_clean` hace `docker stop` y `docker rm` de ese nombre: borraría el contenedor de la prueba anterior y su instantánea. - Una salida sería no limpiar cuando falla `docker run`, o agregar más precisión al sello de tiempo — `sandbox/probar.py:probe_id` y `fail_and_clean`.``
- `reviewer`: ``La sugerencia `STOP_HINT_LINE` usa la ruta relativa `python3 sandbox/launch.py`. En cambio, las sugerencias de `rescatar` usan la ruta absoluta de `launch.py` (`docs/sandbox.md`, pedido 4) — `sandbox/probar.py:STOP_HINT_LINE`.``
- `reviewer`: `` `resolve_probe_branch` llama dos veces a `branch_exists` cuando el objetivo tiene forma de `run_id` pero no hay `resultado.json` — `sandbox/launch.py:2177-2180`. ``
- `test-reviewer`: ``T-04: las rutas de error siguen sin prueba. Son `install` con código distinto de 0 (`sandbox/probar.py:311`), el fallo de `command` (`:316`), el fallo de `docker rm` en `detener` (`:352-353`), el fallo de la instantánea del plugin (`:274-277`) y `SandboxConfig` con `ValueError` (`:267-270`). Agregar pruebas de caracterización con `ProbeRunner(fail_when=...)`.``
- `test-reviewer`: ``T-02: `test_a_valid_contract_runs_docker_run_firewall_clone_install_and_command_in_order` busca el cortafuegos pero no comprueba que se ejecute como `root`. Añadir `assert user_of(firewall) == "root"` — `tests/test_sandbox_probar.py:150`.``
- `test-reviewer`: ``T-02: la prueba de espera agotada solo exige que el log aparezca en `out + err`. No verifica que el `tail` se ejecute sobre `APP_LOG_PATH` — `tests/test_sandbox_probar.py:282`.``

## Pruebas existentes modificadas o borradas
- `tests/test_sandbox_docker_command.py`
- `tests/test_sandbox_launch.py`

## Costo
- Gasto: 3.36 USD de 20.00 USD
- Tiempo: 981 s
- Agentes: 5