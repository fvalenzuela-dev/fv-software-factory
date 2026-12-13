# AGENTS.md

Catálogo y convenciones de los agentes del harness. Este archivo también sirve como guía para cualquier agente de IA que trabaje sobre este repositorio.

> Estado: **en transformación**. Este repo es la fábrica de software sin persona en el ciclo (ver [README](./README.md#roadmap)): la Fase 2 escribe la coordinación en Python y los agentes se irán ajustando.

## Modelo de coordinación

- El **coordinador** es el código Python que conduce la corrida (Fase 2; se dice «coordinador», no «orquestador»). Se lanza con `python3 -I coordinator/run.py --repo <ruta> --request <pedido.json>` y lo conduce [`coordinator/run_flow.py`](./coordinator/run_flow.py): crea la rama, sigue el camino **directo** o el **completo** que declara el pedido ([Camino directo](#camino-directo)) y lanza a cada agente como una sesión propia (`claude -p`; la del `implementer` se reanuda con `--resume` en cada devolución, en [`coordinator/review_cycle.py`](./coordinator/review_cycle.py)). Toda corrida termina en [`coordinator/closing.py`](./coordinator/closing.py), que nunca lanza. Detalle de cada módulo en [`docs/coordinador.md`](./docs/coordinador.md).
- Los **sub-agentes** tienen un propósito único, contexto aislado y devuelven un resultado resumido; las **skills** aportan conocimiento y los **hooks** imponen reglas que ningún agente puede saltarse.

## Catálogo

| Agente | Rol | Herramientas | Modelo | Estado |
|---|---|---|---|---|
| [`explorer`](./agents/explorer.md) | Informe para el planner (solo lectura): `## Respuesta corta`, `## Hallazgos` y opcionales; ~5 000 caracteres | Read, Grep, Glob, Bash (lectura) | sonnet | Borrador v1 |
| [`planner`](./agents/planner.md) | Diseña un plan de **una sola etapa** como JSON (`schemas/plan.schema.json`) en `.harness/planes/` (local, fuera de git; ver [Identificador de trabajo](#identificador-de-trabajo-ticket)); declara los casos de prueba, la documentación que cambia (`R-09`) y criterios de aceptación; usa `blockers` solo por un requisito faltante o una decisión de diseño | Read, Grep, Glob, Bash (lectura y `schema_check`), Write/Edit (solo `.harness/planes/`), Skill | opus | Borrador v1 |
| [`implementer`](./agents/implementer.md) | Implementa una etapa del plan en TDD estricto (🔴 pruebas y 🟢 código, en commits de la rama de trabajo), corrige la etapa devuelta o implementa un encargo directo sin plan ([Camino directo](#camino-directo)), con `coding-standards` y `testing-standards` y la documentación de la etapa (`R-09`); en toda devolución usa el `k` del encargo y deja al menos un commit nuevo | Read, Edit, Write, Grep, Glob, Bash, Skill | sonnet | Borrador v1 |
| [`reviewer`](./agents/reviewer.md) | Revisor general: verifica el plan **y** `coding-standards` (citando `R-XX`), incluida la documentación al día (`R-09`). Con el contrato de veredicto. En el [camino directo](#camino-directo) hace la revisión liviana, sin `test-reviewer` | Read, Grep, Glob, Bash (lectura + linter/type-check; tests solo si no participa el `test-reviewer`), Skill | opus | Borrador v1 |
| [`test-reviewer`](./agents/test-reviewer.md) | Revisor de pruebas: veredicto de la etapa con código; cobertura ≥ 80 % sobre lo cambiado, calidad de las pruebas (`T-XX`) y evidencia TDD (`T-12`). Con el contrato de veredicto. Usa la suite y la evidencia rojo/verde que mide el coordinador (`coordinator/evidence.py`) y, si dicen `no medida` o no vienen, sigue `skills/testing-standards/medicion-manual.md` | Read, Grep, Glob, Bash (lectura + pruebas, cobertura, mutación, carga local), Skill | sonnet | Borrador v1 |

## Skills compartidas

| Skill | Propósito | La usan |
|---|---|---|
| [`coding-standards`](./skills/coding-standards/SKILL.md) | Reglas de código y de documentación (`R-01` a `R-10`) y la tabla "Lenguaje del proyecto", único lugar de la detección | `planner` (define), `implementer` (aplica), `reviewer` (verifica); `test-reviewer`, solo la tabla de detección |
| [`testing-standards`](./skills/testing-standards/SKILL.md) | Reglas de pruebas (`T-01` a `T-12`): cobertura ≥ 80 % sobre el diff, tipos de prueba, calidad, carga, mutación y TDD estricto; referencia `medicion-manual.md` | `planner` (define), `implementer` (aplica), `test-reviewer` (verifica) |
| [`lang-python`](./skills/lang-python/SKILL.md) | Reglas específicas de Python (`PY-01` a `PY-08`): nombres, type hints, docstrings, versión mínima y comandos de pruebas, mutación, linter y tipos | Los cuatro agentes con `Skill`, si `coding-standards` detecta Python |

## Identificador de trabajo (`<TICKET>`)

El ticket es **opcional**. En las plantillas, `<TICKET>` vale:

- **Con ticket:** el código tal como lo dio el usuario (por ejemplo `LLT-101`). Plan: `.harness/planes/<id>-<yyyymmdd>.json`, con `<id>` = `<TICKET>-<descripcion>`. Rama: `feature/<TICKET>-<descripcion>`.
- **Sin ticket:** la descripción corta de la tarea en kebab-case. Plan: `.harness/planes/<id>-<yyyymmdd>.json`, con `<id>` = `<descripcion>`. Rama: `feature/<descripcion>`.

Nunca se inventa un ticket ni se detiene el trabajo por no tenerlo.

## Una etapa por corrida

El plan es de **una sola etapa** y cada corrida es una ronda: la implementa un `implementer` nuevo desde el SHA base que fija el coordinador y la revisan sus revisores en una sola ronda, con un resultado y una confianza cada uno. El `test-reviewer` participa solo si la etapa tiene código. La etapa cubre la tarea completa; el `planner` usa `blockers` solo por un requisito faltante o una decisión de diseño, y la corrida termina como no aceptada.

- Tamaño: la etapa no tiene tope; `board.py diff-check --mode stage` mide el diff real solo como dato (sin umbrales).

El plan vive en [`agents/planner.md`](./agents/planner.md) y [`schemas/plan.schema.json`](./schemas/plan.schema.json).

## Camino directo

Los cambios chicos y claros no necesitan plan: el camino lo declara el pedido (sin clasificador, D4) con `path` (`directo` o `completo`; ausente es `completo`) y, en el directo, `run_flow` lanza a un solo `implementer` sin `explorer` ni `planner`, sin plan y sin `test-reviewer`. El **camino completo** lanza al `explorer`, al `planner` (plan validado por Python) y al ciclo con sus revisores. Los pedidos que no cambian el repo (preguntas, git) no son de ningún camino.

Los criterios del camino directo (un solo objetivo, requisitos claros, sin decisiones de diseño, fuera de zonas sensibles) y sus umbrales (constantes de [`board/board.py`](./board/board.py), que `diff-check` mide) están en [`docs/coordinador.md`](./docs/coordinador.md#camino-directo-detalle). Con código, TDD estricto con ámbito `<id>` sin `-E<N>` (`T-12`); solo documentación o configuración, el `reviewer` revisa igual los criterios del encargo, la coherencia y `R-09` (nunca se aprueba sola).

## Desarrollo guiado por pruebas (TDD)

Todo código se desarrolla con la regla `T-12` de [`testing-standards`](./skills/testing-standards/SKILL.md): la prueba se escribe primero y debe fallar por la razón correcta.

1. El coordinador asegura la rama de trabajo y fija el SHA base de la etapa.
2. El `implementer` implementa la etapa: hace un commit 🔴 rojo con solo pruebas y un commit 🟢 verde con el código (🔵 refactor opcional).
3. Los revisores reciben el SHA base de la etapa y su número, y verifican el rango `<base>..HEAD`; el `test-reviewer` (solo con código) comprueba la evidencia TDD y corre la suite una vez en `HEAD` (`T-12`).
4. Cuando la etapa se aprueba **no hay commit de aprobación** (el plan es local) y la corrida termina: el resultado es la rama y el PR.

Convención de commits: `test(<TICKET>-E<N>): 🔴 …`, `feat(<TICKET>-E<N>): 🟢 …` (o `fix`), `refactor(<TICKET>-E<N>): 🔵 …`; las correcciones tras un rechazo empiezan por `revisión <k>:` (`<k>` es la ronda de corrección que lleva el coordinador, D90, y no el `i<k>` de los veredictos). Casos especiales en `T-12`. En el [camino directo](#camino-directo) (sin plan) el ámbito es `<id>` sin `-E<N>`: `test(<id>): 🔴 …`, `feat(<id>): 🟢 …`, `refactor(<id>): 🔵 …`.

## Documentación viva

Todo cambio documentable actualiza `README.md` y `AGENTS.md` en la misma etapa, según la regla `R-09` de [`coding-standards`](./skills/coding-standards/SKILL.md). `AGENTS.md` es la fuente única de instrucciones para agentes de IA; `CLAUDE.md` y `GEMINI.md`, si existen, solo lo referencian.

## Estado de trabajos (`board.json`)

El estado de los trabajos vive en `.harness/` (local, fuera de git) y solo lo escribe el coordinador, con [`board/board.py`](./board/board.py), nunca a mano. Qué dato vive dónde: estado y ronda en `.harness/board.json`, veredictos en `.harness/trabajos/<id>/veredictos/`, historia en `.harness/traces.db`, resumen en `docs/tareas/<id>.md` y plan en `.harness/planes/<id>-<yyyymmdd>.json`. Detalle: [`docs/estado-de-trabajos.md`](./docs/estado-de-trabajos.md) (subcomandos, esquema, planes, veredictos, cola), [`docs/trazas.md`](./docs/trazas.md) (`traces.db`) y [`docs/tablero.md`](./docs/tablero.md) (tablero y `/fabrica:lanzar`).

## Reglas de seguridad (obligatorias, aplicadas por hooks)

Las hace cumplir el harness con hooks `PreToolUse` antes de cada herramienta: si un agente lo intenta, la llamada se bloquea y recibe una explicación.

| Código | Regla | Hook |
|---|---|---|
| **S-01** | Ningún agente puede leer, buscar, editar ni ejecutar comandos sobre archivos que puedan contener secretos: `.env*` (salvo `.env.example`, `.sample`, `.template`, `.dist`), `web.config`, `app.config`, `appsettings*.json`, `local.settings.json`, `application*.properties/yml`, `secrets.*`, `credentials*`, `.npmrc`, `.pypirc`, `.netrc`, `.pgpass`, `.git-credentials`, llaves y certificados (`*.pem`, `*.key`, `*.pfx`, `id_rsa`…), `*.tfvars`, `*.tfstate`, y carpetas como `.ssh/`, `.aws/`, `.kube/`, `secrets/` | [`protect_secrets.py`](./hooks/scripts/protect_secrets.py) |
| **S-02** | Prohibido volcar las variables de entorno (`printenv`, `env` sin argumentos, `export -p`) y leer por nombre las variables sensibles (`CLAUDE_CODE_OAUTH_TOKEN`, `FABRICA_CLAUDE_TOKEN`, `FABRICA_GH_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN`, `ANTHROPIC_API_KEY`): expansiones `$NOMBRE` y `${NOMBRE…}`, `printenv NOMBRE`, `os.environ`, `getenv` o `process.env` con el nombre, `/proc/<pid>/environ` y `docker inspect` (entero). Se permite pasar la variable solo por nombre (`docker run -e NOMBRE`, `docker exec -e NOMBRE`) | [`protect_secrets.py`](./hooks/scripts/protect_secrets.py) |
| **S-03** | Prohibido acceder a bases de datos con credenciales o remotas: clientes (`psql`, `mysql`, `mongosh`, `sqlcmd`, `redis-cli`, `bq`…), cadenas de conexión (`postgresql://`, `jdbc:`…, `Server=…;Password=`), CLIs de nube (`aws rds`, `gcloud sql`, `az sql`…) y herramientas MCP de bases de datos. **Solo se permite SQLite local.** Excepción: las bases **temporales** que levantan las pruebas de integración con **Testcontainers** (locales, desechables y con credenciales de prueba), siempre a través de la suite de pruebas y nunca con un cliente directo | [`block_remote_databases.py`](./hooks/scripts/block_remote_databases.py) |

Para ampliar la lista, agrega el patrón en el script y documéntalo aquí. Los hooks `S-XX` fallan cerrado: ante un error interno o una entrada inválida bloquean la llamada (código 2).

**Trazas (`S-01`):** nada llega a `.harness/traces.db` sin pasar por [`board/traces_redact.py`](./board/traces_redact.py), que recorta y enmascara secretos y nunca guarda el contenido de `Write`/`Edit`/`Read`; detalle en [`docs/trazas.md`](./docs/trazas.md#trazas-y-secretos-s-01).

**Límites conocidos** (barrera fuerte, no perfecta):
- Una búsqueda amplia con `Grep` sobre una carpeta podría incluir un `.env` si no está en `.gitignore`. Complemento: reglas `deny` en `.claude/settings.json` (por ejemplo `Read(**/.env*)`).
- Un script del proyecto que se conecte por su cuenta a una base no se puede detectar desde el comando.

## Variables de entorno

| Variable | Uso | Por defecto |
|---|---|---|
| `HARNESS_TRACES` | Con el valor `off`, el hook `capture_trace.py` no escribe nada en `.harness/traces.db` | sin definir (captura activa si el proyecto tiene `.harness/`) |

## Hooks informativos

Ayudan a la persona usuaria pero **no son reglas de seguridad** (sin código `S-XX`): nunca bloquean la sesión y ante cualquier falla terminan con código 0.

| Hook | Evento | Qué hace |
|---|---|---|
| [`check_plugin_update.py`](./hooks/scripts/check_plugin_update.py) | `SessionStart` (matcher `startup`) | Una vez al día como máximo consulta la versión publicada del plugin (a través del clon de `fabrica-marketplace`) y, si es mayor que la instalada, avisa con `/plugin update fabrica@fabrica-marketplace`. Nunca actualiza por sí solo |
| [`capture_trace.py`](./hooks/scripts/capture_trace.py) | `SessionStart` a `SessionEnd` (sesión, prompt, herramientas, subagentes) | Un solo script: con `.harness/` presente y `HARNESS_TRACES` distinto de `off`, guarda sesiones, agentes, herramientas y eventos en `traces.db`, siempre por `traces_redact`. Nunca imprime y siempre sale con 0. Detalle en [`docs/trazas.md`](./docs/trazas.md#hook-capture_tracepy) |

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

Orden de los revisores: en serie, `reviewer` y luego `test-reviewer` (D11); todos revisan aunque uno rechace (D88).

Tope de devoluciones (D87): la tercera devolución al `implementer`, por rechazo o por compuerta, termina la corrida como no aceptada (`three_rejections`). Lectura: `Resultado` y `Confianza` exactos; un `APROBADA` con `[bloqueante]` cuenta como `RECHAZADA`. Detalle en [`docs/coordinador.md`](./docs/coordinador.md#tope-de-devoluciones-y-lectura-del-veredicto).

Regla de omisión: un revisor que no responde o no entrega el bloque de veredicto cuenta como confianza < 0.7 en la etapa.


Al lanzar a los revisores, el coordinador les entrega el **SHA base de la etapa** (el `HEAD` previo), el número de la etapa y las pruebas existentes modificadas o borradas: revisan `git diff <base>..HEAD`, no el árbol de trabajo. Tras un rechazo, cada revisor recibe además sus observaciones anteriores, las observaciones combinadas de todos y el **último SHA revisado**: revisa el diff incremental `<ultimo>..HEAD` y verifica sus observaciones, y solo amplía si se tocan archivos no observados o el encargo informa `Plan cambió: sí — etapas N…` (si la línea falta, se asume que no cambió y se anota como `[menor]`). El veredicto sigue cubriendo `<base>..HEAD`.

Reglas de combinación (las implementa `board.py combine`, pero manda esta tabla; las aplica el coordinador a la etapa, considerando los revisores esperados de la ronda):

| Situación | Acción |
|---|---|
| Algún revisor `RECHAZADA` (gana aunque otro revisor dude; sus dudas van como contexto), salvo que sea el tercer rechazo de la etapa | La etapa vuelve al `implementer` con todas sus observaciones bloqueantes |
| 3 rechazos de la etapa (`combine`), o 3 devoluciones del ciclo (revisión o compuertas, D87) | La corrida termina como no aceptada (`reject`, motivo `three_rejections`) |
| Sin rechazos y algún revisor con `REVISIÓN MANUAL` | La corrida termina como no aceptada (`reject`, motivo `manual_review`); no se devuelve nada al `implementer` |
| Sin rechazos y algún revisor con confianza < 0.7, que omitió la etapa, o ningún revisor esperado | La corrida termina como no aceptada (`reject`, motivo `low_confidence`), igual que la fila anterior |
| Todos `APROBADA` con confianza ≥ 0.7 (0.7 exacto aprueba) | Etapa aprobada (`approve`); la corrida termina como aceptada |

Las observaciones `[menor]` no bloquean y no cambian el resultado: van en el resumen de la corrida, `docs/tareas/<id>.md` (las escribe `coordinator/summary.py`; el commit del resumen y la publicación los hace `closing.close_run`, con las piezas de `coordinator/closing.py` y `git_client.push_branch`).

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
5. **Sin efectos externos sin confirmación.** Push de ramas de trabajo y PR/MR permitidos sin confirmación; merge hacia ramas protegidas (`main`, `master`, `develop`, `qa`) prohibido, por convención y sin hook para los agentes (en el coordinador lo impiden `git_client.push_args` y `command_guard.check_arguments`; ver [`docs/coordinador.md`](./docs/coordinador.md)); deploy y envíos a servicios externos siguen requiriendo aprobación.
6. **Registrar aquí.** Todo agente nuevo se añade al catálogo con su estado. Documentación al día: ver `R-09`.

## Para agentes de IA trabajando en este repo

- Este repo contiene la **definición** del harness (Markdown, JSON, scripts), no una aplicación; respeta la estructura de carpetas del [README.md](./README.md).
- Al añadir o modificar un agente, actualiza el catálogo de este archivo y mantén la documentación al día según `R-09`.
- Idioma de la documentación y los prompts: **español**.
- El detalle técnico de cada módulo no vive aquí sino en `docs/` (regla `R-09`): al cambiar un módulo, se actualiza el documento que lo describe.

### Dónde está el detalle

| Tema | Documento |
|---|---|
| Módulos de `coordinator/` | [`docs/coordinador.md`](./docs/coordinador.md) |
| `board.json`, `board.py`, planes, veredictos, cola de trabajo | [`docs/estado-de-trabajos.md`](./docs/estado-de-trabajos.md) |
| `traces.db`, consultas, enmascarado de secretos y `capture_trace.py` | [`docs/trazas.md`](./docs/trazas.md) |
| `/fabrica:lanzar`, `/fabrica:tablero` y `trace_server.py` | [`docs/tablero.md`](./docs/tablero.md) |
| `sandbox/`, `/fabrica:probar --terminar --aislado` | [`docs/sandbox.md`](./docs/sandbox.md) |
