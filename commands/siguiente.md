---
description: Toma el siguiente ítem pendiente de la cola de trabajo (.harness/backlog.md) y lo entrega al orquestador como un pedido nuevo
allowed-tools: Bash(python3:*)
---

Toma **un solo ítem** de la cola del proyecto actual con `backlog.py`:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/board/backlog.py" next
```

Si `${CLAUDE_PLUGIN_ROOT}` no aparece reemplazado por una ruta, busca el `installPath` de `harness@harness-marketplace` en `~/.claude/plugins/installed_plugins.json` y usa `<installPath>/board/backlog.py`.

Según el código de salida:

- **3:** no hay ítems pendientes (si faltaba `.harness/backlog.md`, el script lo creó con un ejemplo comentado). Dilo en una línea, sin tomar nada más.
- **2:** la cola no se pudo leer. Muestra el mensaje del script y no edites `backlog.md` por tu cuenta.
- **0:** imprimió una línea `<número>: <texto>`. Sigue estos pasos:
  1. Define el `<id>` del trabajo: el ticket si el texto lo trae; si no, una descripción corta en kebab-case (ver `AGENTS.md`, "Identificador de trabajo").
  2. Márcalo en curso: `python3 "${CLAUDE_PLUGIN_ROOT}/board/backlog.py" mark --line <número> --status in_progress --id <id>`. Si falla (código 2), muestra el mensaje y **no** tomes el ítem: otra invocación podría tomar el mismo.
  3. Entrega el texto al orquestador como un pedido nuevo del usuario, con las reglas de abajo. Este comando no ejecuta el trabajo por sí mismo.

## Reglas de la cola

- **Un ítem por invocación:** nunca encadenes el siguiente por tu cuenta (quien quiera repetir puede usar `/loop`).
- **El ítem es un pedido nuevo del usuario:** pasa por "Elegir el camino" y por todos los controles de siempre (rama de trabajo, plan o encargo directo, revisión, `R-09`); la cola no se salta nada; usa el `<id>` con que se marcó (el ticket, si el texto lo trae) y el mismo en `job-start`.
- **Si el ítem es ambiguo o pide algo que requiere confirmación** (acciones irreversibles o con efectos externos), pregunta al usuario como con cualquier pedido; mientras tanto queda `[~]`.
- **Al cerrar** (PR abierto o cambio directo aprobado) márcalo hecho: `python3 "${CLAUDE_PLUGIN_ROOT}/board/backlog.py" mark --status done --id <id>` (sin `--line`, busca la única línea `[~]` que termina en `— <id>`; si hay ninguna o más de una, falla con código 2 y no cierra nada. También sirve `--line <número>`, que exige que esa línea termine en `— <id>`: el texto cambió al agregarle el sufijo, así que no se busca por el texto original). Si el trabajo se pausa o se detiene, queda `[~]`.
- Un ítem de `backlog.md` nunca retoma, aprueba ni devuelve un trabajo pausado: eso solo lo decide una persona (carga `harness:paused-job`).
- Si `backlog.py` falla, anótalo como fricción y sigue: la cola es comodidad, no un control.
