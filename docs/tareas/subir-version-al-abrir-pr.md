# subir-version-al-abrir-pr

- Resultado: aceptada
- Rama: `feature/subir-version-al-abrir-pr`
- Camino: `completo`
- SHA base: `df344f304d28c507f7f8292d1d1efd83b510c962`
- HEAD: `370b9d1cc9e3f847a0717fb4ed4c455783eeba4d`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Subir la versión del proyecto cuando la fábrica abre un PR`
- Descripción: `Issue #21 de GitHub (kuroroluzbell/fv-software-factory). Cuando una corrida termina aceptada y va a abrir un PR, la rama debe llevar la versión del proyecto subida y el CHANGELOG al día, para que la persona no lo haga a mano antes del merge (hoy es un commit manual como 14ee9ba, según README 'Publicar una versión'). Lo hace el coordinador en Python de forma determinista (no un agente): un paso de cierre en coordinator/closing.py (close_run) que, solo con la corrida aceptada, sube la versión y commitea 'chore(<ámbito>): versión X.Y.Z' antes del commit del resumen, para que entre en el bundle que publica coordinator/publish.py. Nivel SemVer según kind del pedido: fix -> PARCHE, feature -> MENOR; MAYOR nunca automático. La versión se detecta por manifiesto: .claude-plugin/plugin.json, pyproject.toml ([project].version) y package.json; solo acepta MAYOR.MENOR.PARCHE con enteros. Si hay CHANGELOG.md con formato Keep a Changelog, pasa lo de [Sin publicar] a [X.Y.Z] - AAAA-MM-DD y deja [Sin p…[recortado 496]`
- Criterio 1: `Una corrida aceptada con kind fix sobre la versión 0.16.0 deja en la rama un commit 'chore(<ámbito>): versión 0.16.1'; con kind feature deja 0.17.0.`
- Criterio 2: `Una corrida no aceptada o cortada no crea ningún commit de versión.`
- Criterio 3: `Con CHANGELOG.md que tiene contenido en [Sin publicar], queda una sección [X.Y.Z] - <fecha de hoy> con ese contenido y [Sin publicar] vacío; sin CHANGELOG.md solo cambia la versión.`
- Criterio 4: `La versión se lee y escribe en .claude-plugin/plugin.json, pyproject.toml ([project].version) y package.json, con una prueba por cada manifiesto.`
- Criterio 5: `Un proyecto sin versión reconocible, con varios manifiestos en conflicto o con una versión que no es MAYOR.MENOR.PARCHE de enteros no recibe commit de versión, el resumen lo anota como problema y el PR se abre igual.`
- Criterio 6: `El commit de versión queda antes del commit del resumen y cambia solo el manifiesto y CHANGELOG.md.`
- Criterio 7: `Pruebas en TDD (T-12) con cobertura >= 80 % sobre el diff, y README.md, AGENTS.md y CHANGELOG.md actualizados (R-09).`

## Qué se hizo
- `test(subir-version-al-abrir-pr-E1): 🔴 subida de versión al cerrar una corrida aceptada`
- `feat(subir-version-al-abrir-pr-E1): 🟢 subir la versión al cerrar una corrida aceptada`
- `test(subir-version-al-abrir-pr-E1): pruebas de caracterización de mensajes y bordes de la subida de versión`
- `refactor(subir-version-al-abrir-pr-E1): 🔵 revisión 1: constante NEWLINE (R-05), tipos más precisos y fecha ISO verificada`

## Archivos
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `coordinator/closing.py`
- cambiado: `coordinator/git_client.py`
- cambiado: `coordinator/summary.py`
- cambiado: `coordinator/versioning.py`
- cambiado: `tests/review_support.py`
- cambiado: `tests/test_coordinator_closing.py`
- cambiado: `tests/test_coordinator_closing_process.py`
- cambiado: `tests/test_coordinator_git_client.py`
- cambiado: `tests/test_coordinator_git_client_process.py`
- cambiado: `tests/test_coordinator_summary.py`
- cambiado: `tests/test_coordinator_versioning.py`

## Cómo verificarlo
- `.venv/bin/python -m pytest tests/test_coordinator_versioning.py tests/test_coordinator_git_client.py tests/test_coordinator_git_client_process.py tests/test_coordinator_closing.py tests/test_coordinator_closing_process.py tests/test_coordinator_summary.py tests/test_coordinator_run_flow.py tests/test_plugin_docs.py`
- `.venv/bin/python -m pytest --cov=hooks/scripts --cov=board --cov=coordinator --cov-branch --cov-report=xml`
- `.venv/bin/diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `mutmut sobre una copia de coordinator/versioning.py con tests/test_coordinator_versioning.py como runner (PY-07, umbral de T-11)`

## Observaciones menores
- `reviewer`: ``La observación de la ronda anterior sigue abierta: si `CHANGELOG.md` no se puede leer (es un enlace, pasa de 1 MB o no es UTF-8), se ignora sin avisar en `problems`. El `implementer` lo justifica con las pruebas del rojo; conviene resolverlo en un cambio aparte — `coordinator/closing.py` (`_read_project_file`).``
- `reviewer`: ``La observación de la ronda anterior sigue abierta: ninguna prueba muestra cómo queda el árbol cuando `commit_files` falla después de escribir — `coordinator/closing.py` (`_write_and_commit_version`).``
- `reviewer`: ``No se pudieron correr `ruff` ni `mypy` porque el entorno no los trae — sin archivo.``
- `test-reviewer`: ``Un `CHANGELOG.md` ilegible (enlace, de más de 1 MB o no UTF-8) sigue sin avisar en `problems`. El implementer lo dejó como riesgo anotado y las pruebas de la ronda anterior fijan ese comportamiento — `coordinator/closing.py` (`_read_project_file`).``
- `test-reviewer`: `` `ruff` no está instalado y no existe `.venv`, así que el linter no se corrió. ``

## Costo
- Gasto: 7.40 USD de 20.00 USD
- Tiempo: 1241 s
- Agentes: 8