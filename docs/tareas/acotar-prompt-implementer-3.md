# acotar-prompt-implementer-3

- Resultado: aceptada
- Rama: `feature/acotar-prompt-implementer-3`
- Camino: `completo`
- SHA base: `458328ba4e72da649a5202d14c7fda8d0c69cbde`
- HEAD: `c78683b91f22b30003821934e128636506744146`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Implementer: actualizar y acotar el prompt`
- Descripción: `Actualizar y acotar el prompt del implementer (agents/implementer.md, hoy 121 líneas), que tiene reglas desactualizadas y pide medir lo que ya mide el coordinador. En la corrida acotar-prompt-planner-20261211-223826, ante una falla previa, el implementer respondió «no corregida» sin commits y numeró su corrección «revisión 2:» cuando correspondía «revisión 1:» (desde D87 las devoluciones de compuertas también cuentan y el k lo da el encargo). Cambios: (1) Fallas previas: antes del 🔴, correr la suite en el estado inicial; si algo ya falla, informarlo en el reporte como «falla previa» (prueba y motivo) sin arreglarla fuera del alcance. (2) Numeración y devoluciones: usar exactamente el k del encargo, también cuando devuelve una compuerta (TDD, archivos sin commitear, suite roja); toda devolución exige al menos un commit nuevo con «revisión <k>:»; si la observación no corresponde, explicarlo en el reporte y agregar lo mínimo justificado (por ejemplo una prueba de caracterización). (3) No …[recortado 938]`
- Issue: #7
- Criterio 1: `agents/implementer.md queda entre 70 y 95 líneas.`
- Criterio 2: `Dice que el k de «revisión <k>:» es el del encargo y vale también para las devoluciones de las compuertas, y que toda devolución exige al menos un commit nuevo.`
- Criterio 3: `Indica correr la suite al empezar e informar las fallas previas en el reporte, sin arreglarlas fuera del alcance.`
- Criterio 4: `Ya no pide medir la cobertura sobre el diff ni menciona «Proyectos sin git» ni la llegada como encargo nuevo.`
- Criterio 5: `Conserva TDD estricto (T-12) con commits 🔴/🟢/🔵 y sus ámbitos, el chequeo previo del rojo (linter y formato), el de reutilización del verde (R-07, R-10), R-09 en el commit verde, git add solo de las rutas de la etapa, el árbol limpio, sin --amend ni rebase, los límites, el encargo directo con sus umbrales y el formato del reporte.`
- Criterio 6: `Las pruebas de tests/test_plugin_docs.py que dependan del texto se ajustan y la suite completa pasa.`
- Criterio 7: `AGENTS.md y README.md quedan al día si describen algo que cambió (R-09).`

## Qué se hizo
- `test(acotar-prompt-implementer-3-E1): 🔴 pruebas del prompt acotado del implementer`
- `feat(acotar-prompt-implementer-3-E1): 🟢 prompt del implementer al día y acotado`
- `test(acotar-prompt-implementer-3-E1): 🔴 revisión 1: exigir la sección Verificación del reporte`
- `feat(acotar-prompt-implementer-3-E1): 🟢 revisión 1: restaurar la sección Verificación del reporte`
- `chore(acotar-prompt-implementer-3-E1): versión 0.19.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `agents/implementer.md`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `wc -l agents/implementer.md`
- `python -m pytest tests/test_plugin_docs.py -q`
- `python -m pytest -q`

## Observaciones menores
- `reviewer`: ``Mi observación sobre el `k` y el `i<k>` quedó corregida en `agents/implementer.md:39`.``
- `reviewer`: ``Quedan dos de mis observaciones menores sin atender, y el implementer explicó por qué. La primera es la aclaración «salvo la etapa si el plan cambió»: no aplica porque el encargo trae `Plan cambió: no`. La segunda es el aviso de tocar una etapa aprobada: no aplica porque hay una sola etapa por corrida. Ninguna de las dos tiene impacto hoy.``
- `reviewer`: ``El prompt quedó justo en el tope de 95 líneas, así que cualquier agregado futuro tendrá que compensar líneas — `agents/implementer.md`.``
- `test-reviewer`: ``Las frases requeridas siguen siendo genéricas (`## Verificación` solo exige que el encabezado exista). No verifica su orden ni el contenido de la viñeta. Es el límite de una prueba estructural — `tests/test_plugin_docs.py:743`.``
- `test-reviewer`: ``Sigue sin haber una prueba semántica de que el `k` vale también para las devoluciones de las compuertas. El implementer decidió no atenderla, y lo acepto por ser una observación menor.``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 4.92 USD de 20.00 USD
- Tiempo: 632 s
- Agentes: 8