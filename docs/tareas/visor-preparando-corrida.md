# visor-preparando-corrida

- Resultado: aceptada
- Rama: `fix/visor-preparando-corrida`
- Camino: `directo`
- SHA base: `d0252b44256398f15f419a37746481e9820f8ec3`
- HEAD: `9a034fbfa4a4c1e9c5fb1c67722914969effa385`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: mostrar «Preparando la corrida…» mientras no hay trazas`
- Descripción: ``## Qué Durante el primer minuto de una corrida (cortafuegos, clonado y arranque del contenedor) el visor queda en blanco porque `traces.db` todavía no existe o no tiene trabajos. Debe decir «Preparando la corrida…» con un indicador de actividad, en vez de parecer detenido.``
- Issue: #36
- Criterio 1: ``Con `"traces": false` o `jobs` vacío en el visor de una corrida en vivo, se muestra «Preparando la corrida…» en vez del aviso de «no hay trazas» o de una pantalla vacía.``
- Criterio 2: `En cuanto aparece el trabajo, el visor lo muestra sin recargar.`
- Criterio 3: `El tablero del host o una copia rescatada sin trazas siguen mostrando el aviso actual (no dicen «preparando»).`
- Criterio 4: ``Pruebas en `tests/test_traces_web.py`; `README.md` al día si describe el aviso (`R-09`).``

## Qué se hizo
- `test(visor-preparando-corrida): 🔴 el visor en vivo dice «Preparando la corrida…» sin trazas`
- `feat(visor-preparando-corrida): 🟢 el visor en vivo dice «Preparando la corrida…» mientras no hay trabajos`
- `chore(visor-preparando-corrida): versión 0.19.1`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/trace_server.py`
- cambiado: `board/traces.js`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- ``Con `"traces": false` o `jobs` vacío en el visor de una corrida en vivo, se muestra «Preparando la corrida…» en vez del aviso de «no hay trazas» o de una pantalla vacía.``
- `En cuanto aparece el trabajo, el visor lo muestra sin recargar.`
- `El tablero del host o una copia rescatada sin trazas siguen mostrando el aviso actual (no dicen «preparando»).`
- ``Pruebas en `tests/test_traces_web.py`; `README.md` al día si describe el aviso (`R-09`).``

## Observaciones menores
- `reviewer`: `` **La lógica de `traces.js` solo tiene pruebas que leen el texto del archivo**, sin ejecutar JavaScript: no cubren el paso de «preparando» a la corrida dibujada. Ningún navegador verificó el comportamiento. — `tests/test_traces_web.py:820-834` ``
- `reviewer`: `` **`R-07`:** `API_JOBS_SEGMENT = "jobs"` repite el literal `"jobs"` que ya está en `API_ROUTES`. Se podría usar la constante en las dos partes. — `board/trace_server.py:89` y `board/trace_server.py:303` ``
- `reviewer`: `` **`live` también se agrega cuando `api_response` devuelve un estado de error en `/api/jobs`.** No tiene efecto práctico. — `board/trace_server.py:414` ``

## Costo
- Gasto: 1.46 USD de 20.00 USD
- Tiempo: 445 s
- Agentes: 2