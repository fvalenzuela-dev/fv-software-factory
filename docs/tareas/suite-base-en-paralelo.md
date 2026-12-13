# suite-base-en-paralelo

- Resultado: aceptada
- Rama: `feature/suite-base-en-paralelo`
- Camino: `completo`
- SHA base: `d46be826b128e4afe5b5f3ae7ae0a0bae1ae1518`
- HEAD: `14a1a689b37c87708ea935e2231890e8a019d558`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Coordinador: medir la suite base en paralelo con el explorer y el planner`
- Descripción: `El coordinador mide la suite completa en el SHA base (paso suite_base, coordinator/review_cycle.py, tools.measure_suite(root, base_sha, None, measure_timeout_s)) después del explorer y el planner y antes del primer implementer. En este repo tarda ~67 s (corrida visor-cajas-agente-con-color-20261212-171847) y en ese tramo no corre ningún agente: el visor lo muestra como «Python (otro)». Propuesta: en el camino completo, lanzar la medición de la base en segundo plano al empezar la corrida (después de start_branch, que fija base_sha, en run_flow o donde corresponda), en paralelo con el explorer y el planner, y esperar su resultado solo antes de lanzar al implementer; el ciclo recibe el SuiteReport ya medido (o un futuro) en vez de medir él. En el camino directo (sin explorer ni planner) se comporta como hoy. La medición usa un worktree temporal (git_client.temporary_worktree) que no debe chocar con el explorer y el planner (que son de solo lectura y corren en el clon de trabajo). Un fin t…[recortado 312]`
- Issue: #65
- Criterio 1: `En el camino completo la medición de la suite en base_sha empieza antes de lanzar al explorer y corre en paralelo con el explorer y el planner; el implementer se lanza solo cuando terminó y recibe las mismas fallas previas y cobertura de referencia que hoy.`
- Criterio 2: `En el camino directo el orden y el resultado no cambian.`
- Criterio 3: `Un fin temprano (plan inválido, bloqueado, planner fallido, corte, topes, excepción) no deja procesos de pytest ni worktrees temporales vivos y no espera la medición más de lo necesario.`
- Criterio 4: `El paso suite_base sigue registrándose en traces.db con su inicio y duración reales.`
- Criterio 5: `Los topes de tiempo (agent_timeout_s y total_timeout_s) se siguen respetando, incluida la espera de la medición.`
- Criterio 6: `Pruebas en tests/test_coordinator_review_cycle.py, tests/test_coordinator_run_flow.py o donde corresponda cubren el paralelismo, la espera antes del implementer y la limpieza en los fines tempranos; la suite completa pasa.`
- Criterio 7: `docs/coordinador.md queda al día (R-09).`

## Qué se hizo
- `test(suite-base-en-paralelo-E1): 🔴 medir la suite base en segundo plano`
- `feat(suite-base-en-paralelo-E1): 🟢 medir la suite base en segundo plano`
- `test(suite-base-en-paralelo-E1): ajustar dobles de las pruebas (SIGKILL libera el runner; hilo real fuera de run_flow)`
- `chore(suite-base-en-paralelo-E1): versión 0.37.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `coordinator/base_suite.py`
- cambiado: `coordinator/review_cycle.py`
- cambiado: `coordinator/run_flow.py`
- cambiado: `docs/coordinador.md`
- cambiado: `tests/review_support.py`
- cambiado: `tests/test_coordinator_base_suite.py`
- cambiado: `tests/test_coordinator_review_cycle.py`
- cambiado: `tests/test_coordinator_run_flow.py`

## Cómo verificarlo
- `python -m pytest tests/test_coordinator_base_suite.py tests/test_coordinator_review_cycle.py tests/test_coordinator_run_flow.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`

## Observaciones menores
- `reviewer`: ``Las palabras "de ese reporte" están repetidas en la entrada de `review_cycle.py` ("De ese reporte de ese reporte salen…") — `docs/coordinador.md:320`.``
- `reviewer`: ``La lista de pruebas nuevas de `run_flow` no incluye una que verifique por nombre la cancelación en el fin normal (ciclo terminado). El `finally` la cubre por construcción, pero conviene que el `test-reviewer` confirme que el fixture `background` lo comprueba — `tests/test_coordinator_run_flow.py`.``
- `reviewer`: ``Hay un tercer commit, solo de pruebas, posterior al 🟢 y sin 🔴 propio ("ajustar dobles"). No es una regla `R-XX` y la compuerta `tdd` dio `pass`; su encaje con `T-12` lo juzga el `test-reviewer`.``
- `test-reviewer`: ``T-06: varias pruebas de `base_suite` usan `threading.Timer(0.1, …)` y esperas con timeouts reales (`JOIN_S` = 5 s). Son acotadas y hay hilos de por medio, pero el `Timer` deja ventana de carrera. Mejor liberar con un evento disparado desde el doble, como ya se hizo en `test_cancel_sends_term_and_then_kill_to_the_registered_group`. Afecta a `tests/test_coordinator_base_suite.py` en `test_the_runner_of_a_cancelled_suite_does_not_call_the_real_runner_and_times_out` y `test_a_cancelled_measure_leaves_the_step_as_failed`.``
- `test-reviewer`: `T-01: la cobertura global bajó de 99,6 % a 99,59 %. Es ruido de redondeo, con la cobertura del diff en 98 %.`
- `test-reviewer`: `` `coordinator/base_suite.py:120,153,155`: líneas sin cubrir (`wait` con `_report` no nulo tras el hilo, y la rama de `SIGKILL` en `register` con cancelación concurrente). Una prueba de la carrera `register`/`cancel` cerraría el hueco. ``
- `test-reviewer`: `` `tests/test_coordinator_base_suite.py:241,265`: son líneas de los dobles de prueba, el `raise RuntimeError` y el `return` de un doble. Pueden simplificarse. ``

## Costo
- Gasto: 2.70 USD de 20.00 USD
- Tiempo: 795 s
- Agentes: 5