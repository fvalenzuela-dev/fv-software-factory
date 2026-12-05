---
name: self-evaluation
description: Reglas de medición y plantilla del reporte de autoevaluación de un plan (carpeta global de telemetría, fuera del repo) con tiempos, tokens por agente, rechazos y fricciones de cada etapa. Cargar al aprobar una etapa o al detenerse por 3 rechazos de una etapa, cuando el orquestador ejecuta un plan por etapas. También registra el camino directo (cambios chicos sin plan), solo en `eventos.jsonl`. La usa el orquestador.
---

# Autoevaluación del plan

Cada plan ejecutado deja un reporte con lo que tardó y lo que costó cada etapa (cada una es su propia ronda de implementación y revisión), para optimizar el harness con datos y no con impresiones. Lo crea y edita **solo el orquestador**; los sub-agentes no lo tocan. El reporte vive fuera del repo, en una carpeta global separada por proyecto, para analizar los datos de todos los proyectos juntos.

## 1. Ubicación

- **Carpeta raíz `<dir>`:** la variable de entorno `HARNESS_TELEMETRY_DIR`; si no está definida o está vacía, `~/.harness/telemetria`. El orquestador la resuelve con `echo "${HARNESS_TELEMETRY_DIR:-$HOME/.harness/telemetria}"` (nunca `printenv` ni `env`, prohibidos por `S-02`).
- **Proyecto `<proyecto>`:** el `basename` de `git rev-parse --show-toplevel`.
- **Reporte legible:** `<dir>/<proyecto>/<yyyymmdd>_<id>.md`. `<yyyymmdd>` es la fecha en que se crea el reporte (al medir el `planner`) y se mantiene durante todo el plan; `<id>` es el identificador del plan: la rama sin `feature/` ni `fix/`, es decir, el nombre del archivo del plan en `.harness/planes/` sin la fecha ni la extensión (con ticket `LLT-101-descripcion`, sin ticket la descripción; ver "Identificador de trabajo" en `AGENTS.md`). La fecha va una sola vez, en el nombre del reporte; el campo `plan` de `eventos.jsonl` vale `<id>`, igual que en el camino directo. Si ya existe un archivo con ese nombre de otro plan o ejecución, se agrega el sufijo `_2`, `_3`… El orquestador anota la ruta elegida en la bitácora del plan para reusarla en cada etapa, relativa a `<dir>` (por ejemplo `<dir>/harness/20261119_auto-evaluacion.md`), nunca expandida con el nombre de usuario local.
- **Datos para análisis:** `<dir>/<proyecto>/eventos.jsonl` (ver la sección 5).
- El reporte **no se commitea** ni vive en el repo. La primera escritura fuera del proyecto puede pedir permiso al usuario.
- **Qué vive dónde:** el estado actual de los trabajos y los veredictos viven en `.harness/` del proyecto (`board.json` y `veredictos/`, ver `AGENTS.md`); aquí, en el reporte y en `eventos.jsonl`, viven tiempos, tokens, rechazos históricos y fricciones. `board.json` no lleva tiempos ni tokens y la telemetría no cambia.

## 2. Qué se mide

**Quién mide: los hooks.** En un proyecto con `.harness/`, el hook de captura guarda en `.harness/traces.db` el inicio y el fin de cada delegación, sus tokens y las esperas de una persona; el orquestador no cronometra ni copia tokens. Lo que hace es **exportar**: `python3 -I "${CLAUDE_PLUGIN_ROOT}/board/telemetry_export.py" --root "$(git rev-parse --show-toplevel)" --id <id> (--planner | --stage <N> | --direct) [--result <R>]` escribe las líneas de `eventos.jsonl` (con `fuente: "hooks"`) e imprime la tabla de la etapa en el formato de la plantilla (sección 5). Reejecutarlo es seguro: reemplaza sus propias líneas. Detalle de los argumentos en `AGENTS.md`.

