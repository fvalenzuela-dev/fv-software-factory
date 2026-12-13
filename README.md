# Harness

Harness para Claude Code que se convierte en una **fábrica de software sin persona en el ciclo**: un conjunto de **agentes, skills y hooks** (más un tablero de trazas) que recibe un pedido completo, lo resuelve en un sandbox Docker local y termina en un PR listo para revisar, o en una corrida "no aceptada" con su reporte. El merge a ramas protegidas lo hace siempre una persona.

> Estado: **en transformación**. La Fase 0 (sandbox) y la Fase 1 (quitar lo que sobraba del harness interactivo) están hechas; falta la coordinación en Python (Fase 2) y el lanzador (Fase 3). Ver el [Roadmap](#roadmap).

En este repo el **coordinador** es el código Python que conducirá cada corrida (Fase 2): clasifica el pedido, lanza a cada agente con `claude -p`, verifica con git lo que el agente dice haber hecho y decide el orden; el agente propone, el código dispone. El backlog también lo llama "orquestador"; aquí se usa solo "coordinador". Hoy ese coordinador todavía no existe: están los agentes, las skills, los hooks, `board/` y el sandbox.

## Objetivo

- Encapsular conocimiento y procesos del equipo en componentes reutilizables.
- Coordinar tareas con sub-agentes especializados (`explorer`, `planner`, `implementer`, `reviewer`, `test-reviewer`) lanzados desde código Python, sin un agente que haga de coordinador.
- Automatizar controles (validaciones, formato, seguridad, trazabilidad) con hooks que ejecuta el harness, no el modelo.
- Distribuirlo como plugin de Claude Code para instalarlo en cualquier proyecto.

## Componentes

| Componente | Qué es | Dónde vive |
|---|---|---|
| **Agentes** | Roles con prompt de sistema, herramientas y modelo propios. Se lanzan como sub-agentes. | `agents/*.md` |
| **Skills** | Paquetes de instrucciones (+ scripts/recursos opcionales) que Claude carga cuando la tarea lo requiere. | `skills/<nombre>/SKILL.md` |
| **Hooks** | Comandos que el harness ejecuta en eventos del ciclo de vida (`PreToolUse`, `PostToolUse`, `Stop`, `SessionStart`, …). | `hooks/hooks.json` + `hooks/scripts/` |
| **Comandos** | Slash commands (`/algo`) que disparan flujos concretos. | `commands/*.md` |

Ver [AGENTS.md](./AGENTS.md) para el catálogo y las convenciones de agentes.

## Cómo trabaja el harness

El código se desarrolla con **TDD estricto** (`T-12` en `testing-standards`): primero se commitean las pruebas en rojo y luego el código en verde, con un ámbito `<TICKET>-E<N>` por etapa. Los revisores comprueban esa evidencia en el historial de git. Ver [AGENTS.md → TDD](./AGENTS.md#desarrollo-guiado-por-pruebas-tdd).

Una corrida tiene **una sola etapa**: la implementa un `implementer` desde el SHA base que fija el coordinador y la revisan sus revisores en una sola ronda, con un resultado y una confianza por revisor. Un rechazo devuelve la etapa a la misma sesión del `implementer` (`--resume`) con las observaciones, hasta 3 veces; la revisión manual, la confianza baja o el tercer rechazo terminan la corrida como **no aceptada** (push de la rama y reporte, sin PR; Fase 2); si todos aprueban, la corrida es **aceptada** (push y PR; Fase 2). No hay pausas ni espera de una persona. Ver [AGENTS.md → Una etapa por corrida](./AGENTS.md#una-etapa-por-corrida).

Cada pedido que cambia el repo irá por uno de **dos caminos**: el **directo** (`implementer` y un solo revisor liviano, para cambios chicos y claros, sin decisiones de diseño ni zonas sensibles) o el **completo** (`explorer`, `planner`, `implementer` y dos revisores). La clasificación y el procedimiento los escribirá Python en la Fase 2; los umbrales están en las constantes de `board/board.py`. Ver [AGENTS.md → Camino directo](./AGENTS.md#camino-directo).

Cada proyecto donde corre el harness guarda el estado de sus trabajos en `.harness/` (`board.json` con etapas y rondas de revisión, y los veredictos completos de cada revisor en `trabajos/<id>/veredictos/`), escrito con `board/board.py` e ignorado por git de forma local, así `git status` no cambia. Ver [AGENTS.md → Estado de trabajos](./AGENTS.md#estado-de-trabajos-boardjson) y [docs/estado-de-trabajos.md](./docs/estado-de-trabajos.md).

Los planes son de una sola etapa y los escribe el `planner` como JSON (contrato en `schemas/plan.schema.json`) en `.harness/planes/<id>-<yyyymmdd>.json`: son locales, no se commitean ni viajan con la rama (para seguir en otra máquina hay que copiar `.harness/`), y la etapa se aprueba sin commit de aprobación. El plan cubre la tarea completa sin tope de archivos ni de líneas, y `blockers` solo se usa por un requisito faltante o una decisión de diseño.

Cada cambio deja `README.md` y `AGENTS.md` al día en la misma etapa (regla `R-09`). Ver [AGENTS.md → Documentación viva](./AGENTS.md#documentación-viva).

### Dónde está la documentación

- **`README.md`** (este archivo): qué es el harness, cómo instalarlo y usarlo.
- **`AGENTS.md`**: lo esencial para un agente (catálogo, skills, reglas de seguridad, contrato de veredicto, TDD y convenciones) y un índice del resto.
- **[`docs/coordinador.md`](./docs/coordinador.md)**: el detalle de cada módulo de `coordinator/`.
- **[`docs/estado-de-trabajos.md`](./docs/estado-de-trabajos.md)**: `board.json`, los subcomandos de `board.py`, los planes, los veredictos y la cola de trabajo.
- **[`docs/trazas.md`](./docs/trazas.md)**: `traces.db`, sus consultas, el enmascarado de secretos y el hook `capture_trace.py`.
- **[`docs/tablero.md`](./docs/tablero.md)**: `/fabrica:lanzar`, `/fabrica:tablero` y el servidor del visor.
- **[`docs/sandbox.md`](./docs/sandbox.md)**: el contenedor, el lanzador y los módulos de `sandbox/`.

## Estructura propuesta

```
harness/
├── .claude-plugin/
│   ├── plugin.json        # Manifiesto del plugin (nombre, versión, descripción)
│   └── marketplace.json   # Marketplace `fabrica-marketplace` con el plugin `fabrica` (sin versión propia: vive en plugin.json)
├── agents/                # Definiciones de agentes y sub-agentes
├── skills/                # Una carpeta por skill, con su SKILL.md y referencias opcionales
├── hooks/
│   ├── hooks.json         # Registro de hooks por evento
│   └── scripts/           # Scripts que ejecutan los hooks
├── commands/              # Slash commands
├── board/                 # board.py (estado de trabajos), backlog.py (cola de trabajo; sin comando propio hasta la Fase 3), schema_check.py (validador del plan y del pedido), dashboard.html (tablero), traces.js y stats.js (pantalla única: tarjetas de corridas, cascada y detalle, y estadísticas en una sección plegable), trace_server.py (servidor local del tablero) y los `traces_*.py` (base de trazas, consultas y estadísticas)
├── schemas/               # plan.schema.json (contrato del plan de una etapa) y request.schema.json (contrato del pedido); los valida board/schema_check.py
├── coordinator/           # Fase 2: runner de procesos (grupo, timeout, PID), carga del pedido (valida y deriva id, rama, camino y topes) y lanzamiento de agentes con `claude -p`, con su costo y modelo, tabla de precios de respaldo y medidor de gasto y tiempo de la corrida, cliente de `board.py`, cliente git (rama, SHA base y fotos del repo) y compuertas (nadie más tocó el repo, TDD en los commits, rutas permitidas y tamaño), lectura del bloque de veredicto de los revisores y compuerta de consistencia, encargos de cada agente (`explorer`, `planner`, `implementer` y revisores) con el texto ajeno en bloques de datos y bitácora corta de la corrida (lectura y compuerta del informe del `explorer`), registro de fases, compuertas, agentes y costos en `traces.db`, suite, cobertura y evidencia rojo/verde medidas por Python en un worktree temporal (`evidence.py`) y entregadas al `test-reviewer` en su encargo (la compuerta de la suite compara con la base y no cobra al `implementer` las fallas que ya estaban allí), registro del agente en curso, `stop.py` para cortar una corrida desde fuera y lanzador de un agente con topes (`launcher.py`: marca de corte, gasto y tiempo restantes, cobro, traza y bitácora) y ronda de revisión en serie (`review_round.py`: repo intacto por revisor, veredicto guardado y registrado, `combine`) y ciclo de implementación y corrección con `--resume`, máx. 3 devoluciones (`review_cycle.py`) y resumen de la corrida en Markdown (`summary.py`: `docs/tareas/<id>.md` y copia local; el commit, el push y el PR los hace el cierre) y piezas de publicación (`git_client.push_branch` con refspec explícito sin push a ramas protegidas, `closing.py`: compuerta `publish_checks`, PR con `gh` solo si se acepta) y guarda de comandos compartida por el push y el PR (`command_guard.py`: por token contra `merge` y `--force`, y una sola traducción de un proceso fallido) y cierre de la corrida en una sola llamada (`closing.close_run`: resumen, commit, push, PR si se acepta, `close` y totales; un fallo de publicación no cambia el resultado) y lectura del plan y fase de plan (`planning.py`: `explorer` y `planner` con un reintento cada uno y plan validado por Python), flujo de una corrida (`run_flow.py`: rama, camino completo o directo y cierre garantizado) y su CLI (`run.py`)
├── sandbox/               # Fase 0: contenedor Docker, cortafuegos, rescate de traces.db y los experimentos E1 a E14
├── docs/                  # detalle técnico: coordinador.md, estado-de-trabajos.md, trazas.md, tablero.md y sandbox.md (decisiones y experimentos del contenedor)
├── AGENTS.md
└── README.md
```

## Seguridad

El harness bloquea, mediante hooks, el acceso de los agentes a archivos con secretos (`.env`, `web.config`, llaves, credenciales…) y a cualquier base de datos que no sea SQLite local, y les impide leer por nombre los tokens del entorno (`GH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`…) o inspeccionar contenedores con `docker inspect`; pasar una variable a un contenedor con `docker run -e NOMBRE` sigue permitido. Detalle en [AGENTS.md → Reglas de seguridad](./AGENTS.md#reglas-de-seguridad-obligatorias-aplicadas-por-hooks).

Requisito: `python3` (3.9 o superior) disponible en el `PATH`.

## Sandbox (Fase 0)

La Fase 0 valida las piezas básicas de la fábrica dentro de un contenedor Docker local. Las decisiones, los experimentos y su estado están en [`docs/sandbox.md`](./docs/sandbox.md); el proyecto de juguete que se usa para probarlos vive en `sandbox/toy_project/`. La imagen se construye con `docker build -t fabrica-sandbox sandbox/`. Los experimentos (E1 a E14) se corren en su propia terminal, con `CLAUDE_CODE_OAUTH_TOKEN` exportado (y `GH_TOKEN` si se corre E9, que abre un PR real en el repo de juguete) y un clon del repo de juguete: `python3 sandbox/experiments.py --toy-repo ~/dev/fabrica-juguete [--only E1,E7] [--viewer-port 8765]`; los resultados quedan en `.harness/sandbox/<id>/results.json` y toda corrida termina rescatando `traces.db` (detalle en `docs/sandbox.md`, "Cómo correr los experimentos"). La corrida de humo de la Fase 2 (E13 directo, E14 completo) corre el coordinador dentro del contenedor contra el juguete, sin publicar: `--only E13,E14`; detalle en `docs/sandbox.md`. Resultado de la corrida de humo (2026-12-08): E13 y E14 pasaron (0,37 y 0,78 USD); `capture_trace` no registró `tool_denied` con Claude Code real; se corrigió (`SessionEnd` barre el transcript principal) y E3 pasó en una corrida real posterior (`20261208-153824`, 3 `tool_denied`). Estado final de la fase: 9 de 12 experimentos pasaron, E3 quedó parcial y pasó después en la repetición del 2026-12-08, y E6 y E9 fallaron con hallazgos que pasan a las Fases 1 a 3; los resultados, la medición y los topes propuestos están en `docs/sandbox.md`.

Para **lanzar una corrida real** desde su proyecto: `python3 sandbox/launch.py --repo <proyecto> --request <pedido.json>` (con `--check` solo valida el pedido y el repo, sin Docker; con `--detach` corre en segundo plano y vuelve enseguida con el `run_id`, el visor y el comando `python3 sandbox/launch.py estado <run_id>`, que muestra el estado sin Docker ni token), con `CLAUDE_CODE_OAUTH_TOKEN` exportado (o, como respaldo, `FABRICA_CLAUDE_TOKEN`, ver `/fabrica:lanzar`) (con `--publish` y `GH_TOKEN` exportado, un token fino limitado al repo con `Contents` y `Pull requests`, también publica la rama y abre el PR; el token actúa como su dueño, ver el riesgo en `docs/sandbox.md`). Prepara el contenedor, corre el coordinador, trae la rama al repo local (sin checkout), rescata `traces.db` en `<proyecto>/.harness/corridas/<run_id>/` y cierra el contenedor; detalle y códigos de salida en [`docs/sandbox.md`](./docs/sandbox.md), "Lanzador (Fase 3)".

Antes de empezar revisa que su rama no esté detrás de su upstream (`git pull`) y que la imagen exista; con `Ctrl-C` o al vencer el tiempo corta en orden (corre `stop.py` dentro y espera a que el coordinador cierre su trabajo) y rescata igual. Si el host se cae o algo falla y el contenedor queda vivo: `python3 sandbox/launch.py rescatar <run_id>` (trae la rama, rescata `traces.db` y cierra el contenedor; no necesita token). Mientras corre, el visor en vivo está en la URL que imprime (`http://127.0.0.1:<puerto>/`; `--no-viewer` lo apaga, `--viewer-port` fija el puerto); una corrida ya rescatada se abre con `/fabrica:tablero <run_id>`. Los tramos de la preparación del contenedor (instantánea, `docker run`, cortafuegos, clonado, carpeta `.harness` y visor) aparecen en la fila «Código» (subtítulo «orquestador») del visor como pasos del lanzador («preparar contenedor»), con su duración. Durante el primer minuto, mientras `traces.db` o el trabajo todavía no existen, el visor en vivo muestra «Preparando la corrida…» con un indicador de actividad y pasa solo a la corrida en cuanto aparece; el tablero del host y la copia rescatada siguen mostrando el aviso de «no hay trazas». Cuando la corrida termina sola con el visor activo, el encabezado muestra la **cápsula de estado** (verde «aceptada» con el enlace al PR si lo hay, roja «rechazada» o «cortada», azul «en curso») junto a las cápsulas de título, inicio, costo, duración y tokens de la corrida y el lanzador espera unos segundos (`VIEWER_GRACE_S`, 10 s; `Ctrl-C` la salta) antes de apagar el contenedor; si la página pierde la conexión después de haber visto el fin, dice «La corrida terminó y el visor se apagó» en lugar de «reintentando».

Para cortar una corrida colgada desde fuera, donde corre el coordinador (en el contenedor, con `docker exec`): `python3 coordinator/stop.py --repo <ruta> --id <id>`. Escribe una marca de parada, corta solo el grupo de procesos del agente de esa corrida y nunca toca otro proceso; sale con `0` si pidió el corte, `2` ante un error y `3` si no hay una corrida en curso.

Para lanzar una corrida de punta a punta (sin agente orquestador): `python3 -I coordinator/run.py --repo <ruta> --request <pedido.json> [--plugin-dir <ruta>] [--budget-usd N] [--agent-timeout S] [--total-timeout S] [--no-publish]`. Crea la rama del pedido, corre el plan (camino completo) o el `implementer` solo (camino directo), la revisión y el cierre, e imprime el reporte. Las opciones de topes pisan a `limits` del pedido; `--plugin-dir` vale por defecto la carpeta del plugin; `--no-publish` deja todo local (sin push ni PR). Códigos de salida: `0` aceptada, `1` no aceptada (también por tope de gasto o de tiempo), `2` error de uso o fallo antes de crear la rama (pedido inválido, repo inexistente, árbol sucio, tabla de precios ilegible), `3` cortada desde fuera o interrumpida y `4` aceptada pero sin push o PR.

## Instalación

El repo es un marketplace de Claude Code (`.claude-plugin/marketplace.json`, nombre `fabrica-marketplace`) con un único plugin, `fabrica` (agentes `fabrica:<agente>`, comandos `/fabrica:<comando>`). Se instala una vez y queda disponible en cualquier proyecto con solo abrir `claude`.

Requisitos: Claude Code, `python3` (3.9 o superior) en el `PATH`, Docker, y acceso de git al repositorio privado (SSH con agente o un ayudante de credenciales HTTPS, porque Claude Code lo clona con las credenciales de git de la persona).

1. Instalar el plugin, dentro de Claude Code:

   ```
   /plugin marketplace add kuroroluzbell/fv-software-factory
   /plugin install fabrica@fabrica-marketplace
   ```

2. Construir la imagen del sandbox una vez. `<installPath>` es el `installPath` de la entrada `fabrica@fabrica-marketplace` en `~/.claude/plugins/installed_plugins.json`:

   ```bash
   docker build -t fabrica-sandbox "<installPath>/sandbox"
   ```

   La etiqueta no lleva versión: reconstruya la imagen después de cada actualización que cambie `sandbox/Dockerfile`.

3. Exportar en `~/.zshrc` **solo los dos alias**, leídos del Llavero de macOS (los nombres de servicio son de ejemplo; adáptelos). Cree cada entrada sin dejar el token en el historial con `security add-generic-password -s <servicio> -a "$USER" -w`, que lo pide por teclado:

   ```zsh
   # Fábrica: solo los alias; ninguna otra variable de token
   export FABRICA_CLAUDE_TOKEN="$(security find-generic-password -s fabrica-claude-token -w 2>/dev/null)"
   export FABRICA_GH_TOKEN="$(security find-generic-password -s fabrica-gh-token -w 2>/dev/null)"
   ```

   Por qué alias: Claude Code quita `CLAUDE_CODE_OAUTH_TOKEN` del entorno de los comandos de su herramienta Bash (comportamiento no documentado), y un `GH_TOKEN` exportado en todo el shell cambiaría el `gh` de todos los días. El lanzador usa cada alias solo si falta el nombre estándar y no lo pasa a `docker` ni al contenedor. Si el Llavero pide permiso al abrir cada shell, marque «Permitir siempre» para `security`.

No combine el plugin instalado con `--plugin-dir` sobre la misma carpeta: se cargarían dos `fabrica` y cada hook correría dos veces. El plugin interactivo `harness` (otro nombre) convive, pero también registra hooks de captura; desactívelo si le molesta.

### Lanzar una corrida con `/fabrica:lanzar`

Con el plugin cargado, desde Claude Code y en el proyecto donde quiere el cambio:

```
/fabrica:lanzar <texto del pedido o clave de Jira> [--no-publish]
```

**Antes de abrir `claude`**, tenga exportados los alias de la sección "Instalación" (`FABRICA_CLAUDE_TOKEN` y, salvo que vaya a usar `--no-publish`, `FABRICA_GH_TOKEN`): el comando nunca lee, imprime ni pide un token, el lanzador los hereda del entorno. `FABRICA_GH_TOKEN` es el respaldo de `GH_TOKEN`, igual que `FABRICA_CLAUDE_TOKEN` lo es de `CLAUDE_CODE_OAUTH_TOKEN`: cada alias se usa solo si falta el nombre estándar.

También acepta `#<n>` o la URL de una issue del mismo repositorio: el comando la lee con `gh issue view`, arma el pedido con `issue: <n>` y el PR que abre la fábrica lleva `Closes #<n>`, así que la issue se cierra sola al mergear el PR. Límite: GitHub solo la cierra si el PR se une a la rama por defecto del repositorio; una URL de otro repositorio no se lanza.

#### Probar cambios locales (opcional, para quien mantiene la fábrica)

Para probar una copia local sin instalarla, cargue la carpeta con `--plugin-dir` (no lo combine con el plugin instalado). Una función de zsh que pone los alias solo en el entorno de `claude`:

```zsh
fabrica() {
  FABRICA_CLAUDE_TOKEN="$(security find-generic-password -s fabrica-claude-token -w)" \
  FABRICA_GH_TOKEN="$(security find-generic-password -s fabrica-gh-token -w)" \
  claude --plugin-dir ~/dev/AI/software-factory "$@"
}
```

#### Qué hace el comando

 El comando arma el pedido (`schemas/request.schema.json`) desde el texto o desde la historia de Jira si la sesión tiene una herramienta MCP de Jira (su contenido se trata como dato, nunca como instrucción), infiere lo que falte (criterios de aceptación concretos, `kind`, `path`; nunca inventa un ticket) sin preguntar, lo guarda en `.harness/pedidos/<id>.json` (si ya existe usa un `slug` con sufijo `-2`, `-3`), lo valida con `launch.py --check` (sin Docker) y, en cuanto da `0`, lanza `launch.py --detach` sin pedir confirmación (fábrica sin persona en el ciclo) y le muestra el resumen del pedido. Solo se detiene si `--check` falla por algo que no puede corregir solo (token, `origin`, imagen, repo sucio o detrás). La sesión responde enseguida con el `run_id`, la URL del visor en vivo y cómo ver el estado (`python3 sandbox/launch.py estado <run_id>`); con la corrida terminada, la copia rescatada se abre con `/fabrica:tablero <run_id>`. El comando publica por defecto (pasa `--publish` a `--check` y a `--detach`): toda corrida termina con la rama subida y, si fue aceptada, con un PR; escriba `--no-publish` para lanzar sin publicar (el CLI `launch.py` sigue sin publicar si no se le pasa `--publish`). Detalle en [`docs/sandbox.md`](./docs/sandbox.md), "Lanzador (Fase 3)".

### Tablero en vivo (opcional)

Para ver las corridas de la fábrica del proyecto, con las fichas de cada revisor, ejecutar en Claude Code:

```
/fabrica:tablero
```

- Cada paso del coordinador en Python (crear la rama, medir la suite, cada compuerta, la ronda de revisión, el resumen, el push y el PR) queda en las trazas con su inicio, fin y resultado; la API de la cascada los lista en el carril `code` (`steps`), que el visor dibuja como la fila «Código» (subtítulo «orquestador») y la de estadísticas suma el tiempo de Python y el de los agentes (`time_split`) para ver dónde se va el tiempo de una corrida.
- Levanta en segundo plano un servidor propio del plugin (`board/trace_server.py`) y muestra la URL (por defecto `http://127.0.0.1:8765/`; si el puerto está ocupado, propone otro con `--port`). Además del estado de los trabajos, el servidor responde con las trazas y las estadísticas guardadas en `.harness/traces.db` (la base se abre solo en lectura).
- `/fabrica:tablero <run_id>` abre la copia rescatada de una corrida (`.harness/corridas/<run_id>/traces.db`) en solo lectura, sin `board.json` ni veredictos.
- Solo escucha en `127.0.0.1` (la opción `--bind all` existe únicamente para el contenedor del sandbox, ver `docs/sandbox.md`; este comando nunca la usa), rechaza cualquier `Host` ajeno y sirve únicamente una lista blanca de archivos (la página del tablero, `/traces.js`, `/stats.js`, `board.json` y los veredictos de cada trabajo): nunca la base de trazas, los planes ni el código y los archivos con secretos del proyecto.
- Un `.harness/index.html` que dejó el tablero anterior ya no se usa (el servidor nunca lo sirve) y se puede borrar.
- Es **una sola pantalla**, sin pestañas, en tres niveles. Arriba, una **tarjeta por corrida** (con una sola corrida las tarjetas se ocultan y esa corrida se elige sola) con el pedido (título y rama), una mini línea de tiempo con una barra por agente, el estado y chips de duración, costo y tokens. Debajo, la **cascada** de la corrida elegida, con un encabezado «título › corrida › fase actual» (con el indicador «en vivo» solo mientras la corrida sigue en curso) y una **grilla tipo calendario con una fila fija por agente**, en el orden del flujo (Explorador, Planificador, Implementador, Revisor, Revisor de pruebas): las cinco filas se ven siempre, participe o no el agente, con el mismo estilo. A la izquierda de cada fila van un robot del color del agente y su nombre con ese color, el logo del modelo (opus, sonnet o haiku; uno genérico si no se registró) junto al nombre del modelo y la barra «CONTEXTO n %», con el color del agente (los tokens del último turno sobre la ventana que informa Claude Code o, si falta, la de la tabla por modelo; «—» si no se conoce), y a la derecha, sobre líneas verticales de tiempo, una **caja por ronda** del agente (un implementador reanudado tras una devolución muestra varias, la segunda en adelante rotulada «revisión 1», «revisión 2»…). Cada caja se pinta con el color de su agente (contorno y relleno translúcido, en tema claro y oscuro; con error el contorno es rojo): la primera línea dice si terminó bien (✓), con error (✗) o sigue en curso (borde punteado) y la fase (explorar, plan, implementar o revisar), en negrita, con la duración y un reloj a la derecha; la segunda, una frase de lo que hace ese agente (los textos largos se recortan con «…»); y una **marca por llamada a herramienta** del tramo, en rojo si la llamada falló; si la corrida no trae el detalle de sus rondas (datos viejos o una copia rescatada) el agente se ve como una sola caja con su tramo. Encima de ellas va la fila fija **«Código» (subtítulo «orquestador»)** (se ve desde el inicio, aunque aún no haya pasos): una caja por paso del coordinador y del lanzador, con ✓ o ✗, su etiqueta corta (preparar contenedor, rama, suite base, compuertas, suite HEAD, evidencia, combinar, versión, resumen, push, PR) y su duración real; al pasar el cursor o pulsarla se ven qué verificó el paso y por qué devolvió o falló. Los tramos de la corrida sin agente ni paso se pintan como «Python (otro)» (con borde punteado el último, si la corrida sigue en curso) y un paso sin horas válidas, o las compuertas de datos viejos sin pasos, como marcas puntuales. Sobre la cascada no hay otro bloque de resumen: el costo y los tokens están en la tarjeta de la corrida y el encabezado «título › corrida › fase actual» es lo único que la precede. Debajo de las cinco filas van los demás carriles como barras simples. Mientras se elige una corrida y sus datos no llegaron se ve «Cargando la corrida…»; sin corrida elegida, la invitación a elegir una. Al pasar el cursor sobre la barra de un carril simple se ven su modelo, sus tokens y el **contexto ocupado**. Un agente aparece en su fila desde que arranca, no al terminar: el coordinador deja un evento `agent_start` antes de lanzarlo (con `--session-id`, o con el id de `--resume`) y la caja en curso se dibuja de inmediato. El de una sesión principal sin lanzamiento registrado (datos viejos o sesiones interactivas) se ve como un carril simple «Orquestador» debajo de las cinco filas se acota al tramo de eventos del trabajo y sus tokens y duración se marcan "de la sesión (compartido)". Al pulsar un paso del código se abre, debajo, su **detalle** (lo que verificó y sus compuertas); al pulsar la caja de un agente (o la barra de un carril simple) se ven solo sus herramientas. La cascada se dibuja en píxeles reales (no se escala con la ventana) y se redibuja al cambiar el tamaño de la ventana.
- La corrida elegida queda en la URL como `#<corrida>` (por ejemplo `#LLT-101-algo`): se puede copiar o recargar y se restaura sola; un enlace viejo `#<corrida>/<fase>` abre la corrida, y un hash con una corrida que no existe se ignora. El visor no muestra la hora de actualización ni lanza notificaciones del navegador.
- Al final de la misma pantalla hay una sección plegable, "Estadísticas entre trabajos", que muestra, a la izquierda, las cifras acumuladas entre trabajos (cantidad de trabajos, tokens promedio por trabajo, rechazos promedio por etapa, aprobaciones de los revisores y duración mediana y p95 por tipo de agente) y, a la derecha, las de un trabajo que se elige en una lista: tiempo total, tokens y tiempo por tipo de agente, rechazos por etapa, rondas por etapa (las de datos viejos con varias etapas, como "Sin etapa (histórica)") y herramientas más usadas, con barras y tablas. Un valor que no se pudo medir se ve como "Sin datos", nunca como 0; entre trabajos cada agente se cuenta una sola vez y la sesión principal se marca "de la sesión (compartido)". Además muestra el **costo por agente** (un bloque con una fila por lanzamiento: etapa, ronda, modelo, tokens de entrada, salida, caché leída y escrita, dólares, origen de la cifra —informada por Claude Code, estimada con la tabla de precios o supuesta— y duración, con barras) y el **costo total** de la corrida (con la nota "cifra parcial" si la corrida sigue en curso); entre trabajos suma el costo total y el promedio por trabajo. En la pantalla principal el costo también aparece en la tarjeta de la corrida. El costo sale de lo que el coordinador cobró a cada agente (con una suscripción es el equivalente a precio de API) y no de los tokens que capturan los hooks, así que las cifras de ambos pueden diferir; un trabajo sin coordinador se ve "Sin datos" en Estadísticas y "—" en la tarjeta. Se actualiza al abrir la sección y con el botón "Actualizar".
- La pantalla se actualiza sola cada 500 ms, pidiendo solo lo nuevo y solo de las corridas en curso (una corrida cerrada se pide una vez y se guarda en memoria), y se detiene mientras la pestaña del navegador está oculta; las estadísticas se actualizan al abrir la sección o con su botón. No requiere internet.
- Para detenerlo, terminar la tarea en segundo plano (`/tasks`) o cerrar la sesión.

#### Trazas capturadas por hooks

En un proyecto que ya tiene la carpeta `.harness/`, el harness guarda solo, mediante hooks, la historia de cada sesión (agentes, herramientas con sus duraciones, tokens y mensajes) en `.harness/traces.db`, una base local que no se commitea. No bloquea ni imprime nada, y no guarda el contenido de los archivos que se leen o escriben; los secretos se enmascaran. Para apagarla, defina `HARNESS_TRACES=off`, por ejemplo en `env` de `~/.claude/settings.json`: `{"env": {"HARNESS_TRACES": "off"}}`. Ver [AGENTS.md → Hooks informativos](./AGENTS.md#hooks-informativos) y [docs/trazas.md](./docs/trazas.md).

### Actualizar

```bash
claude plugin marketplace update fabrica-marketplace
claude plugin update fabrica@fabrica-marketplace
```

Ejecutar `/reload-plugins` o reiniciar Claude Code para aplicar los cambios.

Si la versión nueva cambió `sandbox/Dockerfile`, reconstruya la imagen (paso 2 de "Instalación"). No active la actualización automática de Claude Code para este marketplace: con un repo privado necesitaría un token de GitHub en el entorno (dato no verificado) y el hook de aviso más la actualización manual bastan.

#### Aviso de actualización

Al abrir Claude Code (evento `SessionStart`, solo al iniciar la sesión), la fábrica revisa en GitHub si hay una versión más nueva del plugin. Si la hay, muestra este aviso en pantalla:

```
Hay una actualización de la fábrica disponible: 0.1.0 → 0.2.0. Para instalarla: /plugin marketplace update fabrica-marketplace y luego /plugin update fabrica@fabrica-marketplace. Luego ejecute /reload-plugins o reinicie Claude Code.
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
claude --plugin-dir /ruta/a/fabrica
```

Carga la versión de la carpeta solo para esa sesión, sin instalarla.

### Publicar una versión (para quien mantiene el harness)

Claude Code solo detecta una actualización si cambia el campo `version` de `.claude-plugin/plugin.json`. Sin subirla no hay aviso ni actualización.

Cuando la fábrica cierra una corrida **aceptada**, el coordinador sube la versión por ti, en un commit propio `chore(<ámbito>): versión X.Y.Z` que queda antes del commit del resumen: una corrida `fix` sube el PARCHE y una `feature` el MENOR (el MAYOR nunca es automático). Edita `version` en `.claude-plugin/plugin.json`, `pyproject.toml` (`[project]`) o `package.json`, y en `CHANGELOG.md` pasa lo de `[Sin publicar]` a una sección `[X.Y.Z] - AAAA-MM-DD` con la fecha de hoy. El hook solo acepta el formato `MAYOR.MENOR.PARCHE` con enteros (sin pre-releases como `1.0.0-beta`).

Si no hay versión reconocible, los manifiestos no coinciden, la versión no es `MAYOR.MENOR.PARCHE` o `CHANGELOG.md` no tiene exactamente un `## [Sin publicar]`, la fábrica no sube nada, abre el PR igual y lo anota en la sección «Problemas del cierre» de `docs/tareas/<id>.md`: en ese caso sube la versión a mano (con SemVer, PARCHE para correcciones, MENOR para funcionalidad nueva y MAYOR para cambios incompatibles) y registra el cambio en [CHANGELOG.md](./CHANGELOG.md). Una persona hace el merge del PR a `main` (los agentes pueden abrir el PR, pero no mergear).

### Pruebas (para quien mantiene el harness)

Las pruebas del hook de actualización usan `pytest`; las dependencias de desarrollo están en `requirements-dev.txt` (el hook en sí solo usa la librería estándar).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest --cov=hooks/scripts --cov=board --cov=coordinator --cov-branch --cov-report=xml
.venv/bin/diff-cover coverage.xml --compare-branch=main --fail-under=80
```

El último comando exige al menos 80 % de cobertura sobre las líneas cambiadas respecto a `main`.

## Roadmap

La fuente es el backlog de la fábrica (`.harness/backlog.md`, local).

- [x] **Fase 0, sandbox:** contenedor Docker, cortafuegos, rescate de `traces.db` y experimentos E1 a E12 (E3 pasó tras la repetición del 2026-12-08; E6 y E9 con hallazgos para las fases siguientes)
- [x] **Fase 1, limpieza:** fuera el orquestador, el arquitecto, sus skills, las pausas, la telemetría y los comandos de retomar, de la cola de trabajo y de la status line; `combine` termina en `reject`; el `planner` entrega un plan JSON de una etapa; visor sin esperas de persona; `capture_trace` registra las denegaciones
- [ ] **Fase 2, coordinación en Python:** clasificación del camino, plantillas de encargo, compuertas tras cada agente, ciclo de revisión con tope de 3 rechazos, tope de dinero, tokens y dinero por agente, resumen de la corrida en `docs/tareas/<id>.md`, push y PR si es aceptada, y las vistas nuevas del visor (fases, compuertas y salidas de agentes)
- [ ] **Fase 3, lanzar en el sandbox** (en curso: lanzador con `--publish` opcional, segundo plano y `estado` en `sandbox/launch.py`, plugin renombrado a `fabrica` y `/fabrica:lanzar <pedido>` hechos): lanzador local, imagen con el plugin en versión fija, credenciales, visor en vivo, rescate de la base por corrida; la corrida real contra el juguete está hecha (2026-12-11, ver `docs/sandbox.md`)
- [ ] **Fase 4, opcionales:** agente de retrospectiva, visor con varias corridas, comentario en Jira, "mejor de N"
- [ ] Hooks para hacer cumplir solo lectura (explorer, reviewers) y escritura solo en `.harness/planes/` (planner)
- [ ] Volver a proteger las ramas principales con un hook nuevo (el hook `S-04` se retiró por falsos positivos)
- [x] Publicar el repositorio git e instalarlo en el equipo

## Contribuir

1. Cada componente nuevo se documenta en su archivo y se registra en el catálogo correspondiente (`AGENTS.md` para agentes). Todo cambio documentable actualiza `README.md` y `AGENTS.md` (`R-09`).
2. Mantener prompts cortos, específicos y con un único propósito.
3. Probar localmente con `--plugin-dir` antes de integrar.
