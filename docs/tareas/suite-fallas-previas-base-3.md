# suite-fallas-previas-base-3

- Resultado: aceptada
- Rama: `feature/suite-fallas-previas-base-3`
- Camino: `completo`
- SHA base: `df344f304d28c507f7f8292d1d1efd83b510c962`
- HEAD: `ddf73bf051742a47acfacfb1623d7800e410ccd4`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Coordinador: no devolver al implementer por fallas de la suite que ya estaban en la base`
- Descripción: ``Issue #6 de GitHub (https://github.com/kuroroluzbell/fv-software-factory/issues/6). ## Qué La compuerta de la suite (`gates.check_suite`, que llama `coordinator/review_cycle.py`) devuelve el trabajo al `implementer` cuando la suite falla en `HEAD`, aunque la prueba que falla **ya fallaba en el SHA base**, antes de que el agente tocara nada. Debe comparar con la base y no cobrar al `implementer` esas fallas previas. ## Por qué En la corrida `acotar-prompt-planner-20261211-223826`, `tests/test_coordinator_stop_process.py` fallaba porque el contenedor no tenía `ps` (lo arregló el PR #3). El `implementer` hizo bien su etapa, pero: 1. `check_suite` dio `return` («La suite falla en HEAD»). 2. El `implementer` diagnosticó que la falla era previa y no hizo commits; `check_tdd` lo devolvió por no tener commits de la ronda. 3. A la tercera devolución la corrida terminó como no aceptada (`three_rejections`). Una falla del entorno o del repo, ajena a la etapa, hizo fracasar una corrida corre…[recortado 795]``
- Criterio 1: `Con una prueba que ya falla en base_sha y una etapa que no agrega fallas, check_suite da friction (no return) y la corrida llega a la revisión.`
- Criterio 2: `Con una falla nueva en HEAD que no estaba en la base, check_suite sigue dando return.`
- Criterio 3: `Si la suite de la base no se puede medir (not_measured), el comportamiento es el actual.`
- Criterio 4: `evidence.measure_suite informa qué pruebas fallan (por ejemplo con --junitxml), no solo el estado red.`
- Criterio 5: `La suite de la base se mide una sola vez por corrida, antes del primer implementer y en los dos caminos, y se reutiliza para la cobertura de referencia.`
- Criterio 6: `Los encargos del implementer (briefs.implementer_brief) y del test-reviewer informan las fallas previas como dato.`
- Criterio 7: `El resumen de la corrida (docs/tareas/<id>.md) lista las fallas previas, no atribuibles a la etapa, cuando las hay.`
- Criterio 8: `Hay pruebas unitarias nuevas en tests/test_coordinator_gates.py, tests/test_coordinator_evidence.py y tests/test_coordinator_review_cycle.py, y la suite completa pasa.`
- Criterio 9: `AGENTS.md y README.md quedan al día (R-09).`

## Qué se hizo
- `test(suite-fallas-previas-base-3-E1): 🔴 la compuerta de la suite compara con las fallas de la base`
- `test(suite-fallas-previas-base-3-E1): corrige las posiciones del bloque en las pruebas de fallas previas de briefs`
- `test(suite-fallas-previas-base-3-E1): 🔴 la base se mide siempre y una vez: ajusta los conteos de medidas del ciclo`
- `feat(suite-fallas-previas-base-3-E1): 🟢 la compuerta de la suite no cobra las fallas que ya estaban en la base`

## Archivos
- cambiado: `AGENTS.md`
- cambiado: `README.md`
- cambiado: `agents/implementer.md`
- cambiado: `agents/test-reviewer.md`
- cambiado: `coordinator/briefs.py`
- cambiado: `coordinator/evidence.py`
- cambiado: `coordinator/gates.py`
- cambiado: `coordinator/review_cycle.py`
- cambiado: `coordinator/review_round.py`
- cambiado: `coordinator/summary.py`
- cambiado: `tests/test_coordinator_briefs.py`
- cambiado: `tests/test_coordinator_evidence.py`
- cambiado: `tests/test_coordinator_gates.py`
- cambiado: `tests/test_coordinator_review_cycle.py`
- cambiado: `tests/test_coordinator_review_round.py`
- cambiado: `tests/test_coordinator_summary.py`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `python -m pytest tests/test_coordinator_evidence.py tests/test_coordinator_gates.py tests/test_coordinator_review_cycle.py tests/test_coordinator_review_round.py tests/test_coordinator_briefs.py tests/test_coordinator_summary.py tests/test_plugin_docs.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `mutmut sobre una copia de coordinator/gates.py y coordinator/evidence.py, con runner tests/test_coordinator_gates.py y tests/test_coordinator_evidence.py (PY-07)`

## Observaciones menores
- `reviewer`: ``R-10: `_one_line_ids` repite en pequeño la normalización de `run_log.one_line` (`split()` + `join`), sin limpiar ni enmascarar. Lo justifica el ciclo de imports (`run_log` importa `gates`) y es una coincidencia trivial de una línea. Los motivos se limpian después al entrar en la traza (`redact_detail`) y en los bloques de datos de los encargos — `coordinator/gates.py:482`.``
- `reviewer`: ``El plan nombraba `tests/review_support.py` y no se tocó. Se justifica porque `FakeMeasures` ya separa la base (`base=None` → `reference`) de `HEAD` y registra `suite_calls` — `tests/review_support.py:356`.``
- `reviewer`: ``Ahora la medición de la base también corre en el camino directo y en el completo sin `test-reviewer`. Un `GitError` del worktree al arrancar termina la corrida como `gate_failed` antes del primer `implementer`, algo que antes no pasaba en esos casos. Además consume tiempo del tope total. Es un riesgo aceptado en el plan — `coordinator/review_cycle.py:375`.``
- `reviewer`: ``El commit `33da583` (`test(...)` sin 🔴, entre dos rojos) corrige posiciones en las pruebas del rojo, así que no es una prueba de caracterización. Que la evidencia TDD sea válida lo juzga el `test-reviewer`.``
- `reviewer`: ``No se midió la mutación de `evidence.py` (`failed_tests`, `_read_failures`), aunque el plan la pedía en `stage.verification`. Queda para el `test-reviewer` (`T-11`, `PY-07`).``
- `test-reviewer`: ``No medí la mutación de `review_cycle.py`, `briefs.py` ni `summary.py`. Las pruebas de esos archivos son directas y de aserción, pero no tengo un puntaje de esos archivos.``
- `test-reviewer`: ``El implementer no corrió `tests/test_sandbox_launch_process.py` por tiempo. La suite del coordinador en `HEAD` quedó verde, así que no afecta el veredicto.``
- `test-reviewer`: ``No hay `ruff` en el entorno, por lo que el linter no se ejecutó. Eso lo cubre el `reviewer`.``

## Costo
- Gasto: 5.18 USD de 20.00 USD
- Tiempo: 1379 s
- Agentes: 5