- `architect-howard` y `planner`: `--planner` (etapa 0), al presentar el plan. Va en la cabecera del reporte.
- Por etapa: `--stage <N>` al aprobar la etapa (o al detenerse por 3 rechazos). Da el `implementer` y cada revisor por iteración, la fase de revisión (pared), el resultado y los rechazos, y el total de la etapa sin espera de usuario.
- Camino directo: `--direct [--result APROBADA|RECHAZADA|ESCALADO]` al cerrarlo.
- La herramienta `tool_uses` de una vuelta del `implementer` sale en la columna `Herramientas` de la tabla impresa.

El orquestador pega la tabla que imprime el exportador en el reporte `.md` y escribe a mano **solo lo cualitativo**: rechazos con su causa y regla, fricciones, la línea `## Tiempos` del `test-reviewer` y la retrospectiva.

Reglas de medición:

- **Sin datos inventados:** lo que el exportador no pudo medir sale `null` (`no medido` en la tabla) y nunca se estima.
- **Espera de usuario:** la calcula el exportador desde las pausas y reanudaciones de `board.py` y **no cuenta** como tiempo del harness; si no hay trazas, se mide con `date +%s` (`ahora - since`, plan B).
- **Control de cordura de `segundos`:** el exportador deja en `null` un `segundos` fuera de (0, 86 400) s. Si el orquestador mide a mano (plan B), aplica el mismo control: inicio y fin numéricos y `fin - inicio` entre 0 y 86 400; si no, `no medido` en el reporte y `null` en `eventos.jsonl`, con la fricción "tiempo no medido".
- **Ya no hay lista de pendientes de tokens tardíos ni cronómetro manual:** `SubagentStop` se dispara antes de que el orquestador reciba el resultado, así que al aprobar la etapa los tokens ya están en la base. Reejecutar el exportador cubre cualquier dato que llegue tarde.
- **Plan B (sin trazas, exportador fallido o valores `null`):** el orquestador mide a mano solo `segundos` y `tokens`, y solo en las líneas que deben llevarlos: la delegación de su **última** vuelta, `etapa_total` y `directo_total` (y `segundos` de `revision_pared`, que no lleva tokens). Los `null` que son "no aplica" **no se completan**: vueltas que no son la última, `resultado` y `confianza`. Mide con `date +%s` (guardado primero en una variable y comprobado; la hora de inicio de la etapa o del camino directo se anota en el registro temporal como respaldo de este plan B) y copia tal cual los `subagent_tokens` / `duration_ms` que informa la herramienta. Anota la fricción "sin trazas". Ver la sección 5 para cómo se escribe la línea.
- **Plan B del arquitecto sin `.harness/`:** si no se puede pedir `plan-path` antes de delegar (por ejemplo, un repo sin commits ni `.harness/`), no hay trazas del arquitecto. Es el caso del arquitecto sin `.harness/`: mide su delegación a mano con `date +%s` (guardado primero en una variable y comprobado) y escribe su línea (`agente: "architect-howard"`, etapa `0`) con `fuente: "manual"`; los tokens que la herramienta no informe van `null`, nunca estimados. Con trazas, su tiempo y sus tokens salen del exportador con `--planner`, igual que los del `planner`.
- **Tokens `null` al cerrar una etapa:** los tokens ya están en la base cuando termina cada sub-agente; si aun así alguno sale `null`, no frenes la etapa: reejecuta el exportador más adelante (al cerrar el plan, antes del push y del PR, ver la sección 6).
- **Referencia de cobertura de la bitácora:** la cobertura global que se anota en la bitácora lleva siempre su comando (por ejemplo, líneas con `--cov=board --cov=hooks/scripts`), porque cifras medidas con otro alcance no son comparables.

## 3. Qué se anota por etapa

- Tabla de tiempos por agente e iteración, y el total de la etapa (la imprime el exportador).
- El resultado final de la etapa y su nº de rechazos.
- Cada rechazo, con su causa en una línea y la regla citada (`R-XX`, `T-XX`), o `sin regla` si el revisor no citó ninguna.
- Fricciones: plan B de la reanudación y la advertencia sobre los tokens de una vuelta reanudada (sección 5) (el `implementer` ya no existía o `SendMessage` falló), etapa que superó el umbral de `diff-check --mode stage` al medir el diff antes de revisar (dato para ajustar al `planner`), hook que bloqueó y su código `S-XX`, comando fallido, revisor fuera de formato o con confianza < 0.7, pausas al usuario, "tiempo no medido" (un `segundos` que no pasó el control de cordura) "sin trazas" (el exportador falló o devolvió `null` y se usó el plan B) y "tokens no recuperados" (un `tokens` que siguió en `null` tras reejecutar el exportador).
- La línea `## Tiempos` del `test-reviewer`, si participó. La bitácora del plan conserva solo la cobertura global (referencia de la etapa siguiente) y remite a este reporte.

