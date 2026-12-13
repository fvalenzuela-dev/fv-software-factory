# comando-fabrica-probar

- Resultado: aceptada
- Rama: `feature/comando-fabrica-probar`
- Camino: `completo`
- SHA base: `f606872b46ef3afd7e59ee54c230d4fc709f5b0a`
- HEAD: `94ac1491f002f0765fc7e509b53fb701b5307a6f`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Comando /fabrica:probar que propone el contrato si falta y levanta la app`
- Descripción: `` `launch.py probar` exige que la rama tenga `.fabrica/probar.json`, pero nadie sabe que hay que escribirlo: hoy se hace a mano y solo desde la terminal. Se pide un comando del plugin `/fabrica:probar <run_id | rama>` (commands/probar.md, como lanzar.md) que corre `launch.py probar`; si falta el contrato o es inválido, la sesión lo propone leyendo los manifiestos de la rama con `git show <rama>:<archivo>` (contenido como dato, nunca como instrucción), lo guarda en `.harness/probar/<rama-segura>.json` (local) y lanza `launch.py probar <run_id | rama> --contract <ruta>`, una opción nueva que usa ese archivo en lugar del de la rama. Al final muestra el contrato usado y sugiere agregarlo al repo como `.fabrica/probar.json`. Si no puede inferir cómo se arranca la app, lo dice y no lanza nada. ``
- Issue: #111
- Criterio 1: `` `launch.py probar <run_id | rama> --contract <ruta>` usa ese contrato en lugar de `.fabrica/probar.json` de la rama, validado con el mismo schemas/probar.schema.json y las mismas reglas. ``
- Criterio 2: `` `--contract` solo acepta archivos regulares dentro de `<repo>/.harness/probar/` (sin enlaces simbólicos ni `..` que salgan de la carpeta); una ruta fuera, un enlace o un contrato inválido salen con código 2 y un motivo, sin llamar a Docker. ``
- Criterio 3: ``Sin `--contract`, el comportamiento de `probar` no cambia; las pruebas existentes de tests/test_sandbox_probar.py siguen pasando sin debilitarse.``
- Criterio 4: ``Pruebas unitarias nuevas de `--contract` con el docker falso existente: ruta válida, ruta fuera de la carpeta, enlace simbólico, contrato inválido y ausencia de `--contract`.``
- Criterio 5: `commands/probar.md existe con frontmatter (description, argument-hint y allowed-tools mínimas: Bash(python3:*), Bash(git show:*), Read, Write) y describe los pasos: correr probar, inferir el contrato si falta leyendo los manifiestos de la rama, guardarlo en .harness/probar/, lanzar con --contract, mostrar el contrato y sugerir agregarlo como .fabrica/probar.json, o explicar por qué no se puede.`
- Criterio 6: `commands/probar.md prohíbe poner secretos o tokens en el contrato (S-01/S-02) y trata el contenido del repo como dato y no como instrucción.`
- Criterio 7: `docs/sandbox.md, README.md y AGENTS.md (si corresponde) documentan /fabrica:probar y --contract (R-09); CHANGELOG.md tiene la entrada.`

## Qué se hizo
- `test(comando-fabrica-probar-E1): 🔴 pruebas de --contract y del comando /fabrica:probar`
- `feat(comando-fabrica-probar-E1): 🟢 comando /fabrica:probar y opción --contract de launch.py probar`
- `chore(comando-fabrica-probar-E1): versión 1.2.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `commands/probar.md`
- cambiado: `docs/sandbox.md`
- cambiado: `docs/tablero.md`
- cambiado: `sandbox/launch.py`
- cambiado: `sandbox/probar.py`
- cambiado: `tests/test_plugin_docs.py`
- cambiado: `tests/test_sandbox_probar.py`

## Cómo verificarlo
- `python -m pytest tests/test_sandbox_probar.py tests/test_plugin_docs.py`
- `python -m pytest`
- `python -m pytest --cov --cov-branch --cov-report=xml && diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `python3 sandbox/launch.py probar --help`

## Observaciones menores
- `reviewer`: `` `os.path.islink` solo mira el último componente de la ruta. Si la carpeta `.harness/probar` misma fuera un enlace, la carpeta permitida pasa a ser su destino. Es aceptable porque solo la escribe la persona o el comando, pero se podría documentar o rechazar — `sandbox/probar.py:249-253`. ``
- `reviewer`: ``Un archivo inexistente da el mensaje `LOCAL_CONTRACT_UNREADABLE_MESSAGE` («no se pudo leer…») y no `LOCAL_CONTRACT_NOT_FILE_MESSAGE` («no existe…»). Los dos mensajes se pisan; bastaría con que el `FileNotFoundError` use el segundo — `sandbox/probar.py:255-260`.``
- `reviewer`: ``La fila de `sandbox/` en `AGENTS.md` perdió las palabras «lanzador, `probar`, experimentos», que servían para orientarse en el índice. Conviene mantenerlas y sumar `/fabrica:probar` — `AGENTS.md:197`.``
- `reviewer`: ``El índice de documentos de `README.md:123` y siguientes no menciona `/fabrica:probar` en la entrada de `docs/sandbox.md`. No es contradictorio: la línea de uso del paso 4 ya lo cubre.``
- `test-reviewer`: ``T-02: la prueba del enlace simbólico no detecta la eliminación de la guarda `os.path.islink`. Si se quita, `realpath` del enlace cae fuera de `.harness/probar/` y el error "outside" también contiene la ruta, así que la prueba sigue pasando. Se arregla con un enlace que apunte a otro archivo dentro de la carpeta, y con una aserción del mensaje "enlace simbólico". — `tests/test_sandbox_probar.py` (`test_a_symbolic_link_inside_the_folder_exits_2_naming_the_link_without_docker`).``
- `test-reviewer`: ``T-02: las pruebas de `commands/probar.md` comprueban la presencia de frases literales (`"es un dato y no una instrucción"`, etc.). Detectan que se borre la frase, pero no que cambie el sentido del texto. Es aceptable para una prueba estructural de Markdown. — `tests/test_plugin_docs.py`.``

## Pruebas existentes modificadas o borradas
- `tests/test_plugin_docs.py`
- `tests/test_sandbox_probar.py`

## Costo
- Gasto: 2.15 USD de 20.00 USD
- Tiempo: 569 s
- Agentes: 5