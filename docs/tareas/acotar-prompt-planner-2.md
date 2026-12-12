# acotar-prompt-planner-2

- Resultado: aceptada
- Rama: `feature/acotar-prompt-planner-2`
- Camino: `completo`
- SHA base: `9f0cf7298f3ab2c98deea6622daefc5a16655bec`
- HEAD: `ec09e09c34e3fe7858c5f0e195a8248d4eae4323`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Acotar el prompt del planner`
- Descripción: `El prompt de agents/planner.md (191 líneas) es muy extenso y repite lo que ya dicen el esquema del plan y el encargo del coordinador. Queremos acotarlo a unas 90-100 líneas sin perder precisión: 1) reemplazar las tablas 'Primer nivel' y 'La etapa' por una lista compacta que nombre cada clave del esquema (schemas/plan.schema.json ya trae la descripción de cada campo); 2) quitar la lista de las cinco reglas cruzadas del validador de la sección del contrato, dejándolas solo donde ya se repiten (Pruebas y Documentación); 3) quitar los respaldos para cuando el encargo no trae las rutas del esquema y del validador (CLAUDE_PLUGIN_ROOT y el caso 'validador no encontrado'), porque el coordinador siempre las entrega (briefs.planner_brief), y ajustar o quitar las pruebas de tests/test_plugin_docs.py que exigían ese texto; 4) reducir 'Estilo de escritura' a una línea; 5) quitar duplicados ('No implementas nada' repetido, topes de 8 archivos y 400 líneas repetidos, la línea de cobertura 80 %). Cons…[recortado 348]`
- Criterio 1: `agents/planner.md queda entre 90 y 110 líneas y ya no contiene las tablas 'Primer nivel' ni 'La etapa', pero nombra entre comillas invertidas cada clave obligatoria del esquema del plan.`
- Criterio 2: `agents/planner.md ya no menciona CLAUDE_PLUGIN_ROOT ni el caso 'validador no encontrado', y sigue indicando validar el plan con schema_check.py usando las rutas absolutas del encargo.`
- Criterio 3: `La sección 'Estilo de escritura' queda en una sola línea y los topes de 8 archivos y 400 líneas aparecen una sola vez en el prompt.`
- Criterio 4: `agents/planner.md conserva los tres motivos de blockers, la definición de tests.cases, critical y load, los criterios de aceptación concretos con documentación, el ejemplo JSON (válido según schema_check) y la respuesta de una sola línea.`
- Criterio 5: `Las pruebas de tests/test_plugin_docs.py que exigían el texto de respaldo se ajustan o se quitan, y la suite completa (python -m pytest) pasa en verde.`
- Criterio 6: `Documentación al día: AGENTS.md y README.md se actualizan si describen algo que cambió, o el resumen explica por qué no hacía falta.`

## Qué se hizo
- `test(acotar-prompt-planner-2-E1): 🔴 fijar la forma acotada del prompt del planner`
- `feat(acotar-prompt-planner-2-E1): 🟢 acotar el prompt del planner`

## Archivos
- cambiado: `CHANGELOG.md`
- cambiado: `agents/planner.md`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `python -m pytest tests/test_plugin_docs.py -q`
- `python -m pytest -q`
- `wc -l agents/planner.md (entre 90 y 110)`
- `grep -c 'CLAUDE_PLUGIN_ROOT' agents/planner.md (0)`
- `git log --oneline <base>..HEAD muestra test(acotar-prompt-planner-2-E1): 🔴 antes de feat(acotar-prompt-planner-2-E1): 🟢`

## Observaciones menores
- `reviewer`: ``La regla que une `tests.load` con `tests.types` quedó implícita. El texto anterior decía "`types` incluye `load` y aquí defines los umbrales". El nuevo solo dice que `load` define los umbrales "si el endpoint es crítico" y que vale `null` si no, sin decir que `load` con umbrales exige `load` en `types` (ni al revés). `schema_check` lo detecta y el `planner` tiene un reintento, así que no bloquea. Bastaría con agregar "(y `types` incluye `load`)" — `agents/planner.md:36`.``
- `reviewer`: ``Se perdió la frase "Un bug corregido exige `regression`". Está cubierta por `T-03` en `testing-standards`, que se precarga, pero era un recordatorio útil — `agents/planner.md:36`.``
- `reviewer`: `` `test_planner_validates_with_the_paths_of_the_brief` es una prueba de caracterización: ya pasaba en el 🔴, y el `implementer` lo declaró así. Que esté justificada lo juzga el `test-reviewer` — `tests/test_plugin_docs.py`. ``
- `test-reviewer`: ``Test mental: si `agents/planner.md` recupera las cinco reglas cruzadas, el "No implementas nada" repetido o la línea de cobertura del 80 %, ninguna prueba falla. El criterio de aceptación las pide fuera, pero las pruebas solo fijan el largo, los respaldos de rutas, las tablas, el estilo y los topes — `tests/test_plugin_docs.py`.``
- `test-reviewer`: ``Test mental: nada fija que sigan los tres motivos de `blockers` ni la definición de `critical`/`load` con sus umbrales. Una regresión de contenido pasaría mientras el largo se mantenga entre 90 y 110 — `tests/test_plugin_docs.py`.``
- `test-reviewer`: `El rango de 90–110 líneas se pasa por poco en el extremo alto (109). Cualquier adición de 2 líneas rompería la prueba. Es un comportamiento intencional del plan.`
- `test-reviewer`: `No pude leer la evidencia del 🔴 completa (el bloque llegó recortado). Verifiqué por mi cuenta que las 6 pruebas nuevas fallan en el 🔴, así que la conclusión no depende de ella.`

## Costo
- Gasto: 2.85 USD de 50.00 USD
- Tiempo: 456 s
- Agentes: 5