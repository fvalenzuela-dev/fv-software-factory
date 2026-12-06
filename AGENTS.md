# AGENTS.md

Catálogo y convenciones de los agentes del harness. Este archivo también sirve como guía para cualquier agente de IA que trabaje sobre este repositorio.

> Estado: **en transformación**. Este repo es la fábrica de software sin persona en el ciclo (ver `.harness/backlog.md` y las fases del [README](./README.md#roadmap)): la Fase 1 quitó lo que sobraba del harness interactivo y la Fase 2 escribe la coordinación en Python. Los agentes listados abajo se irán ajustando.

## Modelo de coordinación

```
  Python (coordinación, Fase 2)
        │ lanza cada agente con `claude -p --agent`
        ├───────────────┬───────────────┬───────────────┐
        ▼               ▼               ▼               ▼
   Sub-agente A    Sub-agente B    Sub-agente C    Sub-agente D
   (explorar)      (planificar)    (implementar)   (revisar)
```

- El **coordinador** es el código Python que conduce la corrida (Fase 2 del backlog; el backlog también lo llama «orquestador», y en este repo se usa solo «coordinador»): clasifica la petición en uno de dos caminos (**directo** para cambios chicos y claros, **completo** con plan y etapas, ver [Camino directo](#camino-directo)), arma el encargo y lanza a cada agente. Cada agente corre como una sesión propia (`claude -p`) y, tras un rechazo, el coordinador reanuda la misma sesión del `implementer` con `--resume`. Hasta la Fase 2 no hay un coordinador en este repo.
- Los **sub-agentes** tienen un propósito único, contexto aislado y devuelven un resultado resumido a quien los lanzó.
- Las **skills** aportan conocimiento a cualquiera de ellos; los **hooks** imponen reglas que ningún agente puede saltarse.

## Catálogo

| Agente | Rol | Herramientas | Modelo | Estado |
|---|---|---|---|---|
| [`explorer`](./agents/explorer.md) | Investiga código/documentación y devuelve hallazgos con ruta:línea (solo lectura) | Read, Grep, Glob, Bash (lectura) | sonnet | Borrador v1 |
| [`planner`](./agents/planner.md) | Diseña un plan de **una sola etapa** y lo escribe como JSON (`schemas/plan.schema.json`, validable con `board/schema_check.py`) en `.harness/planes/` (local, fuera de git; ticket opcional, ver [Identificador de trabajo](#identificador-de-trabajo-ticket)); declara los casos de prueba que se escriben primero, la documentación que cambia (`R-09`) y criterios de aceptación concretos; usa `blockers` si el pedido no cabe en una etapa, falta un requisito o pide una decisión de diseño; su respuesta final es una sola línea con la ruta | Read, Grep, Glob, Bash (lectura y `schema_check`), Write/Edit (solo `.harness/planes/`), Skill | opus | Borrador v1 |
| [`implementer`](./agents/implementer.md) | Implementa una etapa del plan en TDD estricto (pruebas en rojo y código en verde, con commits de la etapa en la rama de trabajo), o corrige la etapa devuelta si vuelve de revisión, o implementa un encargo directo sin plan (camino directo, ver [Camino directo](#camino-directo)), aplicando `coding-standards` y `testing-standards` y escribiendo la documentación de la etapa (`R-09`) | Read, Edit, Write, Grep, Glob, Bash, Skill | sonnet | Borrador v1 |
| [`reviewer`](./agents/reviewer.md) | Revisor general: verifica que la etapa cumple lo pedido en el plan **y** las reglas de `coding-standards` (citando `R-XX`), incluida la documentación al día (`R-09`). Responde con el contrato de veredicto, con un resultado y una confianza. En el [camino directo](#camino-directo) hace la revisión liviana (criterios del encargo y evidencia TDD básica, sin `test-reviewer`) | Read, Grep, Glob, Bash (lectura + linter/type-check; tests solo si no participa el `test-reviewer`), Skill | opus | Borrador v1 |
| [`test-reviewer`](./agents/test-reviewer.md) | Revisor de pruebas: veredicto de la etapa con código; cobertura ≥ 80 % sobre lo cambiado y calidad real de las pruebas según `testing-standards` (citando `T-XX`) y evidencia TDD en los commits (`T-12`). Responde con el contrato de veredicto | Read, Grep, Glob, Bash (lectura + pruebas, cobertura, mutación, carga local), Skill | sonnet | Borrador v1 |

## Skills compartidas

| Skill | Propósito | La usan |
|---|---|---|
| [`coding-standards`](./skills/coding-standards/SKILL.md) | Reglas de código y de documentación obligatorias (`R-01` a `R-10`, ampliable) y la tabla "Lenguaje del proyecto" (manifiesto → skill de lenguaje), único lugar de la detección | `planner` (define y detecta el lenguaje), `implementer` (aplica), `reviewer` (verifica); `test-reviewer` la usa solo para la tabla de detección |
| [`testing-standards`](./skills/testing-standards/SKILL.md) | Reglas de pruebas obligatorias (`T-01` a `T-12`, ampliable): cobertura ≥ 80 % sobre el diff, tipo de prueba según el cambio, calidad, carga, mutación y TDD estricto | `planner` (define), `implementer` (aplica), `test-reviewer` (verifica) |
| [`lang-python`](./skills/lang-python/SKILL.md) | Reglas específicas de Python (`PY-01` a `PY-08`, ampliable): nombres, type hints, docstrings estilo Google, versión mínima y comandos de pruebas, cobertura, mutación, linter y tipos. Complementa a `coding-standards` y `testing-standards` | `planner`, `implementer`, `reviewer` y `test-reviewer`, a demanda con la herramienta `Skill`, cuando la detección de `coding-standards` encuentra un proyecto Python |

## Identificador de trabajo (`<TICKET>`)

El ticket es **opcional**. En las plantillas, `<TICKET>` vale:

- **Con ticket:** el código tal como lo dio el usuario (por ejemplo `LLT-101`). Plan: `.harness/planes/<id>-<yyyymmdd>.json`, con `<id>` = `<TICKET>-<descripcion>` (la rama sin `feature/` ni `fix/`). Rama: `feature/<TICKET>-<descripcion>`.
- **Sin ticket:** la descripción corta de la tarea en kebab-case (por ejemplo `mensajes-concisos`). Plan: `.harness/planes/<id>-<yyyymmdd>.json`, con `<id>` = `<descripcion>`. Rama: `feature/<descripcion>`.

Nunca se inventa un código de ticket ni se detiene el trabajo por no tenerlo.

## Una etapa por corrida

El plan es de **una sola etapa** y cada corrida es una ronda: la implementa un `implementer` nuevo desde el SHA base que fija el coordinador, la revisan sus revisores en una sola ronda y cada revisor da un solo resultado y una sola confianza. El `test-reviewer` participa solo si la etapa tiene código. Si el pedido no cabe en una etapa, el `planner` lo declara en `blockers` y la corrida termina como no aceptada.

- Tamaño: el tope de la etapa lo fija el `planner` sin contar las pruebas (la efectividad de una revisión cae con diffs más grandes); se mide el diff real con `board.py diff-check --mode stage` y hoy un exceso es solo una fricción que se anota; la Fase 2 decide si pasa a ser una compuerta.

El plan y su tope viven en [`agents/planner.md`](./agents/planner.md) y [`schemas/plan.schema.json`](./schemas/plan.schema.json); el coordinador de la etapa es de la Fase 2.

## Camino directo

Los cambios chicos y claros no necesitan plan: el coordinador clasifica cada pedido antes de tocar el repo (hoy esa clasificación no existe: la escribirá Python en la Fase 2) y, si cumple **todas** las condiciones, lanza a un solo `implementer` sin plan. Si falla una o hay duda, va por el **camino completo** (plan, etapas y revisores). Los pedidos que no cambian el repo (preguntas, explicaciones, git) no son de ningún camino.

Los criterios (un solo objetivo, tamaño, requisitos claros, sin decisiones de diseño, fuera de zonas sensibles y sin plan pedido), el aviso y el caso de los cambios de comportamiento de agentes o skills de este repo dejaron de estar escritos en un prompt (la coordinación pasa a Python, Fase 2); los umbrales están en las constantes de [`board/board.py`](./board/board.py), que `diff-check` mide. El procedimiento (rama, controles, revisión liviana de un solo `reviewer` sin `test-reviewer`, combinación de veredictos con 3 rechazos como tope y fin "no aceptada" si el cambio crece más allá de los umbrales) lo escribirá Python en la Fase 2. Con código, TDD estricto con ámbito `<id>` sin `-E<N>` (`T-12`); solo documentación o configuración, el `reviewer` revisa igual los criterios del encargo, la coherencia y `R-09`, sin los controles de TDD (nunca se aprueba sola).

## Desarrollo guiado por pruebas (TDD)

Todo código se desarrolla con la regla `T-12` de [`testing-standards`](./skills/testing-standards/SKILL.md): la prueba se escribe primero y debe fallar por la razón correcta.

1. El coordinador asegura la rama de trabajo y fija el SHA base de la etapa.
2. El `implementer` implementa la etapa: hace un commit 🔴 rojo con solo pruebas y un commit 🟢 verde con el código (🔵 refactor opcional).
3. Los revisores reciben el SHA base de la etapa y su número, y verifican el rango `<base>..HEAD`; el `test-reviewer` (solo si la etapa tiene código) comprueba la evidencia TDD y corre la suite completa una sola vez, en `HEAD` y con cobertura (`T-12`).
4. Cuando la etapa se aprueba **no hay commit de aprobación** (el plan es local) y la corrida termina: el resultado es la rama y el PR. El plan es de una sola etapa, así que no hay etapa siguiente ni base siguiente.

Convención de commits: `test(<TICKET>-E<N>): 🔴 …`, `feat(<TICKET>-E<N>): 🟢 …` (o `fix`), `refactor(<TICKET>-E<N>): 🔵 …`; las correcciones tras un rechazo empiezan por `revisión <k>:` (`<k>` es el número de ronda de corrección de la etapa, que fija el coordinador; no es el `i<k>` de los archivos de veredicto). Detalle y casos especiales en `T-12`. En el [camino directo](#camino-directo) (sin plan) el ámbito es `<id>` sin `-E<N>`: `test(<id>): 🔴 …`, `feat(<id>): 🟢 …`, `refactor(<id>): 🔵 …`.

## Documentación viva

Todo cambio documentable actualiza `README.md` y `AGENTS.md` en la misma etapa, según la regla `R-09` de [`coding-standards`](./skills/coding-standards/SKILL.md). `AGENTS.md` es la fuente única de instrucciones para agentes de IA; `CLAUDE.md` y `GEMINI.md`, si existen, solo lo referencian.

## Estado de trabajos (`board.json`)

Cada proyecto donde corre el harness guarda el estado de sus trabajos en `.harness/` (raíz del proyecto, local: `board.py` agrega `.harness/` a `.git/info/exclude` la primera vez y nunca toca `.gitignore`, así `git status` y los diffs de revisión no cambian):

```
.harness/
├── board.json                       # estado de los trabajos
├── backlog.md                       # cola de trabajo
├── traces.db                        # trazas SQLite (WAL): sesiones, agentes, herramientas y eventos
├── planes/                          # <id>-<yyyymmdd>.json: planes locales (ruta: plan-path)
└── trabajos/<id>/
    └── veredictos/                  # e<N>-i<k>-<revisor>.md (directo: directo-i<k>-<revisor>.md)
```

- **Único escritor:** el coordinador, siempre a través de [`board/board.py`](./board/board.py) (`python3 board/board.py [--root <proyecto>] <subcomando>`), nunca editando el JSON a mano. El script valida, escribe de forma atómica (temporal + `os.replace`) y ante cualquier error sale con código `2`, un mensaje en español en `stderr` y `board.json` intacto. Compatible con Python 3.9.
- **Subcomandos hoy:** `job-start --id --title --path completo|directo --branch [--plan] [--stage "N|nombre" ...]` (sobre un `id` existente actualiza `path`, `plan` y `stages`), `stage-set --id --stage N --status <estado>`, `review-start --id --iteration K --base-sha SHA --reviewer R [--reviewer R2] [--stage N]` (una ronda revisa una sola etapa: `--stage` es obligatorio en `completo`, una sola vez y de una etapa existente, y está prohibido en `directo`), `verdict-path --id --iteration K --reviewer R [--stage N]` (con `--stage` arma `e<N>-i<k>-<revisor>.md`, sin él `directo-i<k>-<revisor>.md`; imprime la ruta absoluta donde escribir el archivo y crea la carpeta; es el único lugar que arma el nombre), `verdict --id --reviewer R --result APROBADA|RECHAZADA|"REVISIÓN MANUAL" --confidence 0-1 --file RUTA --reviewed-sha SHA [--stage N]` (`--stage` debe coincidir con `review.stage`), `plan-path --branch RAMA --date yyyymmdd` (imprime la ruta absoluta del plan `.harness/planes/<id>-<yyyymmdd>.json`, con `<id>` = la rama sin `feature/` ni `fix/`; si ya hay un plan `.json` de esa rama imprime el más reciente para conservar su fecha (un `.md` viejo no cuenta); rechaza ramas protegidas y fechas inválidas, crea `planes/` y deja `.harness/` en `.git/info/exclude`, sin crear el archivo ni tocar `board.json`; es el único lugar que arma el nombre), `next-k --id ID [--stage N]` (imprime una línea JSON `{id, stage, k, previous}` con el número `revisión <k>:` de la próxima corrección: el mayor `revisión <n>:` del asunto de los commits del ámbito más 1, o `1`; sin `--stage` cuenta el ámbito directo `(<id>)`, y la etapa 1 cuenta también `(<id>)`; esto último es histórico, del escalamiento del camino directo al flujo completo, que ya no existe). `diff-check` y `next-k` son de solo lectura: no escriben `board.json`, no crean `.harness/` ni dejan evento, llaman a git solo con `run_git` —lista de argumentos sin shell, `--fixed-strings`, `--no-ext-diff --no-textconv` y SHA validados con un patrón hexadecimal—, y ante un error salen con `2`. Opciones de `diff-check`: `diff-check --base SHA --mode direct|stage` (mide `<base>..HEAD` con `numstat` sin renombrados y lo compara con los umbrales; `direct` imprime `{mode, change_files, change_lines, test_lines, doc_lines, total_lines, limits, exceeded}`, donde las pruebas son la lista de `T-12`, la documentación es `README.md`, `AGENTS.md` y `CHANGELOG.md` en cualquier carpeta y el resto son archivos de cambio, con los umbrales del camino directo (constantes `MAX_DIRECT_*` de `board.py`); `stage` imprime `{mode, files, lines, deleted_files, test_lines, limits, exceeded}` con los umbrales de una etapa (`MAX_STAGE_*`) y no cuenta las pruebas en `files` ni `lines` (la documentación sí cuenta; las líneas de pruebas van en `test_lines`); un archivo de cambio o de documentación borrado no suma en `files` pero sí sus líneas en `lines`, y se cuenta en `deleted_files` (un renombrado es un alta que cuenta y un borrado que no); `exceeded` vacío significa dentro de los umbrales; un binario cuenta como archivo con 0 líneas), `combine --id ID` (solo lectura: aplica la tabla de "Contrato de veredicto" a la etapa de la ronda actual y imprime una línea JSON `{id, path, stage, iteration, action, reasons, rejections_so_far, reject}`; cuentan los revisores de `expected_reviewers` y uno sin veredicto cuenta como omisión, o sea confianza baja; `action` es `approve`, `return` o `reject` (la corrida termina como no aceptada); `reject` es `null` o `{reason, detail}` (en el camino directo `stage` es `null`), el `reason` por precedencia `manual_review` > `low_confidence` (`three_rejections` es excluyente con ellos) y todos los motivos en `detail`; una etapa con algún `RECHAZADA` siempre se devuelve y nunca termina como no aceptada por las dudas de otro revisor (confianza baja, `REVISIÓN MANUAL`, omisión), que quedan en `reasons` como contexto de la corrección; el único motivo de `reject` de una etapa rechazada es su tercer rechazo (`rejections_so_far` es `rejections` de la etapa, sin restar nada); 0.7 exacto aprueba; en el camino directo no hay contador de rechazos en `board.json`, así que `three_rejections` nunca se dispara (`rejections_so_far` es `0`) y el tope de 3 lo cuenta el coordinador; sin ronda o con un trabajo inexistente sale con `2`), `close --id --result approved|stopped|escalated` y `dashboard [--port P]` (puerto 1024–65535, por defecto 8765; crea `.harness/` si falta e imprime el comando del servidor (`python3 -I -u <plugin>/board/trace_server.py --root <proyecto> --port P`) y la URL, sin copiar ningún archivo ni tocar `board.json`).
- **Eventos en `traces.db`:** después de guardar `board.json`, cada subcomando que cambia estado agrega **un** evento a `.harness/traces.db` (`append_event` de [`board/traces_store.py`](./board/traces_store.py)): `job-start` → `job_start`, `stage-set` → `stage_set` (con `stage` y `detail.status`), `review-start` → `review_start` (`stage`, `iteration`, `detail.reviewers`/`stages`, esta última con un elemento o vacía), `verdict` → `verdict` (`detail.result`/`confidence`), `close` → `close` (`detail.result`) y `plan-path` → `plan_path`; el hook `capture_trace.py` agrega además `tool_denied` (una llamada bloqueada por un hook o rechazada por la persona, con `detail.tool_name` y `detail.reason`; ver "Hooks informativos"). Cada evento lleva `actor`: `orchestrator` por defecto (valor histórico del código: es el coordinador), y `reviewer:<nombre>` en `verdict` (quien decidió es el revisor); un futuro árbitro solo agrega otro valor. Un subcomando que falla no deja evento. La traza es visibilidad, no un control: si la base falta, está corrupta o bloqueada, el subcomando termina igual (código `0`, `board.json` intacto). Solo `plan-path` crea la base (si `.harness/` existe o lo acaba de crear); los demás subcomandos escriben solo si ya existe.
- **Consultas de trazas:** [`board/traces_query.py`](./board/traces_query.py) lee `traces.db` (solo lectura) y arma la cascada de un trabajo; las duraciones se derivan (`fin − inicio`, o "ahora" si sigue en curso), nunca se guardan. La etapa y la iteración se atribuyen por tiempo: `planner` va a la etapa 0; un `implementer` va a la etapa del último `stage_set` (`implementing`/`returned`) anterior a su inicio, con iteración = 1 + los `review_start` previos de esa etapa; un revisor va al último `review_start` anterior a su inicio (etapa e iteración de esa ronda). Cada carril lleva `stage`, `iteration` y `batch`; `round_stage(event)` es la única función que decide la etapa de una ronda (la reutiliza `traces_stats`): la columna `stage` o, en un evento viejo, el único elemento de `detail.stages`. `traces.db` no se migra: los datos viejos conservan `batch` (un carril de una ronda vieja de varias etapas queda con `stage: null` y su `batch`, que el tablero muestra como histórico) y los nuevos lo dejan en `NULL`. `/api/jobs/<id>/stats` devuelve `rounds_by_stage` (con `stage: null` para esas rondas históricas). El visor ya no calcula esperas de una persona ni distingue pausas: el estado de un trabajo es `running` o su resultado de cierre, la cascada solo tiene carriles de la sesión principal (agrupados como "Sesión principal"; su tipo sigue llamándose `orchestrator` hasta la Fase 2) y de agentes, y `/api/jobs/<id>/stats` y `/api/stats` no traen `human_wait_seconds`, `human_wait_percent`, `harness_seconds` ni `approvals.human` (`approvals` solo cuenta a los revisores); un resultado de sub-agente `<agent-message …>` sigue marcándose `internal`. Los eventos `pause` y `resume` de datos viejos se ignoran. Los agentes fantasma (sin inicio ni herramientas) se ignoran. Detalle en el código.
- **Tablero:** `/harness:tablero` ([`commands/tablero.md`](./commands/tablero.md)) abre el tablero de las corridas de la fábrica: corre `dashboard` y levanta en segundo plano [`board/trace_server.py`](./board/trace_server.py) (solo biblioteca estándar, solo `GET`). Escucha solo en `127.0.0.1` (la opción `--bind loopback|all`, por defecto `loopback`, existe solo para el contenedor del sandbox: con `all` escucha en `0.0.0.0`, imprime un aviso en `stderr` y se usa con el puerto publicado en `127.0.0.1` del host; no cambia el chequeo de `Host` ni la lista blanca y nunca acepta una dirección libre), comprueba la cabecera `Host` (`127.0.0.1:<puerto>` o `localhost:<puerto>`, si no `403`) y sirve **solo una lista blanca**: `/` (`board/dashboard.html`), `/traces.js`, `/stats.js`, `/board.json` y `/trabajos/<id>/veredictos/<archivo>.md`; cualquier otra ruta (incluidas las `notas/` de los trabajos, que el visor ya no sirve) (`traces.db*`, `planes/`, `..` también codificado, enlaces simbólicos que salen de `.harness/trabajos`, o `trabajos/` o `board.json` mismos enlazados fuera) da `404` (`S-01`). La API JSON (toda con `"traces": false` y datos vacíos si no hay `traces.db`, que se abre en solo lectura): `GET /api/jobs`, `/api/jobs/<id>/timeline`, `/api/jobs/<id>/events?after=<n>`, `/api/jobs/<id>/stats`, `/api/agents/<agent_id>/tools?after=<n>` y `/api/stats` (`after` no numérico o negativo da `400`; un error interno, `500` sin traza de pila). Reutiliza `traces_query` y `traces_stats`.
- **Cola de trabajo:** `backlog.md` es Markdown que edita una persona (`- [ ]` pendiente, `- [~]` en curso, `- [x]` hecho; también `*` y sangría). [`board/backlog.py`](./board/backlog.py) lo lee y marca: `next` imprime `<línea>: <texto>` del primer pendiente (código `3` si no hay; crea el archivo con un ejemplo comentado si falta) y `mark --line N --status in_progress --id ID` pasa un ítem a `[~]` agregando `— <id>`, y `mark --status done --id ID` (con `--line N` opcional; sin él busca la única línea `[~]` que termina en `— <id>`) lo pasa a `[x]` solo si el texto termina en `— <id>`, dejando el resto del archivo intacto; el `<id>` no puede ser vacío ni tener espacios o caracteres de control; errores con código `2`. Queda sin comando propio: el lanzamiento de ítems será el de la Fase 3 y `backlog.py` y sus pruebas se conservan hasta entonces.
- **Ronda de revisión (`review`):** guarda **solo la ronda actual** (`stage`, `iteration`, `expected_reviewers` y `verdicts[]`); `review-start` reemplaza la anterior y las rondas pasadas quedan en `veredictos/`. Cada veredicto lleva `reviewer`, `stage`, `result`, `confidence`, `file` (relativo a `.harness/`) y `reviewed_sha`; un veredicto repetido del mismo revisor y etapa reemplaza al anterior, y `verdict` exige que el archivo ya exista, que el revisor pertenezca a la ronda y que la etapa sea `review.stage`. En el camino directo `stage` y el `stage` de cada veredicto son `null`.
- **Esquema (versión 3):** `schema_version`, `updated_at` y `jobs[]`; cada trabajo tiene `id`, `title`, `path`, `branch`, `plan`, `phase`, `base_sha`, `created_at`, `updated_at`, `result`, `stages[]` y `review`. Cada etapa: `number`, `name`, `status`, `rejections`. Claves y estados en inglés. `load_board` normaliza en memoria los tableros históricos (`normalize_legacy_job`): de la versión 1 quita `current_batch`, `stages[].batch`, `review.batch` y `review.scopes`, `review.stages` de una etapa pasa a `review.stage`, el de una ronda directa queda en `null` y una ronda vieja de varias etapas se descarta (`review: null`); de la versión 2 quita `pause`, `notes`, `stages[].rejection_base` y `stages[].approved_by` y deja en `returned` una etapa que estaba en `waiting_human`; si el trabajo dependía de una pausa, recalcula su fase. Al perder `rejection_base`, el tope de 3 rechazos cuenta todos los de la etapa, también los previos a una devolución de una persona en un tablero v2. Todo guardado escribe `schema_version: 3`. No hay pausas: una corrida que no se puede aceptar termina con `combine` en `reject`.
- **Estados de etapa:** `pending`, `implementing`, `reviewing`, `returned`, `approved` (equivalen a ⬜ 🔨 🔍 🔁 ✅ del plan). `rejections` sube solo cuando una etapa pasa de `reviewing` a `returned`.
- **Fase del trabajo (derivada por el script, nunca escrita a mano):** `planning` (sin etapas ni ronda de revisión), `implementing`, `reviewing` (alguna etapa en revisión o todas aprobadas hasta el `close`; en el camino directo, sin etapas, mientras la ronda tenga un revisor esperado sin veredicto, y `implementing` cuando ya respondieron todos), `done` (`result` = `approved`) y `stopped` (`stopped` o `escalated`).
- **Qué dato vive dónde:**

  | Dato | Dónde |
  |---|---|
  | Estado actual de trabajos, etapas y ronda en curso | `.harness/board.json` |
  | Texto completo de cada veredicto, por etapa e iteración (los de planes viejos conservan su nombre anterior) | `.harness/trabajos/<id>/veredictos/` |
  | Historia de eventos, herramientas, tiempos y tokens | `.harness/traces.db` (esquema y escritor en [`board/traces_store.py`](./board/traces_store.py); local, nunca se commitea; el tablero nunca la sirve: solo responde lo de la lista blanca y la consulta por la API) |
  | Plan de la corrida (una etapa) | `.harness/planes/<id>-<yyyymmdd>.json` (el contrato del plan manda sobre lo que diga `board.json`) |

- **Planes locales:** los planes viven en `.harness/planes/<id>-<yyyymmdd>.json`, locales y fuera de git, y no viajan con la rama: para seguir un trabajo en otra máquina o clon hay que copiar `.harness/` a mano; sin plan, el coordinador se detiene, nunca lo reconstruye desde `board.json`. Los planes que versiones anteriores del harness dejaron versionados en el repo se ignoran: un trabajo en curso se termina con la versión anterior o se mueve su plan a mano. El coordinador pide la ruta con `plan-path` antes de lanzar al `planner` y, si falla, arma la ruta con la misma regla y comprueba `git check-ignore -q <ruta>`.
- **Contrato del plan:** [`schemas/request.schema.json`](./schemas/request.schema.json) es el contrato del pedido (lo valida `coordinator/request.py` con `schema_check.check_json`, la segunda entrada pública de `schema_check.py`: valida cualquier esquema soportado sin las reglas del plan). [`schemas/plan.schema.json`](./schemas/plan.schema.json) es el JSON Schema del plan de una etapa (`schema_version`, `id`, `branch`, `title`, `goal`, `context`, `blockers`, `stage` con `name`, `summary`, `files` de 1 a 8, `estimated_lines` de 1 a 400, `docs`, `tests`, `verification` y `acceptance`, y `risks` y `out_of_scope`; claves en inglés, textos en español) y la fuente única que sirve también para `--json-schema` en la Fase 2. [`board/schema_check.py`](./board/schema_check.py) lo valida con solo la biblioteca estándar (Python 3.9): soporta `type` (nombre o lista), `required`, `properties`, `additionalProperties`, `items`, `enum`, `const`, `minItems`, `maxItems`, `minLength`, `minimum` y `maximum`, informa cualquier otra palabra clave como "palabra clave no soportada" y nunca ejecuta ni evalúa el contenido del plan (es texto que escribe un modelo). Suma cinco reglas cruzadas: con `tests.tdd` verdadero hace falta al menos un caso, `docs` trae `changes` o `no_change_reason` (nunca los dos ni ninguno) `tests.load` es obligatorio si `tests.types` incluye `load`, `tests.critical` verdadero exige `mutation` en `tests.types` y `tests.load` con umbrales exige `load` en `tests.types`. CLI: `python3 board/schema_check.py --schema <ruta> --file <ruta>`; sale con `0` si el plan es válido y con `2` si no, con un error por línea en `stderr` (`<archivo>: <campo>: <mensaje>`, con la ruta del campo, por ejemplo `stage.acceptance`). Si `blockers` no está vacía, la Fase 2 termina la corrida como no aceptada. `stage.estimated_lines` (hasta 400) es el estimado del `planner` sin contar pruebas, no el umbral de `diff-check --mode stage` (`MAX_STAGE_LINES` de `board.py`): el máximo de `stage.files` coincide con `MAX_STAGE_FILES` de `board.py`. El validador rechaza `NaN`, `Infinity` y `-Infinity` (no son JSON) y un esquema con formas que no soporta (sub-esquemas que no son objetos, `type` o `additionalProperties` de otra forma) sale con `2`, sin traza.
- **Veredictos:** los escribe el **coordinador**, tal cual los respondió el revisor, en la ruta que da `verdict-path` y luego los registra con `verdict`; los revisores siguen sin herramientas de escritura. Si `board.py` falla, el coordinador anota la fricción y sigue: es visibilidad, no un control.
- **Pruebas:** `tests/test_board_jobs.py`, `tests/test_board_reviews.py`, `tests/test_board_plan_path.py`, `tests/test_board_git_queries.py`, `tests/test_board_diff_check.py`, `tests/test_board_combine.py`, `tests/test_board_traces.py`, `tests/test_board_dashboard.py`, `tests/test_trace_server.py`, `tests/test_dashboard_html.py`, `tests/test_traces_web.py`, `tests/test_schema_check.py` (validador del plan, con `tests/fixtures/plan_valid.json`) y `tests/test_plugin_docs.py` (estructura del plugin: piezas borradas, enlaces, skills citadas y contrato de veredicto; helpers compartidos en `tests/board_support.py`).

## Reglas de seguridad (obligatorias, aplicadas por hooks)

Estas reglas no dependen de que el agente "se porte bien": las hace cumplir el harness con hooks `PreToolUse` antes de cada herramienta. Si un agente lo intenta, la llamada se bloquea y recibe una explicación.

| Código | Regla | Hook |
|---|---|---|
| **S-01** | Ningún agente puede leer, buscar, editar ni ejecutar comandos sobre archivos que puedan contener secretos: `.env*` (salvo `.env.example`, `.sample`, `.template`, `.dist`), `web.config`, `app.config`, `appsettings*.json`, `local.settings.json`, `application*.properties/yml`, `secrets.*`, `credentials*`, `.npmrc`, `.pypirc`, `.netrc`, `.pgpass`, `.git-credentials`, llaves y certificados (`*.pem`, `*.key`, `*.pfx`, `id_rsa`…), `*.tfvars`, `*.tfstate`, y carpetas como `.ssh/`, `.aws/`, `.kube/`, `secrets/` | [`protect_secrets.py`](./hooks/scripts/protect_secrets.py) |
| **S-02** | Prohibido volcar las variables de entorno (`printenv`, `env` sin argumentos, `export -p`) y leer por nombre las variables sensibles (`CLAUDE_CODE_OAUTH_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN`, `ANTHROPIC_API_KEY`): expansiones `$NOMBRE` y `${NOMBRE…}`, `printenv NOMBRE`, `os.environ`, `getenv` o `process.env` con el nombre, `/proc/<pid>/environ` y `docker inspect` (entero). Se permite pasar la variable solo por nombre (`docker run -e NOMBRE`, `docker exec -e NOMBRE`) | [`protect_secrets.py`](./hooks/scripts/protect_secrets.py) |
| **S-03** | Prohibido acceder a bases de datos con credenciales o remotas: clientes (`psql`, `mysql`, `mongosh`, `sqlcmd`, `redis-cli`, `bq`…), cadenas de conexión (`postgresql://`, `jdbc:`…, `Server=…;Password=`), CLIs de nube (`aws rds`, `gcloud sql`, `az sql`…) y herramientas MCP de bases de datos. **Solo se permite SQLite local.** Excepción: las bases **temporales** que levantan las pruebas de integración con **Testcontainers** (locales, desechables y con credenciales de prueba), siempre a través de la suite de pruebas y nunca con un cliente directo | [`block_remote_databases.py`](./hooks/scripts/block_remote_databases.py) |

Para ampliar la lista, agrega el patrón en el script correspondiente y documéntalo en esta tabla.

**Trazas (`S-01`):** nada llega a `.harness/traces.db` sin pasar por [`board/traces_redact.py`](./board/traces_redact.py): nunca se guarda el contenido de `Write`/`Edit`/`MultiEdit`/`NotebookEdit` (solo ruta y tamaño) ni el resultado de `Read` (solo nº de líneas); las entradas se recortan a 1 000 caracteres por campo y, en total, a unos 20 000 caracteres por `tool_input` (lo que excede queda como `[omitido por tamaño]`), los resultados a 2 000 (también el mensaje de una llamada bloqueada por un hook o rechazada por la persona, que además se recorta a 1 000 caracteres en el evento `tool_denied`) y los prompts a 300 (con marca `…[recortado N]`); y se enmascaran por contenido las claves de API, los tokens de GitHub/Anthropic/OpenAI/AWS, `Bearer`, `password=` (también con prefijo, como `DB_PASSWORD=`, y en JSON), los valores de claves de diccionario con nombre secreto, las cadenas de conexión con clave y los bloques `PRIVATE KEY`.

**Límites conocidos** (los hooks son una barrera fuerte, no perfecta):
- Una búsqueda amplia con `Grep` sobre una carpeta podría incluir un `.env` si no está en `.gitignore`. Complemento recomendado en cada proyecto: reglas `deny` en `.claude/settings.json` (por ejemplo `Read(**/.env*)`).
- Un script del proyecto que se conecte por su cuenta a una base (por ejemplo, ejecutando la aplicación) no se puede detectar desde el comando.

## Variables de entorno

| Variable | Uso | Por defecto |
|---|---|---|
| `HARNESS_TRACES` | Con el valor `off`, el hook `capture_trace.py` no escribe nada en `.harness/traces.db` | sin definir (captura activa si el proyecto tiene `.harness/`) |

## Hooks informativos

Hooks que ayudan a la persona usuaria pero **no son reglas de seguridad** (por eso no llevan código `S-XX`). Nunca bloquean la sesión: ante cualquier falla terminan con código 0 y sin salida.

| Hook | Evento | Qué hace |
|---|---|---|
| [`check_plugin_update.py`](./hooks/scripts/check_plugin_update.py) | `SessionStart` (matcher `startup`) | Una vez al día como máximo consulta en GitHub la versión publicada del plugin y, si es mayor que la instalada, muestra un aviso (`systemMessage`) con los comandos para actualizar. Nunca actualiza por sí solo. Caché en `${CLAUDE_PLUGIN_DATA}/update-check.json` |
| [`capture_trace.py`](./hooks/scripts/capture_trace.py) | `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `SubagentStart`, `SubagentStop`, `Stop`, `SessionEnd` | Un solo script, despacha por `hook_event_name`. Solo si el proyecto ya tiene `.harness/` (crea `traces.db` si falta) y `HARNESS_TRACES` no es `off`, guarda sesiones, agentes (con tokens leídos de su transcript), herramientas con inicio y fin, y eventos `session_start`, `prompt`, `turn_end`, `subagent_start`, `subagent_stop`, `session_end` y `tool_denied`. Un hook `PreToolUse` que bloquea una llamada (o una persona que la rechaza) impide `PostToolUse` y `PostToolUseFailure`: en `Stop` y `SubagentStop`, solo si el agente tiene llamadas en `running`, busca en su transcript (el principal o `agent_transcript_path`) el `tool_result` con `is_error` de esas llamadas, las cierra como `error` con el mensaje del hook y agrega el evento `tool_denied` (herramienta y motivo recortado). Los hooks de seguridad no se tocan. Todo pasa por `traces_redact` (nunca guarda el contenido de `Write`/`Edit`/`Read`; recorta y enmascara secretos). Fija el trabajo de la sesión al ver un `board.py ... --id <id>` (o `plan-path --branch`) en un `Bash`, con respaldo en la rama de `.git/HEAD` y `board.json`. Nunca imprime, siempre sale con 0, se ejecuta con `python3 -I -S`; `PreToolUse`, `SessionStart`, `UserPromptSubmit` y `SubagentStart` son síncronos (`timeout` 5 s) y el resto `async` |

## Contrato de veredicto (revisores)

Todo agente o skill de revisión debe terminar su respuesta con este bloque, para que el coordinador pueda combinar veredictos de varios revisores sobre la etapa:

```
## Veredicto
- Resultado: APROBADA | RECHAZADA | REVISIÓN MANUAL
- Confianza: 0.0 – 1.0
- Revisor: <nombre del agente o skill>

## Observaciones
- [bloqueante] Algo que impide aprobar — `archivo:línea`
- [menor] Sugerencia que no impide aprobar — `archivo:línea`

## Dudas (si la confianza es < 0.7)
- Qué no pudo verificar y qué necesitaría decidir una persona.
```

Regla de omisión: un revisor que no responde o no entrega el bloque de veredicto cuenta como confianza < 0.7 en la etapa.

Al lanzar a los revisores, el coordinador les entrega el **SHA base de la etapa** (el `HEAD` antes de empezarla) y el número de la etapa: revisan `git diff <base>..HEAD`, no el árbol de trabajo. Tras un rechazo, cada revisor recibe además sus observaciones anteriores, las observaciones combinadas de todos y el **último SHA revisado**: revisa el diff incremental `<ultimo>..HEAD` y verifica sus observaciones, y solo amplía si se tocan archivos no observados o el encargo informa `Plan cambió: sí — etapas N…` (lo informa el coordinador; si la línea falta, el revisor asume que no cambió y lo anota como `[menor]`). El veredicto sigue cubriendo `<base>..HEAD`.

Reglas de combinación (las implementa `board.py combine`, pero manda esta tabla; las aplica el coordinador a la etapa, considerando los revisores esperados de la ronda):

| Situación | Acción |
|---|---|
| Algún revisor `RECHAZADA` (gana aunque otro revisor dude; sus dudas van como contexto), salvo que sea el tercer rechazo de la etapa | La etapa vuelve al `implementer` con todas sus observaciones bloqueantes |
| 3 rechazos de la etapa | La corrida termina como no aceptada (`reject`, motivo `three_rejections`) |
| Sin rechazos y algún revisor con `REVISIÓN MANUAL` | La corrida termina como no aceptada (`reject`, motivo `manual_review`); no se devuelve nada al `implementer` |
| Sin rechazos y algún revisor con confianza < 0.7, que omitió la etapa, o ningún revisor esperado | La corrida termina como no aceptada (`reject`, motivo `low_confidence`), igual que la fila anterior |
| Todos `APROBADA` con confianza ≥ 0.7 (0.7 exacto aprueba) | Etapa aprobada (`approve`); la corrida termina como aceptada |

Las observaciones `[menor]` no bloquean y no cambian el resultado: el coordinador las incluye en el resumen de la corrida (Fase 2).

## Formato de un agente

Cada agente vive en `agents/<nombre>.md`, con frontmatter YAML y el prompt de sistema en el cuerpo:

```markdown
---
name: explorer
description: Investiga el código y devuelve hallazgos concisos. Usar cuando haya que buscar en varios archivos antes de decidir.
tools: Read, Grep, Glob
model: sonnet
---

Eres un agente de exploración de solo lectura. Tu objetivo es...

## Entrada esperada
...

## Salida
Devuelve un resumen con: hallazgos, archivos relevantes (ruta:línea) y dudas abiertas.
```

### Campos

- **name**: kebab-case, único. Los agentes nuevos se nombran `<rol>-<persona>`: el rol completo en inglés (por ejemplo `reviewer`, no `rev`) y el nombre de pila del personaje en minúsculas (por ejemplo `reviewer-sheldon`); el nombre completo del personaje va en el prompt. Los agentes existentes conservan su nombre.
- **description**: cuándo usarlo. Es lo que el coordinador lee para decidir a quién lanzar, así que debe ser específica.
- **tools**: lista mínima necesaria (principio de menor privilegio). Omitir = hereda todas. Para cargar una skill a demanda el agente necesita `Skill` en `tools`.
- **skills**: skills que se **precargan** completas al iniciar el agente (nombres sin prefijo de plugin). No limita el acceso a otras skills; las condicionales, como las de lenguaje, no van aquí y se cargan a demanda con `Skill`.
- **model**: opcional (`opus`, `sonnet`, `haiku`, `inherit`).

## Convenciones

1. **Un propósito por agente.** Si la descripción necesita un "y además…", probablemente son dos agentes.
2. **Contrato explícito.** Cada agente documenta qué recibe y qué devuelve.
3. **Salida resumida.** Los sub-agentes devuelven conclusiones, no volcados de archivos.
4. **Menor privilegio.** Agentes de análisis no tienen herramientas de escritura.
5. **Sin efectos externos sin confirmación.** Push de ramas de trabajo y PR/MR permitidos sin confirmación; merge hacia ramas protegidas (`main`, `master`, `develop`, `qa`) prohibido, por convención y sin hook que lo imponga; deploy y envíos a servicios externos siguen requiriendo aprobación.
6. **Registrar aquí.** Todo agente nuevo se añade al catálogo con su estado. Documentación al día: ver `R-09`.

## Para agentes de IA trabajando en este repo

- Este repo contiene la **definición** del harness (Markdown, JSON, scripts), no una aplicación.
- Al crear un componente, respeta la estructura de carpetas descrita en [README.md](./README.md).
- Al añadir o modificar un agente, actualiza el catálogo de este archivo.
- Mantén la documentación al día según `R-09`.
- Idioma de la documentación y los prompts: **español**.
- `coordinator/` guarda el coordinador en Python (Fase 2; módulos planos, sin `__init__.py`, y está en el `pythonpath` de `pytest.ini`). `coordinator/process_runner.py`: `run_process` lanza sin shell y en una sesión nueva (`start_new_session`), acepta `cwd` y `stdin`, avisa el PID con `on_start(pid)`, hereda el entorno con `env=None` y, al vencer el timeout, mata **todo el grupo** (`SIGTERM`, gracia y `SIGKILL`) y devuelve `timed_out=True` en un `ProcessOutcome`; un binario inexistente da el código 127. `coordinator/agent_runner.py`: `run_agent` arma el comando con `claude_command.claude_args`, lo ejecuta con un `ProcessRunner` inyectado (el prompt solo por stdin) y lee la salida con `parse_result`; devuelve un `AgentRun` con sesión, tokens, costo y modelo, y `error` (`timeout`, `unreadable_output`, `binary_missing`) sin copiar la salida del proceso. Sus pruebas nunca ejecutan `claude`, Docker ni red: `tests/test_coordinator_process_runner.py` (procesos `python` locales) y `tests/test_coordinator_agent_runner.py` (runner falso). `coordinator/request.py`: `load_request(archivo)` y `parse_request(datos)` validan el pedido JSON (`schemas/request.schema.json`, con `schema_check.check_json`) y derivan `id` (`<ticket>-<slug>` o `<slug>`), `branch` (`<kind>/<id>`, validada con `board.plan_job_id`, que rechaza las ramas protegidas), `path` (`directo` o `completo`; si falta o es `null`, `completo` y `path_declared=False`), `diff_mode` (`direct` o `stage`, el modo de `diff-check` que corresponde) y `limits` (`budget_usd` 5, `agent_timeout_s` 900 y `total_timeout_s` 3 600 por defecto, finitos y mayores que 0, con `agent_timeout_s` ≤ `total_timeout_s`; validados con `sandbox_config.check_positive_number`). `ticket` tiene la forma `LLT-101` y `slug` es kebab-case ASCII de hasta 60 caracteres. Un pedido incompleto lanza `RequestError` con todos los motivos (en español) sin crear `.harness/`, escribir `board.json`, llamar a git ni lanzar procesos. Pruebas: `tests/test_coordinator_request.py` (con `tests/fixtures/request_valid.json`).
- `sandbox/` guarda el código de la Fase 0 (sandbox Docker); su documentación está en [`docs/sandbox.md`](./docs/sandbox.md). `sandbox/toy_project/` es contenido del repo de juguete (`kuroroluzbell/fabrica-juguete`), no parte del harness: sus pruebas corren en la suite de este repo vía `pytest.ini`.
  - `sandbox/sandbox_config.py`: `SandboxConfig` (dataclass congelada con los topes y rutas, validada en `__post_init__`). `sandbox/docker_command.py`: funciones puras que arman los argumentos de `docker` (`run_args`, `exec_args`, `stop_args`, `remove_args`); nunca ejecutan Docker, nunca llevan tokens en `run_args` y `exec_args` solo reenvía por nombre `CLAUDE_CODE_OAUTH_TOKEN` o `GH_TOKEN`. `sandbox/claude_command.py`: arma el comando `claude -p` (el prompt va por stdin, nunca como argumento) y lee su salida JSON (`parse_result` también lee `modelUsage`: `model_usage` por modelo y `model`, el de mayor costo); nunca usa `--bare`. `sandbox/Dockerfile` y `sandbox/.dockerignore`: imagen `fabrica-sandbox` (usuario `factory` uid 1000, sin `sudo`, Claude Code fijo en `2.1.337`, contexto de build solo `sandbox/`); `docker_command` suma `clone_args` (clonado desde `/src` con `safe.directory` solo para `/src`, más `.harness/`) y `build_args`. `.claude-plugin/plugin.json`: manifiesto mínimo del plugin (`name: "harness"`) que `--plugin-dir` necesita. `sandbox/firewall.py` y `sandbox/allowed_domains.txt`: cortafuegos con lista permitida de dominios (`load_domains`, `resolve`, `build_rules`, `apply`; `--dry-run` imprime las reglas sin privilegios); salida `DROP` por defecto en IPv4 e IPv6, y el script se ejecuta como root con `docker exec -u root`. `sandbox/rescue.py`: rescate de `traces.db` (`backup_database` con la API de backup de SQLite, `verify_copy` con `integrity_check` y las tablas de `traces_store`, `rescue_container` que trae la copia con `docker cp` y solo detiene y elimina el contenedor tras un rescate verificado; borra antes la copia vieja del contenedor para poder reintentar y rechaza un `.partial` que sea enlace o no sea archivo regular). El visor dentro del contenedor usa `board/trace_server.py --bind all` (ver `docs/sandbox.md`, "Visor"). `sandbox/experiments.py`, `sandbox/infra_experiments.py` y `sandbox/experiment_checks.py`: script que corre la persona en su terminal (E1 a E12; `experiments.py` tiene la maquinaria y los que llaman a Claude, `infra_experiments.py` E3, E4 y E9 a E12, que importa a `experiments`, por eso el registro se arma con `all_experiments()` y el script corre como el módulo `experiments`; `--toy-repo`, `--only`, `--viewer-port`): `git archive HEAD` del repo de la fábrica (ruta absoluta, no depende del directorio actual), `docker run`, cortafuegos como root (si devuelve distinto de 0 aborta sin lanzar agentes y deja el contenedor), clonado, experimentos, rescate de `traces.db` (borra antes un `.partial` viejo con `rescue.discard_copy`; toda corrida termina con él, y E3, E4 y E11 se evalúan sobre la copia rescatada) y `results.json` en `.harness/sandbox/<id>/` (después del rescate, con su bloque `rescue`). Todo proceso pasa por un `CommandRunner` y toda petición HTTP por un `HttpFetcher`, que las pruebas simulan; solo las llamadas a `claude` reciben `CLAUDE_CODE_OAUTH_TOKEN` (por nombre, `exec_args(..., interactive=True)`, prompt por stdin) y solo los pasos de E9 que hablan con GitHub reciben `GH_TOKEN` (por nombre, `Context.run_github`; sin URL con credenciales ni `gh auth token`); el `.env` falso de E3 se crea solo dentro del contenedor; `experiment_checks` tiene los evaluadores (`passed`, `failed`, `partial`; los de E3 y E4 leen `traces.db` en solo lectura). Ningún agente lo ejecuta contra Docker, Claude o GitHub reales. Pruebas: `tests/test_sandbox_experiments.py`, `tests/test_sandbox_infra_experiments.py` (helpers compartidos en `tests/sandbox_support.py`), `tests/test_sandbox_experiment_checks.py`, `tests/test_sandbox_config.py`, `tests/test_sandbox_docker_command.py`, `tests/test_sandbox_claude_command.py`, `tests/test_sandbox_firewall.py`, `tests/test_sandbox_rescue.py` y `tests/test_sandbox_image.py` (pruebas estructurales del `Dockerfile` y del manifiesto). `sandbox` está en el `pythonpath` de `pytest.ini` (módulos planos, como `board/`).
