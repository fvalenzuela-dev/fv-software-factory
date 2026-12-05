# Harness

Harness para Claude Code: un conjunto de **agentes, sub-agentes, skills y hooks** que se montan sobre Claude para darle flujos de trabajo propios, reproducibles y compartibles con el equipo.

> Estado: **en diseño**. Este documento se irá actualizando a medida que definamos las piezas.

## Objetivo

- Encapsular conocimiento y procesos del equipo en componentes reutilizables.
- Orquestar tareas complejas mediante un agente principal que delega en sub-agentes especializados.
- Automatizar controles (validaciones, formato, seguridad, trazabilidad) con hooks que ejecuta el harness, no el modelo.
- Distribuirlo como plugin de Claude Code para instalarlo en cualquier proyecto.

## Componentes

| Componente | Qué es | Dónde vive |
|---|---|---|
| **Agentes** | Roles con prompt de sistema, herramientas y modelo propios. Pueden invocarse como sub-agentes desde el agente principal. | `agents/*.md` |
| **Skills** | Paquetes de instrucciones (+ scripts/recursos opcionales) que Claude carga cuando la tarea lo requiere. | `skills/<nombre>/SKILL.md` |
| **Hooks** | Comandos que el harness ejecuta en eventos del ciclo de vida (`PreToolUse`, `PostToolUse`, `Stop`, `SessionStart`, …). | `hooks/hooks.json` + `hooks/scripts/` |
| **Comandos** | Slash commands (`/algo`) que disparan flujos concretos. | `commands/*.md` |

Ver [AGENTS.md](./AGENTS.md) para el catálogo y las convenciones de agentes.

## Cómo trabaja el harness

