# rutas-protegidas-y-pruebas-existentes

- Resultado: aceptada
- Rama: `feature/rutas-protegidas-y-pruebas-existentes`
- Camino: `completo`
- SHA base: `e262d6343f338b808873e67dc9c84bcd1dde2f19`
- HEAD: `0cb0a807c886634c55d8f09dbfb7d49cb944354a`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Rutas protegidas y aviso de pruebas existentes modificadas`
- Descripción: ``Hoy el `implementer` puede modificar cualquier archivo del repo, incluidos los que definen las reglas con que se evalúa su propio trabajo: las pruebas que ya existían, la configuración de las pruebas y el workflow del CI. Un agente puede dejar la suite en verde debilitando una prueba antigua o bajando un umbral en vez de corregir su código, y hoy eso solo lo detiene el `reviewer` si lo nota. La compuerta de rutas (`coordinator/gates.py`, `check_paths`) ya falla por la carpeta de estado, `.git`, secretos y enlaces, y avisa de archivos de código fuera del plan, pero las pruebas y la configuración no entran en ninguna lista. Se piden dos cosas, tomando la idea de los archivos protegidos de disler/super-simple-software-factory («ningún agente edita la maquinaria que lo evalúa»). (A) Rutas protegidas, en código: una lista fija de rutas que definen las reglas (`.github/workflows/`, `pytest.ini`, `.coveragerc`, `tox.ini`); si el diff `<base>..HEAD` toca alguna y el pedido no la autoriza, la c…[recortado 1284]``
- Criterio 1: `` `schemas/request.schema.json` acepta el campo opcional `allow_protected_paths` (lista de textos no vacíos) y `coordinator/request.py` lo valida: rechaza rutas absolutas, rutas con `..` y valores que no sean texto; un pedido sin el campo sigue siendo válido. ``
- Criterio 2: ``Con un diff que modifica, crea o borra un archivo bajo `.github/workflows/`, o `pytest.ini`, `.coveragerc` o `tox.ini`, y un pedido sin `allow_protected_paths`, la compuerta de rutas devuelve `return` con un mensaje en español que nombra cada archivo protegido tocado.``
- Criterio 3: ``Con el mismo diff y un pedido cuyo `allow_protected_paths` incluye esa ruta o un prefijo de carpeta que la contiene, la compuerta no devuelve nada por ese archivo.``
- Criterio 4: ``La devolución por ruta protegida cuenta como una devolución del ciclo (tope de 3, D87) y llega al `implementer` reanudado como las demás devoluciones de compuerta.``
- Criterio 5: ``Las rutas protegidas son una constante con nombre en un solo lugar; las reglas que ya existían en `check_paths` (carpeta de estado, `.git`, secretos, enlaces, archivos fuera del plan) no cambian su comportamiento y sus pruebas siguen pasando.``
- Criterio 6: ``El coordinador calcula la lista de archivos de prueba que existían en el SHA base y fueron modificados o borrados en `<base>..HEAD`, usando la clasificación existente de `board.classify_path`; un archivo de prueba nuevo no aparece en la lista.``
- Criterio 7: ``Si esa lista no está vacía, el encargo del `reviewer` y el del `test-reviewer` la incluyen como un dato con nombre (constante en `coordinator/briefs.py`) y los prompts `agents/reviewer.md` y `agents/test-reviewer.md` dicen qué hacer con ella: juzgar cada archivo y marcar como `[bloqueante]` una prueba debilitada sin que el pedido lo justifique. Si la lista está vacía, el encargo no cambia.``
- Criterio 8: ``El resumen de la corrida (`docs/tareas/<id>.md`) lista las pruebas existentes modificadas o borradas cuando las hay.``
- Criterio 9: `` `commands/lanzar.md` documenta `allow_protected_paths` y dice que solo se llena cuando el texto del pedido pide explícitamente cambiar el CI o la configuración de pruebas. ``
- Criterio 10: `Todo el código nuevo tiene pruebas escritas primero (TDD) y la cobertura sobre las líneas cambiadas es de al menos 80 %; la suite completa pasa en Python 3.9 y 3.12.`
- Criterio 11: `` `docs/coordinador.md`, `AGENTS.md` (si cambia lo que reciben los revisores) y `CHANGELOG.md` bajo `[Sin publicar]` quedan al día. ``

## Qué se hizo
- `test(rutas-protegidas-y-pruebas-existentes-E1): 🔴 rutas protegidas y pruebas existentes modificadas`
- `feat(rutas-protegidas-y-pruebas-existentes-E1): 🟢 rutas protegidas y pruebas existentes modificadas`
- `chore(rutas-protegidas-y-pruebas-existentes-E1): versión 0.39.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `agents/reviewer.md`
- cambiado: `agents/test-reviewer.md`
- cambiado: `commands/lanzar.md`
- cambiado: `coordinator/briefs.py`
- cambiado: `coordinator/closing.py`
- cambiado: `coordinator/gates.py`
- cambiado: `coordinator/git_client.py`
- cambiado: `coordinator/request.py`
- cambiado: `coordinator/review_cycle.py`
- cambiado: `coordinator/review_round.py`
- cambiado: `coordinator/summary.py`
- cambiado: `docs/coordinador.md`
- cambiado: `schemas/request.schema.json`
- cambiado: `tests/review_support.py`
- cambiado: `tests/test_coordinator_briefs.py`
- cambiado: `tests/test_coordinator_closing.py`
- cambiado: `tests/test_coordinator_gates.py`
- cambiado: `tests/test_coordinator_git_client_process.py`
- cambiado: `tests/test_coordinator_request.py`
- cambiado: `tests/test_coordinator_review_cycle.py`
- cambiado: `tests/test_coordinator_review_round.py`
- cambiado: `tests/test_coordinator_summary.py`

