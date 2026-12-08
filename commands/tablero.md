---
description: Abre el tablero en vivo de las corridas de la fábrica, o la copia rescatada de una corrida con /harness:tablero <run_id>, en http://127.0.0.1 (servidor local con lista blanca; nunca expone traces.db ni los planes)
argument-hint: "[run_id]"
allowed-tools: Bash(python3:*)
---

Publica el tablero del proyecto actual ejecutando `board.py`:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/board/board.py" dashboard
```

Si la persona pasó un `<run_id>` (`$ARGUMENTS`), ábrele la copia rescatada de esa corrida (`.harness/corridas/<run_id>/traces.db`) en vez del tablero vivo: agrega `--run <run_id>` al comando (`dashboard --run <run_id>`). El script valida el nombre y exige que la copia exista (si no, sale con `2`); el servidor que imprime usa `--traces <ruta>` en lugar de `--root`: sirve esa sola base en solo lectura, sin `board.json` ni veredictos. Nunca armes tú la ruta ni pases otro archivo.

Si `${CLAUDE_PLUGIN_ROOT}` no aparece reemplazado por una ruta, busca el `installPath` de `harness@harness-marketplace` en `~/.claude/plugins/installed_plugins.json` y usa `<installPath>/board/board.py`.

El script (sin `--run`) prepara `.harness/` y no copia ningún archivo; con `--run` no crea nada. En ambos casos imprime dos líneas: el comando del servidor y la URL. Según el código de salida:

- **0:** ejecuta la primera línea impresa (el comando `python3 -I -u …/board/trace_server.py --root … --port …`) tal cual, con `run_in_background`; ya escucha solo en `127.0.0.1` (nunca pasas `--bind all`: es solo para el contenedor del sandbox) y sirve únicamente una lista blanca de archivos de `.harness` más la API de trazas (nunca `traces.db` ni los planes). Nunca lo reemplaces por `http.server` ni sirvas la raíz del proyecto u otra carpeta: expondría archivos con secretos (`S-01`). Espera unos segundos y revisa la salida del servidor: el arranque no imprime nada, así que, si no aparece un error, el servidor arrancó; responde en una línea con la URL (la segunda línea impresa) y que se detiene terminando esa tarea en segundo plano (`/tasks`) o cerrando la sesión.
- **Puerto ocupado** (el servidor termina con `Cannot listen on 127.0.0.1:<puerto>`): dilo en una línea y vuelve a ejecutar el script con `--port <otro>` (entre 1024 y 65535, por ejemplo 8766); no matas procesos ajenos.
- **2:** el puerto no es válido, falta el servidor del plugin o no se pudo crear `.harness/`. Muestra el mensaje del script y no modifiques nada por tu cuenta.
