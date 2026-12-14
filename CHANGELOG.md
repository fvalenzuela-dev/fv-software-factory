# Changelog

Todos los cambios relevantes del harness se registran aquí. El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el versionado sigue [SemVer](https://semver.org/lang/es/).

## [Sin publicar]

## [1.5.1] - 2026-12-14

### Corregido

- La subida de versión del cierre también actualiza el lockfile del proyecto (`uv.lock` junto a `pyproject.toml`, `package-lock.json` junto a `package.json`) en el mismo commit que el manifiesto y `CHANGELOG.md`, para que `uv lock --check`, `uv sync --locked` y `npm ci` no fallen en CI por la versión vieja del propio proyecto. La edición es por texto; si el lock no trae el proyecto, trae otra versión que el manifiesto o no se puede leer, no se sube la versión y queda el problema del cierre.

## [1.5.0] - 2026-12-14

### Cambiado

- La prueba local de `launch.py probar` (y `/fabrica:probar`) usa un `git worktree` desechable en `../<repo>.probar/<rama>` en lugar de cambiar de rama en la carpeta de la persona: ya no exige árbol limpio, enlaza los archivos ignorados de la raíz del repo (sin abrirlos ni nombrarlos) y `--terminar` borra el worktree. El estado `.harness/probar/local.json` guarda `worktree` en lugar de `previous` y `detached`.

## [1.4.0] - 2026-12-14

### Agregado

- Corrida de corrección: el pedido admite `continue_branch` y el coordinador continúa esa rama existente desde su punta (`git_client.continue_branch`), mide solo los commits nuevos, hace push a la misma rama sin force y no abre otro PR si ya hay uno (`gh pr list`). Comando `/fabrica:corregir <n.º de PR | rama | run_id> "<observación>"` y opción `/fabrica:probar --mal "<observación>"` (`launch.py corregir` y `probar --mal`), módulo `sandbox/correction.py` y `board.py plan-path --id`.

## [1.3.0] - 2026-12-13

### Agregado

- `launch.py probar --terminar` (y `/fabrica:probar --terminar`): apaga solo el grupo de procesos de la prueba local, tras verificar la huella de arranque del PID, y vuelve a la rama anterior. Módulo nuevo `sandbox/probar_local.py`, que guarda el estado en `.harness/probar/local.json`.

### Cambiado

- `launch.py probar <n.º de PR | rama | run_id>` ahora levanta la rama por defecto **en el equipo de la persona**, en su misma carpeta y con su archivo de entorno (exige árbol limpio, cambia de rama, corre `install` y `command` y espera `ready_path` en `127.0.0.1`); el código de la rama corre sin aislamiento y con sus credenciales. El contenedor aislado de antes queda tras `--aislado`, sin cambios.

## [1.2.0] - 2026-12-13

### Agregado

- Comando `/fabrica:probar <run_id | rama>` y opción `launch.py probar --contract <ruta>`: si la rama no trae `.fabrica/probar.json`, el comando propone el contrato desde sus manifiestos, lo guarda en `.harness/probar/` y lanza con el archivo (solo archivos regulares de esa carpeta, sin enlaces). Módulo `sandbox/probar.py`: `validate_contract` y `read_local_contract`.

## [1.1.0] - 2026-12-13

### Agregado

- Lanzador: `launch.py probar <run_id | rama>` levanta la aplicación de una rama en un contenedor aislado (misma imagen y cortafuegos, sin tokens) y da su URL en `127.0.0.1`, según `.fabrica/probar.json` validado con `schemas/probar.schema.json`; `launch.py detener <id>` la apaga y la borra (solo contenedores `fabrica-probar-*`). Módulo nuevo `sandbox/probar.py` y `docker_command.probe_run_args` y `clone_branch_args`.

## [1.0.1] - 2026-12-13

### Corregido

- Trazas: `traces_redact` enmascara también los JWT, los tokens de Slack, Stripe, Google, npm y GitLab y la credencial de `Authorization: Basic`, y `board.record_trace_event` enmascara todo `detail` de los eventos de `board.py` (por ejemplo el título de `job-start`); `RunTrace` ya no enmascara por su cuenta.

## [1.0.0] - 2026-12-13

### Cambiado

- El repo se trasladó a `fvalenzuela-dev/fv-software-factory` y el comando de instalación del marketplace usa la ruta nueva (`/plugin marketplace add fvalenzuela-dev/fv-software-factory`).

## [0.39.0] - 2026-12-13

### Agregado

- Rutas protegidas: la compuerta de rutas devuelve el trabajo al `implementer` si toca `.github/workflows/`, `pytest.ini`, `.coveragerc` o `tox.ini` sin que el pedido lo autorice con el campo nuevo `allow_protected_paths`.
- Los revisores y el resumen de la corrida reciben la lista de pruebas existentes modificadas o borradas (`git_client.modified_existing_tests`).
- Prueba de punta a punta del coordinador (`tests/test_coordinator_end_to_end.py`): corre `coordinator/run.py` como subproceso con un `claude` simulado en `PATH` (`tests/fake_claude.py` y `tests/e2e_support.py`) y cubre el camino directo, el completo y el rechazo repetido (`three_rejections`), sin red, Docker, tokens ni publicación. No cambia `coordinator/`.

### Cambiado

- `tests/test_plugin_docs.py` deja de exigir 15 frases de prosa en los prompts del `planner`, `explorer`, `implementer`, `reviewer` y `test-reviewer`, en `medicion-manual.md` y en el README: reescribir un prompt con otras palabras ya no rompe la suite. Se conservan las comprobaciones de estructura, las frases retiradas (prohibidas) y las que nombran algo que el código lee (constantes de `briefs`, rutas, comandos, códigos de regla y el contrato de veredicto).

## [0.38.1] - 2026-12-13

### Agregado

- Integración continua con GitHub Actions (`.github/workflows/ci.yml`): corre la suite con cobertura en cada PR y en cada push a `main` (Python 3.9 y 3.12) y, en los PR, exige 80 % de cobertura sobre las líneas cambiadas con `diff-cover`.

### Corregido

- El coordinador ya no sube la versión si `## [Sin publicar]` de `CHANGELOG.md` no tiene ninguna entrada (viñeta): antes dejaba una sección de versión vacía; ahora lo trata como los demás problemas de versión (`coordinator/versioning.py`, `NO_ENTRIES_MESSAGE`).
- Los hooks de seguridad `protect_secrets.py` y `block_remote_databases.py` fallan cerrado: ante un error interno o una entrada inválida bloquean la llamada con código 2 y un mensaje claro, en vez de salir con código 1 y dejar pasar la herramienta. Se suman pruebas de fallo cerrado y las primeras pruebas de `block_remote_databases.py`.

## [0.38.0] - 2026-12-13

### Cambiado

- El informe del `explorer` pasa a escribirse para el `planner`: `agents/explorer.md` suma las secciones opcionales `## Archivos a tocar`, `## Pruebas existentes`, `## Documentación` y `## Riesgos y bloqueos`, fija un tamaño de unos 5 000 caracteres y quita `rg` de los comandos de lectura.
- Se elimina la profundidad del encargo del `explorer`: `coordinator/briefs.py` ya no define `DEPTH_QUICK`, `DEPTH_MEDIUM`, `DEPTH_THOROUGH` ni `FACT_DEPTH`, y `explorer_brief` y `coordinator/planning.py` dejan de pasarla; `AGENTS.md` y `docs/coordinador.md` quedan al día.

## [0.37.2] - 2026-12-13

### Corregido

- El enlace al PR de la cápsula de estado del visor (`board/traces.js`) se abre en una pestaña nueva (`target="_blank"`); `docs/tablero.md` lo refleja.

## [0.37.1] - 2026-12-13

### Corregido

- Compatibilidad con Python 3.9: `review_cycle` ya no falla al importarse (el campo `base_suite` ocultaba el módulo del mismo nombre) y las pruebas usan `Optional[X]` en vez de `X | None`.

## [0.37.0] - 2026-12-13

## [0.36.0] - 2026-12-13

### Cambiado

- El prompt del `reviewer` se acota (de 141 a unas 95 líneas): quita los controles de historia y de orden rojo/verde que ya hacen las compuertas del coordinador y aclara que `REVISIÓN MANUAL` termina la corrida como no aceptada (`manual_review`); suma pruebas de longitud y de frases en `tests/test_plugin_docs.py`.

## [0.35.2] - 2026-12-13

## [0.35.1] - 2026-12-13

## [0.35.0] - 2026-12-13

### Cambiado

- El README pasa a ser una guía de uso de la fábrica, con «Credenciales» por servicio y por sistema operativo (macOS, Linux y Windows); el detalle del coordinador, del lanzador y del visor pasa a `docs/`.

## [0.34.0] - 2026-12-13

## [0.33.0] - 2026-12-13

### Cambiado

- El encabezado del visor muestra cápsulas de la corrida (título, estado, inicio, costo, duración con reloj en vivo y tokens de caché leída, entrada y salida) y reemplaza el recuadro de fin `#traces-end`; `/api/jobs` suma `tokens_detail`.

## [0.32.0] - 2026-12-12

### Cambiado

- El prompt del `test-reviewer` se acota (de 206 a unas 120 líneas) y la medición manual pasa a `skills/testing-standards/medicion-manual.md`, que solo se lee cuando la suite o la evidencia del coordinador dicen `no medida` o no vienen.

## [0.31.1] - 2026-12-12

## [0.31.0] - 2026-12-12

### Cambiado

- `AGENTS.md` se adelgaza (por debajo de 20 KB) y el detalle técnico de cada módulo pasa, sin cambios, a `docs/coordinador.md`, `docs/estado-de-trabajos.md`, `docs/trazas.md`, `docs/tablero.md` y `docs/sandbox.md`, enlazados desde `AGENTS.md`; las pruebas de documentación vigilan también esos documentos.

## [0.30.0] - 2026-12-12

## [0.29.0] - 2026-12-12

## [0.28.2] - 2026-12-12

### Corregido

- Visor de trazas: la barra «CONTEXTO» usa la ventana real del modelo: la que informa Claude Code en `modelUsage.<modelo>.contextWindow` (guardada en `detail.context_window` del `agent_run`) o, si falta, la tabla de `board/traces_context.py`, ahora con 1 000 000 para `claude-opus-5*` y `claude-sonnet-5*` (antes 200 000, y el porcentaje salía unas 5 veces más alto).

## [0.28.1] - 2026-12-12

## [0.28.0] - 2026-12-12

### Cambiado

- Visor de trazas más limpio: la cascada ya no dibuja la fila de bloques por fase ni su detalle, la fila de código se rotula «Código» con el subtítulo «orquestador», el hash de la selección queda como `#<corrida>` y se quitan el botón «Activar avisos», las notificaciones del navegador y la hora de actualización. Los eventos `phase` se siguen guardando y la API no cambia.

## [0.27.0] - 2026-12-12

## [0.26.1] - 2026-12-12

## [0.26.0] - 2026-12-12

## [0.25.0] - 2026-12-12

## [0.24.0] - 2026-12-12

## [0.23.0] - 2026-12-12

## [0.22.0] - 2026-12-12

## [0.21.0] - 2026-12-12

### Agregado
- Coordinador y trazas (`trazas-pasos-coordinador-con-duracion`, issue #39): cada paso del coordinador (rama, suite en la base, compuertas, suite y evidencia en HEAD, `combine`, versión, resumen, push y PR) queda en `traces.db` como evento `step` con inicio, fin y resultado; el carril «Código» de la API trae esos pasos y `/api/jobs/<id>/stats` suma `time_split` con el tiempo de Python y el de agentes.

## [0.20.2] - 2026-12-12

### Corregido
- Coordinador (`resumen-head-y-costo-agente-cortado`, issue #41): el resumen y `CloseOutcome` informan el `HEAD` real de la rama al terminar el ciclo, un agente cortado por el tope de tiempo (código 124) se nombra así y su costo se estima con lo que se pueda leer antes de asumir el tope entregado.

## [0.20.1] - 2026-12-12

### Corregido
- Visor en vivo (`visor-preparando-corrida`, issue #36): mientras la corrida prepara el contenedor y todavía no hay trabajos, el visor del contenedor (`/api/jobs` con `live: true`, solo con `--bind all`) dice «Preparando la corrida…» con un indicador de actividad en vez de quedar en blanco; el tablero del host y las copias rescatadas siguen con el aviso de siempre. Pruebas en `tests/test_traces_web.py`.

## [0.20.0] - 2026-12-12

### Cambiado
- Visor en vivo (`tablero-sin-tarjeta-unica`): con una sola corrida en `/api/jobs` el recuadro de tarjetas se oculta y esa corrida se selecciona sola (un hash válido manda); con dos o más o con cero todo sigue igual. Pruebas en `tests/test_traces_web.py`.

## [0.19.0] - 2026-12-12

### Cambiado
- Implementer (`acotar-prompt-implementer-3`): `agents/implementer.md` baja de 121 a 94 líneas; el `k` de `revisión <k>:` es el del encargo (hecho «Ronda de corrección») y vale también para las devoluciones de las compuertas, toda devolución exige al menos un commit nuevo, corre la suite antes del 🔴 e informa cada «falla previa», ya no pide cobertura sobre el diff, mutación ni carga (las mide el coordinador) y los obstáculos terminan la corrida como no aceptada. Pruebas en `tests/test_plugin_docs.py`.

## [0.18.0] - 2026-12-12

## [0.17.0] - 2026-12-12

### Agregado
- Visor en vivo (`notificacion-fin-corrida`, issue #23): al terminar una corrida que la página vio en curso, `board/traces.js` lanza una notificación del sistema («Corrida terminada», con resultado y rama; una por corrida) y el botón «Activar avisos» pide el permiso solo con su clic. Sin permiso o sin soporte el visor sigue igual; la API y la lista blanca no cambian (`S-01`). Pruebas en `tests/test_traces_web.py` y `tests/test_dashboard_html.py`.
- Coordinador (`subir-version-al-abrir-pr`, issue #21): una corrida aceptada deja en su rama un commit `chore(<ámbito>): versión X.Y.Z` con la versión subida según SemVer (`fix` sube el PARCHE y `feature` el MENOR; el MAYOR nunca es automático) en `.claude-plugin/plugin.json`, `pyproject.toml` o `package.json` y `CHANGELOG.md` con `[Sin publicar]` pasado a `[X.Y.Z] - AAAA-MM-DD`, antes del commit del resumen. Si no se puede subir, la fábrica abre el PR igual y lo anota en «Problemas del cierre» del resumen. Módulo nuevo `coordinator/versioning.py`, `git_client.commit_files` y `render_summary(closing_problems=...)`. Pruebas en `tests/test_coordinator_versioning.py`, `tests/test_coordinator_closing.py`, `tests/test_coordinator_closing_process.py` y `tests/test_coordinator_git_client*.py`.
- Sandbox (`mutmut-en-sandbox`): la imagen `fabrica-sandbox` instala `uv==0.13.15` y, con él, `mutmut==2.5.1` en un entorno de Python 3.13 (`uv tool install --python 3.13`, porque `pony` no importa en 3.15), para que el `test-reviewer` mida la mutación (`T-11`) de las etapas críticas dentro del contenedor. Hay que reconstruir la imagen con `docker build -t fabrica-sandbox sandbox/`. Prueba en `tests/test_sandbox_image.py`.

## [0.16.0] - 2026-12-12

### Agregado
- Visor en vivo (`visor-fin-de-corrida`, issue #12): cuando el trabajo de la corrida queda cerrado, la página (`board/traces.js`) muestra un aviso de fin con el resultado en español, la rama, el PR si lo hay y el comando `/fabrica:tablero <run_id>`; si después pierde la conexión dice «La corrida terminó y el visor se apagó» en lugar de «reintentando». El lanzador (`sandbox/launch.py`) espera una gracia corta, solo con el visor activo, después de rescatar `traces.db` y antes de detener el contenedor (un `Ctrl-C` o un corte la saltan; `rescatar` no cambia). La lista blanca del servidor no cambia (`S-01`). Pruebas en `tests/test_traces_web.py`, `tests/test_dashboard_html.py`, `tests/test_traces_query.py`, `tests/test_board_traces.py`, `tests/test_trace_server.py`, `tests/test_sandbox_launch_rescue.py` y `tests/test_sandbox_launch_publish.py`.

### Cambiado
- Coordinador (`presupuesto-20-usd`, issue #14): el presupuesto por defecto de una corrida sube de 5 a 20 USD (`DEFAULT_BUDGET_USD` en `coordinator/request.py`); `limits.budget_usd` y `--budget-usd` siguen mandando, y `agent_timeout_s` (900) y `total_timeout_s` (3 600) no cambian.
- Planner (`quitar-tope-etapa`, issue #11): se quita el tope de tamaño de la etapa; el plan cubre la tarea completa aunque pase de 8 archivos o 400 líneas. El esquema deja de limitar `stage.files` y `stage.estimated_lines`, el `planner` ya no bloquea por tamaño ni por «varios objetivos», `board.py` elimina `MAX_STAGE_FILES` y `MAX_STAGE_LINES` (`diff-check --mode stage` mide sin umbrales, con `limits` `{}` y `exceeded` `[]`) y `gates.check_size` en `stage` siempre pasa. El camino directo no cambia.
- Planner (`acotar-prompt-planner-2`): `agents/planner.md` baja de 191 a 109 líneas; las tablas del esquema pasan a una lista de las 18 claves obligatorias, se quitan las cinco reglas cruzadas repetidas y los respaldos con `CLAUDE_PLUGIN_ROOT` (el encargo siempre trae las rutas del esquema y del validador). Pruebas en `tests/test_plugin_docs.py`.

## [0.15.2] - 2026-12-11

### Corregido
- Pruebas (`prueba-stop-sin-ps`): `process_is_gone` de `tests/test_coordinator_stop_process.py` lee el estado del proceso desde `/proc/<pid>/stat` y usa `ps` solo donde no hay `/proc`; dentro de la imagen `fabrica-sandbox`, que no trae `procps`, fallaba con `FileNotFoundError: 'ps'`.

## [0.15.1] - 2026-12-11

### Corregido
- Sandbox (`contenedor-init`): el contenedor arranca con `--init` (`docker_command.run_args`, constante `INIT_FLAG`) para que tini recoja los procesos zombi; antes `sleep infinity` era el PID 1 y no los recogía, y en la corrida `acotar-prompt-planner-20261211-215306` 508 zombis (491 de `git`) llenaron `--pids-limit 512` y ningún `docker exec` pudo arrancar. Pruebas en `tests/test_sandbox_docker_command.py` y `docs/sandbox.md` actualizado.

## [0.15.0] - 2026-12-11

### Agregado
- Instalación desde un marketplace (`fabrica-desde-claude`): `.claude-plugin/marketplace.json` declara `fabrica-marketplace` con el plugin `fabrica` (fuente `./`, sin versión propia) y se instala con `/plugin marketplace add kuroroluzbell/fv-software-factory` y `/plugin install fabrica@fabrica-marketplace`; el README explica la instalación, cómo construir la imagen desde el `installPath` y el bloque de `~/.zshrc` que exporta solo `FABRICA_CLAUDE_TOKEN` y `FABRICA_GH_TOKEN`; la función `fabrica` pasa a ser opcional. `FABRICA_GH_TOKEN` es el respaldo de `GH_TOKEN` en el lanzador (mismas reglas que `FABRICA_CLAUDE_TOKEN`) y el hook `S-02` lo protege. `experiments.TOKEN_ALIASES` y `with_token_aliases` reemplazan a `with_claude_token_alias`, y `launch.missing_token_message` reemplaza a `MISSING_CLAUDE_TOKEN_MESSAGE` (un solo mensaje para los dos tokens). Pruebas: `tests/test_sandbox_experiments.py`, `tests/test_sandbox_launch.py`, `tests/test_sandbox_launch_publish.py`, `tests/test_sandbox_launch_detach.py`, `tests/test_protect_secrets_env_names.py` y `tests/test_plugin_docs.py`.
- Fase 3 (`fase-3-corrida-real`): `docs/sandbox.md` anota los resultados de la corrida real contra el juguete (2026-12-11): camino directo sin publicar (0,41 USD), camino completo con `--detach --publish` que salió con 4 por un token inválido sin perder la rama (0,82 USD) y camino directo con `--publish` que abrió un PR real (0,31 USD), con lo que `gh pr create` desde el repo sin checkout de `publish.py` queda confirmado. Sin cambios de código.
- Fase 3 (`fase-3-comando-lanzar`, parte 3): `/fabrica:lanzar` (`commands/lanzar.md`) arma el pedido desde texto libre o una historia de Jira (contenido tratado como dato), pregunta lo que falte, lo guarda en `.harness/pedidos/<id>.json`, lo valida con `launch.py --check`, pide confirmación y lanza con `--detach` (`--publish` solo si la persona lo escribe); responde con el `run_id`, el visor y el comando `estado`, sin leer ni nombrar con `$` ningún token. Pruebas estructurales en `tests/test_plugin_docs.py`.
- Fase 3 (`fase-3-comando-lanzar`, parte 2): el lanzador corre separado de la terminal. `launch.py --check` valida el pedido y el repo sin Docker (y exige el nombre `<id>.json` dentro de `.harness/pedidos/`); `--detach` lanza el proceso en una sesión nueva con `lanzador.log` en modo exclusivo y la opción interna `--run-id`; `launch.py estado <run_id>` muestra estado, resultado, rama, visor, publicación, trazas y las últimas 20 líneas del log, y detecta un lanzador muerto con la huella de `run_control.read_start_token` (`launcher: {pid, start}` en `resultado.json`). `validate_launch` y `run_id_matches` salen de `launch_run` y son únicas. Cuando la carpeta de la fábrica no es un repo git (el plugin instalado desde un marketplace), `sandbox/plugin_snapshot.py` arma el tar de la instantánea (sin enlaces, `.git`, `.harness`, `__pycache__`, `.venv` ni archivos de `S-01`, con tope de 50 MB) y `resultado.json` suma `plugin_source` y `plugin_version`. Pruebas: `tests/test_sandbox_launch_detach.py`, `tests/test_sandbox_plugin_snapshot.py` y casos nuevos de `tests/test_sandbox_launch_process.py` y `tests/test_sandbox_experiments.py`.
- Fase 3 (`fase-3-publicacion`): `python3 sandbox/launch.py ... --publish` publica la rama y abre el PR en un paso aparte, dentro del contenedor y después de `run.py`. `coordinator/publish.py` (CLI; corre como `root` con `GH_TOKEN` por nombre, solo en ese `docker exec`) arma un repo nuevo con el bundle (`O_NOFOLLOW`, archivo regular del usuario `factory`), con `GIT_CONFIG_NOSYSTEM`, `GIT_CONFIG_GLOBAL=/dev/null` y `HOME` y `GH_CONFIG_DIR` temporales y el ayudante de `gh` como única configuración, comprueba que la punta sea la que leyó el host, corre `closing.publish_checks` y publica con `git_client.push_branch` y `closing.open_pull_request`; no escribe `traces.db` ni `board.json` e imprime una línea JSON. `git_client.fetch_bundle` (con `GitError.rejected`) es la única importación de bundles y `launch.import_bundle` pasa a ser una envoltura. `publish.github_remote_url` es la única validación de la URL del `origin`; `Context.run_github` suma `user` y `stdin`. El lanzador suma `publish_mode` (aceptada: push y PR; no aceptada: solo push; cortada o sin rama: nada), `publish` en `resultado.json`, el aviso con la URL o el problema y el código `4` para una corrida aceptada cuya publicación falló; `rescatar` no publica. Pruebas: `tests/test_coordinator_publish.py`, `tests/test_coordinator_publish_process.py`, `tests/test_sandbox_launch_publish.py` y casos nuevos de `tests/test_coordinator_git_client.py`, `tests/test_coordinator_git_client_process.py` y `tests/test_sandbox_experiments.py`.
- Fase 3 (`fase-3-corte-rescate-y-visor`): corte ordenado, `rescatar` y visor de la corrida. El lanzador corta con `coordinator/stop.py` dentro del contenedor (sin token) y espera, con tope de 120 s, a que desaparezca `pids.json` antes de traer la rama y rescatar (un segundo `Ctrl-C` salta la espera y un tercero deja el contenedor vivo); `launch.py rescatar <run_id>` recupera la rama y `traces.db` de un contenedor vivo o detenido con la misma `finish_run` y sin token; `resultado.json` se escribe desde antes de `prepare_container` (`status` `running` y luego `finished`); nuevas precondiciones (base detrás de su upstream e imagen inexistente, ambas con `2`); visor en vivo dentro del contenedor (`--no-viewer`, `--viewer-port`; `infra_experiments.viewer_command` compartida con E10); `trace_server.py --traces <ruta>` y `board.py dashboard --run <run_id>` (`/harness:tablero <run_id>`) abren una `traces.db` rescatada en solo lectura; el pedido se lee con `schema_check.read_json`, el error inesperado guarda su tipo y mensaje enmascarado y el aviso de una rama que no volvió propone `rescatar`. `rescue.close_container` y `board.RUNS_DIR` (única carpeta de las corridas) son nuevas. Pruebas: `tests/test_sandbox_launch_rescue.py`, `tests/test_trace_server_traces.py` y casos nuevos de `tests/test_board_dashboard.py`, `tests/test_sandbox_infra_experiments.py` y `tests/test_sandbox_launch_process.py`.
- Fase 3 (`fase-3-lanzador`): `sandbox/launch.py`, el lanzador mínimo sin publicar. Valida el pedido y el repo del host antes de Docker (códigos `2`), prepara el contenedor `fabrica-<run_id>` con la maquinaria de `experiments`, corre el coordinador con `--no-publish` (`factory_experiments.run_coordinator`, compartida con E13 y E14; solo esa llamada lleva `CLAUDE_CODE_OAUTH_TOKEN`, por nombre), trae la rama al repo del host por un bundle verificado (`bundle verify`, `transfer.fsckObjects`, sin checkout), rescata `traces.db` en `<proyecto>/.harness/corridas/<run_id>/` y escribe `resultado.json`; todo fin pasa por un `finally` y una falla de infraestructura sale con `5` dejando el contenedor vivo. `rescue_container` suma `close` (con `False` rescata sin detener ni eliminar el contenedor) y `experiments.discard_snapshot`. Pruebas: `tests/test_sandbox_launch.py`, `tests/test_sandbox_launch_process.py` y casos nuevos de `tests/test_sandbox_factory_experiments.py` y `tests/test_sandbox_rescue.py`.
- Sandbox (`e3-confirmado`): E3 pasó en una corrida real (`20261208-153824`, `--only E3`, Claude Code `2.1.337`) tras `fix/registro-de-bloqueos`: 3 eventos `tool_denied`, las 3 llamadas bloqueadas cerradas como `error` y el agente principal con tokens registrados (4 de entrada, 453 de salida). `docs/sandbox.md` pasa E3 a `pasó` y quita el pendiente de repetirlo; `README.md` actualiza su estado.
- Fase 2 (`resultados-corrida-de-humo`): resultados reales de la corrida de humo (D140) en `docs/sandbox.md`: E13 (camino directo) y E14 (camino completo, tras actualizar el clon del juguete) pasaron con 0,37 y 0,78 USD de gasto; E10 pasó; E6 falló igual (confirma D5) y E3 sigue parcial, con un hallazgo nuevo pendiente: `capture_trace` no registró ningún `tool_denied` con Claude Code `2.1.337` real. "Cómo correr los experimentos" avisa que el clon debe estar al día con `origin/main` y que E10 permite ver la corrida en vivo.
- Fase 2 (`corrida-de-humo`): `sandbox/factory_experiments.py` con E13 (camino directo) y E14 (camino completo, el «E13b» de D15), que corren el coordinador dentro del contenedor contra el juguete con Claude Code real (`run.py ... --no-publish`, sin `GH_TOKEN`, solo `CLAUDE_CODE_OAUTH_TOKEN` por nombre, pedido escrito dentro del contenedor por stdin) y se evalúan tras el rescate con `experiment_checks.evaluate_factory_run` (código de salida, resumen en la rama y eventos `agent_run`, `run_totals` y `close`). `experiments.OPT_IN_EXPERIMENTS`: E13 y E14 solo corren con `--only`. `Context.run_with_claude_token`, único lugar del `docker exec` con el token de Claude; E6 usa `harness:planner`. La imagen instala `pytest==8.4.2`, `pytest-cov==7.1.0` y `diff-cover==10.0.0`. Los resultados reales se documentan en un pedido posterior. Pruebas: `tests/test_sandbox_factory_experiments.py` y casos nuevos de `tests/test_sandbox_experiments.py`, `tests/test_sandbox_experiment_checks.py` y `tests/test_sandbox_image.py`.
- Fase 2 (`visor-costo-por-agente`): el tablero muestra tokens y costo por agente y el total de la corrida. `board.TRACE_KIND_AGENT_RUN` y `TRACE_KIND_RUN_TOTALS` (reutilizadas por `coordinator/run_trace.py`), `traces_query.agent_costs` y `run_cost` (el total sale del último `run_totals` válido o, si no, de la suma de las filas, marcado `final`), `cost_usd` en `/api/jobs`, `costs` en `/api/jobs/<id>/stats` y `cost_usd` y `avg_job_cost_usd` en `/api/stats`; en el visor, el bloque «Costo por agente» y el costo total en «Estadísticas» y el costo en la tarjeta y el encabezado de «Trazas». Sin rutas nuevas ni cambios en la lista blanca. Pruebas: `tests/test_traces_costs.py` y casos nuevos de `tests/test_trace_server.py`, `tests/test_stats_web.py`, `tests/test_traces_web.py` y `tests/test_coordinator_run_trace.py`.
- Fase 2 (`flujo-y-cli`): `coordinator/planning.py` (`read_plan` y `file_digest` leen y validan el plan que escribió el `planner` —nunca siguen enlaces, tope de 200 000 bytes, huella previa para saber que se reescribió, `id` y `branch` del pedido, todos los errores juntos—; `run_planning` lanza al `explorer` y al `planner` con un reintento cada uno y `job_start` con el plan y la etapa), `gates.check_plan`, `briefs.explorer_retry_brief` y `planner_fix_brief`, `summary.early_ending` y los motivos `planner_failed`, `plan_invalid`, `plan_blocked`, `board_failed`, `setup_failed`, `flow_error` e `interrumpida`, `review_round.check_repo` y `review_cycle.unusable` públicos, `coordinator/run_flow.py` (`run_flow`: foto previa, rama, `job_start` y `begin` en ese orden, caminos completo y directo y cierre garantizado con `close_run` y `RunControl.end` ante cualquier excepción o interrupción; `exit_code` con `0`, `1`, `3` y `4`) y `coordinator/run.py` (`python3 -I coordinator/run.py --repo <ruta> --request <pedido.json>` con `--plugin-dir`, `--budget-usd`, `--agent-timeout`, `--total-timeout` y `--no-publish`; `2` ante un error de uso o un fallo antes de crear la rama). `request.load_request` suma `limits_override` para los topes de la CLI. Pruebas: `tests/test_coordinator_planning.py`, `tests/test_coordinator_run_flow.py`, `tests/test_coordinator_run.py` y `tests/test_coordinator_run_process.py`.
- Fase 2 (`cierre`, parte D, guarda de comandos): `coordinator/command_guard.py`, módulo hoja con `check_arguments` (movida desde `closing.py`, que la reexporta), `OutcomeMessages` y `outcome_problem`, la única traducción de un `ProcessOutcome` a un motivo; `git_client.push_branch` aplica la guarda antes de lanzar (un token prohibido es un `GitError` y no se lanza nada) y, como `closing.open_pull_request`, traduce el proceso con `outcome_problem`; los textos no cambian y no hay ciclo de imports.
- Fase 2 (`cierre`, parte C, cierre de corrida): `closing.close_run(setup, ending, tools)` con `CloseSetup`, `CloseTools` y `CloseOutcome` (con `report()`): `phase` `closing`, lecturas de git, resumen y su commit `docs(<ámbito>): resumen de la tarea`, `publish_checks` y push (no si la corrida se cortó o `publish` está apagado), PR solo si fue aceptada, `board.close` con el mapa aceptada→`approved`, no aceptada→`escalated`, cortada→`stopped` y los totales; nunca lanza una `Exception` y un fallo de publicación no cambia el resultado (queda en `problems` y en los gates). `git_client.push_args` exige el prefijo `feature/` o `fix/` (D114). `publish_checks` mide los merges hasta el `HEAD` esperado (antes pasaba `HEAD` y `git_client.merges` lo rechazaba con git real). Pruebas: `tests/test_coordinator_closing.py`, `tests/test_coordinator_closing_process.py` (git real, bare local y `gh` falso) y `tests/test_coordinator_git_client.py`.
- Fase 2 (`cierre`, parte B, publicación): `git_client.push_args` y `push_branch` (refspec explícito `refs/heads/<rama>:refs/heads/<rama>`, `protocol.ext.allow=never`, `--no-verify`, `GitError` ante una rama protegida o mal formada antes de lanzar nada), `commit_file` con `--literal-pathspecs`, y `coordinator/closing.py` (`publish_checks` exige rama del pedido, configuración igual a la foto inicial, sin rutas prohibidas ni merges y `HEAD` esperado; `pull_request_args`, `check_arguments` por token y `open_pull_request` con el cuerpo por stdin). El cierre que las orquesta (`close_run`) viene en el pedido siguiente. Pruebas: `tests/test_coordinator_closing.py`, casos nuevos de `tests/test_coordinator_git_client.py` y `tests/test_coordinator_git_client_process.py`.
- Fase 2 (`cierre`, parte A, resumen): `coordinator/summary.py` (`RunEnding` y `ending_from_cycle`, `render_summary` con el resultado y el motivo en español, el pedido, los commits, los archivos, la verificación, las observaciones y el costo de todo fin, también el no aceptado; `inline_code` pone todo texto ajeno en una viñeta propia, en una línea, enmascarado y en código en línea que no puede cerrar; `write_summary` escribe la copia local `.harness/trabajos/<id>/resumen.md` y `docs/tareas/<id>.md` sin pasar por enlaces simbólicos), `git_client.commit_file` (commitea solo un archivo), `run_log.one_line` público y `briefs.fence_length`. Todavía no los usa ningún flujo; el commit del resumen, el push, el PR y el cierre son la parte B.
- Fase 2 (`ciclo-de-revision`, parte C, ciclo y devoluciones): `coordinator/review_cycle.py` (`run_review_cycle` lanza al `implementer`, corre las compuertas y la medición de la suite y de la evidencia, abre la ronda de revisión y, si el trabajo vuelve por una compuerta o por los revisores, reanuda la misma sesión con `--resume` y un encargo de corrección; un solo contador de devoluciones, a la tercera la corrida termina como no aceptada; devuelve un `CycleOutcome` y nunca cierra el trabajo). `briefs.commit_scope` y `review_round.answer_text` y `attempt` pasan a públicos y `ReviewSetup` rechaza un camino directo con `test-reviewer` al construirse.
- Fase 2 (`ciclo-de-revision`, parte B, ronda de revisión): `coordinator/review_round.py` (`run_review_round` abre la ronda con `review_start` y `phase` `reviewing`, lanza en serie al `reviewer` y después al `test-reviewer` aunque uno rechace, comprueba tras cada uno que el repo quedó intacto, guarda cada veredicto tal cual y sin salir de `veredictos/`, lo registra con `verdict` y pide `combine`; un error de `board.py` o de git se traza y nunca aprueba; `stop` corta sin lanzar al siguiente; `round_observations` extrae las observaciones por revisor). Todavía no lo usa ningún flujo; el ciclo con devoluciones y `--resume` es la parte C.
- Fase 2 (`ciclo-de-revision`, parte A, lanzador): `coordinator/launcher.py` (`Launcher.launch` lanza un agente solo si no hay marca de corte y `RunMeter` entrega tope; registra el PID con `RunControl`, llama siempre a `agent_finished`, cobra con `RunMeter.charge`, traza con `RunTrace.agent` y anota en la bitácora; el exceso de un tope o la marca de corte durante el agente vuelven en `stop` y un argumento que `claude_args` rechaza vuelve como `failure` sin cobrar; `agent_id` es el único lugar del prefijo `harness:`). Todavía no lo usa ningún flujo; la ronda de revisión y el ciclo con `--resume` son las partes B y C.
- Fase 2 (`suite-y-evidencia`, parte A, suite y cobertura): `coordinator/evidence.py` (`measure_suite` corre la suite con cobertura en un worktree temporal y devuelve un `SuiteReport` con la cobertura global y la del diff de `diff-cover`; solo proyectos Python, con el entorno sin las variables de `S-02`; `not_measured` si falta una herramienta, no hay pruebas, pytest falla por otra causa o vence el tiempo; lectores de `coverage.xml` y del JSON de `diff-cover` que nunca lanzan), `git_client.temporary_worktree`, `gates.check_suite` (suite roja vuelve al `implementer`; sin medir o diff bajo 80 % es fricción) y el parámetro `suite` de `briefs.test_reviewer_brief`. El `test-reviewer` usa la suite medida por el coordinador si viene en el encargo y la mide como siempre si no viene o dice `no medida`.
- Fase 2 (`suite-y-evidencia`, parte B, medición de la evidencia rojo/verde): `gates.phase_pairs` empareja cada commit 🔴 de la ronda con su 🟢; `evidence.red_green_evidence` corre en un worktree temporal los módulos de prueba de cada 🔴 (y del 🟢 si después cambió algo que no es documentación), `parse_junit` lee el informe JUnit sin lanzar y `classify_red` clasifica cada prueba (`valid`, `to_confirm`, `invalid`, `passed`). Todavía no la usa ningún flujo.
- Fase 2 (`suite-y-evidencia`, parte C, evidencia en el encargo): `briefs.test_reviewer_brief(..., red_green=...)` entrega al `test-reviewer` la evidencia rojo/verde en un solo bloque de datos (clase en español, excepción y mensaje de cada prueba, y la línea del 🟢) y `agents/test-reviewer.md` la usa en vez de extraer y correr los 🔴, juzgando solo lo que pide criterio; si dice `no medida` o no viene, mide como siempre. Todavía no la usa ningún flujo.
- Fase 2 (`bitacora-y-encargos-de-plan`, parte A de `encargos-y-bitacora`): `coordinator/run_log.py` (`clean_text`: quita caracteres de control, normaliza saltos y enmascara y recorta con `traces_redact.redact_text`; `RunLog`: bitácora en memoria que solo escribe el coordinador, de una línea y 300 caracteres por entrada, con las 20 últimas en `render()`) y `coordinator/briefs.py` (`data_block`: el texto ajeno va entre vallas de comillas invertidas más largas que cualquier racha del texto; `explorer_brief` y `planner_brief`, que traen solo los datos de la corrida y nunca usan texto ajeno como plantilla). `verdicts.read_explorer` y `gates.check_explorer` (`pass` o `friction`, nunca `fail`) exigen `## Respuesta corta` y `## Hallazgos` en el informe del `explorer`, y `agents/explorer.md` las declara obligatorias. Todavía no los usa ningún flujo; los encargos del `implementer` y de los revisores son de la parte B (ya entregada, ver la entrada siguiente).
- Fase 2 (`encargos-de-implementacion-y-revision`, parte B de `encargos-y-bitacora`): `coordinator/briefs.py` suma `implementer_brief` (camino completo y directo, con el ámbito y los umbrales tomados de `board`), `implementer_fix_brief` (mensaje de `--resume` con la ronda `k`, observaciones agrupadas por revisor, motivos de compuerta en bloque de datos y rutas de los veredictos), `reviewer_brief`, `test_reviewer_brief` y `ReviewRound` (re-revisión), con los topes de 1 000 por observación, 8 000 por bloque, 3 000 el informe del `implementer` y 6 000 la respuesta anterior. Todavía no los usa ningún flujo.
- Fase 2 (`veredictos`): `coordinator/verdicts.py` (`parse_verdict`, `VerdictReading`, `Verdict`, `Observation`: lee la última sección `## Veredicto` fuera de bloques de código, con `Resultado` exacto y `Confianza` con punto, y las observaciones con su etiqueta; nunca lanza) y `coordinator/gates.py` suma `check_verdict` (`VerdictCheck`: un `APROBADA` con `[bloqueante]` se registra como `RECHAZADA`; las demás incoherencias son `friction`) y el resultado `omitted` para un veredicto ilegible. Todavía no los usa ningún flujo.
- Fase 2 (`compuertas`): `coordinator/git_client.py` (`GitError`, `start_branch` que crea la rama nueva y fija el SHA base, `snapshot` con huella de `.git/config` y `.git/hooks`, `commits`, `rewritten`, `merges`, `ancestry`, `changed_paths`, `dirty_paths` y parseo puro) y `coordinator/gates.py` (`GateResult` con `pass|friction|return|fail`; compuertas `check_untouched`, `check_tdd`, `check_paths` con `protect_secrets.is_secret_path`, `check_size` y `record_gate`). `board.run_git` suma `core.fsmonitor=false` y `core.hooksPath=/dev/null` para que la configuración del repo no ejecute código. Todavía no los usa ningún flujo.
- Fase 2 (`corte-de-corrida`): `coordinator/run_control.py` (`RunControl`: registra en `.harness/trabajos/<id>/pids.json` el PID y la huella de arranque del coordinador y del agente en curso, con un `run_token` por corrida; `on_start`, `agent_finished` y `end` nunca lanzan, `stop_requested` solo vale con el `run_token` propio; `is_same_process` y `stop_agent_group` mandan `SIGTERM` y `SIGKILL` solo al grupo del agente verificado) y `coordinator/stop.py` (`python3 coordinator/stop.py --repo <ruta> --id <id>`: escribe la marca `stop.json`, corta al agente, nunca manda señales al coordinador y, si este murió, cierra el trabajo abierto como `stopped` con el motivo `cortada desde fuera`; códigos `0`, `2` y `3`). Todavía no los usa ningún flujo.
- Fase 2 (`board-y-trazas`): `coordinator/board_client.py` (`BoardClient`: invoca `board.py` como proceso con `-I` y opciones `--opcion=valor`, un método por subcomando, `BoardCallError` ante cualquier fallo y validación de la forma de `combine`, `next_k` y `diff_check`) y `coordinator/run_trace.py` (`RunTrace`: eventos `phase`, `gate`, `agent_run`, `run_totals` y `board_error` en `traces.db`, con actor `orchestrator`, tokens en `detail.usage`, sin prompt ni `structured_output`, y sin lanzar nunca). `traces_redact` suma `redact_detail`. Todavía no los usa ningún flujo.
- Fase 2 (`consumo-y-topes`): `coordinator/prices.json` (tabla de precios de respaldo con `as_of`, `source` y `unit`; los valores se copiaron de la referencia de la skill `claude-api` y la persona debe verificarlos antes de mergear), `coordinator/pricing.py` (`load_price_table`, `price_for`, `max_price`, `estimate_cost_usd`; un modelo desconocido paga el máximo de cada columna) y `coordinator/spending.py` (`as_amount`, `agent_cost` con el orden costo informado, `modelUsage`, `usage` y tope entregado, y `RunMeter`: gasto en micro-USD enteros, `next_allowance` y `charge` con los motivos `tope de gasto` y `tope de tiempo`). Todavía no los usa ningún flujo.
- Fase 2 (`pedido`): `schemas/request.schema.json` (contrato del pedido: `ticket` opcional, `slug`, `kind`, `title`, `description`, `acceptance`, `path` y `limits`), `schema_check.check_json` (valida cualquier esquema soportado sin las reglas del plan) y `coordinator/request.py` (`load_request`, `parse_request`, `Request`, `Limits`, `RequestError`): deriva id, rama (con `board.plan_job_id`), camino (`null` o ausente da `completo`), `diff_mode` y topes por defecto (5 USD, 900 s por agente, 3 600 s por corrida), y rechaza un pedido incompleto con todos los motivos antes de tocar git, `board.json` o lanzar un agente.
- Fase 2 (`lanzar-agente`): `coordinator/process_runner.py` (`run_process`: sin shell, sesión nueva, `cwd`, `stdin`, `on_start(pid)`, y al vencer el timeout mata el grupo entero con `SIGTERM` y `SIGKILL`; devuelve `timed_out`) y `coordinator/agent_runner.py` (`run_agent`: `claude -p --agent` con `claude_args` y `parse_result`, devuelve `AgentRun` con sesión, tokens, costo y modelo; el timeout, la salida ilegible y el binario ausente quedan en `error`). `claude_command.parse_result` suma `model_usage` (`ModelUsage` por modelo, lector tolerante) y `model` (el de mayor `costUSD`). `coordinator` entra en el `pythonpath` de `pytest.ini`.
- Fase 2 (`validador-y-diff-check`): `schema_check.py` suma dos reglas cruzadas (`tests.critical` verdadero exige `mutation` en `tests.types` y `tests.load` con umbrales exige `load`), y `diff-check --mode stage` no cuenta los archivos borrados en `files` (sí sus líneas en `lines`) y agrega `deleted_files`; `--mode direct` no cambia.
- Fase 1 (E9): `tests/test_plugin_docs.py` verifica que `siguiente` y `statusline` no existen ni se citan, que `commands/tablero.md` habla de corridas de la fábrica sin ejecutar `--bind` y que `pytest.ini` no incluye `statusline`.
- Fase 1: `docs/sandbox.md` (E6) deja anotado lo que la Fase 2 debe probar: `--json-schema schemas/plan.schema.json` con `--agent harness:planner` y, si no llega `structured_output`, la herramienta `StructuredOutput` habilitada; mientras tanto el plan es un archivo. Pruebas de `agents/planner.md` (ejemplo válido contra el esquema, claves del esquema nombradas, frontmatter) en `tests/test_plugin_docs.py`.
- Fase 1: `schema_check` informa `type: []` y los límites `minItems`, `maxItems` y `minLength` negativos como forma no soportada, y `check_plan` queda como única entrada pública del validador.
- Sandbox de la Fase 0, resultados de las corridas reales en `docs/sandbox.md`: pasaron E1, E2, E4, E5, E7, E8, E10, E11 y E12; E3 quedó parcial (los tres intentos figuran sin resultado, evidencia fuerte de bloqueo por hook); E6 falló (la salida no trae `structured_output`, hipótesis: `tools` restringidas del agente) y E9 falló según el evaluador por decisión de la persona (GitHub tomó el push como merge del PR). Incluye la medición (4 a 12 s y 0,0005 a 0,054 USD por llamada, unos 0,10 USD la corrida completa), los topes por defecto propuestos y las respuestas de 0.3, con pendientes para las Fases 1 a 3.
- Sandbox de la Fase 0: `sandbox/toy_project/` (contenido del repo de juguete: `slugify` con sus pruebas pytest y `pyproject.toml`) y el esqueleto de `docs/sandbox.md` (decisiones del contenedor, experimentos E1 a E12 pendientes, preguntas de medición y proyecto de juguete). `pytest.ini` suma las pruebas y la ruta del juguete.
- Sandbox de la Fase 0: `sandbox/sandbox_config.py` (`SandboxConfig` validada con los topes de CPU, memoria, timeout, presupuesto y puerto del visor) y `sandbox/docker_command.py` (`run_args`, `exec_args`, `stop_args`, `remove_args`: argumentos de `docker` sin tokens, con montajes de solo lectura y el visor solo en `127.0.0.1`). `docs/sandbox.md` documenta las decisiones del contenedor. `sandbox` entra en el `pythonpath` de `pytest.ini`.
- Sandbox de la Fase 0: `sandbox/claude_command.py` (`claude_args`, `host_timeout`, `parse_result`): arma `timeout --kill-after … claude -p` (el prompt va por stdin; `exec_args` suma `interactive` para `-i`) con `bypassPermissions`, `--max-budget-usd` y sin `--bare` nunca, y lee la salida JSON (`session_id`, tokens, costo o `None`). `SandboxConfig` guarda `repo_path` y `plugin_snapshot` como rutas absolutas resueltas, valida `image` y exige presupuesto y timeout finitos; `exec_args` valida `user`. `docs/sandbox.md` suma "Permisos y topes de Claude".
- Sandbox de la Fase 0: `sandbox/firewall.py` y `sandbox/allowed_domains.txt` (cortafuegos con lista permitida): `load_domains` (rechaza comodines, IP, esquemas y duplicados), `resolve`, `build_rules` y `apply` generan reglas `iptables` / `ip6tables` con salida `DROP` por defecto, DNS solo hacia el resolutor de `/etc/resolv.conf`, 443 hacia las IP resueltas e IPv6 de salida bloqueado entero; `--dry-run` imprime las reglas sin privilegios. `docs/sandbox.md` suma "Red".
- Sandbox de la Fase 0: `sandbox/Dockerfile` y `sandbox/.dockerignore` (imagen `fabrica-sandbox` sobre `python:3.15-slim`, con `git`, `sqlite3`, `gh`, `iptables`, `pytest` y Claude Code `2.1.337`; usuario `factory` uid 1000 sin `sudo` y sin bits setuid ni setgid) y `.claude-plugin/plugin.json` (manifiesto mínimo, `name: "harness"`, que `--plugin-dir` necesita). `docker_command` suma `clone_args` y `build_args`. `docs/sandbox.md` suma "Imagen".
- Sandbox de la Fase 0: `sandbox/rescue.py` (rescate de `traces.db`): `backup_database` copia en línea con la API de backup de SQLite (incluye el WAL), `verify_copy` exige `integrity_check` `ok` y las tablas de `traces_store`, y `rescue_container` trae la copia con `docker cp` a `<repo>/.harness/corridas/<run_id>/traces.db` sin sobrescribir y solo detiene y elimina el contenedor tras un rescate verificado.
- Sandbox de la Fase 0: `board/trace_server.py --bind loopback|all` (por defecto `loopback`) para alcanzar el visor desde el host cuando corre dentro del contenedor: con `all` escucha en `0.0.0.0` e imprime un aviso en `stderr`; no acepta otra dirección, y el chequeo de `Host` y la lista blanca no cambian (pruebas que repiten con `all` los casos de `403` y `404`). `docs/sandbox.md` suma "Visor".
- Sandbox de la Fase 0: `sandbox/experiments.py` y `sandbox/experiment_checks.py` (experimentos E1, E2 y E5 a E8 con Claude Code): `python3 sandbox/experiments.py --toy-repo <clon> [--only E1,E7]` toma la instantánea del plugin con `git archive HEAD`, levanta el contenedor, aplica el cortafuegos (si falla no lanza ningún agente y deja el contenedor), clona el juguete, corre los experimentos, guarda `.harness/sandbox/<id>/results.json` y rescata `traces.db`. Solo las llamadas a `claude` reciben `CLAUDE_CODE_OAUTH_TOKEN`, por nombre, con el prompt por stdin; los resultados nunca guardan tokens ni el entorno. Cada experimento tiene un evaluador puro con estados `passed`, `failed` y `partial`. `docs/sandbox.md` suma "Cómo correr los experimentos".
- Sandbox de la Fase 0: `sandbox/infra_experiments.py` suma los experimentos de seguridad e infraestructura E3, E4 y E9 a E12 al runner (`--only` acepta `E1` a `E12`; `--viewer-port` publica el puerto del visor solo para E10). E3 planta un `.env` falso solo dentro del contenedor y comprueba en `traces.db` que los hooks bloquean su lectura, el volcado del entorno y un cliente de base de datos remota; E4 verifica la sesión, el agente y las herramientas y que no haya prefijos de token; E9 es el único con `GH_TOKEN` (por nombre, con `gh auth setup-git`, sin URL con credenciales): rama, PR y rechazo del push a `main`; E10 prueba el visor `--bind all` desde el host (200 y `403` con un `Host` ajeno); E11 abre la copia rescatada en un visor local; E12 comprueba el cortafuegos con `curl`. `experiment_checks` suma `evaluate_hooks`, `evaluate_traces`, `evaluate_git`, `evaluate_viewer`, `evaluate_rescue_viewer` y `evaluate_firewall`; `exec_args` suma `detach` (`-d`).
  - Toda corrida termina con el rescate de `traces.db` y `results.json` se escribe después, con su bloque `rescue` (si falla, el contenedor se conserva y E3, E4 y E11 quedan `failed`). `docs/sandbox.md` documenta E3, E4, E9 a E12, el PR del juguete que debe revisar y unir la persona y que una excepción imprevista deja ese experimento en `failed` mientras la corrida sigue.
- Fase 1: `board.py` normaliza en memoria un `board.json` de la versión 2 (`drop_removed_legacy_fields`, `normalize_legacy_review`): quita `pause`, `notes`, `rejection_base` y `approved_by`, deja en `returned` una etapa en `waiting_human` y recalcula la fase del trabajo si dependía de una pausa; el primer guardado escribe `schema_version: 3`.
- Fase 1: `capture_trace` registra las llamadas bloqueadas por un hook. En `Stop` y `SubagentStop`, solo si el agente tiene llamadas en `running`, `close_denied_calls` busca en su transcript el `tool_result` con `is_error` de cada una (`traces_tokens.read_tool_errors`, que corta al encontrarlas todas), la cierra como `error` con el mensaje del hook, redactado y recortado por `traces_redact`, y agrega el evento `tool_denied` con `tool_name` y `reason` (`traces_store.KIND_TOOL_DENIED`, `traces_store.open_tool_calls`). Los hooks de seguridad no cambian. Con esto `evaluate_hooks` de E3 queda `passed` sobre una base armada así; falta repetir E3 en una corrida real (`docs/sandbox.md`).
- Fase 1: `schemas/plan.schema.json` (contrato del plan de una etapa: `id`, `branch`, `goal`, `context`, `blockers`, `stage` con `files` de 1 a 8, `estimated_lines` de 1 a 400, `docs`, `tests`, `verification` y `acceptance`, `risks` y `out_of_scope`) y `board/schema_check.py`, su validador con solo la biblioteca estándar (Python 3.9). Soporta el subconjunto de JSON Schema que usa el esquema, informa una palabra clave desconocida en vez de ignorarla, nunca ejecuta el contenido del plan y suma las reglas cruzadas (TDD con casos, documentación con cambios o motivo, `load` obligatorio con el tipo `load`). CLI `python3 board/schema_check.py --schema <ruta> --file <ruta>`: `0` si es válido, `2` con un error por línea en `stderr` que nombra la ruta del campo.

### Cambiado
- `lanzar-sin-confirmacion`: `/fabrica:lanzar` lanza sin pedir confirmación (fábrica sin persona en el ciclo, decisión del 2026-12-11): en cuanto `--check` da `0` lanza con `--detach` y muestra el resumen después; infiere criterios, `kind` y `path` en vez de preguntar y usa un `slug` con sufijo si el pedido ya existe. Solo se detiene si `--check` falla por algo que no puede corregir solo.
- `lanzar-publica-por-defecto`: `/fabrica:lanzar` publica por defecto (pasa `--publish` a `--check` y a `--detach`); `--no-publish` lanza sin publicar. Revierte D179 por decisión de la persona (2026-12-11). `sandbox/launch.py` no cambia.
- **Cambio que rompe compatibilidad** (`fase-3-comando-lanzar`, parte 1): el plugin pasa a llamarse `fabrica` (antes `harness`) para convivir con el harness interactivo. Los agentes se lanzan como `--agent fabrica:<agente>` y el tablero es `/fabrica:tablero`; la configuración local que nombre `harness:` para la fábrica debe actualizarse. `claude_command.PLUGIN_NAME` y `plugin_agent` son el único lugar del prefijo (`launcher.agent_id` delega y `launcher.PLUGIN_AGENT_FORMAT` y `experiment_checks.HARNESS_AGENT_PREFIX` desaparecen). El aviso de actualización consulta `fabrica-marketplace` y propone `fabrica@fabrica-marketplace`. No cambian `.harness/`, los mensajes «Bloqueado por el harness» ni el historial.
- `process_runner.signal_group` pasa a ser pública (antes `_signal_group`) y acepta la función que envía la señal; el comportamiento de `run_process` no cambia.
- Fase 1 (E10): `README.md` y `AGENTS.md` describen la fábrica y no el harness interactivo: el coordinador es el código Python de la Fase 2 (único término para el rol; el backlog lo llama "orquestador"), una corrida tiene una sola etapa (`AGENTS.md` → "Una etapa por corrida", antes "Ejecución por etapas") y termina aceptada (push y PR) o no aceptada (rama y reporte), sin pausas ni telemetría; el `README.md` trae el roadmap por fases y el pendiente de repetir E3. Los prompts de `implementer`, `reviewer`, `test-reviewer` y `explorer` hablan del coordinador, el `implementer` se reanuda con `--resume` (ya no `SendMessage`) y su regla de "escalar" pasa a detenerse con "No aceptada".
- Fase 1 (E4, revisión 1): `board/traces.js` rotula el grupo de la sesión principal "Sesión principal" (antes "Sesión y esperas de una persona").
- Fase 1 (E10, revisión 1): `README.md` aclara que el plugin se carga hoy con `claude --plugin-dir` y que el marketplace (`marketplace.json`) aún no existe; el camino directo siempre lleva un `reviewer` (el cambio sin código se revisa sin controles de TDD; se retira el término «D8»); `AGENTS.md` y `agents/test-reviewer.md` quedan sin etapa siguiente, bitácora ni reporte del plan.
- Fase 1 (E9): `commands/tablero.md` habla de las corridas de la fábrica (antes, trabajos del harness) y sigue sin `--bind all`; `README.md` y `AGENTS.md` quitan "Status line" y el comando de la cola de trabajo, y `backlog.py` queda sin comando propio.
- **Cambio incompatible, `planner` y plan JSON:** `agents/planner.md` se reescribe para entregar un plan de **una sola etapa** como archivo JSON que cumple `schemas/plan.schema.json` (sin plantilla Markdown, bitácora ni etapas múltiples): explica cada clave, trae un ejemplo completo válido, usa `blockers` cuando el pedido no cabe en una etapa, falta un requisito o pide una decisión de diseño, se valida con `python3 board/schema_check.py` y responde con una sola línea con la ruta. `board.py plan-path` imprime `<id>-<yyyymmdd>.json` y un plan `.md` viejo no cuenta como plan existente. `implementer`, `reviewer` y `test-reviewer` leen `stage.acceptance`, `stage.tests`, `stage.docs` y `stage.verification` en vez de secciones Markdown.
- Fase 1, visor sin pausas, sin persona y sin arquitecto: `traces_query` ya no arma carriles `human_wait` (se quitan `_wait_lane`, `_formal_waits`, `_informal_waits`, `_inside_any`, `STATE_PAUSED`, `LANE_HUMAN_WAIT`, `WAIT_*`) ni importa constantes de pausa de `board.py`; el estado de un trabajo es `running` o su cierre, los carriles ya no traen `actor` ni `wait_type` y `PLANNING_TYPES` solo tiene `planner`. `traces_stats` quita `human_wait_seconds`, `human_wait_percent`, `harness_seconds` y `approvals.human`. `trace_server` saca `notas` de la lista blanca (solo queda `veredictos`; `notas` da `404`). `traces.js`, `stats.js` y `dashboard.html` pierden las etiquetas, colores, tarjeta de pausa, notas, `approved_by` y la fase y el estado de espera de una persona. `tests/test_dashboard_html.py` y `tests/test_traces_web.py` ya no exigen etiquetas para `waiting_human` ni para `pause`/`resume`.
- **Cambio incompatible, `board.py combine`:** la acción `pause` pasa a `reject` (la corrida termina como no aceptada) y la clave `pause` de la salida pasa a `reject`: `null` o `{reason, detail}`, sin `stages`, con los mismos motivos (`manual_review`, `low_confidence`, `three_rejections`) y la misma precedencia. La salida queda `{id, path, stage, iteration, action, reasons, rejections_so_far, reject}` con `action` `approve`, `return` o `reject`; un rechazo sigue ganando a las dudas de otro revisor. La tabla de combinación del "Contrato de veredicto" de `AGENTS.md` dice "no aceptada" en lugar de pausa. Las constantes `ACTION_PAUSE`, `PAUSE_PRECEDENCE` y `PAUSE_DETAIL_*` pasan a `ACTION_REJECT` y `REJECT_*`.
- `sandbox/rescue.py`: `backup_database` deja la copia en `journal_mode = DELETE` y sin `-wal` ni `-shm` (la copia en WAL no abría con `mode=ro`: E3, E4 y E11 fallaron en la corrida real y el visor respondía `500`).
- `sandbox/experiment_checks.py` y `sandbox/claude_command.py`: E6 acepta el JSON dentro de un bloque de código del texto (`partial`) y, si falla sin salida estructurada, su detalle trae las claves de nivel superior de la salida (`AgentResult.output_keys`) y un extracto del texto (enmascarado al guardarse).
- `sandbox/experiments.py`: `main` recibe `fetch` y `sleep` (frontera HTTP y espera) y el registro de experimentos se arma con `all_experiments()`; el script se ejecuta como el módulo `experiments`. `GH_TOKEN` es obligatorio solo si se elige E9.
- `sandbox/rescue.py`: `rescue_container` borra `/tmp/rescue/traces.db` del contenedor (como `factory`, sin tokens) antes del backup para que un reintento funcione, y `verify_copy` rechaza un `traces.db.partial` que sea enlace simbólico o no sea archivo regular (se descarta sin seguir el enlace). `sys.path` solo suma `board/` si falta.
- `S-02` (`hooks/scripts/protect_secrets.py`): además de volcar el entorno, el hook bloquea leer por nombre las variables sensibles `CLAUDE_CODE_OAUTH_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN` y `ANTHROPIC_API_KEY` (expansiones `$NOMBRE` y `${NOMBRE…}`, `printenv NOMBRE`, `os.environ`, `getenv` o `process.env` con el nombre, `/proc/<pid>/environ`) y todo `docker inspect`. Pasar la variable solo por nombre (`docker run -e NOMBRE`, `docker exec -e NOMBRE`) sigue permitido. Pruebas nuevas en `tests/test_protect_secrets_env_names.py`.
- `docs/sandbox.md` (E3): el pendiente "que `capture_trace` registre las denegaciones" pasa a ajuste hecho de la Fase 1, con la repetición de E3 en una corrida real como confirmación pendiente. `AGENTS.md` describe el evento `tool_denied` y el cierre de llamadas bloqueadas en "Hooks informativos", "Eventos en `traces.db`" y "Trazas (`S-01`)".
- Fase 1: `tests/test_orchestrator_modules.py` pasa a `tests/test_plugin_docs.py` y conserva las pruebas generales de documentación (frontmatter de skills, enlaces, skills citadas, contrato de veredicto, vocabulario de tandas, umbrales no repetidos, razones del rojo y subsecciones del changelog), sin las del orquestador, sus skills ni el exportador; suma las de ausencia de lo eliminado. `agents/planner.md`, `skills/coding-standards/SKILL.md` y la descripción de `skills/lang-python/SKILL.md` dejan de remitir al documento de arquitectura (la detección de lenguaje queda en dos pasos). La descripción de `.claude-plugin/plugin.json`, `AGENTS.md` y `README.md` ya no nombran al orquestador ni al arquitecto; `AGENTS.md` describe la coordinación como código Python de la Fase 2.
- **Cambio incompatible, `board.json` versión 3:** el esquema sube a 3 sin `pause`, `notes`, `stages[].rejection_base` ni `stages[].approved_by`; el estado de etapa `waiting_human` y la fase `waiting_human` dejan de existir. `rejections_so_far` de `combine` es `rejections` de la etapa sin restar nada (el límite de 3 no se reinicia). Las constantes `PAUSE_MANUAL_REVIEW`, `PAUSE_LOW_CONFIDENCE` y `PAUSE_THREE_REJECTIONS` pasan a `REASON_MANUAL_REVIEW`, `REASON_LOW_CONFIDENCE` y `REASON_THREE_REJECTIONS`, y el motivo del tercer rechazo ya no habla de "la última decisión de una persona". `README.md` y `AGENTS.md` ("Estado de trabajos") dejan de describir pausas, notas y `waiting_human`. `tests/test_dashboard_html.py` y `tests/test_traces_web.py` ya no excluyen `waiting_human`, `pause` ni `resume`, y la prueba de palabras retiradas del visor detecta también `camelCase` (`pauseCard`).

### Eliminado
- Fase 1 (E9): el comando `/harness:siguiente` (`commands/siguiente.md`), que entregaba el ítem al orquestador interactivo, y la status line completa: `statusline/` (`statusline.sh` e `install_statusline.py`), `commands/statusline.md`, `tests/test_install_statusline.py` y `tests/test_statusline_script.py`. `pytest.ini` deja `statusline` del `pythonpath` y el comando de cobertura del `README.md` deja `--cov=statusline`. `board/backlog.py` y `tests/test_backlog.py` se conservan hasta la Fase 3.
- Fase 1: la plantilla Markdown del plan de `agents/planner.md` (estados de etapa, bitácora y división en varias etapas) y la función pública `validate` de `board/schema_check.py` (queda `check_plan`).
- Fase 1: del visor, las esperas de una persona (formales e informales), el estado `paused`, las aprobaciones humanas, la tarjeta de pausa, las notas, `approved_by` y el color y la etiqueta de `architect-howard`.
- Fase 1: la telemetría. Se borran `board/telemetry_export.py` y `tests/test_telemetry_export.py`, y con ellos `eventos.jsonl`, los reportes de autoevaluación y la variable `HARNESS_TELEMETRY_DIR`. Se conservan las trazas (`capture_trace.py`, `traces.db`, `traces_*`) y el visor.
- Fase 1: los agentes `orchestrator` y `architect-howard`, las skills `full-path`, `direct-path`, `paused-job` y `self-evaluation`, el comando `/harness:retomar` y `settings.json` (que lanzaba el orquestador por defecto: ahora cada agente se lanza con `--agent`). Con ellos se van la sección "Escenarios de humo del orquestador" del `README.md` y la prueba `test_current_changelog_describes_the_net_state_without_unpublished_features`. `commands/siguiente.md` ya no remite a `paused-job`.
- **Cambio incompatible, `board.py`:** los subcomandos `pause`, `resume` y `note-path` (salen con `2` por uso incorrecto), el actor `human` y los eventos `pause` y `resume` de `traces.db`, la carpeta `trabajos/<id>/notas/` y `tests/test_board_resume.py`. Se acaba así la pausa a la espera de una persona.

### Corregido
- `/fabrica:lanzar` no lanzaba desde Claude Code (`token-dentro-de-claude`): Claude Code quita `CLAUDE_CODE_OAUTH_TOKEN` del entorno de sus comandos Bash y `launch.py` salía con `2`. El lanzador acepta además `FABRICA_CLAUDE_TOKEN` como respaldo (`experiments.CLAUDE_TOKEN_ALIAS_NAME` y `with_claude_token_alias`, aplicada una vez en `launch.main`; el alias no llega a los procesos de `docker` ni al contenedor; el git del host y el proceso de `--detach` heredan el entorno de la terminal, como con los otros tokens), `MISSING_CLAUDE_TOKEN_MESSAGE` nombra las dos variables, `protect_secrets.py` bloquea leer el alias por nombre (`S-02`) y `commands/lanzar.md` y el README explican cómo exportarlo, con una función de shell para el Llavero.
- `board.py` funciona con `python3 -I` (antes fallaba con `ModuleNotFoundError: traces_store`, código 1) y `traces_redact` guarda `NaN` e `inf` como `null` en lugar de JSON inválido.
- `sandbox_config.check_positive_number` rechaza un entero demasiado grande para un `float` con `ValueError` (antes `OverflowError`); `coordinator/request.py` ya no lo atrapa aparte.

## [0.14.0] - 2026-12-05

### Agregado
- Subcomandos de solo lectura de `board.py` que sacan del prompt del orquestador las reglas mecánicas (no escriben `board.json`, no crean `.harness/`, no dejan eventos; imprimen una línea JSON y ante un error de uso salen con `2`). Todo git pasa por el ayudante `run_git` (sin shell, `--fixed-strings`, `--no-ext-diff --no-textconv`, SHA validados con un patrón hexadecimal):
  - `next-k --id ID [--stage N]`: número `revisión <k>:` de la próxima corrección (el ámbito directo sin `--stage`; en la etapa 1 también cuenta `(<id>)` por el escalamiento).
  - `diff-check --base SHA --mode direct|stage`: mide `<base>..HEAD` (sin renombrados; un binario cuenta como archivo con 0 líneas) y lo compara con los umbrales del camino directo (separando archivos de cambio, pruebas y documentación `R-09`) o de una etapa (`MAX_STAGE_FILES` y `MAX_STAGE_LINES`; no cuenta las pruebas en `files` ni `lines`, la documentación sí, e informa `test_lines`); `exceeded` lista lo superado. Los umbrales son constantes de `board.py`.
  - `combine --id ID` y la función pura `combine_round`: aplican la tabla "Contrato de veredicto" a la etapa de la ronda actual y solo con los revisores que debían opinar, y imprimen `{id, path, stage, iteration, action, reasons, rejections_so_far, pause}` con `action` `approve`, `return` o `pause`. Una omisión cuenta como confianza baja, 0.7 aprueba, el tercer rechazo desde `rejection_base` pausa (`pause.detail` marca `etapa N: three_rejections`) y la pausa lleva el motivo por precedencia (`manual_review` > `low_confidence`). Una etapa con algún `RECHAZADA` siempre se devuelve y nunca entra en la pausa (las dudas de otro revisor quedan como contexto en sus `reasons`). En el camino directo no hay contador de rechazos: el orquestador sigue contando el tope de 3.
- Skills del orquestador que se cargan solo cuando hacen falta, con su prueba estructural `tests/test_orchestrator_modules.py` (frontmatter, marcadores de las reglas movidas, referencias válidas, tope de palabras del núcleo, umbrales frente a `board.py`, ausencia de umbrales repetidos en `AGENTS.md` y `README.md`, y ausencia del vocabulario de tandas en prompts, skills, comandos, `AGENTS.md` y `README.md`):
  - `full-path` (`skills/full-path/SKILL.md`): camino completo (solución nueva, rama y `plan-path`, PR abiertos, ciclo de una etapa con `diff-check`, `review-start --stage`, `combine` y `next-k`, rechazo y reanudación con `SendMessage`, cierre de etapa y de plan).
  - `direct-path` (`skills/direct-path/SKILL.md`): camino directo con `diff-check --mode direct`, `combine` y `next-k` sin `--stage`; tras un `devolver` de una persona la cuenta de rechazos vuelve a empezar.
  - `paused-job` (`skills/paused-job/SKILL.md`): retomar un trabajo pausado, solo por decisión de una persona.
- `README.md` → "Probar cambios locales": cinco escenarios de humo del orquestador (rechazo y reanudación con `SendMessage`, pausa por baja confianza, escalamiento de directo a completo, retomar con `aprobar` y con `devolver`, `/harness:siguiente`) que una persona corre en una sesión real y comprueba con las llamadas `Skill` del tablero y el estado final de `board.json`.

### Cambiado
- **Cambio incompatible: se elimina el concepto de tanda.** Cada etapa del plan tiene su propio SHA base, su propio `implementer` nuevo y su propia ronda de revisión, con un solo resultado y una sola confianza por revisor; el `test-reviewer` participa solo en las etapas con código. El `planner` ya no agrupa etapas (sin `## Tandas` ni `**Tanda:**`) y fija el tope por etapa (≤ 8 archivos y ~400 líneas, sin contar pruebas). Los prompts de `planner`, `implementer`, `reviewer` y `test-reviewer`, el "Contrato de veredicto" (un solo bloque), `AGENTS.md` ("Ejecución por etapas"), `README.md`, `self-evaluation` y `testing-standards` hablan de etapas.
- **Cambio incompatible, `board.json`:** `board.py` pasa a `schema_version: 2`. Las etapas ya no llevan `batch`, el trabajo no tiene `current_batch` y la ronda guarda `review.stage` (sin `batch`, `stages` ni `scopes`); los trabajos de la versión 1 se normalizan al leerlos (una ronda vieja de varias etapas se descarta y el orquestador la reabre). `job-start --stage "N|nombre"`, `review-start --stage N` (una sola etapa; obligatoria en `completo` y prohibida en `directo`; sin `--batch`), `verdict-path --stage N` (`e<N>-i<k>-<revisor>.md`) y `verdict --stage N` (debe coincidir con `review.stage`); `pause --stage` acepta como máximo una etapa (`pause.stages` sigue siendo una lista de 0 o 1). Los eventos `stage_set` y `review_start` guardan la etapa en `stage` y dejan `batch` en `NULL`.
- **Cambio incompatible, `eventos.jsonl`:** `board/telemetry_export.py --stage N` reemplaza a `--batch N`. Las líneas nuevas no llevan `tanda`, `etapas` ni `tanda_total` ni líneas de veredicto por etapa; `etapa_total` lleva el tiempo, los tokens y el resultado de la etapa, y `--planner` escribe `etapa: 0`. El reemplazo idempotente usa la clave `(plan, camino, etapa)` y no toca las líneas viejas con `tanda`; el reporte usa `## Etapa N` y "Total de la etapa". Quien sume `tanda_total` en un análisis propio debe usar `etapa_total`.
- Las trazas atribuyen por etapa (incompatible) para quien lea la API: los carriles de `/api/jobs/<id>/timeline` llevan `stage`, `iteration` y `batch` (solo en datos viejos) y ya no `stages`; `/api/jobs/<id>/stats` devuelve `rounds_by_stage` en vez de `rounds_by_batch`. `traces_query.round_stage` resuelve la etapa de una ronda, también en eventos viejos; `traces.db` no se migra.
- El tablero muestra etapas: la tarjeta dice "Etapa N" desde `review.stage`, la cascada de "Trazas" agrupa por "Etapa N · iteración k" (con "Planificación" y "Sin etapa asignada") y "Estadísticas" muestra "Rondas de revisión por etapa" desde `rounds_by_stage`. Los datos viejos solo se marcan "Tanda N (histórica)" o "Sin etapa (histórica)".
- `agents/orchestrator.md` pasa de ~6 500 a menos de 2 000 palabras: queda el núcleo (rol, idioma y tono, brevedad, cómo explicar, entender y planificar, elegir el camino con sus umbrales, delegar, verificar, cerrar y límites), una lista de invariantes (nunca `resume` sin decisión humana, rama de trabajo, `board.py` único escritor, revisión y `combine` antes de aprobar, `T-12`, `R-09`, `S-01` a `S-03`), una tabla de disparadores (`harness:full-path`, `harness:direct-path`, `harness:paused-job`, `harness:self-evaluation`, con el momento de carga y la regla "si dudas, cárgala") y un "Estado del trabajo" condensado con la ubicación única del script y la tabla subcomando → cuándo. Los procedimientos viven solo en sus skills, que describen el ciclo de una etapa (`SHA base` → `implementer` nuevo → `diff-check --mode stage` → revisores → `combine` → aprobar, devolver o pausar).
- La cola de trabajo pasa a `commands/siguiente.md` (un ítem por invocación, cierre con `backlog.py mark --status done`, nunca retoma un trabajo pausado). `skills/self-evaluation/SKILL.md` suma los planes B de telemetría que el orquestador repetía (arquitecto sin `.harness/`, reejecución del exportador ante tokens `null`). `commands/retomar.md` carga `harness:paused-job`.
- `testing-standards`: en `T-12`, el "antes" de un refactor puro es la base de la etapa, la suite completa se corre una vez por ronda de revisión de la etapa y la tabla "Razón correcta del rojo" acepta como rojo válido el error por la clave nueva del contrato de datos o la opción de línea de comandos nueva; `implementer` y `test-reviewer` remiten a esa tabla en vez de repetir la lista.
- `AGENTS.md` y `README.md` dejan de repetir los umbrales del camino directo y el tope de tamaño de una etapa: remiten a "Elegir el camino" del núcleo, a `direct-path`, a `agents/planner.md` y a `full-path`.

## [0.13.0] - 2026-12-04

### Agregado
- `board/traces_redact.py`: redacción y recorte previos a guardar trazas (`S-01`). `redact_tool_input`, `redact_tool_result` y `redact_text` nunca guardan el contenido de `Write`/`Edit`/`MultiEdit`/`NotebookEdit` ni el resultado de `Read` (solo ruta, tamaño y nº de líneas), recortan entradas (1 000 por campo y un tope global de unos 20 000 caracteres por `tool_input`, con marcador `[omitido por tamaño]`), resultados (2 000) y prompts (300) y enmascaran secretos por contenido (también en las claves de diccionario); no lanzan excepciones (etapa 1 del plan `web-trazas-hooks`).
- `board/traces_store.py`: base SQLite en `.harness/traces.db` (WAL, `user_version` 1; tablas `sessions`, `agents`, `tool_calls` y `events`) y su API de escritura (`open_store`, `upsert_session`, `upsert_agent`, `start_tool_call`, `finish_tool_call`, `reassign_tool_calls`, `set_agent_usage`, `append_event`, `set_session_job`). `open_store` nunca crea `.harness/` ni lanza excepciones, crea la base con permisos `0600` y no toma el bloqueo de escritura si ya está al día (etapa 2 del plan `web-trazas-hooks`).
- `board/traces_tokens.py`: `read_usage` lee tokens de un transcript JSONL de forma incremental (desplazamiento en bytes, deduplicado por `message.id`, tolerante a líneas rotas y a la última línea a medio escribir) y separa consumo (suma) de ocupación (`context_tokens`); `read_agent_meta` lee el `.meta.json` del sub-agente (etapa 3 del plan `web-trazas-hooks`).
- `hooks/scripts/capture_trace.py`: hook de captura de trazas registrado en `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `SubagentStart`, `SubagentStop`, `Stop` y `SessionEnd`. En proyectos con `.harness/` guarda en `traces.db` sesiones, agentes (tokens desde sus transcripts), herramientas con inicio y fin y eventos, todo redactado; deduce el trabajo de la sesión desde `board.py` o la rama. Nunca imprime ni bloquea (siempre código 0), corre con `python3 -I -S` y se apaga con `HARNESS_TRACES=off`. Las entradas de `hooks.json` de seguridad y de actualización no cambian (etapa 5 del plan `web-trazas-hooks`).
- `board/traces_query.py`: consultas de solo lectura sobre `traces.db`: `list_jobs`, `job_timeline` (carriles de la cascada con duraciones derivadas, tokens, tanda/iteración/etapas atribuidas por tiempo y esperas humanas formales e informales) y `job_events` (cursor `after_id`, tope de 500). Ignora agentes fantasma y distingue los resultados de sub-agentes de los mensajes de la persona (etapa 6 del plan `web-trazas-hooks`).
- `board/traces_stats.py`: estadísticas de solo lectura sobre `traces.db`: `agent_tool_calls` (detalle de herramientas con cursor), `job_stats` (tiempo total, del harness sin esperas humanas, espera humana, tokens y tiempo por tipo de agente, rondas por tanda, rechazos por etapa, herramientas y tasa de error, quién aprobó) y `overall_stats` (mediana y p95 por tipo de agente, tokens promedio por trabajo, rechazos por etapa promedio, % de espera humana); reutiliza la atribución de `traces_query.py` y devuelve `None` en vez de dividir por cero (etapa 7 del plan `web-trazas-hooks`).
- `board/trace_server.py`: servidor local del tablero (biblioteca estándar, solo `127.0.0.1` y `GET`) con API JSON sobre `traces.db` (`/api/jobs`, `/api/jobs/<id>/timeline|events|stats`, `/api/agents/<id>/tools`, `/api/stats`), comprobación de `Host` contra *DNS rebinding* y una lista blanca de archivos (la página, `/traces.js`, `/stats.js`, `/board.json` y los veredictos y notas de cada trabajo); nunca sirve `traces.db*` ni los planes, rechaza `board.json` y `trabajos/` enlazados fuera de `.harness` y abre la base en solo lectura (etapa 8 del plan `web-trazas-hooks`).
- `board/traces.js` y pestañas en `board/dashboard.html`: "Tablero", "Trazas" y "Estadísticas" (aviso por ahora). "Trazas" lista los trabajos, dibuja la cascada en SVG (carriles por agente agrupados por tanda e iteración, revisores en paralelo, esperas de una persona, tokens en el tooltip), muestra las herramientas del agente elegido y se actualiza en vivo cada 3 s pidiendo solo lo nuevo (cursor `after`). El carril del orquestador se acota al tramo de eventos del trabajo y sus tokens y duración se marcan "de la sesión (compartido)"; sin `innerHTML` ni recursos externos (etapa 9 del plan `web-trazas-hooks`).
- `board/stats.js` y la pestaña "Estadísticas" de `board/dashboard.html`: cifras acumuladas entre trabajos (de `/api/stats`) y de un trabajo elegido (de `/api/jobs/<id>/stats`: tiempo total, del harness, espera humana, tokens y tiempo por tipo de agente, rechazos por etapa, rondas por tanda y herramientas más usadas) con barras SVG y tablas; los valores `null` se ven como "Sin datos" y el orquestador, como "de la sesión (compartido)". `traces.js` comparte con `stats.js` sus ayudantes (`window.harnessShared`) y anuncia el cambio de pestaña; `overall_stats` cuenta cada agente una sola vez entre trabajos (duraciones y tokens promedio), de modo que el orquestador compartido de una sesión no se repite (etapa 10 del plan `web-trazas-hooks`).
- `board/telemetry_export.py`: exporta a `eventos.jsonl` las líneas de una tanda (`--batch N`), del planner (`--planner`) o del camino directo (`--direct`) desde `traces.db` (solo lectura, reutiliza `traces_query` y `traces_stats`), con el esquema de `self-evaluation` más `fuente: "hooks"` y `tokens_entrada`, `tokens_salida`, `tokens_cache_lectura`, `tokens_cache_escritura` (`tokens` sigue siendo el contexto). Reemplaza de forma atómica e idempotente las líneas de ese plan y tanda sin tocar las ajenas, pone `null` en lo que falta o en `segundos` fuera de (0, 86 400), imprime la tabla Markdown del reporte y sale con 2 si no hay base o datos (etapa 11 del plan `web-trazas-hooks`).
- `board.py` registra en `.harness/traces.db` un evento por cada subcomando que cambia estado (`job_start`, `stage_set`, `review_start`, `verdict`, `pause`, `resume`, `close`, `plan_path`) con su `actor` (`orchestrator`, `reviewer:<nombre>`, `human`); un fallo de la base nunca cambia el código de salida ni `board.json` (etapa 4 del plan `web-trazas-hooks`).
- Subcomando `plan-path --branch RAMA --date yyyymmdd` de `board.py`: imprime la ruta local del plan (`.harness/planes/<id>-<yyyymmdd>.md`, con `<id>` = la rama sin `feature/` ni `fix/`), reutiliza el plan existente de la rama para conservar su fecha, rechaza ramas protegidas y fechas inválidas, y deja `.harness/` en `.git/info/exclude` aunque aún no exista `board.json` (etapa 1 del plan `planes-locales`).

### Cambiado
- `orchestrator` y skill `self-evaluation`: los tiempos y los tokens ya no se miden a mano con `date +%s` ni se copian de la herramienta; los capturan los hooks y el orquestador corre `board/telemetry_export.py` (`--planner` al presentar el plan, `--batch T` al aprobar cada tanda, `--direct` al cerrar un camino directo), pega la tabla en el reporte y escribe solo lo cualitativo. Plan B sin trazas: completa la misma línea con `fuente: "hooks+manual"` o escribe `fuente: "manual"`, sin estimar. Se elimina la lista de pendientes de tokens tardíos. La skill documenta `fuente`, los campos de tokens (D3), que en vueltas reanudadas los tokens van solo a la última vuelta (`tanda_total.tokens` ya no es comparable con la serie manual) y que la cobertura global de la bitácora lleva su comando.
- `board/telemetry_export.py`: al reejecutarse reemplaza también las líneas `fuente: "hooks+manual"` y `"manual"` de la misma clave (plan, tanda, camino, agente, iteración, etapa), conservando los valores manuales donde el nuevo cálculo deja `null` (una sin contraparte se conserva); las viejas sin `fuente` y las de otros planes no se tocan.
- `board.py dashboard` y `/harness:tablero` lanzan `board/trace_server.py` en vez de `http.server`: ya no copian el tablero a `.harness/index.html` ni sirven `.harness/` completo, solo una lista blanca de rutas (etapa 8 del plan `web-trazas-hooks`).
- **Cambio incompatible:** los planes viven solo en local, en `.harness/planes/<id>-<yyyymmdd>.md`, y ya no se commitean. No hay commit de aprobación por tanda: la base de la tanda siguiente es el `HEAD` al aprobar. El orquestador decide la rama y pide la ruta con `plan-path` antes de invocar al planner; los revisores reciben `Plan cambió:` en las re-revisiones; el reporte de telemetría pasa a `<yyyymmdd>_<id>.md`. Los planes viejos en `docs/plans/` de otros proyectos se ignoran (un trabajo en curso se termina con la versión anterior o se mueve su plan a mano a `.harness/planes/`). `docs/plans/` se eliminó de este repo y se ignora en `.gitignore` (etapa 4 del plan `planes-locales`).
- `planner`: cuando una etapa cambia qué agente hace una tarea o en qué orden, el plan declara quién la hace ahora y en qué paso, y verifica que ese agente tenga ya el dato que necesita. No cambia contratos.
- `orchestrator` y `planner`: antes de delegar el plan, el orquestador lista los PR abiertos con los archivos que tocan (`gh pr list`, solo lectura; si falla, es fricción y sigue) y el `planner` señala en "Riesgos" los archivos compartidos y el orden de merge recomendado (`git merge main`, nunca rebase). No cambia contratos.

## [0.12.0] - 2026-11-29

### Cambiado
- Mutación (`T-11`) más barata en la revisión: el `test-reviewer` la corre al final y la omite si la etapa ya tiene una observación bloqueante, y en una re-revisión la repite solo si cambiaron archivos de código o de pruebas de la etapa; si no, reutiliza el puntaje de su ronda anterior, que el orquestador le entrega. No cambia el contrato de veredicto.

## [0.11.0] - 2026-11-29

### Agregado
- Estado durable en `.harness/` con `board/board.py` (trabajos, etapas, rondas de revisión, veredictos y pausas en `board.json`, escritura atómica y validada) y veredictos guardados como archivos por el orquestador (etapas 1 a 3 del plan `fabrica-visual`).
- Tablero HTML en vivo (`board/dashboard.html`, sin dependencias externas) y comando `/harness:tablero`, que lo copia a `.harness/index.html` con el subcomando `dashboard` de `board.py` y levanta un servidor solo sobre `.harness/` y en `127.0.0.1` (etapas 4 y 5 del plan `fabrica-visual`).
- Cola de trabajo: `board/backlog.py` (`next` y `mark` sobre `.harness/backlog.md`, sin tocar el resto del archivo) y comando `/harness:siguiente`, que toma un solo ítem por invocación y lo procesa como un pedido nuevo del usuario (etapa 6 del plan `fabrica-visual`).
- Comando `/harness:retomar <id> aprobar|devolver <nota>` y subcomandos `note-path` y `resume` de `board.py`: solo una persona retoma un trabajo pausado; la aprobación queda como `approved_by: "human"`, la devolución guarda la nota en `notas/` y reinicia desde ahí el límite de 3 rechazos, y la sección "Retomar un trabajo pausado" del orquestador explica cómo reconstruir el contexto en otra sesión (etapa 7 del plan `fabrica-visual`). `note-path` nunca devuelve el nombre de un archivo o enlace que ya existe (agrega un sufijo numérico), `resume` imprime la pausa que quitó (línea JSON), `--id` se valida en todos los subcomandos, los enlaces simbólicos se rechazan (notas: hacia fuera de `trabajos/<id>/notas/`; veredictos: hacia fuera de `trabajos/<id>/veredictos/`) y `/harness:retomar` lleva `disable-model-invocation: true`.

### Cambiado
- El orquestador reanuda con `SendMessage` al mismo `implementer` de la tanda cuando una etapa vuelve rechazada (identificador solo en el registro temporal, nunca en `board.json`; plan B con uno nuevo si el agente ya no existe, no hay identificador o la herramienta falla, y tras `devolver` en otra sesión; cada tanda nueva empieza con un `implementer` nuevo), y el `implementer` reanudado relee solo lo que va a tocar y lo que nombran las observaciones, sin aflojar `T-12`. `self-evaluation` agrega `reanudado` a las líneas del `implementer` de `eventos.jsonl` (sin el campo se lee `false`) y advierte que los tokens de una vuelta reanudada se anotan tal cual y miden contexto y no consumo (se suman por convención en los totales, pero no sirven para calcular el ahorro; este se compara con `segundos` y con `tool_uses`, anotado solo en el reporte `.md`) (etapa 8 del plan `fabrica-visual`).
- `implementer`: dos chequeos previos en el ciclo TDD. Antes del commit 🔴, sintaxis o compilación, linter y formato en modo verificación sobre las pruebas nuevas, sin corregir el error que nombra el símbolo que la etapa va a crear (rojo válido de `T-12`; no reemplaza la verificación de la razón del fallo); antes del 🟢, buscar constantes, literales, tokens o lógica equivalentes y reutilizarlos, y mover las constantes asociadas al mover lógica (`R-07`, `R-10`). Aplican también a las correcciones tras un rechazo y al camino directo. No cambia contratos.
- Telemetría (`self-evaluation`): antes de escribir cualquier `segundos` se comprueba que inicio y fin son números y que la diferencia es mayor que 0 y menor que 86 400 s (si no, `no medido` / `null` y fricción), y los valores `no medido` / `null` pendientes del aviso de una delegación se anotan en una lista de pendientes que se repasa en puntos de control obligatorios (aprobar la tanda siguiente, antes de la retrospectiva, 3 rechazos y cierre del cambio directo). No cambia el esquema de `eventos.jsonl`.

### Corregido
- `board.py job-start` valida `--id` con un patrón único compartido con `backlog.py` (sin separadores de ruta, `.` ni `..`), y un trabajo del camino directo con una ronda de revisión abierta se muestra en `reviewing` y no en `planning`.

## [0.10.0] - 2026-11-20

### Agregado
- Agente `architect-howard` (opus, con `WebSearch` y `WebFetch`, sin `Bash`): propone arquitectura y stack de una solución nueva en `docs/architecture/` antes del `planner`, con aprobación explícita del usuario (si faltan requisitos escribe igual el documento con ❓ y el orquestador presenta las preguntas junto con la aprobación); su tiempo y tokens se miden en la telemetría (`self-evaluation`); y convención de nombres `<rol>-<persona>` para los agentes nuevos.
- Regla `R-10 · Sin código duplicado` en `coding-standards`: la lógica repetida se extrae; el `reviewer` compara el diff y busca lógica equivalente en el proyecto.
- Detección explícita de lenguaje: `coding-standards` tiene la tabla "Lenguaje del proyecto" (manifiesto → skill) y `planner`, `implementer`, `reviewer` y `test-reviewer` cargan a demanda, con la herramienta `Skill`, la skill del lenguaje detectado (`lang-python` en proyectos Python).
- Skill `lang-python`: reglas específicas de Python (`PY-01` a `PY-08`): nombres, type hints obligatorios, docstrings estilo Google, versión mínima (Python 3.15 en proyectos nuevos), comandos de pruebas, cobertura y mutación, linter y tipos.
- Ejecución por tandas: el `planner` agrupa las etapas en tandas de 1 a 3 etapas consecutivas (sección `## Tandas` del plan; una etapa va sola si pide decisión del usuario o prueba manual, es crítica, depende de que la anterior esté aprobada o es un refactor puro que no abre su tanda; tope de 8 archivos y unas 400 líneas) y el orquestador implementa y revisa cada tanda en una sola ronda, con un commit de aprobación por tanda (`etapa N`, `etapas N y M` o `etapas N a M aprobadas`). Un plan sin tandas se ejecuta etapa por etapa.
- Camino directo para cambios chicos y claros: el orquestador clasifica cada pedido (un objetivo, hasta 3 archivos y 100 líneas, sin decisiones de diseño ni zonas sensibles), avisa en una línea y delega en un solo `implementer` sin plan, con commits de ámbito `<id>` sin `-E<N>`; con código, una revisión liviana de un solo `reviewer` (evidencia TDD básica, sin `test-reviewer`); sin código, sin revisor. Si el cambio crece, se escala al flujo completo conservando los commits, que la etapa 1 absorbe.

### Cambiado
- Contrato de veredicto por etapa: con varias etapas, cada revisor da un resultado y una confianza por etapa y prefija sus observaciones con `E<N>`; el orquestador combina por etapa (pausa de toda la tanda ante cualquier duda, vuelve solo la etapa rechazada, 3 rechazos por etapa). `implementer`, `reviewer` y `test-reviewer` trabajan por tanda, y `T-12` fija que el "antes" de un refactor puro es la base de la tanda.
- Telemetría por tanda (`self-evaluation`): el reporte pasa a `## Tanda <T> — etapas <lista>` y `eventos.jsonl` agrega `tanda` y `etapas` a todas las líneas, más el agente `tanda_total`; las líneas viejas se leen como `tanda = etapa`.
- `R-08` ya no lleva la tabla de convenciones: remite a la skill del lenguaje detectado (o a la convención oficial si no hay skill). Lo Python de `T-01`, `T-03` y `T-11` (comandos de `pytest`, `httpx`/`TestClient`, detalle de `mutmut`) pasa a `lang-python`; `testing-standards` conserva el respaldo para los otros lenguajes y el principio general de la mutación.
- Telemetría (`self-evaluation`): la tanda se cierra sin esperar el aviso de tokens de un revisor (se escribe `no medido` y se completa después, fuera del repo); el inicio de cada tanda se guarda en una variable y se comprueba; en un plan sin `## Tandas` el número de tanda es el de la etapa; la cabecera del reporte suma la línea **Arquitecto:** y cada delegación del `architect-howard` es una iteración nueva.
- `T-12` fija el ámbito `<id>` sin `-E<N>` del camino directo, el escalamiento (commits conservados que cuentan como de la etapa 1) y que allí verifica el `reviewer`; `self-evaluation` agrega el campo `camino` a `eventos.jsonl`, el agente `directo_total` y el resultado `ESCALADO`, y las líneas sin `camino` se leen como `completo`.
- Camino directo y cambios de comportamiento (D8): en este repo, modificar el comportamiento de un agente o una skill cuenta como código solo a efectos de la revisión (puede ir directo, sin TDD, con revisión liviana del `reviewer`); las erratas y la documentación pura van sin revisor; cambiar un contrato entre agentes va por el camino completo. Además, `directo_total` define `segundos` e `iteracion`, el escalamiento no vuelve a contar lo ya registrado como directo, y reescribir `eventos.jsonl` completa los `no medido`.

## [0.9.0] - 2026-11-20

### Eliminado
- Hook `S-04` de ramas protegidas (`protect_git_branches.py`), sus pruebas y la variable `HARNESS_PROTECTED_BRANCHES`: daba falsos positivos. No trabajar ni mergear sobre `main`, `master`, `develop` y `qa` queda como convención de los agentes, sin hook que la imponga.

## [0.8.0] - 2026-11-19

### Agregado
- Skill `self-evaluation`: el orquestador mide el `planner`, el `implementer` y la revisión de cada etapa y escribe al aprobarla un reporte en una carpeta global fuera del repo, `<HARNESS_TELEMETRY_DIR>/<proyecto>/<yyyymmdd>_<plan>.md` (por defecto `~/.harness/telemetria`), con tiempos, rechazos y fricciones, más una línea por medición en `eventos.jsonl` para analizar todos los proyectos juntos. El reporte no se commitea. Registra también los tokens y la duración de cada sub-agente que informa la herramienta de delegación. Los tiempos del `test-reviewer` pasan de la bitácora al reporte.
- Retrospectiva al cerrar el plan: antes del push y del PR el orquestador completa en el reporte global un resumen numérico, el cuello de botella, las causas raíz de los rechazos y hasta cinco propuestas de mejora (solo propuestas, no las aplica), e incluye las propuestas en la descripción del PR.

## [0.7.0] - 2026-11-15

### Cambiado
- El `test-reviewer` corre la suite completa una sola vez por revisión, en `HEAD` y con cobertura; el verde de cada 🟢 se comprueba con las pruebas de su 🔴 y la cobertura global de referencia sale de la bitácora. Informa los tiempos de cada paso.
- El `test-reviewer` reutiliza las dependencias del repo en las carpetas extraídas (enlace a `node_modules`, `.venv`, cachés offline de .NET, Maven, Gradle y Go) cuando los lockfiles no cambiaron, en lugar de reinstalarlas; la copia de mutación (`T-11`) usa el mismo procedimiento.
- El `reviewer` no corre la suite ni compila cuando participa el `test-reviewer` (solo linter, formato y type-check sin emitir), para no chocar con su corrida; si el plan exige un build que las pruebas no cubren, lo corre el `test-reviewer` justo después de su corrida única.
- Re-revisión acotada tras un rechazo: cada revisor recibe el último SHA revisado, sus observaciones y las combinadas, revisa el diff incremental y solo amplía a `<base>..HEAD` si se tocan archivos no observados o cambia el plan. El `test-reviewer` no repite la evidencia TDD original.
- Aclaraciones de revisión: el `reviewer` asume que el `test-reviewer` participa si la etapa tiene código y el orquestador no lo indica (y corre la suite si se le dice que no participa); "si cambió el plan" no incluye marcas de estado ni bitácora; el build que las pruebas no cubren se corre sobre `HEAD` extraído si su salida no está ignorada por git.

## [0.6.0] - 2026-11-15

### Agregado
- Regla `R-09 · Documentación viva` en `coding-standards`: cada cambio deja `README.md` y `AGENTS.md` al día; `AGENTS.md` es la fuente única para agentes de IA.

### Cambiado
- El `planner` declara la documentación de cada etapa, el `implementer` la escribe en el commit verde, el `reviewer` rechaza si falta y el orquestador la aplica en sus cambios directos (`R-09`).

## [0.5.0] - 2026-11-15

### Agregado
- Status line del harness (`statusline/statusline.sh`): modelo, carpeta, rama, contexto, gasto y límites de uso de 5 horas y 7 días.
- Comando `/harness:statusline`, que la instala en `~/.claude/settings.json` sin reemplazar otra status line salvo que la persona lo confirme.

## [0.4.0] - 2026-11-11

### Cambiado
- El orquestador responde de forma breve: dice qué hizo sin explicar cómo ni por qué, salvo que haga falta para decidir, y amplía solo si se lo piden. Se quitaron las secciones fijas de cierre ("Qué se hizo / Por qué").
- El ticket es opcional: sin ticket, la descripción corta de la tarea sirve como identificador del plan, la rama y los commits (ver "Identificador de trabajo" en `AGENTS.md`).

## [0.3.0] - 2026-11-08

### Agregado
- Regla `T-12` y flujo de TDD estricto: commits separados en rojo, verde y refactor, cuya evidencia verifica el `test-reviewer`.
- Hook `S-04` (`hooks/scripts/protect_git_branches.py`). Estando en una rama protegida, bloquea el merge y el pull que traen otra rama, el rebase y el reset hacia otra rama, el cherry-pick y también `git commit`, `revert` y `am`; se permite actualizarla desde su propia copia remota. Desde cualquier rama bloquea mover el puntero de una protegida (`branch -f`, `checkout -B`, `fetch origin x:main`, etc.).
- `S-04` también bloquea el push a ramas protegidas y el merge o auto-merge de PR/MR por CLI, API y MCP.
- Variable `HARNESS_PROTECTED_BRANCHES`: reemplaza la lista por defecto (`main`, `master`, `develop` y `qa`), admite patrones como `release/*` y, si el hook no puede determinar la rama actual, falla cerrado.
- Mensajes de bloqueo en español.
- Reglas de mutación de `T-11`: el runner ejecuta solo pruebas unitarias y trabaja sobre una copia.

### Cambiado
- Los agentes pueden commitear en ramas de trabajo, hacer push de ellas y abrir PR/MR sin confirmación. El merge hacia una protegida lo hace una persona.
- Los revisores revisan por rango de commits (`<base>..HEAD`).

### Nota
- La política nueva se aplica al actualizar el plugin.
- `S-04` es una red contra accidentes, no una barrera contra evasiones. Se recomienda activar además la protección de ramas en el servidor (ver "Límites conocidos de `S-04`" en `AGENTS.md`).

## [0.2.0] - 2026-11-07

### Agregado
- Aviso de actualización al iniciar sesión: el hook `SessionStart` (`hooks/scripts/check_plugin_update.py`) consulta GitHub como máximo una vez al día y, si hay una versión más nueva, muestra los comandos para actualizar. Es silencioso ante cualquier falla y nunca actualiza por sí solo.
- Infraestructura de pruebas (`pytest.ini`, `requirements-dev.txt`, `tests/`) con cobertura y `diff-cover`.
- Documentación del aviso, de cómo publicar una versión y de cómo correr las pruebas en el README.

### Nota
- Quien tenga instalada la 0.1.0 no recibirá el aviso de la 0.2.0, porque el hook llega en esa versión. Hay que avisarle una sola vez por fuera para que actualice a mano.

## [0.1.0]

### Agregado
- Versión inicial del harness: agentes (`orchestrator`, `explorer`, `planner`, `implementer`, `reviewer`, `test-reviewer`), skills (`coding-standards`, `testing-standards`) y hooks de seguridad (secretos y bases de datos).
