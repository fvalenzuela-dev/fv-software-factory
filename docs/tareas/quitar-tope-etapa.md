# quitar-tope-etapa

- Resultado: no aceptada
- Motivo: Se superó el tope de gasto de la corrida.
- Rama: `feature/quitar-tope-etapa`
- Camino: `completo`
- SHA base: `25ba3649b05500002af7d769efa0b77d9fd936fa`
- HEAD: `3f363c2f4c85f7402e843116ff37ce2edd3eb9f2`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Plan: quitar el tope de 8 archivos y 400 líneas de la etapa para permitir la tarea completa`
- Descripción: `Issue #11 de GitHub (https://github.com/kuroroluzbell/fv-software-factory/issues/11). Qué: quitar el tope de tamaño de la etapa para que el planner planifique la tarea completa en una sola corrida, en vez de bloquearla y pedir que se parta en varios pedidos. Por qué: la corrida visor-agentes-en-trazas-20261211-233836 (issue #5) terminó no aceptada sin escribir código porque el planner estimó más de 400 líneas y declaró en blockers «no cabe en una etapa». Partir una issue a mano obliga a una persona a intervenir, y eso va contra la idea de una fábrica sin persona en el ciclo: se prefiere un PR más grande que una tarea sin hacer. Dónde vive hoy: schemas/plan.schema.json (stage.files maxItems 8, stage.estimated_lines maximum 400); agents/planner.md, sección «Qué cabe en una etapa» (los topes y el motivo (1) de blockers: no cabe en una etapa o son varios objetivos); board/board.py (MAX_STAGE_FILES = 8 y MAX_STAGE_LINES = 600, umbrales de diff-check --mode stage); coordinator/gates.py ch…[recortado 739]`
- Criterio 1: `schemas/plan.schema.json ya no limita stage.files a 8 ni stage.estimated_lines a 400; estimated_lines sigue siendo un entero >= 1, solo informativo.`
- Criterio 2: `agents/planner.md ya no menciona esos topes ni usa «no cabe en una etapa» o «son varios objetivos» como motivo de blockers; los motivos que quedan son solo un requisito faltante y una decisión de diseño.`
- Criterio 3: `Un plan con más de 8 archivos y más de 400 líneas estimadas pasa board/schema_check.py (prueba nueva).`
- Criterio 4: `Las constantes MAX_STAGE_FILES y MAX_STAGE_LINES ya no existen en board/board.py ni se referencian en el código, las pruebas ni la documentación.`
- Criterio 5: `diff-check --mode stage sigue midiendo files, lines, deleted_files y test_lines, pero ya no compara contra umbrales de etapa (exceeded vacío) y check_size en modo stage no da friction por tamaño; hay pruebas que lo verifican.`
- Criterio 6: `El camino directo no cambia: MAX_DIRECT_* y su fin «no aceptada» por tamaño siguen igual, y sus pruebas pasan sin cambios.`
- Criterio 7: `La suite completa pasa.`
- Criterio 8: `AGENTS.md y README.md quedan al día (R-09).`

## Qué se hizo
- `test(quitar-tope-etapa-E1): 🔴 la etapa no tiene tope de tamaño`
- `test(quitar-tope-etapa-E1): 🔴 ajusta pruebas viejas que amarraban el tope de la etapa`
- `feat(quitar-tope-etapa-E1): 🟢 quita el tope de tamaño de la etapa`
- `docs(quitar-tope-etapa-E1): revisión 1: deja la entrada del CHANGELOG solo en Sin publicar`

## Archivos
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `agents/planner.md`
- cambiado: `board/board.py`
- cambiado: `coordinator/gates.py`
- cambiado: `schemas/plan.schema.json`
- cambiado: `tests/test_board_diff_check.py`
- cambiado: `tests/test_coordinator_gates.py`
- cambiado: `tests/test_coordinator_review_cycle.py`
- cambiado: `tests/test_plugin_docs.py`
- cambiado: `tests/test_schema_check.py`

## Cómo verificarlo
- `python3 -m pytest -q`
- `python3 -m pytest -q tests/test_schema_check.py tests/test_board_diff_check.py tests/test_coordinator_gates.py tests/test_coordinator_review_cycle.py tests/test_plugin_docs.py`
- `grep -rn MAX_STAGE_ board coordinator tests agents skills schemas AGENTS.md README.md (sin resultados)`
- `python3 board/schema_check.py --schema schemas/plan.schema.json --file <plan con 12 archivos y 900 líneas> (código 0)`

## Por qué no se aceptó

## Costo
- Gasto: 5.08 USD de 5.00 USD
- Tiempo: 612 s
- Agentes: 7