## 4. Cuándo se escribe

- **Durante la etapa:** los hooks guardan los datos en `.harness/traces.db` (ignorada por git, sin commits); el orquestador solo lleva en un registro temporal fuera del repo las fricciones y el identificador del `implementer`, para que el árbol siga limpio (`git status` vacío, sin excepciones).
- **Al aprobar cada etapa:** en cuanto queda aprobada (no hay commit de aprobación: el plan es local). En ese momento, se corre `telemetry_export.py --stage <N>` (agrega las líneas de `eventos.jsonl`), se pega su tabla como sección de la etapa en el reporte global y se escribe lo cualitativo.
- **Si una etapa se detiene por 3 rechazos:** se escribe igual al pedir intervención, con lo medido de la etapa, en el reporte global. No hay commit; las etapas ya aprobadas conservan su marca.
- Si la sesión se cortó, las trazas siguen en la base y el exportador las lee; sin trazas, la sección se escribe con `no medido`.

## 5. Plantilla y esquema de `eventos.jsonl`

```markdown
# Reporte — <id>

- **Plan:** `.harness/planes/<id>-<yyyymmdd>.md`
- **Rama:** `<rama de trabajo>`
- **Arquitecto:** <N> s · <N> tokens por delegación (o `no medido`; o `no aplica` si no es una solución nueva)
- **Planner:** <N> s · <N> tokens (o `no medido`)

## Etapa <N>

| Iteración | Agente | Tiempo | Tokens | Herramientas | Resultado |
|---|---|---|---|---|---|
| 1 | implementer | <N> s | <N> | <N> | — |
| 1 | reviewer | <N> s | <N> | — | APROBADA / RECHAZADA (<confianza>) |
| 1 | test-reviewer | <N> s | <N> | — | APROBADA / RECHAZADA (<confianza>) (o fila omitida si no participó) |
| 1 | Revisión (pared) | <N> s | — | — | — |
| 2 | implementer (reanudado) | <N> s | <N> (contexto, no consumo) | <N> | — |

- **Total de la etapa:** <N> s · <N> tokens de sub-agentes (sin espera de usuario).
- **Resultado:** <APROBADA | RECHAZADA | REVISIÓN MANUAL | sin veredicto>
- **Espera de usuario:** <N> s (o "ninguna").
- **Rechazos:** <N> en total. <causa en una línea> (`R-XX` / `T-XX`).
- **Fricciones:** <hook `S-XX`, comando fallido, revisor fuera de formato, pausa, plan B de una reanudación del `implementer` y, si hubo vueltas reanudadas, la advertencia de que sus tokens miden contexto y no se usan para calcular el ahorro> o "ninguna".
- **Tiempos del test-reviewer:** <línea `## Tiempos` copiada> o "no participó".

## Retrospectiva

