# Medición manual de la suite, la cobertura y el rojo

Procedimiento de respaldo del `test-reviewer`: se lee **solo** cuando la suite o la evidencia rojo/verde del encargo dicen `no medida` o no vienen. Si el coordinador ya las midió, esos números se toman como hechos y no se repite nada de esto. La definición de rojo válido está en la tabla "Razón correcta del rojo" de `T-12` (`SKILL.md`); aquí no se enumeran razones.

## Rojo: extraer el commit sin tocar el repositorio del usuario

```bash
RED=<sha-rojo>
WORK=<scratchpad>/tdd-${RED:0:7}
mkdir -p "$WORK"
git archive "$RED" | tar -x -C "$WORK"
cd "$WORK"
PYTHONPATH="$WORK/src:$WORK:$PYTHONPATH" /ruta/absoluta/al/repo/.venv/bin/python -c 'import <paquete>; print(<paquete>.__file__)'
PYTHONPATH="$WORK/src:$WORK:$PYTHONPATH" /ruta/absoluta/al/repo/.venv/bin/python -m pytest -rA --junitxml="$WORK/red.xml" <un-archivo-de-prueba-nuevo>
```

- **Principio (cualquier lenguaje): el código bajo prueba debe venir de la carpeta extraída, no del árbol del usuario ni de una instalación previa, y lo compruebas antes de evaluar.** Si el resultado se obtuvo importando o compilando otro árbol, no es válido: la confianza baja a menos de 0.7. Sin esta comprobación aparecen falsos "pasa en el rojo" (una instalación editable apunta al árbol del usuario, que ya tiene el código) o falsos fallos (`ModuleNotFoundError` del paquete existente en proyectos con `src/`).
- **Python:** antepón `PYTHONPATH="$WORK/src:$WORK"` (solo `$WORK` si no hay `src/`) y conserva lo que ya hubiera en `PYTHONPATH`. Antes de ejecutar, comprueba con `python -c 'import <paquete>; print(<paquete>.__file__)'` que la ruta queda **dentro de `$WORK`**. Si no queda ahí, el resultado no es válido.
- Usa el intérprete del proyecto **por ruta absoluta** y ejecuta desde la carpeta extraída, no desde el repo del usuario. Usa `python -m pytest` (no `pytest` a secas): así la carpeta extraída entra al `sys.path`.
- Confirma que **cada prueba nueva falla** (cada caso parametrizado cuenta) y lee el motivo en la salida `-rA` o en el **texto** de los elementos `<failure>`/`<error>` de `red.xml` (el atributo `message` puede decir solo "collection failure"): debe ser una razón válida de la tabla "Razón correcta del rojo" de `T-12`; las que esa tabla marca como "No cuenta" no valen.
- Las pruebas que ya existían deben pasar. Una prueba nueva que pasa en el rojo solo se acepta si el `implementer` la justificó como de caracterización y el comportamiento ya existía.
- Si el módulo es nuevo, el archivo de pruebas falla completo en la recolección (`ModuleNotFoundError` que nombra el módulo) y pytest no lista las pruebas una por una: cuenta como fallo de **todas** las pruebas de ese archivo, y el número de pruebas nuevas lo sacas del `git diff` del commit rojo. Ejecuta cada archivo nuevo por separado o usa `--continue-on-collection-errors` para que un archivo roto no oculte el resultado de los demás.
- `git archive` omite los archivos marcados `export-ignore` en `.gitattributes`. Si falta un archivo de prueba en la carpeta extraída, usa la alternativa de worktree (más abajo).

## Dependencias (cualquier lenguaje): reutilizar antes que reinstalar, sin modificar el repo del usuario

