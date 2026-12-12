# visor-calendario-agentes-2

- Resultado: aceptada
- Rama: `feature/visor-calendario-agentes-2`
- Camino: `completo`
- SHA base: `3b7b994477972ad51c053bfaa766b79b6761522d`
- HEAD: `446dde1fc097b2808245c00c3ab0265ce9e3e544`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Visor: vista tipo calendario con una fila fija por agente`
- Descripción: ``## Qué Rediseñar la cascada de la corrida como una grilla tipo calendario (referencia: la vista de «Super Simple Software Factory» que compartió Fernando). ## Diseño - **Una fila por agente, siempre visible desde el inicio y en el orden del flujo:** `explorer`, `planner`, `implementer`, `reviewer`, `test-reviewer`. Los agentes que no participan en la corrida (por ejemplo en el camino directo) se ven **igual que los demás**, con su fila vacía. - **Columna izquierda de cada fila:** ícono y nombre con el color del agente, el modelo, y la barra «CONTEXTO n %» (dato del issue de % de contexto). - **Grilla:** líneas verticales de tiempo. Cada ejecución del agente es una caja en su fila con: ✓ / ✗ / en curso (borde punteado), nombre de la fase (`explorar`, `plan`, `implementar`, `revisar`), una frase de qué hace, la duración con ícono de reloj y, abajo, las marcas de cada herramienta usada. - Una nueva ronda (`--resume` tras una devolución) es otra caja en la misma fila, rotulada `revisión <…[recortado 562]``
- Issue: #33
- Criterio 1: `Al abrir el visor de una corrida que recién empieza se ven las cinco filas de agentes, aunque ninguno haya corrido.`
- Criterio 2: `Las filas mantienen el orden del flujo y ninguna se oculta ni se atenúa por no participar.`
- Criterio 3: `Cada caja muestra estado, fase, descripción, duración y marcas de herramientas; una devolución crea otra caja en la misma fila.`
- Criterio 4: ``La columna izquierda muestra modelo y % de contexto (con `—` si no hay dato).``
- Criterio 5: ``Sigue funcionando con copias rescatadas (`--traces`) y con datos viejos.``
- Criterio 6: ``Pruebas en `tests/test_traces_web.py` / `tests/test_dashboard_html.py`; `README.md` al día (`R-09`).``
- Criterio 7: `Con una corrida elegida cuyos datos aún no llegan, la vista muestra un texto de carga y no «Elija una corrida de las tarjetas…».`

## Qué se hizo
- `test(visor-calendario-agentes-2-E1): 🔴 grilla de calendario con una fila fija por agente`
- `feat(visor-calendario-agentes-2-E1): 🟢 cascada como grilla de calendario con una fila fija por agente`
- `test(visor-calendario-agentes-2-E1): revisión 1: pruebas de comportamiento de roundsOf con node (caracterización, sin 🔴)`
- `docs(visor-calendario-agentes-2-E1): revisión 1: README y AGENTS describen la grilla y quitan el grupo Sesión principal, el tooltip de contexto y la tanda histórica`
- `chore(visor-calendario-agentes-2-E1): versión 0.23.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `python -m pytest tests/test_traces_web.py tests/test_dashboard_html.py -q`
- `python -m pytest --cov --cov-branch --cov-report=xml -q`
- `diff-cover coverage.xml --compare-branch=<base> --fail-under=80`

## Observaciones menores
- `reviewer`: ``R-09: la frase corregida del `README.md` quedó mal construida. Dice «…se ve como un carril simple «Orquestador» debajo de las cinco filas se acota al tramo de eventos…» y le falta la «y» antes de «se acota». Está en `README.md:155`.``
- `reviewer`: ``Siguen pendientes las observaciones menores de la ronda anterior, que no bloquean: - una herramienta que cae justo en el límite entre dos rondas se marca en ambas cajas (`board/traces.js:773-776`); - algunas marcas pueden quedar fuera de una caja ensanchada (`board/traces.js:748-750`); - las cajas por ronda no tienen `<title>` (`board/traces.js:746-789`).``
- `test-reviewer`: ``Las pruebas de `buildRoundBox` (clase `round-error` o `round-running` y etiqueta «revisión k») siguen sin DOM simulado. Es la observación menor de la ronda anterior, y no bloquea.``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 6.81 USD de 20.00 USD
- Tiempo: 867 s
- Agentes: 8