# fabrica

**fabrica** es una fábrica de software sin persona en el ciclo, hecha como plugin de Claude Code: usted entrega un pedido (texto, issue de GitHub o clave de Jira), la fábrica lo resuelve en un sandbox Docker local con agentes, skills y hooks, y termina en un PR listo para revisar o en una corrida «no aceptada» con su reporte. **El merge a ramas protegidas lo hace siempre una persona.**

El **coordinador** es código Python (`coordinator/`) que conduce cada corrida: crea la rama, lanza a cada agente con `claude -p`, verifica con git lo que el agente dice haber hecho y decide el orden; el agente propone, el código dispone.

## Requisitos

- Claude Code.
- `python3` (3.9 o superior) en el `PATH`.
- Docker.
- Acceso de git al repositorio privado (SSH con agente o un ayudante de credenciales HTTPS: Claude Code lo clona con sus credenciales).

## Credenciales

La fábrica usa **alias** (`FABRICA_*`) en lugar de los nombres estándar: Claude Code quita `CLAUDE_CODE_OAUTH_TOKEN` del entorno de los comandos de su herramienta Bash, y un `GH_TOKEN` exportado en todo el shell cambiaría el `gh` de todos los días. El lanzador usa cada alias solo si falta el nombre estándar y no lo pasa a `docker` ni al contenedor.

| Servicio | Qué necesita | Variable | Respaldo |
|---|---|---|---|
| Claude | Token de larga duración: `claude setup-token` | `FABRICA_CLAUDE_TOKEN` | `CLAUDE_CODE_OAUTH_TOKEN` |
| GitHub | Token *fine-grained* limitado al repo, con `Contents` y `Pull requests` en lectura y escritura, y con vencimiento. Solo para publicar (sin él, `--no-publish`) | `FABRICA_GH_TOKEN` | `GH_TOKEN` |
| Jira | Herramienta MCP de Atlassian en Claude Code. Sin ella, `/fabrica:lanzar` pide el texto del pedido | — | — |
| GitLab | no soportado: la publicación solo acepta un `origin` de GitHub | — | — |

Reglas comunes: **exporte los alias antes de abrir `claude`**; el comando nunca lee, imprime ni pide un token. No deje el token en el historial, en un archivo del repo ni en el chat (`S-02`): cada guardado lo pide por teclado. Los nombres de servicio de los ejemplos son de muestra; adáptelos.

### macOS (Llavero)

```bash
security add-generic-password -s fabrica-claude-token -a "$USER" -w
security add-generic-password -s fabrica-gh-token -a "$USER" -w
```

En `~/.zshrc`:

```zsh
export FABRICA_CLAUDE_TOKEN="$(security find-generic-password -s fabrica-claude-token -w 2>/dev/null)"
export FABRICA_GH_TOKEN="$(security find-generic-password -s fabrica-gh-token -w 2>/dev/null)"
```

Si el Llavero pide permiso en cada shell, marque «Permitir siempre» para `security`.

### Linux (secret-tool, no probado)

Requiere `libsecret-tools` y un servicio de claves activo (no probado en este repo). `secret-tool store` pide el valor por teclado:

```bash
secret-tool store --label="fabrica claude" service fabrica-claude-token
secret-tool store --label="fabrica github" service fabrica-gh-token
```

En `~/.bashrc` o `~/.zshrc`:

```bash
export FABRICA_CLAUDE_TOKEN="$(secret-tool lookup service fabrica-claude-token 2>/dev/null)"
export FABRICA_GH_TOKEN="$(secret-tool lookup service fabrica-gh-token 2>/dev/null)"
```

### Windows

Lo recomendado es **WSL2**: dentro de la distribución se sigue la sección de Linux. En PowerShell nativo (no probado) se puede guardar el token con el módulo `Microsoft.PowerShell.SecretManagement` y exportarlo en `$PROFILE`; no use `setx`, porque deja el token en el registro de Windows y en el entorno de todos los procesos.

```powershell
Set-Secret -Name fabrica-claude-token
Set-Secret -Name fabrica-gh-token
```

En `$PROFILE` (no probado):

```powershell
$env:FABRICA_CLAUDE_TOKEN = Get-Secret -Name fabrica-claude-token -AsPlainText
$env:FABRICA_GH_TOKEN = Get-Secret -Name fabrica-gh-token -AsPlainText
```

## Inicio rápido

1. Instale el plugin, dentro de Claude Code:

   ```
   /plugin marketplace add fvalenzuela-dev/fv-software-factory
   /plugin install fabrica@fabrica-marketplace
   ```

   No lo combine con `--plugin-dir` sobre la misma carpeta: se cargarían dos `fabrica` y cada hook correría dos veces.

2. Construya la imagen del sandbox una vez. `<installPath>` es el `installPath` de la entrada `fabrica@fabrica-marketplace` en `~/.claude/plugins/installed_plugins.json`:

   ```bash
   docker build -t fabrica-sandbox "<installPath>/sandbox"
   ```

