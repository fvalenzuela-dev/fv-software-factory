---
description: Instala la status line del harness (modelo, carpeta, rama, contexto, gasto y límites de uso) en la configuración de Claude Code
allowed-tools: Bash(python3:*)
---

Instala la status line del harness ejecutando su instalador:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/statusline/install_statusline.py"
```

Si `${CLAUDE_PLUGIN_ROOT}` no aparece reemplazado por una ruta, busca el `installPath` de `harness@harness-marketplace` en `~/.claude/plugins/installed_plugins.json` y usa `<installPath>/statusline/install_statusline.py`.

Según el código de salida:

- **0:** quedó instalada. Dilo en una línea; si el mensaje avisa que falta `jq`, repite ese aviso.
- **1:** ya hay otra status line configurada. Muestra cuál y pregunta si se reemplaza. Solo con un sí, vuelve a ejecutar el instalador agregando `--force`.
- **2:** `settings.json` no se pudo leer. Muestra el mensaje del instalador y no modifiques el archivo por tu cuenta.