(Se completa al cerrar el plan; ver la sección 6.)
```

`eventos.jsonl` recibe, en el mismo momento en que se escribe el reporte, una línea JSON por medición (append). Campos: `fecha` (ISO 8601 UTC), `proyecto`, `plan`, `reporte` (nombre de archivo del reporte sin extensión), `etapa` (número de la etapa; `0` para el `architect-howard` y el `planner`; `null` en el camino directo), `iteracion` (`1` para el `planner`; para el `architect-howard`, el número de su delegación: 1, 2…), `agente` (`architect-howard` | `planner` | `implementer` | `reviewer` | `test-reviewer` | `revision_pared` | `etapa_total` | `directo_total`), `camino` (`"directo"` | `"completo"`; ver la sección 7), `segundos`, `tokens`, `resultado` (`APROBADA` | `RECHAZADA` | `REVISIÓN MANUAL`; en `directo_total` también `ESCALADO`) y `confianza`. Lo no medido va como `null`, nunca estimado. Lo que no aplica también va como `null`: `resultado` y `confianza` solo los llevan los revisores, y `etapa_total` lleva el `resultado` final de la etapa. `etapa` y `camino` van en **todas** las líneas; solo las líneas históricas llevan `tanda` y `etapas` (ver abajo). Las líneas que escribe el exportador agregan `fuente` y los campos de tokens de D3 (abajo). Reglas por tipo de línea:

- **`fuente`:** `"hooks"` si la línea la escribió el exportador desde las trazas; `"hooks+manual"` si el orquestador completó a mano algún campo que el exportador dejó en `null`; `"manual"` si no hubo trazas ni exportador y la línea es completa y manual. Las líneas viejas sin `fuente` se leen como `"manual"`.
- **Tokens (D3):** `tokens` sigue siendo el **tamaño del contexto** (`context_tokens`, comparable con la serie histórica; no es consumo). El consumo va en `tokens_entrada`, `tokens_salida`, `tokens_cache_lectura` y `tokens_cache_escritura` (`null` si no se midió, nunca estimado).
- **Vueltas reanudadas:** como los transcripts no permiten separar las vueltas, el exportador asigna los tokens **solo a la última vuelta** del agente; las anteriores quedan con `null`. Por eso, en etapas con reanudación, `etapa_total.tokens` **deja de ser comparable con la serie manual** anterior (que sumaba el contexto de cada vuelta): no se mezclan en un mismo análisis.
- **Convivencia con el plan B (una sola línea por plan, camino, etapa, agente e iteración):** el orquestador **completa la misma línea** del exportador: rellena solo los campos en `null` que midió a mano y cambia `fuente` a `"hooks+manual"`; nunca agrega una segunda línea, así las sumas no se duplican. Si el exportador falló y no escribió la línea, escribe la línea completa con `fuente: "manual"`, sin estimar. Al reejecutar el exportador, reemplaza las líneas `hooks`, `hooks+manual` y `manual` de la misma clave (plan, camino, etapa, agente e iteración) y **conserva los valores manuales** de las dos últimas en los campos que el nuevo cálculo deja en `null`, con `fuente: "hooks+manual"` (si el nuevo cálculo ya trae el campo, gana el nuevo y `fuente` vuelve a `"hooks"`; una línea `hooks` previa no aporta valores). Una línea `hooks+manual` o `manual` sin contraparte en el nuevo cálculo se conserva tal cual. Las líneas viejas sin `fuente` y las de otros planes no se tocan.

- **Delegación** (`implementer`, `reviewer`, `test-reviewer`) y `etapa_total`: llevan `segundos` y `tokens` (el costo de la etapa va en `etapa_total`). Los revisores llevan además su `resultado` y su `confianza`.
- **Pared de la revisión:** una línea por ronda; `revision_pared` lleva solo `segundos` (de la primera revisión al último fin de revisor) y sus `tokens` van en `null`, porque el contexto de los revisores ya está en sus propias líneas.
- **`etapa_total`:** una línea por etapa con su `resultado` final, `segundos` y `tokens` (el total sin espera de usuario).
- **`reanudado` (solo en las líneas del `implementer`):** `true` si esa vuelta fue una reanudación del mismo agente con `SendMessage` tras un rechazo (ver `harness:full-path`, sección "Rechazo y reanudación"), `false` si fue una delegación nueva (el exportador lo calcula desde los eventos de inicio del agente; incluido el plan B, cuando el agente ya no existía y se creó uno nuevo). Las líneas sin el campo se leen como `false`; el resto del esquema no cambia. Cada vuelta reanudada es una iteración con su propia línea.
  - **Cómo se anotan sus tokens:** con trazas, los del exportador (solo la última vuelta lleva tokens, ver arriba); en el plan B, tal cual los informa la herramienta, sin estimar ni restar. Medición única que hizo el orquestador en una sesión real (no una prueba manual de una persona; no generalizar): la primera vuelta de un `implementer` informó `subagent_tokens` 54003 con `tool_uses` 4 y 38128 ms; la vuelta reanudada, una respuesta corta sin herramientas, informó 54625 con `tool_uses` 0 y 3847 ms. `tool_uses` y `duration_ms` son **por vuelta**; `subagent_tokens` no es el consumo de la vuelta ni un acumulado: parece el **tamaño del contexto del agente al terminar la vuelta**.
  - **Una sola regla para los totales:** en `etapa_total` y `directo_total` los tokens se suman como siempre, por convención, pero la cifra mide contexto y no consumo, así que **no sirve para calcular el ahorro de la reanudación** ni se resta entre vueltas; no se sabe si la suma sobrestima o subestima el costo real. El ahorro se compara con `segundos` y con el `tool_uses` de cada vuelta (solo en el reporte `.md`, ver sección 2); en el camino directo, solo con `segundos`.
  - **Pendiente de verificación por una persona:** la reanudación observada por una persona, qué ocurre al reanudar desde **otra sesión** (por eso existe el plan B) y si un agente reanudado relee el plan por su cuenta.
- **Líneas viejas:** las líneas sin `camino` se leen como `"completo"`; las líneas sin `reanudado`, como `false`; las sin `fuente`, como `"manual"`.
- **Líneas históricas con `tanda`:** una línea con `tanda` es de un plan anterior y no se reescribe: su costo está en `tanda_total` y una tanda de una etapa equivale a `etapa_total`; las líneas sin `tanda` se leen por `etapa`. Si una etapa tiene líneas con y sin `tanda` (exportada antes con `--batch` y después con `--stage`), se usan las nuevas. Quien sume `tanda_total` en un análisis propio usa `etapa_total` para los planes nuevos.

Ejemplo de una delegación de revisor y del total de una etapa:

```json
{"fecha":"2026-12-05T14:03:22Z","proyecto":"harness","plan":"ejemplo-por-etapas","reporte":"20261205_ejemplo-por-etapas","etapa":2,"camino":"completo","iteracion":1,"agente":"reviewer","segundos":212,"tokens":48210,"resultado":"APROBADA","confianza":0.9,"fuente":"hooks","tokens_entrada":120,"tokens_salida":3400,"tokens_cache_lectura":41000,"tokens_cache_escritura":3690}
{"fecha":"2026-12-05T14:03:22Z","proyecto":"harness","plan":"ejemplo-por-etapas","reporte":"20261205_ejemplo-por-etapas","etapa":2,"camino":"completo","iteracion":1,"agente":"etapa_total","segundos":600,"tokens":180000,"resultado":"APROBADA","confianza":null,"fuente":"hooks","tokens_entrada":400,"tokens_salida":9000,"tokens_cache_lectura":150000,"tokens_cache_escritura":20600}
```

Ejemplo de la delegación del `planner` (etapa `0`):

```json
{"fecha":"2026-12-05T09:30:00Z","proyecto":"harness","plan":"ejemplo-por-etapas","reporte":"20261205_ejemplo-por-etapas","etapa":0,"camino":"completo","iteracion":1,"agente":"planner","segundos":300,"tokens":70000,"resultado":null,"confianza":null,"fuente":"hooks","tokens_entrada":200,"tokens_salida":8000,"tokens_cache_lectura":55000,"tokens_cache_escritura":6800}
```

## 6. Retrospectiva al cerrar el plan

Al terminar todas las etapas, antes del push y del PR, el orquestador reejecuta el exportador de las etapas con datos `null` (si ya llegaron) y luego completa la sección `## Retrospectiva` del reporte global (sin commit: está fuera del repo). Contenido:

