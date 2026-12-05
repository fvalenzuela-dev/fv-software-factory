# Changelog

Todos los cambios relevantes del harness se registran aquí. El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el versionado sigue [SemVer](https://semver.org/lang/es/).

## [Sin publicar]

### Agregado
- Sandbox de la Fase 0: `sandbox/toy_project/` (contenido del repo de juguete: `slugify` con sus pruebas pytest y `pyproject.toml`) y el esqueleto de `docs/sandbox.md` (decisiones del contenedor, experimentos E1 a E12 pendientes, preguntas de medición y proyecto de juguete). `pytest.ini` suma las pruebas y la ruta del juguete.
- Sandbox de la Fase 0: `sandbox/sandbox_config.py` (`SandboxConfig` validada con los topes de CPU, memoria, timeout, presupuesto y puerto del visor) y `sandbox/docker_command.py` (`run_args`, `exec_args`, `stop_args`, `remove_args`: argumentos de `docker` sin tokens, con montajes de solo lectura y el visor solo en `127.0.0.1`). `docs/sandbox.md` documenta las decisiones del contenedor. `sandbox` entra en el `pythonpath` de `pytest.ini`.
- Sandbox de la Fase 0: `sandbox/claude_command.py` (`claude_args`, `host_timeout`, `parse_result`): arma `timeout --kill-after … claude -p` (el prompt va por stdin; `exec_args` suma `interactive` para `-i`) con `bypassPermissions`, `--max-budget-usd` y sin `--bare` nunca, y lee la salida JSON (`session_id`, tokens, costo o `None`). `SandboxConfig` guarda `repo_path` y `plugin_snapshot` como rutas absolutas resueltas, valida `image` y exige presupuesto y timeout finitos; `exec_args` valida `user`. `docs/sandbox.md` suma "Permisos y topes de Claude".
- Sandbox de la Fase 0: `sandbox/firewall.py` y `sandbox/allowed_domains.txt` (cortafuegos con lista permitida): `load_domains` (rechaza comodines, IP, esquemas y duplicados), `resolve`, `build_rules` y `apply` generan reglas `iptables` / `ip6tables` con salida `DROP` por defecto, DNS solo hacia el resolutor de `/etc/resolv.conf`, 443 hacia las IP resueltas e IPv6 de salida bloqueado entero; `--dry-run` imprime las reglas sin privilegios. `docs/sandbox.md` suma "Red".

### Cambiado
- `S-02` (`hooks/scripts/protect_secrets.py`): además de volcar el entorno, el hook bloquea leer por nombre las variables sensibles `CLAUDE_CODE_OAUTH_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN` y `ANTHROPIC_API_KEY` (expansiones `$NOMBRE` y `${NOMBRE…}`, `printenv NOMBRE`, `os.environ`, `getenv` o `process.env` con el nombre, `/proc/<pid>/environ`) y todo `docker inspect`. Pasar la variable solo por nombre (`docker run -e NOMBRE`, `docker exec -e NOMBRE`) sigue permitido. Pruebas nuevas en `tests/test_protect_secrets_env_names.py`.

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
