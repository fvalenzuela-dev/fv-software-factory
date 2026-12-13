# readme-guia-de-uso

- Resultado: aceptada
- Rama: `feature/readme-guia-de-uso`
- Camino: `completo`
- SHA base: `c6ee706ce0bc263cd0d7a4134e1b10462574f8ed`
- HEAD: `4354cc0e44060f5a3a59ce825fd1f441e9142be5`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `README: reescribirlo como guía de uso de la fábrica, con credenciales por sistema operativo`
- Descripción: `El README.md (~36 KB) está desactualizado y sobrecargado: dice que falta la coordinación en Python (Fase 2) y el lanzador (Fase 3) y que el coordinador «todavía no existe» (ya corre de punta a punta); habla de que el coordinador «clasifica el pedido» (no hay clasificador, D4: el camino lo declara el pedido); se titula «Harness» y la estructura muestra harness/ (el producto es la fábrica, plugin fabrica); el visor descrito está desfasado (cajas que crecen en vivo, «Compuertas (n)», cápsulas de indicadores en el encabezado, cascada compacta); tiene restos (nota 0.1.0 → 0.2.0 del aviso de actualización, «pruebas del hook de actualización» cuando es toda la suite, dos secciones «Probar cambios locales», «Contribuir» sin docs/) y detalle que no corresponde (la línea de coordinator/ en «Estructura», la historia de experimentos de la Fase 0, un párrafo de ~3 KB del visor, los códigos de salida de run.py y stop.py). Reescribirlo como guía para quien usa la fábrica, sin perder información (lo q…[recortado 2339]`
- Issue: #68
- Criterio 1: `README.md pesa menos de 15 KB (wc -c) y no dice que el coordinador o el lanzador «falta», «todavía no existe» o «clasifica» el pedido.`
- Criterio 2: `El título y la estructura usan el nombre de la fábrica (fabrica), no «Harness» ni harness/.`
- Criterio 3: `Hay una sección «Credenciales» con la tabla de Claude, GitHub, Jira y GitLab (GitLab marcado como no soportado) y bloques para macOS, Linux y Windows (WSL2 recomendado, sin setx, lo no verificado marcado «no probado»); ningún ejemplo trae un token real ni lo escribe en un archivo del repo.`
- Criterio 4: `El roadmap marca lo hecho de la Fase 2 y la Fase 3 según el estado real del repo.`
- Criterio 5: `Todo lo que sale del README está en algún documento de docs/ enlazado, y todos los enlaces relativos del README y de esos documentos apuntan a archivos que existen.`
- Criterio 6: `Hay una sola sección «Probar cambios locales», sin la nota de la 0.1.0 → 0.2.0, y «Contribuir» menciona docs/ (R-09).`
- Criterio 7: `tests/test_plugin_docs.py y cualquier prueba que lea el README se ajustan sin debilitar lo que verifican, y la suite completa pasa.`

## Qué se hizo
- `test(readme-guia-de-uso-E1): 🔴 pruebas del README como guía de uso`
- `feat(readme-guia-de-uso-E1): 🟢 README como guía de uso con credenciales por sistema operativo`
- `test(readme-guia-de-uso-E1): 🔴 revisión 1: pruebas de docs sin duplicados ni contradicciones`
- `fix(readme-guia-de-uso-E1): 🟢 revisión 1: docs sin duplicados ni contradicciones`
- `chore(readme-guia-de-uso-E1): versión 0.35.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `docs/sandbox.md`
- cambiado: `docs/tablero.md`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `wc -c README.md`
- `python3 -m pytest tests/test_plugin_docs.py`
- `python3 -m pytest`

## Observaciones menores
- `reviewer`: ``R-09: la sección «Visor y estadísticas» de `docs/tablero.md` (líneas 14-23) se solapa en parte con la sección «Tablero» que tiene arriba. Un ejemplo: la viñeta «Cajas en vivo» (`docs/tablero.md:19`) y «Cajas de la cascada en vivo» (`docs/tablero.md:11`). No se contradicen. Conviene fusionarlas más adelante. — `docs/tablero.md:11`, `docs/tablero.md:19`.``
- `reviewer`: ``Las pruebas nuevas usan `MOVED_DOCS_FILES[0]` para referirse a `coordinador.md`, y así la prueba depende del orden de la lista. Sería más claro una constante propia, como `COORDINATOR_DOC_FILE`. — `tests/test_plugin_docs.py:1253-1258`.``
- `test-reviewer`: ``T-02: la prueba de códigos de salida ahora comprueba solo `docs/coordinador.md`, y la frase contradictoria tiene una guarda negativa. Con eso queda resuelta mi observación anterior.``
- `test-reviewer`: `T-02: la sección «Credenciales» ahora se verifica con las cuatro variables específicas. Con eso queda resuelta mi observación anterior sobre frases genéricas.`
- `test-reviewer`: ``T-01: `tablero.md` ya tiene la prueba de `HARNESS_TRACES`. El resto del contenido nuevo de `docs/sandbox.md` («Preparando la corrida…», los pasos «preparar contenedor» y el mensaje de fin del visor) no tiene prueba directa. El plan tampoco lo exigía.``
- `test-reviewer`: ``T-01: la rama `end == -1` de `readme_section` sigue sin ejercerse — `tests/test_plugin_docs.py:1185`.``

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 3.75 USD de 20.00 USD
- Tiempo: 991 s
- Agentes: 8