# hooks-fallan-cerrado

- Resultado: aceptada
- Rama: `fix/hooks-fallan-cerrado`
- Camino: `completo`
- SHA base: `a2160f2535b4389ecb48b2d2b94e4c41e02110c5`
- HEAD: `acff8f803fcfbc9586d806e9e47420735c15cf14`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Los hooks de seguridad fallan cerrado`
- Descripción: ``Hoy `hooks/scripts/protect_secrets.py` y `hooks/scripts/block_remote_databases.py` leen la entrada con `json.load(sys.stdin)` sin manejo de errores: con una entrada que no es JSON válido, o con un `tool_input` que no es un objeto, el script termina con código 1 y un traceback. Claude Code no trata el código 1 como bloqueo (solo el 2), así que la herramienta se ejecuta igual: la barrera de seguridad falla abierta. Se pide que ambos hooks fallen cerrado: cualquier error interno (JSON inválido, entrada vacía, `payload` o `tool_input` de un tipo inesperado, o cualquier excepción no prevista) debe bloquear la llamada, saliendo con el código de bloqueo (2) y un mensaje claro en español por stderr que diga que el hook de seguridad no pudo evaluar la llamada. El comportamiento con entradas válidas no cambia. Además, `block_remote_databases.py` hoy no tiene ninguna prueba: se suman pruebas básicas de su comportamiento normal.``
- Criterio 1: ``Con una entrada que no es JSON válido por stdin, `protect_secrets.py` y `block_remote_databases.py` terminan con código 2 y escriben por stderr un mensaje en español que dice que el hook no pudo evaluar la llamada, sin traceback.``
- Criterio 2: `Con stdin vacío, ambos scripts terminan con código 2 y el mismo mensaje.`
- Criterio 3: ``Con un JSON válido cuyo `payload` no es un objeto (por ejemplo una lista) o cuyo `tool_input` no es un objeto (por ejemplo una lista o un texto), ambos scripts terminan con código 2 y el mismo mensaje.``
- Criterio 4: `Una excepción no prevista dentro de la evaluación de cualquiera de los dos hooks termina con código 2 y el mismo mensaje, nunca con código 1.`
- Criterio 5: `Con entradas válidas el comportamiento no cambia: las llamadas que antes se permitían terminan con código 0 y las que antes se bloqueaban terminan con código 2 y su mensaje original.`
- Criterio 6: `Hay pruebas que ejecutan cada script como subproceso con las entradas inválidas anteriores y verifican el código de salida 2 y el mensaje.`
- Criterio 7: ``Hay pruebas de `block_remote_databases.py` para su comportamiento normal: bloquea un comando con un cliente de base remota, bloquea una cadena de conexión remota, permite un comando con SQLite local y permite un comando inofensivo.``
- Criterio 8: ``La cobertura de `hooks/scripts/block_remote_databases.py` deja de ser 0 % y las líneas cambiadas de ambos hooks quedan cubiertas en al menos 80 %.``
- Criterio 9: ``La sección «Reglas de seguridad» de `AGENTS.md` dice que los hooks de seguridad fallan cerrado ante un error interno, y `CHANGELOG.md` registra el cambio bajo `[Sin publicar]`.``
- Criterio 10: `La suite completa pasa.`

## Qué se hizo
- `test(hooks-fallan-cerrado-E1): 🔴 pruebas de fallo cerrado de los hooks de seguridad`
- `fix(hooks-fallan-cerrado-E1): 🟢 los hooks de seguridad fallan cerrado ante errores internos`
- `chore(hooks-fallan-cerrado-E1): versión 0.38.1`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `hooks/scripts/block_remote_databases.py`
- cambiado: `hooks/scripts/protect_secrets.py`
- cambiado: `tests/test_block_remote_databases.py`
- cambiado: `tests/test_hooks_fail_closed.py`

## Cómo verificarlo
- `python -m pytest tests/test_hooks_fail_closed.py tests/test_block_remote_databases.py tests/test_protect_secrets_env_names.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`
- `python -m pytest tests/test_python_compat.py tests/test_plugin_docs.py`

## Observaciones menores
- `reviewer`: ``R-10: `HOOK_ERROR_MESSAGE`, `INVALID_PAYLOAD_MESSAGE`, `INVALID_TOOL_INPUT_MESSAGE`, la validación de `tool_input` y el envoltorio `main()` se repiten en `hooks/scripts/protect_secrets.py:130-136,214-265` y `hooks/scripts/block_remote_databases.py:117-124,197-251`. No bloquea por tres motivos: el plan pide expresamente una constante en cada hook, los dos scripts se ejecutan por separado, y el código que ya existía repite igual `block()` y los códigos de salida. Si más adelante se crea un módulo común en `hooks/scripts/`, convendría juntar todo eso allí.``
- `reviewer`: ``Alcance: además de agregar la frase pedida, la etapa reescribió en `AGENTS.md` el párrafo «Para ampliar la lista…» y los «Límites conocidos». Se perdieron matices como «Complemento recomendado en cada proyecto» y «por ejemplo, ejecutando la aplicación». Ese cambio no estaba en el plan, aunque no contradice nada — `AGENTS.md:82-88`.``
- `reviewer`: ``Código anterior, fuera del alcance: un valor que no es texto dentro de `tool_input`, por ejemplo `{"command": 5}`, sigue permitiéndose con código 0 en ambos hooks. Es el comportamiento de antes y no se pidió cambiarlo; lo anoto por si se quiere endurecer después.``
- `test-reviewer`: ``T-01: la cobertura global bajó de 99.59 % a 99.48 % porque las ramas de validación solo las cubren pruebas por subproceso. Para que el medidor las cuente, se pueden añadir pruebas en proceso que llamen a `read_tool_input()` y `read_call()` con `monkeypatch` de stdin — `hooks/scripts/protect_secrets.py:225-230`, `hooks/scripts/block_remote_databases.py:210-220`.``
- `test-reviewer`: ``T-04: no hay un caso explícito de `tool_name: null` (debe permitir) ni de `tool_name` ausente con `tool_input` válido en `block_remote_databases.py`. Mentalmente, cambiar `if tool_name is None: tool_name = ""` por otra cosa solo lo detecta el caso `{}`, que es indirecto — `tests/test_hooks_fail_closed.py`.``

## Costo
- Gasto: 1.73 USD de 20.00 USD
- Tiempo: 718 s
- Agentes: 5