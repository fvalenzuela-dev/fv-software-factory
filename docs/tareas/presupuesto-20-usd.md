# presupuesto-20-usd

- Resultado: aceptada
- Rama: `feature/presupuesto-20-usd`
- Camino: `directo`
- SHA base: `4e4fa7ae32a5281acaf15b1d5901d5a614ca3106`
- HEAD: `f97e77578517e420e911aa642cd0fdcb3883d83a`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Coordinador: subir el presupuesto por defecto de la corrida de 5 a 20 USD`
- Descripción: `Issue #14 de GitHub (https://github.com/kuroroluzbell/fv-software-factory/issues/14). Qué: subir el presupuesto por defecto de una corrida de 5 USD a 20 USD (DEFAULT_BUDGET_USD en coordinator/request.py). Por qué: la corrida quitar-tope-etapa-20261211-234547 (issue #11) terminó no aceptada por superar el tope de gasto (5,08 de 5,00 USD) cuando ya había hecho todo el trabajo. En el camino completo una sola devolución ya agota 5 USD, y la fábrica permite hasta 3 devoluciones. Dónde vive: coordinator/request.py (DEFAULT_BUDGET_USD = 5); documentación que nombra el valor: AGENTS.md (limits: «budget_usd 5 … por defecto»), docs/sandbox.md y README.md si lo menciona; pruebas: tests/test_coordinator_request.py y cualquier otra que fije el 5 por defecto. Los resúmenes viejos de docs/tareas/ no se tocan.`
- Criterio 1: `Un pedido sin limits.budget_usd queda con un presupuesto de 20 USD (prueba).`
- Criterio 2: `Un pedido con limits.budget_usd explícito y --budget-usd de run.py siguen mandando sobre el valor por defecto (las pruebas existentes pasan).`
- Criterio 3: `agent_timeout_s (900) y total_timeout_s (3600) por defecto no cambian.`
- Criterio 4: `No quedan menciones del 5 USD por defecto en AGENTS.md, README.md, docs/sandbox.md ni commands/lanzar.md; los resúmenes de docs/tareas/ no se tocan.`
- Criterio 5: `La suite completa pasa.`
- Criterio 6: `AGENTS.md, README.md y CHANGELOG.md quedan al día (R-09).`

## Qué se hizo
- `test(presupuesto-20-usd): 🔴 el presupuesto por defecto es 20 USD`
- `test(presupuesto-20-usd): 🔴 el resumen muestra el presupuesto por defecto de 20 USD`
- `feat(presupuesto-20-usd): 🟢 subir el presupuesto por defecto de la corrida de 5 a 20 USD`
- `docs(presupuesto-20-usd): revisión 1: E14 usa topes propios, no los de por defecto`

## Archivos
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `coordinator/request.py`
- cambiado: `docs/sandbox.md`
- cambiado: `tests/test_coordinator_request.py`
- cambiado: `tests/test_coordinator_summary.py`

## Cómo verificarlo
- `Un pedido sin limits.budget_usd queda con un presupuesto de 20 USD (prueba).`
- `Un pedido con limits.budget_usd explícito y --budget-usd de run.py siguen mandando sobre el valor por defecto (las pruebas existentes pasan).`
- `agent_timeout_s (900) y total_timeout_s (3600) por defecto no cambian.`
- `No quedan menciones del 5 USD por defecto en AGENTS.md, README.md, docs/sandbox.md ni commands/lanzar.md; los resúmenes de docs/tareas/ no se tocan.`
- `La suite completa pasa.`
- `AGENTS.md, README.md y CHANGELOG.md quedan al día (R-09).`

## Observaciones menores
- `reviewer`: `` `ruff check` y `ruff format --check` siguen sin poder correrse porque la herramienta no está instalada en el entorno. El único cambio de código de la corrida es un literal numérico — `coordinator/request.py:23`. ``

## Costo
- Gasto: 2.77 USD de 5.00 USD
- Tiempo: 425 s
- Agentes: 4