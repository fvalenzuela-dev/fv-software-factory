# visor-agrandar-grilla

- Resultado: aceptada
- Rama: `feature/visor-agrandar-grilla`
- Camino: `directo`
- SHA base: `cef1c09c9e26a31cfea24d1652d8fe257f81cd85`
- HEAD: `9eabee42eadbe8e563ed459b48395adeecaf37cb`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: agrandar un poco la grilla de la cascada sin agrandar los textos`
- Descripción: `En el visor (board/dashboard.html y board/traces.js), la grilla de la cascada de la corrida se ve apretada. Se pide aumentarla un poco (del orden de un 20 %): más alto de filas y barras y algo más de espacio entre ellas, para que se lea mejor. Los textos (tamaño de fuente de etiquetas, ejes, chips y detalle) no deben cambiar.`
- Criterio 1: `Las constantes de tamaño de la cascada en board/traces.js (por ejemplo ROW_HEIGHT, BAR_HEIGHT, ROW_BOX_HEIGHT y afines) aumentan entre un 15 % y un 30 % respecto de sus valores actuales, manteniendo las proporciones entre ellas.`
- Criterio 2: `Ningún font-size ni tamaño de texto cambia en board/dashboard.html ni en board/traces.js.`
- Criterio 3: `Las pruebas existentes del visor pasan y hay una prueba que fija los nuevos valores de la grilla.`
- Criterio 4: `La documentación del visor (docs/tablero.md) se actualiza si menciona esos tamaños; si no, no se toca.`

## Qué se hizo
- `test(visor-agrandar-grilla): 🔴 fijar la grilla de la cascada ~20 % más grande`
- `feat(visor-agrandar-grilla): 🟢 agrandar ~20 % la grilla de la cascada sin tocar los textos`

## Archivos
- cambiado: `board/traces.js`
- cambiado: `docs/tablero.md`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `Las constantes de tamaño de la cascada en board/traces.js (por ejemplo ROW_HEIGHT, BAR_HEIGHT, ROW_BOX_HEIGHT y afines) aumentan entre un 15 % y un 30 % respecto de sus valores actuales, manteniendo las proporciones entre ellas.`
- `Ningún font-size ni tamaño de texto cambia en board/dashboard.html ni en board/traces.js.`
- `Las pruebas existentes del visor pasan y hay una prueba que fija los nuevos valores de la grilla.`
- `La documentación del visor (docs/tablero.md) se actualiza si menciona esos tamaños; si no, no se toca.`

## Observaciones menores
- `reviewer`: `` `STEP_TEXT_Y` sigue en 19 aunque la caja de paso ahora mide 35 px (antes 29). El texto queda unos 3 px por encima del centro vertical de la caja. Es un detalle visual que no incumple ningún criterio, porque el pedido prohibía tocar los textos, pero conviene revisarlo a ojo en el visor — `board/traces.js:92`. ``
- `reviewer`: ``No pude correr `ruff` porque no está instalado. El diff de Python es pequeño y solo de pruebas — `tests/test_traces_web.py:1388-1416`.``

## Problemas del cierre
- `No se subió la versión: CHANGELOG.md: no tiene entradas bajo '## [Sin publicar]'`

## Pruebas existentes modificadas o borradas
- `tests/test_traces_web.py`

## Costo
- Gasto: 0.58 USD de 20.00 USD
- Tiempo: 478 s
- Agentes: 2