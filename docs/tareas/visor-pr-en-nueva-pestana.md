# visor-pr-en-nueva-pestana

- Resultado: aceptada
- Rama: `fix/visor-pr-en-nueva-pestana`
- Camino: `directo`
- SHA base: `181267578bb17bfd8ce15b3ece8fc35f4aaa3a51`
- HEAD: `e3f9aa7029675a9850fe442aa78ee58e27cd1f14`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `Visor: abrir el PR en una pestaña nueva`
- Descripción: `En el visor (board/traces.js, cápsula de estado del encabezado, alrededor de safePullRequestUrl), el enlace al PR de una corrida aceptada se abre en la misma pestaña y reemplaza al visor (el enlace tiene rel="noopener noreferrer" pero no target). Se quiere que abra en una pestaña o ventana nueva (target="_blank"), conservando rel="noopener noreferrer" y la regla de que solo se enlaza una URL https:. Si hay otros enlaces externos del visor a GitHub (por ejemplo en tarjetas o estadísticas), aplicar lo mismo.`
- Criterio 1: `El enlace al PR de la cápsula de estado tiene target="_blank" y rel="noopener noreferrer".`
- Criterio 2: `Un pr_url que no es https: sigue sin mostrarse como enlace.`
- Criterio 3: `Cualquier otro enlace del visor que lleve fuera del tablero (por ejemplo a GitHub) abre también en una pestaña nueva con rel="noopener noreferrer".`
- Criterio 4: `Las pruebas de tests/test_traces_web.py cubren target y rel del enlace al PR; la suite completa pasa.`
- Criterio 5: `docs/tablero.md queda al día si describe el enlace (R-09).`

## Qué se hizo
- `test(visor-pr-en-nueva-pestana): 🔴 el enlace al PR abre en pestaña nueva`
- `feat(visor-pr-en-nueva-pestana): 🟢 abrir el enlace al PR en una pestaña nueva`
- `chore(visor-pr-en-nueva-pestana): versión 0.37.2`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `board/traces.js`
- cambiado: `docs/tablero.md`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `El enlace al PR de la cápsula de estado tiene target="_blank" y rel="noopener noreferrer".`
- `Un pr_url que no es https: sigue sin mostrarse como enlace.`
- `Cualquier otro enlace del visor que lleve fuera del tablero (por ejemplo a GitHub) abre también en una pestaña nueva con rel="noopener noreferrer".`
- `Las pruebas de tests/test_traces_web.py cubren target y rel del enlace al PR; la suite completa pasa.`
- `docs/tablero.md queda al día si describe el enlace (R-09).`

## Observaciones menores
- `reviewer`: ``La prueba es estática, sobre el texto de `traces.js`, y no ejercita el DOM. Sigue el estilo de las demás pruebas del archivo, así que basta para este cambio — `tests/test_traces_web.py:442`.``

## Costo
- Gasto: 0.49 USD de 20.00 USD
- Tiempo: 437 s
- Agentes: 2