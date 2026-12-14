# probar-en-worktree

- Resultado: aceptada
- Rama: `feature/probar-en-worktree`
- Camino: `completo`
- SHA base: `df9edca323c98477bff9d17222edcb33efb8b367`
- HEAD: `fc2b1d70be70884c7c118f617a9b8ecd0bb96edf`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `/fabrica:probar local en un git worktree, sin cambiar la rama de la carpeta de trabajo`
- Descripción: `El modo local de /fabrica:probar cambia la rama de la carpeta de trabajo de la persona, exige el árbol limpio y no le deja seguir trabajando mientras prueba. Se pide que la prueba local use un git worktree en una carpeta fuera del repo (por ejemplo ../<repo>.probar/<rama-segura>), que en su raíz cree enlaces simbólicos a los archivos (no carpetas) de la raíz del repo principal que git ignora y no existen en el worktree (como los archivos de entorno locales), sin leer, copiar ni imprimir su contenido; que corra install y command ahí, espere ready_path e imprima la URL; y que --terminar apague solo el proceso levantado y borre el worktree. Ya no se exige árbol limpio. --mal y --aislado siguen igual.`
- Issue: #117
- Criterio 1: `La prueba local crea un git worktree de la rama en una carpeta fuera del repo principal y la carpeta de trabajo de la persona nunca cambia de rama ni de contenido.`
- Criterio 2: `Ya no se exige árbol limpio: con cambios sin commitear en la carpeta principal la prueba arranca y esos cambios quedan intactos.`
- Criterio 3: `En la raíz del worktree se crean enlaces simbólicos solo a archivos regulares de la raíz del repo principal que git ignora y que no existen en el worktree; nunca a carpetas, archivos versionados ni rutas fuera del repo, y el script nunca lee ni imprime su contenido.`
- Criterio 4: `install, command y la espera de ready_path corren en el worktree, con el mismo contrato (.fabrica/probar.json o --contract) y el mismo estado en .harness/probar/.`
- Criterio 5: `--terminar apaga solo el grupo de procesos que levantó y borra el worktree (git worktree remove y prune si hace falta); un worktree previo de la misma rama creado por probar se reutiliza o se limpia y uno ajeno se rechaza con un motivo.`
- Criterio 6: `--mal y --aislado siguen funcionando y sus pruebas existentes pasan sin debilitarse.`
- Criterio 7: `Pruebas unitarias cubren: worktree fuera del repo, rama principal intacta, enlaces solo a archivos ignorados de la raíz, sin lectura de su contenido, árbol sucio permitido, --terminar borra el worktree, worktree previo propio o ajeno.`
- Criterio 8: `Una prueba de proceso con git real y un servidor HTTP mínimo: con cambios sin commitear en la carpeta principal, levanta desde el worktree, la app ve un archivo ignorado enlazado, responde y, al terminar, la carpeta principal sigue en su rama con sus cambios y el worktree ya no existe.`
- Criterio 9: `commands/probar.md, docs/sandbox.md, README.md, AGENTS.md y CHANGELOG.md documentan el worktree, los enlaces y el fin del requisito de árbol limpio (R-09).`

## Qué se hizo
- `test(probar-en-worktree-E1): 🔴 prueba local en un git worktree`
- `test(probar-en-worktree-E1): 🔴 el comando probar describe el worktree y los archivos ignorados`
- `feat(probar-en-worktree-E1): 🟢 prueba local en un git worktree`
- `chore(probar-en-worktree-E1): versión 1.5.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `commands/probar.md`
- cambiado: `docs/sandbox.md`
- cambiado: `sandbox/launch.py`
- cambiado: `sandbox/probar.py`
- cambiado: `sandbox/probar_local.py`
- cambiado: `tests/test_plugin_docs.py`
- cambiado: `tests/test_sandbox_launch_correction.py`
- cambiado: `tests/test_sandbox_probar.py`
- cambiado: `tests/test_sandbox_probar_local.py`
- cambiado: `tests/test_sandbox_probar_local_process.py`

## Cómo verificarlo
- `python -m pytest tests/test_sandbox_probar_local.py tests/test_sandbox_probar_local_process.py`
- `python -m pytest tests/test_sandbox_launch.py tests/test_sandbox_launch_correction.py tests/test_plugin_docs.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`

## Observaciones menores
- `reviewer`: `` `import re` quedó sin uso al borrar `SHA_PATTERN`; conviene quitarlo — `sandbox/probar_local.py:23`. ``
- `reviewer`: ``Si `mkdir` o `write_bytes` del registro, o `borders.spawn`, lanzan `OSError` después de `create_worktree`, el worktree queda creado y no se limpia. Antes del cambio, un fallo en ese mismo punto también dejaba la carpeta en la rama nueva — `sandbox/probar_local.py:619-632`.``
- `reviewer`: `` `git ls-files` sin `-z` entrecomilla los nombres con caracteres no ASCII. `lstat` falla con esos nombres y el archivo no se enlaza, sin aviso. No es un riesgo de seguridad, pero el enlace falta sin que nadie se entere — `sandbox/probar_local.py:493`. ``
- `reviewer`: ``Después de `--terminar` queda la carpeta vacía `../<repo>.probar/`. El plan no pide borrarla.``
- `reviewer`: ``La anotación `"LocalBorders"` va entre comillas sin necesidad, porque la clase ya está definida antes — `sandbox/probar_local.py:511`.``
- `test-reviewer`: `` `prepare_worktree_folder` tiene condiciones que ninguna prueba aísla, y varias son seguridad (`T-02`). Son el enlace simbólico en la ruta, el worktree registrado de otro repo y la carpeta fuera de `.probar`. Solo `test_a_foreign_folder_in_the_worktree_path_exits_2_and_is_left_alone` cubre la carpeta ajena en general, así que un `and` cambiado por `or` en `own` podría sobrevivir. Conviene una prueba por condición — `sandbox/probar_local.py:~470`. ``
- `test-reviewer`: ``Los manejadores de error `except` de `remove_worktree`, `create_worktree` y `ignored_root_files` (líneas 449, 461-462, 484-485, 496-497, 504-505 y 524-525) no tienen prueba. Por ejemplo, `ignored_root_files` devuelve `[]` si `git ls-files` falla y `link_ignored_files` ignora un `OSError` del enlace. Una prueba por cada uno cerraría la diferencia con el 96 %.``
- `test-reviewer`: ``No pude confirmar la evidencia roja de las pruebas de `test_sandbox_probar_local.py` que cayeron en el recorte, porque la evidencia llegó truncada. Esa parte se apoya en el informe del implementer.``

## Pruebas existentes modificadas o borradas
- `tests/test_plugin_docs.py`
- `tests/test_sandbox_launch_correction.py`
- `tests/test_sandbox_probar.py`
- `tests/test_sandbox_probar_local.py`
- `tests/test_sandbox_probar_local_process.py`

## Costo
- Gasto: 3.26 USD de 20.00 USD
- Tiempo: 959 s
- Agentes: 5