1. **Resumen numérico:** tiempo total del harness, espera de usuario, tiempo y tokens por tipo de agente (con su porcentaje) y nº de iteraciones por etapa.
2. **Cuello de botella:** dónde se fue la mayor parte del tiempo y de los tokens, con cifras del propio reporte.
3. **Causas raíz de los rechazos:** agrupadas por regla o por tipo (plan ambiguo, regla mal entendida, error de implementación).
4. **Propuestas de mejora:** como máximo cinco, priorizadas por impacto. Cada una dice qué archivo o regla del harness cambiar (`agents/…`, `skills/…`, `R-XX` / `T-XX`), qué cambio y qué dato del reporte la justifica.
5. **Solo propuesta:** el orquestador **no aplica** las propuestas por su cuenta; las muestra al usuario en el resumen final, una línea cada una, y las incluye en la descripción del PR junto con la ruta del reporte.

## 7. Camino directo

Los cambios chicos que el orquestador resuelve por el camino directo (un solo `implementer`, sin plan; ver `AGENTS.md → Camino directo`) se registran **solo en `eventos.jsonl`**: no hay reporte `.md` ni retrospectiva, porque un reporte por cada cambio chico costaría más que el cambio. Sin estos datos no se podría saber cuánto ahorra el camino directo ni ajustar sus umbrales.

