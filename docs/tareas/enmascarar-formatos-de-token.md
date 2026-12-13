# enmascarar-formatos-de-token

- Resultado: aceptada
- Rama: `fix/enmascarar-formatos-de-token`
- Camino: `completo`
- SHA base: `cef1c09c9e26a31cfea24d1652d8fe257f81cd85`
- HEAD: `c6f86af6fa250d83b6213ce421ae013ffb9ba4bd`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Trazas: enmascarar formatos comunes de token que hoy no se reconocen`
- Descripción: `board/traces_redact.py enmascara llaves privadas, llaves de AWS, tokens de GitHub, valores sk-, cabeceras Bearer, pares nombre=valor con nombre sensible y credenciales en URL, pero no reconoce otros formatos comunes: JWT (tres tramos base64 que empiezan con eyJ), Slack (xoxb-, xoxp-, xoxa-), Stripe (sk_live_, rk_live_; hoy solo se cubre el guion, no el guion bajo), Google (AIza...), npm (npm_...), GitLab (glpat-...) y la cabecera Authorization: Basic. Un token de esos tipos quedaría legible en traces.db, contra la regla S-01 para las trazas. Hay que sumar esos patrones manteniendo el presupuesto de trabajo acotado y la garantía de que el enmascarado nunca lanza, y confirmar si los eventos que escribe board.py (record_trace_event) pasan por el enmascarado.`
- Issue: #90
- Criterio 1: `board/traces_redact.py enmascara JWT, tokens de Slack (xoxb-, xoxp-, xoxa-), Stripe (sk_live_, rk_live_), Google (AIza...), npm (npm_...), GitLab (glpat-...) y la cabecera Authorization: Basic.`
- Criterio 2: `tests/test_traces_redact.py tiene al menos una prueba por formato nuevo, con valores falsos (nunca reales), que comprueba que el valor no queda legible tras enmascarar.`
- Criterio 3: `Hay pruebas de que no se enmascara texto normal parecido (por ejemplo palabras que empiezan con 'npm' o 'eyJ' sin forma de token, o 'Authorization' sin credencial).`
- Criterio 4: `El enmascarado sigue sin lanzar excepciones ante entradas arbitrarias y conserva su presupuesto de trabajo acotado (las pruebas existentes de esos límites siguen pasando).`
- Criterio 5: `Se verifica si los eventos que escribe board.py con record_trace_event pasan por traces_redact; si no pasan, se hacen pasar, con una prueba que lo demuestre.`
- Criterio 6: `docs/trazas.md (sección de trazas y secretos) lista los formatos nuevos que se enmascaran.`
- Criterio 7: `La suite completa de pruebas pasa.`

## Qué se hizo
- `test(enmascarar-formatos-de-token-E1): 🔴 formatos nuevos de token y enmascarado en board`
- `test(enmascarar-formatos-de-token-E1): 🔴 corrige el largo de la llave de Google de ejemplo`
- `feat(enmascarar-formatos-de-token-E1): 🟢 enmascara formatos nuevos de token y los eventos de board`
- `chore(enmascarar-formatos-de-token-E1): versión 1.0.1`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `board/board.py`
- cambiado: `board/traces_redact.py`
- cambiado: `coordinator/run_trace.py`
- cambiado: `docs/trazas.md`
- cambiado: `tests/test_board_traces.py`
- cambiado: `tests/test_coordinator_run_trace.py`
- cambiado: `tests/test_traces_redact.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_redact.py tests/test_board_traces.py`
- `python -m pytest tests -k "run_trace or trace"`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`

## Observaciones menores
- `reviewer`: ``El patrón de Stripe también enmascara `sk_test_` y `rk_test_` (lo comprobé a mano), pero ninguna prueba lo cubre y `docs/trazas.md` solo menciona `sk_live_` y `rk_live_`. Convendría agregar el caso `_test_` a `STRIPE_KEYS` y a la documentación — `board/traces_redact.py:64`, `docs/trazas.md:15`.``
- `reviewer`: `` `GITLAB_TOKEN` está definido igual en dos módulos de prueba. Lo permite la excepción de `R-10` para pruebas, así que solo lo anoto — `tests/test_board_traces.py:24`, `tests/test_traces_redact.py:37`. ``
- `reviewer`: ``Ahora `record_trace_event` enmascara el `detail` antes de comprobar si existe la base, así que lo enmascara aunque el evento se descarte después. El costo es mínimo y no hace falta cambiarlo — `board/board.py:700-703`.``
- `test-reviewer`: ``T-12: 9 pruebas nuevas pasan en el rojo (7 textos benignos y 2 de rendimiento con entradas hostiles) y el informe del `implementer` solo justifica `test_step_detail_keeps_a_single_trim_marker`. Son guardas contra falsos positivos y regresión de rendimiento que no pueden fallar antes de agregar los patrones. Conviene declararlas como caracterización — `tests/test_traces_redact.py`.``
- `test-reviewer`: ``El `implementer` no anotó el SHA del commit de corrección del rojo (`9fb339e`). Es solo un dato de trazabilidad en el informe.``
- `test-reviewer`: ``No pude revisar el detalle de las pruebas de `tests/test_coordinator_run_trace.py` fuera del diff: la evidencia del rojo llegó recortada. Tomé como válidas las líneas marcadas `válida` y `pasó` visibles.``

## Pruebas existentes modificadas o borradas
- `tests/test_board_traces.py`
- `tests/test_coordinator_run_trace.py`
- `tests/test_traces_redact.py`

## Costo
- Gasto: 1.93 USD de 20.00 USD
- Tiempo: 547 s
- Agentes: 5