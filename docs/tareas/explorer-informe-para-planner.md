# explorer-informe-para-planner

- Resultado: aceptada
- Rama: `feature/explorer-informe-para-planner`
- Camino: `completo`
- SHA base: `f43c903be37f31a7a9e604b706448cff42ce2d02`
- HEAD: `807b3cbb8ba5f1189171b59077e6444e4bce7fe7`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Explorer: orientar el informe al planner y avisar el tope de tamaño`
- Descripción: `Orientar el prompt del explorer (agents/explorer.md, 61 líneas) a su lector real en la fábrica, el planner, y alinearlo con lo que hace el coordinador. Hoy el prompt habla de responder «la pregunta concreta», pero en la fábrica recibe un pedido y su informe lo lee el planner (coordinator/planning.py), que necesita archivos, pruebas, documentación y riesgos para armar stage.files, tests, docs y blockers. El coordinador recorta el informe a 6 000 caracteres (EXPLORER_LIMIT en coordinator/briefs.py) y el prompt no lo dice: si se extiende, se pierden las últimas secciones. El coordinador siempre pide profundidad «media» (coordinator/planning.py), así que «rápida» y «exhaustiva» nunca se usan. Cambios: (1) agregar secciones al informe pensadas para el planner: archivos a tocar (ruta:línea), pruebas existentes de esa zona y cómo se corren, documentación que lo menciona (README.md, AGENTS.md y docs/) y riesgos o bloqueos; ## Respuesta corta y ## Hallazgos siguen siendo las obligatorias (si al…[recortado 521]`
- Issue: #9
- Criterio 1: `agents/explorer.md pide las secciones de archivos a tocar, pruebas existentes, documentación y riesgos, dirigidas al planner, y mantiene ## Respuesta corta y ## Hallazgos como obligatorias.`
- Criterio 2: `El prompt indica un tope de tamaño del informe (alrededor de 5 000 caracteres), menor que EXPLORER_LIMIT, y pide priorizar los hallazgos.`
- Criterio 3: `El prompt ya no describe niveles de profundidad que el coordinador no usa, y briefs.explorer_brief queda coherente con el prompt.`
- Criterio 4: `Los comandos de Bash que lista el prompt existen en la imagen del sandbox (sandbox/Dockerfile), o se quitan.`
- Criterio 5: `Si cambian las secciones obligatorias, coordinator/verdicts.py, coordinator/briefs.py y sus pruebas (tests/test_coordinator_verdicts.py, tests/test_coordinator_briefs.py, tests/fixtures/explorer/) quedan alineados.`
- Criterio 6: `La suite completa pasa y AGENTS.md, README.md y docs/ quedan al día (R-09).`

## Qué se hizo
- `test(explorer-informe-para-planner-E1): 🔴 informe del explorer para el planner y sin profundidad`
- `feat(explorer-informe-para-planner-E1): 🟢 informe del explorer para el planner, sin profundidad`
- `chore(explorer-informe-para-planner-E1): versión 0.38.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `agents/explorer.md`
- cambiado: `coordinator/briefs.py`
- cambiado: `coordinator/planning.py`
- cambiado: `docs/coordinador.md`
- cambiado: `tests/test_coordinator_briefs.py`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `python -m pytest tests/test_coordinator_briefs.py tests/test_plugin_docs.py tests/test_coordinator_planning.py tests/test_coordinator_verdicts.py`
- `python -m pytest`
- `grep -rn "DEPTH_\|Profundidad" coordinator tests docs agents AGENTS.md README.md (sin coincidencias de la profundidad del explorer)`

## Observaciones menores
- `reviewer`: ``El bloque de formato todavía dice «responder directamente la pregunta» en `## Respuesta corta`. El resto del rol ya habla del «pedido». Conviene cambiar «la pregunta» por «el pedido» para que sea coherente — `agents/explorer.md` (bloque «Formato de respuesta»).``
- `reviewer`: ``La `description` del frontmatter no menciona que el informe es para el planner. Es lo que lee quien elige al agente; convendría alinearla con el rol — `agents/explorer.md:3`.``
- `reviewer`: ``El plan pedía que la fila de `AGENTS.md` nombrara las secciones opcionales nuevas, pero la fila solo dice «y opcionales». El motivo es el límite de 20 000 bytes y el detalle está en el prompt, así que es aceptable — `AGENTS.md` (Catálogo, fila del explorer).``
- `test-reviewer`: `` `tests/test_plugin_docs.py` (`test_explorer_bash_commands_are_the_ones_the_sandbox_image_has`): la lista `SANDBOX_COMMANDS` está escrita a mano en la prueba y puede quedar desfasada respecto de la imagen del sandbox. Conviene derivarla de una fuente única si existe. ``
- `test-reviewer`: `` `tests/test_plugin_docs.py` (`test_explorer_prompt_states_the_size_cap`): solo comprueba que aparece el texto `5 000`, no que sea el tope declarado ni que sea menor que el recorte de 6 000. Es débil, pero aceptable para una prueba de documentación. ``
- `test-reviewer`: `` `tests/test_coordinator_briefs.py` (`test_briefs_no_longer_exposes_the_explorer_depth`): las aserciones negativas con `hasattr` fijan la ausencia de símbolos. Es coherente con el cambio, pero no protege comportamiento. ``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 1.60 USD de 20.00 USD
- Tiempo: 669 s
- Agentes: 5