## Respuesta corta
Los encargos los arma hoy un orquestador a mano; la Fase 2 los escribe Python.

## Hallazgos
- El coordinador lanza a cada agente con `claude -p` — `coordinator/agent_runner.py:23`
- El texto final del agente está en `AgentRun.result.result` — `sandbox/claude_command.py:60`

## Flujo
1. `run_agent()` en `coordinator/agent_runner.py:80` → llama a `claude_args`.
2. `parse_result()` lee la salida.

## Inferencias
- El encargo se arma antes de lanzar al agente, porque el prompt va por stdin.

## Dudas abiertas
- No se confirmó cómo se reintenta un informe ilegible.
