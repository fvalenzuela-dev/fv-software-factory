# prueba-punta-a-punta-claude-simulado

- Resultado: aceptada
- Rama: `feature/prueba-punta-a-punta-claude-simulado`
- Camino: `completo`
- SHA base: `e262d6343f338b808873e67dc9c84bcd1dde2f19`
- HEAD: `f94787edb2874217fe1acb24b9160c1dd220d181`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Prueba de punta a punta del coordinador con un claude simulado`
- Descripción: ``Hoy las pruebas cubren cada módulo de `coordinator/` por separado y, a nivel de proceso (`tests/test_coordinator_run_process.py`), solo los casos de error del arranque de `coordinator/run.py` (pedido inválido, árbol sucio, repo inexistente). No hay ninguna prueba que corra una corrida completa: pedido → rama → agentes → compuertas → revisión → cierre con resumen. Por eso un fallo de cableado entre módulos (por ejemplo el de la versión 0.37.1, donde `review_cycle` fallaba al importarse en Python 3.9 aunque las pruebas de cada pieza pasaban) solo se detecta en una corrida real, que cuesta dinero y tiempo. Se pide agregar una prueba de punta a punta que ejecute `coordinator/run.py` como subproceso sobre un repositorio git temporal, con un `claude` simulado: un ejecutable guionado que el coordinador lanza en lugar del real y que, según el agente que se le pide, hace lo que haría ese agente (el `implementer` crea los commits rojo y verde con la convención del proyecto; los revisores devuelv…[recortado 621]``
- Criterio 1: ``Existe una prueba que ejecuta `coordinator/run.py` como subproceso con un pedido de camino `directo` sobre un repositorio git temporal y un `claude` simulado, y la corrida termina como aceptada: el código de salida es el de corrida aceptada, la rama de trabajo existe con los commits del `implementer` simulado y se escribió el resumen `docs/tareas/<id>.md`.``
- Criterio 2: ``Existe una prueba equivalente con un pedido de camino `completo` (explorer, planner con un plan JSON válido, implementer, reviewer y test-reviewer simulados) que termina como aceptada con las mismas comprobaciones.``
- Criterio 3: ``Existe al menos una prueba de punta a punta de un final no aceptado: el revisor simulado rechaza hasta agotar el tope de devoluciones y la corrida termina como no aceptada con el motivo `three_rejections`, sin publicar.``
- Criterio 4: `Las pruebas no usan red, Docker ni tokens reales, no hacen push ni abren PR, y no dependen de la configuración global de git de la máquina (fijan nombre y correo de prueba).`
- Criterio 5: ``Las pruebas son deterministas y cada una tarda menos de 30 segundos en una máquina de desarrollo; el `claude` simulado vive en `tests/` (o en un ayudante de `tests/`), nunca en `coordinator/` ni en `sandbox/`.``
- Criterio 6: ``Si se reutiliza un mecanismo existente para sustituir al `claude` real, el resumen de la corrida dice cuál; si hizo falta un cambio en `coordinator/`, es mínimo, no cambia el comportamiento con el `claude` real y queda cubierto por pruebas.``
- Criterio 7: `La suite completa pasa en Python 3.9 y 3.12 (el CI del PR queda en verde).`
- Criterio 8: `` `README.md` (sección «Pruebas») o `docs/coordinador.md` menciona la prueba de punta a punta y cómo correrla sola, y `CHANGELOG.md` registra el cambio bajo `[Sin publicar]`. ``

## Qué se hizo
- `test(prueba-punta-a-punta-claude-simulado-E1): 🔴 prueba de punta a punta del coordinador con un claude simulado`
- `test(prueba-punta-a-punta-claude-simulado-E1): 🔴 comprobar el motivo del rechazo en el resumen de la tarea`
- `feat(prueba-punta-a-punta-claude-simulado-E1): 🟢 claude simulado y ayudantes de la prueba de punta a punta`
- `chore(prueba-punta-a-punta-claude-simulado-E1): versión 0.39.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `docs/coordinador.md`
- cambiado: `tests/e2e_support.py`
- cambiado: `tests/fake_claude.py`
- cambiado: `tests/test_coordinator_end_to_end.py`

## Cómo verificarlo
- `python -m pytest tests/test_coordinator_end_to_end.py -v --durations=0`
- `python -m pytest --cov=hooks/scripts --cov=board --cov=coordinator --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=main --fail-under=80`
- `git diff --stat main..HEAD -- coordinator/ sandbox/`

## Observaciones menores
- `reviewer`: `` `R-07`: el literal `"Rama"` va directo en `fact(brief, "Rama")`, mientras que las demás claves son constantes (`FACT_*`). Convendría declarar `FACT_BRANCH = "Rama"` a nivel de módulo, por coherencia — `tests/fake_claude.py:114`. ``
- `reviewer`: `` `R-06`: el mensaje de `ValueError("The planner brief has no plan path or branch.")` es un literal. Al ser código de un doble de prueba está dentro de la excepción, pero podría ir en una constante como `UNKNOWN_AGENT_MESSAGE` — `tests/fake_claude.py:116`. ``
- `reviewer`: `` `PY-02`: los ayudantes `run_job`, `subjects` y `assert_clean_local_run` no tienen type hints. La excepción de `PY-02` solo cubre las funciones de prueba y las fixtures, pero el proyecto ya escribe así sus ayudantes de prueba, por ejemplo en `tests/test_coordinator_run_process.py:21-46` — `tests/test_coordinator_end_to_end.py:31-52`. ``
- `reviewer`: `` `R-10`: el simulado repite las claves de `coordinator/briefs.py:108-129` (`Ruta del plan`, `Ámbito de commits`, `Ronda de corrección`) en vez de importarlas. Que el doble sea independiente es razonable, porque corre como proceso aparte, pero si esas claves cambian en `briefs.py`, la prueba de punta a punta lo detectará como fallo — `tests/fake_claude.py:36-38`. ``
- `test-reviewer`: ``T-06: el determinismo depende de un tope de 25 s por subproceso y de la ausencia de `sleep` (confirmé que no hay `sleep`, `skip` ni `xfail`). Un equipo lento podría agotar el tope, pero el fallo sería visible y no silencioso.``
- `test-reviewer`: ``T-04: la rama `read_calls` sin bitácora no se prueba — `tests/e2e_support.py:125`. Bastaría una prueba de una línea.``
- `test-reviewer`: ``Calidad de las aserciones, sin hallazgos. - Hice el ejercicio mental sobre dos puntos y los dos fallarían: - Si el coordinador dejara de usar `--resume` en las devoluciones, fallaría `[call["resume"] ...] == [False, True, True]`. - Si el ámbito de commits perdiera `-E1`, fallarían las aserciones de `RED_SUBJECT` y `GREEN_SUBJECT` del camino completo. - Las pruebas también comprueban que no hay remoto ni llamadas a `gh`, y que el autor es el de prueba. - No corrí mutación, y eso no fue un hecho medido.``

## Costo
- Gasto: 2.40 USD de 20.00 USD
- Tiempo: 578 s
- Agentes: 5