El código se desarrolla con **TDD estricto** (`T-12` en `testing-standards`): primero se commitean las pruebas en rojo y luego el código en verde, con un ámbito `<TICKET>-E<N>` por etapa. Los revisores comprueban esa evidencia en el historial de git. Ver [AGENTS.md → TDD](./AGENTS.md#desarrollo-guiado-por-pruebas-tdd).

Cada etapa de un plan es su propia ronda: la implementa un `implementer` nuevo desde su propio SHA base y la revisan sus revisores en una sola ronda, con un resultado y una confianza por revisor. Ver [AGENTS.md → Ejecución por etapas](./AGENTS.md#ejecución-por-etapas).

El flujo por etapas del camino completo vive en una skill que el orquestador carga solo cuando lo necesita ([`full-path`](./skills/full-path/SKILL.md)).

Cada pedido que cambia el repo va por uno de **dos caminos**: el **directo** (un solo `implementer` sin plan y revisión liviana, para cambios chicos y claros, sin decisiones de diseño ni zonas sensibles) o el **completo** (plan, etapas y revisores). El orquestador elige antes de empezar y, si un cambio directo crece, pasa al flujo completo sin perder lo hecho. Los criterios y los umbrales están en "Elegir el camino" de [`agents/orchestrator.md`](./agents/orchestrator.md) y el procedimiento en la skill [`direct-path`](./skills/direct-path/SKILL.md). Ver [AGENTS.md → Camino directo](./AGENTS.md#camino-directo).

Cada proyecto donde corre el harness guarda el estado de sus trabajos en `.harness/` (`board.json` con etapas, rondas de revisión y pausas, y los veredictos completos de cada revisor en `trabajos/<id>/veredictos/`), escrito por el orquestador con `board/board.py` e ignorado por git de forma local, así `git status` no cambia. Ver [AGENTS.md → Estado de trabajos](./AGENTS.md#estado-de-trabajos-boardjson).

Los planes viven en `.harness/planes/<id>-<yyyymmdd>.md`: son locales, no se commitean ni viajan con la rama (para seguir en otra máquina hay que copiar `.harness/`), y las etapas se aprueban sin commit de aprobación.

Los tiempos y los tokens se capturan solos con hooks y el orquestador los exporta al aprobar cada etapa (si faltan datos, los completa a mano, marcando la línea con `fuente`). Cada plan deja un reporte en `~/.harness/telemetria/<proyecto>/<yyyymmdd>_<id>.md` (con `<id>` = la rama sin `feature/` ni `fix/`; fuera del repo, nunca se commitea) con los tiempos, los tokens por agente, los rechazos y las fricciones de cada etapa, y agrega una línea por medición a `eventos.jsonl` de esa carpeta para analizar todos los proyectos juntos. El camino directo (cambios chicos sin plan) solo agrega líneas a `eventos.jsonl`, sin reporte, y cada línea indica su `camino`. Para cambiar la carpeta, define `HARNESS_TELEMETRY_DIR`, por ejemplo en `env` de `~/.claude/settings.json`: `{"env": {"HARNESS_TELEMETRY_DIR": "/ruta/telemetria"}}`. La primera escritura fuera del proyecto puede pedir permiso. Ver [AGENTS.md → Skills compartidas](./AGENTS.md#skills-compartidas).

Cada cambio deja `README.md` y `AGENTS.md` al día en la misma etapa (regla `R-09`). Ver [AGENTS.md → Documentación viva](./AGENTS.md#documentación-viva).

## Estructura propuesta

```
harness/
├── .claude-plugin/
│   ├── plugin.json        # Manifiesto del plugin (nombre, versión, descripción)
│   └── marketplace.json   # Catálogo para instalarlo desde git
├── settings.json          # Define al orchestrator como agente principal
├── agents/                # Definiciones de agentes y sub-agentes
├── skills/                # Una carpeta por skill, con su SKILL.md
├── hooks/
│   ├── hooks.json         # Registro de hooks por evento
│   └── scripts/           # Scripts que ejecutan los hooks
├── commands/              # Slash commands
├── statusline/            # Status line del harness y su instalador
├── board/                 # board.py (estado de trabajos), backlog.py (cola de trabajo) dashboard.html (tablero), traces.js y stats.js (pestañas "Trazas" y "Estadísticas"), trace_server.py (servidor local del tablero) y los `traces_*.py` (base de trazas, consultas y estadísticas)
├── docs/                  # architecture/ (arquitectura de soluciones nuevas)
├── AGENTS.md
└── README.md
```

## Seguridad

El harness bloquea, mediante hooks, el acceso de los agentes a archivos con secretos (`.env`, `web.config`, llaves, credenciales…) y a cualquier base de datos que no sea SQLite local, y les impide leer por nombre los tokens del entorno (`GH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`…) o inspeccionar contenedores con `docker inspect`; pasar una variable a un contenedor con `docker run -e NOMBRE` sigue permitido. Detalle en [AGENTS.md → Reglas de seguridad](./AGENTS.md#reglas-de-seguridad-obligatorias-aplicadas-por-hooks).

Requisito: `python3` (3.9 o superior) disponible en el `PATH`.

## Sandbox (Fase 0)

La Fase 0 valida las piezas básicas de la fábrica dentro de un contenedor Docker local. Las decisiones, los experimentos y su estado están en [`docs/sandbox.md`](./docs/sandbox.md); el proyecto de juguete que se usa para probarlos vive en `sandbox/toy_project/`. La imagen se construye con `docker build -t fabrica-sandbox sandbox/`. Los experimentos (E1 a E12) se corren en su propia terminal, con `CLAUDE_CODE_OAUTH_TOKEN` exportado (y `GH_TOKEN` si se corre E9, que abre un PR real en el repo de juguete) y un clon del repo de juguete: `python3 sandbox/experiments.py --toy-repo ~/dev/fabrica-juguete [--only E1,E7] [--viewer-port 8765]`; los resultados quedan en `.harness/sandbox/<id>/results.json` y toda corrida termina rescatando `traces.db` (detalle en `docs/sandbox.md`, "Cómo correr los experimentos"). Estado final de la fase: 9 de 12 experimentos pasaron, E3 quedó parcial (bloqueo con evidencia fuerte, no concluyente) y E6 y E9 fallaron con hallazgos que pasan a las Fases 1 a 3; los resultados, la medición y los topes propuestos están en `docs/sandbox.md`.

## Instalación

Este repositorio es a la vez el **plugin** (`.claude-plugin/plugin.json`) y su **marketplace** (`.claude-plugin/marketplace.json`). Al instalarlo con scope `user` (el valor por defecto), queda disponible en **todos los proyectos** de esa persona.

### Para cada persona del equipo

Requisitos: Claude Code instalado, `python3` en el `PATH` y acceso de lectura al repositorio git.

```bash
claude plugin install harness --marketplace <url-del-repositorio-git>
```

O desde dentro de Claude Code:

```
/plugin marketplace add <url-del-repositorio-git>
/plugin install harness@harness-marketplace
```

Al abrir Claude Code en cualquier proyecto, el agente principal es el `orchestrator` (lo define el `settings.json` del plugin).

### Status line (opcional)

El harness trae una status line que muestra modelo, carpeta, rama, uso del contexto, gasto de la sesión y los límites de uso de 5 horas y 7 días, con el tiempo que falta para cada reinicio:

```
✨ Opus │ 📁 harness │ 🌿 main │ 🧠 42% │ 💰 $1.50 │ ⏳ 5h 12% ↻ 2h 10m │ 📅 7d 56% ↻ 3d 4h
```

Para activarla, ejecutar en Claude Code:

```
/harness:statusline
```

- Copia el script a `~/.claude/harness-statusline.sh` y apunta `statusLine` de `~/.claude/settings.json` a esa copia, así una actualización del plugin no rompe la configuración.
- Si ya hay otra status line, pregunta antes de reemplazarla.
- Requiere `jq`.
- Al actualizar el plugin, volver a ejecutar `/harness:statusline` para tomar la versión nueva del script.

### Tablero en vivo (opcional)

Para ver los trabajos del proyecto por fase, con las fichas de cada revisor y los trabajos que esperan a una persona, ejecutar en Claude Code:

```
/harness:tablero
```

- Levanta en segundo plano un servidor propio del plugin (`board/trace_server.py`) y muestra la URL (por defecto `http://127.0.0.1:8765/`; si el puerto está ocupado, propone otro con `--port`). Además del estado de los trabajos, el servidor responde con las trazas y las estadísticas guardadas en `.harness/traces.db` (la base se abre solo en lectura).
- Solo escucha en `127.0.0.1` (la opción `--bind all` existe únicamente para el contenedor del sandbox, ver `docs/sandbox.md`; este comando nunca la usa), rechaza cualquier `Host` ajeno y sirve únicamente una lista blanca de archivos (la página del tablero, `/traces.js`, `/stats.js`, `board.json` y los veredictos y notas de cada trabajo): nunca la base de trazas, los planes ni el código y los archivos con secretos del proyecto.
- Un `.harness/index.html` que dejó el tablero anterior ya no se usa (el servidor nunca lo sirve) y se puede borrar.
- Tiene tres pestañas: "Tablero" (los trabajos por fase), "Trazas" y "Estadísticas". En "Trazas" se elige un trabajo de la lista y se ve su **cascada**: un carril por agente agrupado por etapa e iteración (los datos viejos que traen tanda se ven como "Tanda N (histórica)"), con la duración de cada barra, los revisores en paralelo, las esperas de una persona en otro color y los tokens al pasar el cursor. Al pulsar una barra se ven las herramientas de ese agente (nombre, estado, duración, entrada y resultado ya redactados). El carril del orquestador se acota al tramo de eventos del trabajo y sus tokens y duración se marcan "de la sesión (compartido)", porque la sesión pudo atender otros trabajos.
- "Estadísticas" muestra, a la izquierda, las cifras acumuladas entre trabajos (cantidad de trabajos, tokens promedio por trabajo, rechazos promedio por etapa, % de espera de una persona, aprobaciones y duración mediana y p95 por tipo de agente) y, a la derecha, las de un trabajo que se elige en una lista: tiempo total, tiempo del harness, espera de una persona, tokens y tiempo por tipo de agente, rechazos por etapa, rondas por etapa (las de datos viejos con varias etapas, como "Sin etapa (histórica)") y herramientas más usadas, con barras y tablas. Un valor que no se pudo medir se ve como "Sin datos", nunca como 0; entre trabajos cada agente se cuenta una sola vez y el orquestador se marca "de la sesión (compartido)". Se actualiza al abrir la pestaña y con el botón "Actualizar".
- "Tablero" y "Trazas" se actualizan solos cada 3 segundos ("Trazas" pide solo lo nuevo); "Estadísticas" se actualiza al abrirla o con su botón. No requiere internet.
- Para detenerlo, terminar la tarea en segundo plano (`/tasks`) o cerrar la sesión.

#### Trazas capturadas por hooks

En un proyecto que ya tiene la carpeta `.harness/`, el harness guarda solo, mediante hooks, la historia de cada sesión (agentes, herramientas con sus duraciones, tokens y mensajes) en `.harness/traces.db`, una base local que no se commitea. No bloquea ni imprime nada, y no guarda el contenido de los archivos que se leen o escriben; los secretos se enmascaran. Para apagarla, defina `HARNESS_TRACES=off`, por ejemplo en `env` de `~/.claude/settings.json`: `{"env": {"HARNESS_TRACES": "off"}}`. Ver [AGENTS.md → Hooks informativos](./AGENTS.md#hooks-informativos).

### Cola de trabajo (opcional)

Para dejar una lista de pedidos y que el harness los tome de a uno, escribir `.harness/backlog.md` (local, ignorado por git) con una línea por ítem:

```
- [ ] Agregar la validación del correo en el formulario de registro
- [ ] Corregir el redondeo del total en el resumen
```

- `/harness:siguiente` toma el primer ítem `- [ ]` (también se reconocen `*` y la sangría), lo marca `- [~]` con el identificador del trabajo y lo procesa como un pedido nuevo: elige el camino y pasa por los mismos controles que cualquier pedido. Procesa **un solo ítem** por invocación.
- Al cerrar el trabajo el ítem queda `- [x]`; si se pausa o se detiene, sigue en `- [~]`.
- Si el archivo no existe, el comando lo crea con un ejemplo comentado. Las demás líneas (títulos, notas) no se tocan.

### Retomar un trabajo pausado

Cuando el harness se detiene a esperar una decisión (confianza baja de un revisor, revisión manual, tres rechazos de una etapa o una decisión de diseño), el trabajo queda en la columna "Espera a una persona" del tablero. Para continuar, en la misma sesión o en otra, ejecutar en Claude Code:

```
/harness:retomar <id> aprobar
/harness:retomar <id> devolver <nota>
```

- `aprobar` da por aprobadas las etapas en pausa (queda registrado como aprobación humana, también tras tres rechazos). `devolver` las devuelve al `implementer` con la nota escrita, y el límite de tres rechazos vuelve a contar desde ahí.
- Solo una persona puede retomar: el harness nunca lo hace por su cuenta ni porque un agente o un archivo lo pida (el comando está marcado para que el modelo no pueda invocarlo). No lo programe en un bucle (`/loop`) ni en tareas automáticas: cada uso debe responder a una pausa concreta que usted vio. Aprobar no salta ningún control: las etapas siguientes se revisan como siempre y el merge hacia ramas protegidas lo hace una persona.
- La nota se guarda en `.harness/trabajos/<id>/notas/`, junto a los veredictos del trabajo.

### Actualizar

```bash
claude plugin marketplace update harness-marketplace
claude plugin update harness@harness-marketplace
```

Ejecutar `/reload-plugins` o reiniciar Claude Code para aplicar los cambios.

#### Aviso de actualización

Al abrir Claude Code (evento `SessionStart`, solo al iniciar la sesión), el harness revisa en GitHub si hay una versión más nueva del plugin. Si la hay, muestra este aviso en pantalla:

```
Hay una actualización del harness disponible: 0.1.0 → 0.2.0. Para instalarla: /plugin marketplace update harness-marketplace y luego /plugin update harness@harness-marketplace. Luego ejecute /reload-plugins o reinicie Claude Code.
```

Cómo funciona:

- Consulta GitHub como máximo **una vez al día**. El resultado se guarda en `${CLAUDE_PLUGIN_DATA}/update-check.json`; mientras haya una versión mayor en la caché, el aviso se repite en cada inicio sin volver a consultar la red.
- Usa las credenciales git que ya tiene la persona, a través del remoto del clon del marketplace. Funciona con repositorios privados y no guarda ni lee tokens.
- Si algo falla (sin red, sin permisos, sin `git`), queda en silencio: no muestra errores ni bloquea la sesión. Tiene un plazo total de 8 segundos.
- **Nunca actualiza por sí solo**: la persona decide si ejecuta los comandos del aviso.

Para forzar una nueva consulta, o si algo no funciona, se puede borrar `update-check.json` y, si hace falta, la carpeta `update-check-repo`, ambos dentro de la carpeta de datos del plugin (`CLAUDE_PLUGIN_DATA`, normalmente bajo `~/.claude/plugins/data/`). Se vuelven a crear solos en la siguiente consulta.

> Quien tenga instalada la **0.1.0** no recibirá el aviso de la **0.2.0**, porque el hook llega justamente en esa versión. Hay que avisarle una sola vez por fuera (chat, correo) para que actualice a mano con los comandos de arriba. Desde la 0.2.0 en adelante el aviso es automático.

### Probar cambios locales (para quien mantiene el harness)

```bash
claude --plugin-dir /ruta/a/harness
```

Carga la versión de la carpeta solo para esa sesión, sin instalarla.

#### Escenarios de humo del orquestador

El orquestador carga sus procedimientos como skills (`harness:full-path`, `harness:direct-path`, `harness:paused-job`) solo cuando los necesita, y un modelo podría saltarse la carga. Después de cambiar `agents/orchestrator.md` o esas skills, una persona corre estos cinco escenarios en un **repo de prueba** (git, rama de trabajo, suite de pruebas mínima) con `claude --plugin-dir /ruta/a/harness`. No los corre ningún agente. Cada escenario anota si pasó; uno que falle se trata como `REVISIÓN MANUAL` del cambio.

**Cómo comprobar cada uno**

- **Llamada `Skill`:** en la misma sesión (o en otra, con el mismo repo) ejecutar `/harness:tablero`, abrir la pestaña "Trazas", elegir el trabajo, abrir el carril del orquestador y buscar en sus herramientas las llamadas `Skill`; el argumento es el nombre de la skill esperada. El orden importa: la skill se carga antes de la primera acción que cubre, excepto en el escenario 4, donde el comando `/harness:retomar` corre primero `board.py resume` y solo después manda cargar la skill.
- **Estado final:** leer `.harness/board.json`, por ejemplo `jq '.jobs[] | select(.id=="<id>") | {phase, path, result, pause, stages}' .harness/board.json`. El `<id>` lo imprime el orquestador al registrar el trabajo.

**1. Rechazo y reanudación con `SendMessage`**

- *Cómo provocarlo:* pedir un cambio que vaya por el camino completo (por ejemplo, una función nueva con su prueba y una opción de configuración, en cuatro o más archivos, para que el plan tenga más de una etapa) e incluir en el pedido un requisito que el `implementer` cumpla pero que un revisor deba rechazar, como un nombre de función en español (viola `R-01`) o un literal sin constante en una comparación (viola `R-05`). El `implementer` podría negarse a incumplir una regla; si no hay rechazo, repetir con otra infracción. Si el revisor responde `REVISIÓN MANUAL` en vez de `RECHAZADA`, es una pausa (escenario 2), no este escenario.
- *Llamadas `Skill` esperadas:* `harness:full-path` antes de crear la rama o delegar en el `planner`. Tras el rechazo, la reanudación aparece como una herramienta `SendMessage` del orquestador hacia el mismo `implementer` (no como un `implementer` nuevo en la cascada).
- *Estado final esperado:* la etapa rechazada terminó en `approved` con `rejections` en 1 (que pasó por `returned` se ve en los eventos `stage_set` del tablero, no en el estado final); los commits de la corrección empiezan por `revisión 1:`; `jq '.jobs[] | select(.id=="<id>").stages' .harness/board.json` y `ls .harness/trabajos/<id>/veredictos/` muestran los veredictos de la primera y la segunda ronda (`e<N>-i1-…`, `e<N>-i2-…`).

**2. Pausa por baja confianza**

- *Cómo provocarlo:* pedir un cambio por el camino completo (pidiendo un plan para forzarlo) cuyo criterio de aceptación un revisor no pueda comprobar con el repo de prueba (por ejemplo, "debe coincidir con el comportamiento del sistema externo X", que no existe ahí). Si el revisor aprueba con confianza alta, repetir con un criterio más difícil de verificar.
- *Llamadas `Skill` esperadas:* `harness:full-path` (la pausa la decide `board.py combine`, que el orquestador corre antes de `stage-set … returned` y de `pause`). Para forzar el camino completo, el pedido dice «pide un plan»; si no, puede ir por el directo.
- *Estado final esperado:* `phase` en `waiting_human`, `pause.reason` igual a `low_confidence` (o `manual_review`), `pause.stages` con la etapa afectada y esa etapa en `waiting_human`. El orquestador pregunta a la persona y no devuelve nada al `implementer` mientras tanto.

**3. Escalamiento de directo a completo**

- *Cómo provocarlo:* pedir algo chico y claro, de modo que el orquestador avise `Lo hago directo: …`, y responder a ese aviso «prefiero el flujo completo». Alternativas: un pedido que supere el umbral del camino directo (en `agents/orchestrator.md`, sección «Elegir el camino») o pedir a mitad del trabajo una decisión de diseño nueva.
- *Llamadas `Skill` esperadas:* primero `harness:direct-path`; al escalar, `harness:full-path`. El orquestador avisa `Esto creció: paso al flujo completo porque <motivo>`.
- *Estado final esperado:* el trabajo `<id>` pasa a `path` igual a `completo` con un `plan` y etapas; existe `.harness/planes/<id>-<yyyymmdd>.md`; los commits con ámbito `(<id>)` anteriores al escalamiento siguen en la rama y la etapa 1 del plan los absorbe (no hay `reset` ni `--amend`; `git reflog` no muestra reescrituras).

**4. Retomar con `aprobar` y con `devolver`**

- *Cómo provocarlo:* partir de una pausa como la del escenario 2 (dos veces, una por cada decisión).
  - `/harness:retomar <id> aprobar`
  - `/harness:retomar <id> devolver <nota>` (por ejemplo, "gana el rechazo")
- *Llamadas `Skill` esperadas:* `harness:paused-job`, después de `board.py resume` (que el comando corre primero; con `devolver`, también `note-path` y la nota) y antes de reanudar al `implementer`, marcar el plan o cualquier `stage-set`.
- *Estado final esperado* (revisarlo justo después de cada `/harness:retomar`, antes de que el ciclo siga):
  - Con `aprobar`: la etapa de la pausa en `approved` con `approved_by` igual a `human`, `pause` en `null`; el orquestador sigue con la etapa siguiente sin saltar ningún control.
  - Con `devolver`: la etapa en `returned` sin sumar un rechazo, `rejection_base` igual a `rejections`, la nota en `notes` y en `.harness/trabajos/<id>/notas/`, `pause` en `null`; el orquestador reanuda al `implementer` con la nota y el `<k>` que da `board.py next-k`.

**5. `/harness:siguiente`**

- *Cómo provocarlo:* escribir en `.harness/backlog.md` dos ítems pendientes (`- [ ] …`) y ejecutar `/harness:siguiente` una vez.
- *Llamadas `Skill` esperadas:* ninguna para tomar el ítem (el comando ya trae sus reglas al contexto); después, la del camino que elija el orquestador (`harness:direct-path` o `harness:full-path`).
- *Estado final esperado:* solo el primer ítem pasó a `- [~] … — <id>` (y a `- [x] … — <id>` al cerrar el trabajo); el segundo sigue en `- [ ]`, y si había un trabajo pausado el comando no lo retomó.

### Publicar una versión (para quien mantiene el harness)

Claude Code solo detecta una actualización si cambia el campo `version` de `.claude-plugin/plugin.json`. Sin subirla no hay aviso ni actualización.

1. Subir `version` en `.claude-plugin/plugin.json` siguiendo [SemVer](https://semver.org/lang/es/): PARCHE para correcciones, MENOR para funcionalidad nueva, MAYOR para cambios incompatibles. El hook solo acepta el formato `MAYOR.MENOR.PARCHE` con enteros (sin pre-releases como `1.0.0-beta`).
2. Registrar el cambio en [CHANGELOG.md](./CHANGELOG.md): pasar lo de `[Sin publicar]` a una sección `[X.Y.Z] - AAAA-MM-DD`.
3. Una persona hace el merge del PR a `main` (los agentes pueden abrir el PR, pero no mergear).

### Pruebas (para quien mantiene el harness)

Las pruebas del hook de actualización usan `pytest`; las dependencias de desarrollo están en `requirements-dev.txt` (el hook en sí solo usa la librería estándar).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest --cov=hooks/scripts --cov=statusline --cov=board --cov-branch --cov-report=xml
.venv/bin/diff-cover coverage.xml --compare-branch=main --fail-under=80
```

El último comando exige al menos 80 % de cobertura sobre las líneas cambiadas respecto a `main`.

## Roadmap

- [x] Definir el agente orquestador y su contrato con los sub-agentes
- [x] Definir el primer set de sub-agentes
- [x] Crear las primeras skills (`coding-standards`, `testing-standards`)
- [x] Hooks de seguridad (secretos y bases de datos)
- [x] Crear `plugin.json`
- [x] Probar la carga local (agentes, skills, hooks y orchestrator como agente principal)
- [x] Aviso de actualización del plugin (FV_02)
- [x] Skill de lenguaje `lang-python`
- [ ] Publicar el repositorio git e instalarlo en el equipo
- [x] Agente `architect-howard` para soluciones nuevas
- [ ] Prueba de punta a punta con un ticket de ejemplo
- [ ] Hooks para hacer cumplir solo lectura (explorer, reviewers) y escritura solo en `.harness/planes/` (planner) y en `docs/architecture/` (architect-howard)
- [ ] Documentar convenciones de contribución
- [x] TDD estricto (`T-12`) y política de git (FV_03)
- [ ] Volver a proteger las ramas principales con un hook nuevo (el hook `S-04` se retiró por falsos positivos)
- [ ] (futuro) Cuenta o token de los agentes sin permiso de merge en el servidor (defensa en profundidad para la protección de ramas)
- [ ] (futuro) hook que exija tocar una prueba antes de editar código — descartado por ahora por frágil

## Contribuir

1. Cada componente nuevo se documenta en su archivo y se registra en el catálogo correspondiente (`AGENTS.md` para agentes). Todo cambio documentable actualiza `README.md` y `AGENTS.md` (`R-09`).
2. Mantener prompts cortos, específicos y con un único propósito.
3. Probar localmente con `--plugin-dir` antes de integrar.