3. Con los alias de «Credenciales» exportados, abra `claude` en el proyecto donde quiere el cambio y lance:

   ```
   /fabrica:lanzar <texto del pedido, #issue o clave de Jira> [--no-publish]
   ```

   El comando arma el pedido, lo valida sin Docker y lanza la corrida en segundo plano; responde con el `run_id`, la URL del visor y cómo ver el estado. Con `#<n>` o la URL de una issue del mismo repo, el PR lleva `Closes #<n>`.

4. Siga la corrida:
   - Visor en vivo: la URL que imprime (`http://127.0.0.1:<puerto>/`).
   - Estado, sin Docker ni token: `python3 sandbox/launch.py estado <run_id>`.
   - Si el host se cae y el contenedor queda vivo: `python3 sandbox/launch.py rescatar <run_id>` (trae la rama y `traces.db`; no necesita token).
   - Ver la rama funcionando: `python3 sandbox/launch.py probar <n.º de PR | rama | run_id>` (o `/fabrica:probar`) la levanta **en su equipo**, en un `git worktree` aparte (`../<repo>.probar/<rama>`, fuera de su repo) y con su propio archivo de entorno, y da su URL en `127.0.0.1`. Su carpeta no cambia de rama ni de contenido y puede seguir trabajando con cambios sin commitear: enlaza en el worktree los archivos ignorados de la raíz, corre allí `install` y `command` y, al terminar, `probar --terminar` apaga solo ese proceso y borra el worktree. **Advertencia:** el código de la rama corre sin aislamiento y con sus credenciales. `--aislado` conserva el contenedor de siempre (sin tokens; `python3 sandbox/launch.py detener <id>` lo apaga). La rama declara cómo en `.fabrica/probar.json`, o `/fabrica:probar` lo propone desde sus manifiestos si falta, lo guarda en `.harness/probar/` y lanza con `--contract <ruta>` (detalle en [`docs/sandbox.md`](./docs/sandbox.md#probar-y-detener)).
   - Si la prueba salió mal: `/fabrica:corregir <n.º de PR | rama | run_id> "<observación>"` (o `/fabrica:probar --mal "<observación>"`, que usa la rama de la prueba en curso) apaga la prueba local y lanza una **corrida de corrección** sobre esa misma rama, sin abrir otra rama ni otro PR.
   - Corrida ya rescatada o tablero del proyecto: `/fabrica:tablero <run_id>` o `/fabrica:tablero`.

5. Para actualizar: `/plugin marketplace update fabrica-marketplace`, `/plugin update fabrica@fabrica-marketplace` y luego `/reload-plugins`. Si cambió `sandbox/Dockerfile`, reconstruya la imagen (paso 2). Al abrir Claude Code la fábrica avisa si hay versión nueva; nunca actualiza por sí sola. No active la actualización automática de Claude Code para este marketplace: con un repo privado necesitaría un token de GitHub en el entorno.

## Cómo funciona una corrida

- El pedido declara su **camino**: **directo** (un `implementer` y un revisor liviano, para cambios chicos y claros) o **completo** (`explorer`, `planner`, `implementer` y dos revisores: `reviewer` y `test-reviewer`).
- El código se desarrolla con **TDD estricto** (`T-12`): commit 🔴 con las pruebas, commit 🟢 con el código. El plan es de una sola etapa, un JSON local en `.harness/planes/<id>-<yyyymmdd>.json` (fuera de git).
- Tras cada agente, Python verifica con git (compuertas, suite, cobertura y evidencia rojo/verde). Un rechazo vuelve al mismo `implementer` (`--resume`) hasta 3 veces; hay topes de gasto y de tiempo.
- Resultado: **aceptada** (push y PR), **no aceptada** (rama y reporte, sin PR: revisión manual, confianza baja, tres rechazos o un tope) o **cortada** (desde fuera, por `Ctrl-C` o por el tiempo). No hay pausas ni espera de una persona; el resumen queda en `docs/tareas/<id>.md`.
- **Corrida de corrección:** un pedido con `continue_branch` continúa una rama existente desde su punta (en vez de crear la suya): las compuertas y los revisores miden solo los commits nuevos, el push va a la misma rama (nunca con force) y, si ya hay un PR abierto para ella, no se abre otro. La corrección tiene su propio id (`<slug>-c<n>`), su resumen y su plan; `/fabrica:corregir` arma el pedido y lo lanza.
- Seguridad: hooks bloquean secretos, bases remotas y la lectura por nombre de los tokens (`S-01` a `S-03`).

## Documentación

- [`AGENTS.md`](./AGENTS.md): catálogo de agentes y skills, reglas de seguridad, contrato de veredicto, TDD y convenciones (fuente única para agentes de IA).
- [`docs/coordinador.md`](./docs/coordinador.md): módulos de `coordinator/` y códigos de salida de `run.py` y `stop.py`.
- [`docs/estado-de-trabajos.md`](./docs/estado-de-trabajos.md): `board.json`, `board.py`, planes, veredictos y cola de trabajo.
- [`docs/trazas.md`](./docs/trazas.md): `traces.db`, consultas, enmascarado de secretos y `capture_trace.py`.
- [`docs/tablero.md`](./docs/tablero.md): `/fabrica:lanzar`, `/fabrica:tablero`, el visor, las estadísticas y el aviso de actualización.
- [`docs/sandbox.md`](./docs/sandbox.md): contenedor, lanzador, experimentos de la Fase 0 y módulos de `sandbox/`.

Estructura del repo: `agents/`, `skills/`, `hooks/` (`hooks.json` y `scripts/`), `commands/`, `board/`, `schemas/`, `coordinator/`, `sandbox/`, `docs/`, `.claude-plugin/` (`plugin.json` y `marketplace.json`), `.github/` (workflow de CI), `AGENTS.md` y este `README.md`.

## Roadmap

La fuente es el backlog de la fábrica (`.harness/backlog.md`, local).

- [x] **Fase 0, sandbox:** contenedor Docker, cortafuegos, rescate de `traces.db` y experimentos E1 a E14.
- [x] **Fase 1, limpieza:** fuera el orquestador, el arquitecto y las pausas; `combine` termina en `reject`; el `planner` entrega un plan JSON de una etapa.
- [x] **Fase 2, coordinación en Python:** `coordinator/` completo (`run_flow`, compuertas, ciclo de revisión con tope de 3 rechazos, topes de gasto y tiempo, resumen, push y PR, `closing` y `versioning`).
- [x] **Fase 3, lanzar en el sandbox:** `sandbox/launch.py` con `--detach`, `estado` y `rescatar`, visor en vivo, plugin `fabrica` con `/fabrica:lanzar` y corrida real contra el juguete (2026-12-11).
- [ ] **Fase 4, opcionales:** agente de retrospectiva, visor con varias corridas, comentario en Jira, «mejor de N».
- [ ] Hooks para hacer cumplir solo lectura (explorer, reviewers) y escritura solo en `.harness/planes/` (planner).
- [ ] Volver a proteger las ramas principales con un hook nuevo (el `S-04` se retiró por falsos positivos).
- [x] Publicar el repositorio git e instalarlo en el equipo.

## Mantenimiento

Para quien mantiene la fábrica.

### Probar cambios locales

Para probar una copia local sin instalarla (no la combine con el plugin instalado), cargue la carpeta con `--plugin-dir`; una función de zsh pone los alias solo en el entorno de `claude`:

```zsh
fabrica() {
  FABRICA_CLAUDE_TOKEN="$(security find-generic-password -s fabrica-claude-token -w)" \
  FABRICA_GH_TOKEN="$(security find-generic-password -s fabrica-gh-token -w)" \
  claude --plugin-dir /ruta/a/fabrica "$@"
}
```

### Pruebas

Las pruebas de toda la suite usan `pytest`; las dependencias de desarrollo están en `requirements-dev.txt`.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest --cov=hooks/scripts --cov=board --cov=coordinator --cov-branch --cov-report=xml
.venv/bin/diff-cover coverage.xml --compare-branch=main --fail-under=80
```

El último comando exige al menos 80 % de cobertura sobre las líneas cambiadas respecto a `main`.

La prueba de punta a punta (`tests/test_coordinator_end_to_end.py`) corre `coordinator/run.py` completo, como subproceso, sobre un repositorio git temporal y con un `claude` simulado (`tests/fake_claude.py`) que se encuentra por `PATH`: sin red, Docker, tokens ni publicación. Cubre el camino directo, el completo y un rechazo repetido (`three_rejections`). Para correrla sola: `.venv/bin/python -m pytest tests/test_coordinator_end_to_end.py -v`. Detalle en [`docs/coordinador.md`](./docs/coordinador.md#pruebas-del-coordinador-punta-a-punta).

El CI ([`.github/workflows/ci.yml`](./.github/workflows/ci.yml)) corre esto mismo en cada PR y en cada push a `main`, con Python 3.9 y 3.12.

### Versión y CHANGELOG

Claude Code solo detecta una actualización si cambia `version` en `.claude-plugin/plugin.json`. Cuando una corrida se **acepta**, el coordinador sube la versión en un commit propio `chore(<ámbito>): versión X.Y.Z` (PARCHE si es `fix`, MENOR si es `feature`; el MAYOR nunca es automático) y pasa lo de `[Sin publicar]` de [`CHANGELOG.md`](./CHANGELOG.md) a una sección con la fecha de hoy. Si no puede (versión no reconocible, manifiestos que no coinciden o `CHANGELOG.md` sin exactamente un `## [Sin publicar]` o con ese apartado sin ninguna entrada), abre el PR igual, lo anota en `docs/tareas/<id>.md` y la versión se sube a mano con SemVer.

## Contribuir

1. Cada componente nuevo se documenta en su archivo y se registra en el catálogo correspondiente (`AGENTS.md` para agentes); el detalle técnico de cada módulo vive en `docs/`. Todo cambio documentable actualiza `README.md`, `AGENTS.md` y el documento de `docs/` afectado (`R-09`).
2. Mantenga los prompts cortos, específicos y con un único propósito.
3. Pruebe localmente con `--plugin-dir` antes de integrar.