## Cómo verificarlo
- `python3 -m pytest`
- `python3 -m pytest --cov --cov-branch --cov-report=xml && diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `La suite completa pasa en Python 3.9 y en 3.12 (sin sintaxis X | None en anotaciones evaluadas).`
- `mutmut sobre una copia en el scratchpad de las funciones nuevas de gates.py y request.py, con el runner de sus pruebas unitarias (PY-07); al menos 70 % de mutantes muertos.`
- `python3 board/schema_check.py --schema schemas/request.schema.json --file <pedido de ejemplo con allow_protected_paths>`

## Observaciones menores
- `reviewer`: ``El plan no pedía cambiar la frase de «Una etapa por corrida» que decía «sin tope de archivos ni de líneas». Se entiende el motivo: `AGENTS.md` queda en 19 994 bytes, justo debajo del tope de 20 000 que impone `tests/test_plugin_docs.py` (`AGENTS_MAX_BYTES`). Además, la viñeta siguiente ya dice que no hay tope, así que no se pierde información — `AGENTS.md:41`.``
- `reviewer`: `` `R-09`: las entradas que ya existían en `docs/coordinador.md` quedaron incompletas. Siguen describiendo `check_paths(changes, plan_files)` solo con `fail` y `friction`, `render_summary(...)` sin `modified_tests` y `request.py` sin el campo nuevo. La entrada nueva cubre todo, pero la próxima vez conviene corregir también esas descripciones — `docs/coordinador.md:11`, `docs/coordinador.md:13`. ``
- `reviewer`: ``El docstring del parámetro `git` no menciona `modified_existing_tests`, aunque ahora se usa — `coordinator/closing.py:336`, `coordinator/review_round.py:100`.``
- `reviewer`: ``Una autorización `"./"` o `"."` pasa la validación pero no coincide con ninguna ruta. No hace daño, aunque falla en silencio — `coordinator/request.py:359`.``
- `test-reviewer`: ``T-02: el mutante `continue` → `break` en `check_paths` sobrevive. `test_a_protected_path_and_a_secret_fail_and_keep_both_reasons` pone el archivo prohibido al final de la lista, así que `break` no altera el resultado. Agrega una prueba con el archivo prohibido primero y uno protegido después, y exige el motivo protegido — `coordinator/gates.py:389`, `tests/test_coordinator_gates.py`.``
- `test-reviewer`: ``T-01 / lo que no pude comprobar: la prueba de `closing` para un fallo de `modified_existing_tests` solo la leí en el diff, y no mutué `closing.py` ni `review_round.py`.``
- `test-reviewer`: ``El implementer dijo que `ruff` y `mutmut` no estaban instalados, pero `mutmut` está disponible en `/opt/uv-tools/mutmut`. Solo corrí la mutación sobre `gates.py`.``

## Costo
- Gasto: 3.33 USD de 20.00 USD
- Tiempo: 1367 s
- Agentes: 5