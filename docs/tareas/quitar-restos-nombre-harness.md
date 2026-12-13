# quitar-restos-nombre-harness

- Resultado: aceptada
- Rama: `fix/quitar-restos-nombre-harness`
- Camino: `directo`
- SHA base: `84aa8934d1543bddcf910e7e114de0f25a04d6c2`
- HEAD: `400b507c9eb4fe1fd2d06a46c95a9c09197cb762`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Quitar restos del nombre anterior del plugin (harness → fabrica)`
- Descripción: ``Issue #83 de GitHub (fvalenzuela-dev/fv-software-factory). El plugin hoy se llama `fabrica`, pero quedan menciones al nombre anterior que confunden a quien lee: `docs/sandbox.md` dice `harness:planner` en dos lugares (la fila del experimento E6 y el párrafo que describe `sandbox/experiments.py`), donde hoy corresponde `fabrica:planner`; y en `.claude-plugin/plugin.json` la `description` empieza con «Harness de desarrollo» y las `keywords` incluyen `harness`. Hay que corregir esas menciones y reescribir la `description` del manifiesto para que describa la fábrica (como referencia, `.claude-plugin/marketplace.json` ya la describe como «Fábrica de software: sub-agentes, coordinador, reglas de código y pruebas, lanzador en contenedor y hooks de seguridad.»). Además, sumar `harness:planner` a la lista de frases prohibidas de `tests/test_plugin_docs.py`, que hoy no lo detecta. No se renombra la carpeta de estado `.harness/` ni la variable `HARNESS_TRACES`, y no se reescribe la historia (`CHA…[recortado 60]``
- Issue: #83
- Criterio 1: `` `grep -n "harness:planner" docs/sandbox.md` no devuelve nada: las menciones vigentes dicen `fabrica:planner`. ``
- Criterio 2: ``La `description` de `.claude-plugin/plugin.json` ya no empieza con «Harness de desarrollo» y describe la fábrica de software; el archivo sigue siendo JSON válido y `name` sigue siendo `fabrica`.``
- Criterio 3: ``Las `keywords` de `.claude-plugin/plugin.json` no incluyen `harness`.``
- Criterio 4: `` `tests/test_plugin_docs.py` tiene una prueba que falla si `harness:planner` vuelve a aparecer en la documentación vigente, escrita primero en rojo (falla antes de corregir `docs/sandbox.md`). ``
- Criterio 5: ``No cambian la carpeta `.harness/`, la variable `HARNESS_TRACES`, las secciones ya publicadas de `CHANGELOG.md` ni `docs/tareas/`.``
- Criterio 6: `La suite completa pasa.`

## Qué se hizo
- `test(quitar-restos-nombre-harness): 🔴 prohibir harness:planner y nombre viejo en el manifiesto`
- `fix(quitar-restos-nombre-harness): 🟢 quitar restos del nombre harness en sandbox.md y plugin.json`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `docs/sandbox.md`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `` `grep -n "harness:planner" docs/sandbox.md` no devuelve nada: las menciones vigentes dicen `fabrica:planner`. ``
- ``La `description` de `.claude-plugin/plugin.json` ya no empieza con «Harness de desarrollo» y describe la fábrica de software; el archivo sigue siendo JSON válido y `name` sigue siendo `fabrica`.``
- ``Las `keywords` de `.claude-plugin/plugin.json` no incluyen `harness`.``
- `` `tests/test_plugin_docs.py` tiene una prueba que falla si `harness:planner` vuelve a aparecer en la documentación vigente, escrita primero en rojo (falla antes de corregir `docs/sandbox.md`). ``
- ``No cambian la carpeta `.harness/`, la variable `HARNESS_TRACES`, las secciones ya publicadas de `CHANGELOG.md` ni `docs/tareas/`.``
- `La suite completa pasa.`

## Observaciones menores
- `reviewer`: ``Queda una mención vigente del nombre anterior: `docs/sandbox.md:130` (experimento E3) dice `harness:implementer`. El código lanza el agente con el prefijo del plugin vigente, que hoy es `fabrica` (`sandbox/experiments.py:80-82`, `claude_command.plugin_agent`). El pedido no la nombraba, pero es el mismo tipo de resto. Conviene cambiarla a `fabrica:implementer` y sumar `"harness" + ":implementer"` y `"harness" + ":explorer"` a `RENAMED_PLUGIN_FORBIDDEN_PHRASES` en otro cambio.``
- `reviewer`: ``Cambiar `harness:explorer` por `fabrica:explorer` en la fila E6 va un poco más allá de lo pedido, pero es coherente con el objetivo del issue y no tiene riesgo.``
- `reviewer`: ``Prueba existente modificada (`tests/test_plugin_docs.py`): solo se amplía la lista de frases prohibidas y se agrega una prueba. Ninguna prueba queda debilitada.``
- `reviewer`: ``El linter no se pudo correr porque `ruff` no está en el entorno. Las líneas nuevas cumplen a simple vista `R-01`, `R-05` y `R-07`: constantes a nivel de módulo y nombres en inglés.``

## Problemas del cierre
- `No se subió la versión: CHANGELOG.md: no tiene entradas bajo '## [Sin publicar]'`

## Pruebas existentes modificadas o borradas
- `tests/test_plugin_docs.py`

## Costo
- Gasto: 0.60 USD de 20.00 USD
- Tiempo: 458 s
- Agentes: 2