- **Qué se mide:** una línea por delegación (`implementer` y `reviewer`, por iteración; sin `reviewer` en cambios solo de documentación o configuración) y una línea `directo_total` al terminar, con `segundos` y `tokens` como en el resto de la skill (las escribe el exportador).
- **Cuándo se escribe:** al terminar el trabajo directo, sea cual sea el final: aprobado, escalado al flujo completo o detenido por 3 rechazos. Sin commit (está fuera del repo).
- **Valores:** `camino` = `"directo"`, `plan` = `<id>` (el ticket o la descripción corta en kebab-case), y `reporte` y `etapa` en `null`. `directo_total` lleva el `resultado` `APROBADA`, `RECHAZADA` (3 rechazos) o `ESCALADO`.
- **`camino` en toda línea nueva**, también las del flujo completo (`"completo"`); así las sumas por agente siguen siendo comparables y se filtran por camino.
- **`directo_total`:** `segundos` va desde el `job_start` del trabajo (en el plan B, desde la hora de inicio que el orquestador anotó con `date +%s` en el registro temporal, junto al SHA base) hasta el último commit del encargo cuando no hay revisor, o hasta el veredicto final cuando lo hay, menos la espera de usuario; `iteracion` es la de la última ronda (1 si no hubo rechazos).
- **Cómo se escribe:** al cerrarlo se corre `telemetry_export.py --id <id> --direct --result <APROBADA|RECHAZADA|ESCALADO>`, que escribe las líneas con `fuente: "hooks"` y `directo_total`. Lo que salga `null` se completa a mano solo si se midió y solo en `segundos` y `tokens` de las líneas que deben llevarlos (`directo_total` y la delegación de su última vuelta; plan B, `fuente: "hooks+manual"`) o queda `null`; sin exportador, la línea completa va con `fuente: "manual"`. Aquí no hay reporte `.md` ni campo de fricción: "tiempo no medido" y "sin trazas" se mencionan en el aviso final al usuario. El control de cordura de `segundos` (sección 2) aplica a `directo_total`.
- **Si se escala:** las líneas ya escritas quedan con `camino: "directo"` y el plan empieza su propio reporte como siempre. El tiempo y los tokens ya registrados como directos **no se vuelven a contar** en el total de la etapa 1: esta mide desde que empieza su propio trabajo.

Ejemplo de la delegación del `implementer` y del cierre de un cambio directo aprobado:

```json
{"fecha":"2026-11-20T16:40:00Z","proyecto":"harness","plan":"camino-directo-ejemplo","reporte":null,"etapa":null,"camino":"directo","iteracion":1,"agente":"implementer","segundos":95,"tokens":21400,"resultado":null,"confianza":null,"reanudado":false,"fuente":"hooks","tokens_entrada":80,"tokens_salida":1500,"tokens_cache_lectura":18000,"tokens_cache_escritura":1820}
{"fecha":"2026-11-20T16:40:00Z","proyecto":"harness","plan":"camino-directo-ejemplo","reporte":null,"etapa":null,"camino":"directo","iteracion":1,"agente":"directo_total","segundos":240,"tokens":52000,"resultado":"APROBADA","confianza":null,"fuente":"hooks","tokens_entrada":200,"tokens_salida":4000,"tokens_cache_lectura":44000,"tokens_cache_escritura":3800}
```
