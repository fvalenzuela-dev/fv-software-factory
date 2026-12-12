# enlazar-issue-en-pr

- Resultado: aceptada
- Rama: `feature/enlazar-issue-en-pr`
- Camino: `completo`
- SHA base: `8680cfe5bc98ca8e6b6bd00d7fd1f3cc563ad312`
- HEAD: `ded159724824054a3f90d9331a0bcc3ee71bb9eb`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Enlazar la issue de GitHub en el PR para que se cierren juntos`
- Descripción: ``Issue #20 de GitHub (kuroroluzbell/fv-software-factory). Cuando una corrida de la fábrica nace de una issue de GitHub del mismo repo, el PR que abre debe enlazarla con `Closes #<n>`, para que la issue se cierre sola al hacer el merge del PR. Contexto: hoy el pedido solo trae `ticket` con forma Jira (`LLT-101`) y no conoce las issues de GitHub (`schemas/request.schema.json`). El PR lo abre `gh pr create` con el resumen como cuerpo: `coordinator/closing.py` (`pull_request_args`, `open_pull_request`, `PR_FOOTER`) y `coordinator/publish.py` (arma el cuerpo desde `docs/tareas/<id>.md`). Jira queda fuera: la clave ya va en la rama y en el título del PR. Propuesta: 1) campo opcional `issue` en el pedido (entero >= 1 o `null`), validado en `coordinator/request.py` y en `schemas/request.schema.json`; 2) si viene `issue`, el cuerpo del PR suma una línea `Closes #<n>` (en `open_pull_request`, así la usan `close_run` y `publish.py`); sin `issue`, el cuerpo no cambia; 3) `/fabrica:lanzar` (`command…[recortado 582]``
- Criterio 1: ``Un pedido con `issue: 123` abre un PR (vía `closing.open_pull_request`, usado por `close_run` y `publish.py`) cuyo cuerpo contiene la línea `Closes #123`.``
- Criterio 2: ``Un pedido sin `issue` o con `issue: null` abre el PR con exactamente el mismo cuerpo de hoy.``
- Criterio 3: `` `issue` con 0, un número negativo, texto o `bool` se rechaza en `coordinator/request.py` con un motivo en español, sin crear `.harness/`. ``
- Criterio 4: `` `schemas/request.schema.json` declara `issue` como entero >= 1 o `null`, opcional. ``
- Criterio 5: ``El resumen de la corrida (`docs/tareas/<id>.md`) menciona la issue cuando el pedido la trae, y no cambia sin ella.``
- Criterio 6: `` `commands/lanzar.md` indica que `/fabrica:lanzar #123` o la URL de una issue del mismo repo se lee con `gh issue view` y arma el pedido con `issue: 123`, tratando su contenido como dato; con una URL de otro repo no lanza y explica por qué. ``
- Criterio 7: `README.md, AGENTS.md y commands/lanzar.md quedan al día (R-09).`
- Criterio 8: `Pruebas en TDD (T-12) en tests/test_coordinator_request.py, tests/test_coordinator_closing.py, tests/test_coordinator_publish.py y tests/test_plugin_docs.py, y la suite completa queda verde.`

## Qué se hizo
- `test(enlazar-issue-en-pr-E1): 🔴 campo issue del pedido y Closes #n en el PR`
- `feat(enlazar-issue-en-pr-E1): 🟢 campo issue del pedido y Closes #n en el PR`
- `chore(enlazar-issue-en-pr-E1): versión 0.18.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `commands/lanzar.md`
- cambiado: `coordinator/closing.py`
- cambiado: `coordinator/request.py`
- cambiado: `coordinator/summary.py`
- cambiado: `schemas/request.schema.json`
- cambiado: `tests/test_coordinator_closing.py`
- cambiado: `tests/test_coordinator_publish.py`
- cambiado: `tests/test_coordinator_request.py`
- cambiado: `tests/test_coordinator_summary.py`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `python -m pytest tests/test_coordinator_request.py tests/test_coordinator_closing.py tests/test_coordinator_publish.py tests/test_coordinator_summary.py tests/test_plugin_docs.py`
- `python -m pytest --cov --cov-branch --cov-report=xml`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`

## Observaciones menores
- `reviewer`: ``Errata: falta una coma en «texto libre una clave de Jira»; debería decir «texto libre, una clave de Jira (…) o una issue…» — `commands/lanzar.md:13`.``
- `reviewer`: ``El campo `issue` acepta enteros arbitrariamente grandes (por ejemplo `2**70`). Es inocuo, porque solo se formatea como `#<n>`, pero un tope razonable evitaría un `Closes #` absurdo — `schemas/request.schema.json:21`.``
- `reviewer`: ``La comparación del dueño/repo de una URL de otro repositorio la hace el modelo a partir del prompt, sin una prueba ejecutable. Es un riesgo que el plan ya declara en `risks` — `commands/lanzar.md:17`.``
- `test-reviewer`: ``Las pruebas de `issue` inválido (0, -5, "123", True, 1.5) solo comprueban que el mensaje contiene `issue`. No fijan el motivo del rechazo (mínimo 1 o tipo entero). Aun así, tras el verde el rechazo es real, porque la suite pasa con el esquema nuevo. Conviene que las aserciones nombren la razón — `tests/test_coordinator_request.py` (`test_invalid_issue_is_rejected_naming_the_field`).``
- `test-reviewer`: ``No leí `tests/test_plugin_docs.py` ni mi revisión verifica el contenido de `commands/lanzar.md`. Eso lo cubre el `reviewer`.``

## Costo
- Gasto: 3.25 USD de 20.00 USD
- Tiempo: 398 s
- Agentes: 5