La carpeta extraída no trae dependencias ni lo que genera la compilación. Se reutilizan solo si los manifiestos y lockfiles del commit extraído son iguales a los de `HEAD`: `git diff --quiet <sha> HEAD -- <lockfiles>` (por ejemplo, Python: `requirements*.txt`, `pyproject.toml`, `poetry.lock`, `uv.lock`; Node: `package.json`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`; .NET: `*.csproj`, `packages.lock.json`, `Directory.Packages.props`; Java: `pom.xml`, `build.gradle*`, `gradle.lockfile`, `gradle/libs.versions.toml`; Go: `go.mod`, `go.sum`). Si cambiaron (un commit posterior al extraído cambió dependencias, por ejemplo), no se reutilizan: se restauran en el scratchpad en **modo offline primero**; la restauración normal, también dentro del scratchpad, es solo el respaldo si el offline falla.

| Ecosistema | Lockfiles iguales: reutilizar | Lockfile distinto: restaurar en `$WORK` |
|---|---|---|
| Python | `.venv` del repo por ruta absoluta (como arriba) | Crear un entorno nuevo (`python -m venv $WORK/.venv`). Con uv: `uv sync --offline` o `uv pip install --offline …`. pip no tiene modo offline desde su caché: `--no-index` solo sirve junto con `--find-links <carpeta con wheels>`; si no hay esa carpeta, pasa directo al respaldo (instalación normal dentro del entorno del scratchpad) |
| Node | `ln -s <repo>/node_modules $WORK/node_modules` (uno por paquete en monorepos) | `npm ci --prefer-offline --no-audit --no-fund` o `pnpm install --offline --frozen-lockfile` |
| .NET | No se enlazan `bin/` ni `obj/` (guardan rutas absolutas): `dotnet restore --source ~/.nuget/packages` en `$WORK` (la carpeta global sirve como origen local; `dotnet restore` no tiene `--offline`) | Igual; si falta un paquete en la carpeta global, respaldo normal |
| Java | Maven: `mvn -o` en `$WORK`. Gradle: `--offline` | Igual, con `-o` / `--offline` |
| Go | `GOPROXY=off` sobre la caché de módulos | Igual |

- **Por un enlace al repo del usuario nunca se instala, borra ni actualiza nada:** nada de `npm install`/`ci` en una carpeta con enlace. Se aceptan las escrituras de caché de las herramientas (`node_modules/.cache`, `node_modules/.vite`) y los reportes de cobertura; si la herramienta lo permite, manda la caché al scratchpad (por ejemplo `jest --cacheDirectory`).
- **La comprobación del origen del código sigue siendo obligatoria:** el código bajo prueba debe resolverse dentro de `$WORK`, no a través del enlace. Si el enlace hace que se resuelva fuera de `$WORK`, descarta el enlace y restaura en `$WORK` en modo offline. En Node, compruébalo con `node -p "require.resolve('<módulo>')"` ejecutado desde `$WORK`: la ruta debe quedar dentro de `$WORK`.
- Si nada de lo anterior funciona, la confianza baja a menos de 0.7.

## Suite y cobertura en `HEAD`

- **Dónde:** en el repo del usuario, solo si `git status --porcelain` sale vacío. Si muestra cualquier cosa (archivos sin commit, sin seguimiento o en conflicto), extrae `HEAD` al scratchpad (`git archive`) y corre ahí, con la misma comprobación de origen del código.
- **Una sola corrida** de la suite completa con cobertura de líneas y de ramas, con la herramienta del proyecto (en Python, `python -m pytest --cov --cov-branch --cov-report=xml`). Esa corrida confirma que la suite está verde, y da la cobertura global y la base de la cobertura sobre el diff.
- **Cobertura sobre el diff:** contra la base de la etapa, una sola vez (en Python, `diff-cover coverage.xml --compare-branch=<base>`). Mínimo 80 % de líneas y de ramas (`T-01`).
- **Cobertura de referencia en la base:** solo si el encargo dice `no hay referencia: mídela una sola vez en la base`: `git archive <base>` al scratchpad, con la comprobación de origen del código y las dependencias de arriba, y una sola corrida con cobertura. Repórtala en tu informe.
- En el repo del usuario solo ejecutas pruebas y cobertura. Los reportes y cachés que generen las herramientas en rutas ignoradas por git (`coverage.xml`, `.pytest_cache`, `bin/`, `obj/`, `target/`) son aceptables.

## Verde de un 🟢 sin evidencia medida

Si después del 🟢 hay commits que cambian algo que no sea documentación (`*.md`, `docs/`), extrae el 🟢 (con la comprobación de origen del código) y corre **solo las pruebas de su 🔴**. Si no, la corrida de `HEAD` vale como verde.

## Alternativa con worktree

Solo si la suite necesita que la carpeta sea un repositorio git (por ejemplo, pruebas que leen metadatos del propio repo): `git worktree add --detach <scratchpad>/tdd-<sha> <rojo>`; al terminar, `git worktree remove --force <scratchpad>/tdd-<sha>` y `git worktree prune`. Escribe en `.git/worktrees/`, así que es la segunda opción.

## Limpieza

Borra las carpetas `tdd-<sha>` y la copia de mutación de tu scratchpad al terminar, también si algo falló. Antes borra los **enlaces** a dependencias del repo, en todas esas carpetas (`rm <WORK>/node_modules` sin `-r`, o `unlink`): se borra el enlace, nunca su destino.

## Prohibido en el repositorio del usuario

`git stash`, `git checkout`, `git switch` y `git reset`.
