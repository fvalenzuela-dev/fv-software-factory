# version-actualiza-lockfile

- Resultado: aceptada
- Rama: `fix/version-actualiza-lockfile`
- Camino: `completo`
- SHA base: `a8ba3a78f55e2ce8bdd9eb02256f02b246bfd8d9`
- HEAD: `9d6a2682d6db29a6cb5a912e5723f7174e4f9daa`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Subida de versión: actualizar también uv.lock y package-lock.json en el mismo commit`
- Descripción: `Al cerrar una corrida aceptada, coordinator/closing.py sube la versión con versioning.plan_bump en el manifiesto y en CHANGELOG.md, pero no en el lockfile: en proyectos con uv.lock o package-lock.json el lock queda con la versión vieja del propio proyecto y uv lock --check, uv sync --locked o npm ci fallan en CI. Se pide que la subida de versión edite también el lockfile como texto (puro, sin red ni procesos, sin correr uv lock ni npm install) y lo incluya en el mismo commit de versión.`
- Issue: #119
- Criterio 1: `Con pyproject.toml y uv.lock, la subida cambia solo la version del bloque [[package]] del propio proyecto (name igual a [project].name normalizado según PEP 503, con source editable = "." o virtual = "."); el resto de uv.lock queda byte a byte igual.`
- Criterio 2: `Con package.json y package-lock.json, la subida cambia la version de la raíz y la de packages[""] (si existen); el resto del archivo queda byte a byte igual.`
- Criterio 3: `Si el lockfile existe pero no trae el bloque del proyecto, o su versión no coincide con la del manifiesto antes de subir, no se sube la versión y queda como problema del cierre con un motivo en español; nunca un lock inconsistente.`
- Criterio 4: `Sin lockfile, el comportamiento no cambia y las pruebas existentes de versioning y closing siguen pasando sin debilitarse.`
- Criterio 5: `El commit de versión del cierre incluye juntos el manifiesto, CHANGELOG.md y el lockfile; una prueba de closing lo verifica.`
- Criterio 6: `No se ejecuta uv, npm ni ningún proceso para el lockfile; versioning sigue siendo puro.`
- Criterio 7: `Pruebas unitarias de versioning cubren: uv.lock editable y virtual, nombre con guiones, puntos o mayúsculas, bloque ausente, versión distinta, package-lock.json con raíz y packages[""], y sin lockfile.`
- Criterio 8: `docs/coordinador.md y CHANGELOG.md documentan el cambio (R-09).`

## Qué se hizo
- `test(version-actualiza-lockfile-E1): 🔴 la subida de versión actualiza uv.lock y package-lock.json`
- `fix(version-actualiza-lockfile-E1): 🟢 la subida de versión actualiza uv.lock y package-lock.json`
- `chore(version-actualiza-lockfile-E1): versión 1.5.1`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `coordinator/closing.py`
- cambiado: `coordinator/versioning.py`
- cambiado: `docs/coordinador.md`
- cambiado: `tests/test_coordinator_closing.py`
- cambiado: `tests/test_coordinator_closing_process.py`
- cambiado: `tests/test_coordinator_versioning.py`

## Cómo verificarlo
- `python3 -m pytest tests/test_coordinator_versioning.py tests/test_coordinator_closing.py tests/test_coordinator_closing_process.py`
- `python3 -m pytest`
- `python3 -m pytest --cov --cov-branch --cov-report=xml && diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `mutmut sobre una copia de coordinator/versioning.py en el scratchpad, con tests/test_coordinator_versioning.py como runner (PY-07), puntaje >= 70 %`
- `grep -nE 'subprocess|os\.system|import os' coordinator/versioning.py no encuentra nada: versioning sigue puro`

## Observaciones menores
- `reviewer`: `` Hay un caso donde el cierre contradice la documentación. Si un lock existe pero no se puede leer (por ejemplo, un `package-lock.json` de más de 1 MB) y su manifiesto no trae versión (un `package.json` sin `version` en un proyecto que versiona con `plugin.json`), `_plan_version` bloquea igual la subida. En cambio, `plan_bump` y `docs/coordinador.md` dicen que "sin versión en su manifiesto el resultado no cambia". El criterio 4, tal como está escrito, admite este comportamiento, así que no lo bloqueo. Para alinearlo bastaría con revisar el lock ilegible solo si su manifiesto trae versión, o documentar la excepción. — `coordinator/closing.py:570-575` ``
- `reviewer`: `` Si la `version` del bloque del proyecto en `uv.lock` no está entre comillas, el error reutiliza `PYPROJECT_FORM_MESSAGE` ("la clave version de [project] no es un texto entre comillas"). Lleva el prefijo `uv.lock:`, pero confunde. Convendría un mensaje propio para el lock. — `coordinator/versioning.py:264` ``
- `test-reviewer`: ``Las líneas 309, 323, 354 y 366 de `coordinator/versioning.py` no tienen prueba directa. Se podría añadir una prueba unitaria de `read_uv_lock_versions` y de `read_package_lock_versions` con una versión que no sea texto.``
- `test-reviewer`: `La cobertura global bajó 0.01 puntos (99.33 % → 99.32 %). Está dentro del ruido de redondeo, pero conviene vigilarla.`
- `test-reviewer`: ``El `implementer` no corrió la suite completa tras corregir la aserción del 🟢. Lo cubre la corrida del coordinador en `HEAD`, que salió verde.``

## Pruebas existentes modificadas o borradas
- `tests/test_coordinator_closing.py`
- `tests/test_coordinator_closing_process.py`
- `tests/test_coordinator_versioning.py`

## Costo
- Gasto: 2.21 USD de 20.00 USD
- Tiempo: 557 s
- Agentes: 5