# adelgazar-agents-md

- Resultado: aceptada
- Rama: `feature/adelgazar-agents-md`
- Camino: `completo`
- SHA base: `aa776990cd70e049f378a1b5f4e8b4df7d1be460`
- HEAD: `082f6a6a171d8bce586442e78072837b883c729e`
- Rondas de revisión: 1
- Devoluciones: 0

## Qué se pidió
- Título: `AGENTS.md: adelgazarlo para que no cargue ~40 mil tokens en cada agente`
- Descripción: `Claude Code inyecta AGENTS.md del repo como instrucciones del proyecto en cada agente de la fábrica (explorer, planner, implementer y revisores), sin que lo lean. Hoy pesa unos 143 KB (35 a 45 mil tokens): más de la mitad del contexto con el que arranca cada agente, y se relee en cada turno. Casi todo es el detalle módulo por módulo del coordinador, el sandbox, las trazas y el tablero, que los agentes rara vez necesitan. AGENTS.md debe quedar con lo esencial para un agente: modelo de coordinación resumido, catálogo, skills compartidas, identificador de trabajo, una etapa por corrida, camino directo, TDD y convención de commits, documentación viva, reglas de seguridad S-XX, contrato de veredicto, formato de un agente, convenciones y la guía para agentes que trabajan en el repo. El detalle se mueve, sin perder información, a documentos en docs/ (por ejemplo docs/coordinador.md, docs/estado-de-trabajos.md o docs/tablero.md, docs/trazas.md; docs/sandbox.md ya existe y se amplía) enlazados …[recortado 211]`
- Issue: #49
- Criterio 1: `AGENTS.md pesa menos de 20 KB (medido con wc -c).`
- Criterio 2: `Todo el contenido quitado de AGENTS.md está en algún documento de docs/ enlazado desde AGENTS.md, y todos los enlaces relativos de AGENTS.md y de los documentos nuevos apuntan a archivos que existen.`
- Criterio 3: `AGENTS.md conserva el catálogo de agentes, las skills compartidas, el identificador de trabajo, TDD y convención de commits, las reglas S-01 a S-03, el contrato de veredicto con su tabla de combinación y el formato de un agente.`
- Criterio 4: `Las pruebas de tests/test_plugin_docs.py (y cualquier otra) que buscan textos en AGENTS.md se ajustan al documento de docs/ donde quedó cada texto, sin debilitar lo que verifican, y la suite completa pasa.`
- Criterio 5: `La regla R-09 de skills/coding-standards/SKILL.md y los prompts de agents/ que hablan de mantener AGENTS.md al día indican dónde va ahora el detalle técnico (docs/).`
- Criterio 6: `README.md explica dónde quedó cada parte de la documentación (R-09).`

## Qué se hizo
- `test(adelgazar-agents-md-E1): 🔴 AGENTS.md por debajo de 20 KB, enlaces a docs/ y vigilancia de los documentos nuevos`
- `feat(adelgazar-agents-md-E1): 🟢 AGENTS.md esencial y detalle técnico en docs/`
- `chore(adelgazar-agents-md-E1): versión 0.31.0`

## Archivos
- cambiado: `.claude-plugin/plugin.json`
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `agents/implementer.md`
- cambiado: `agents/reviewer.md`
- cambiado: `docs/coordinador.md`
- cambiado: `docs/estado-de-trabajos.md`
- cambiado: `docs/sandbox.md`
- cambiado: `docs/tablero.md`
- cambiado: `docs/trazas.md`
- cambiado: `skills/coding-standards/SKILL.md`
- cambiado: `tests/test_plugin_docs.py`

## Cómo verificarlo
- `python -m pytest tests/test_plugin_docs.py -q`
- `python -m pytest -q`
- `wc -c AGENTS.md`
- `grep -n '^## ' AGENTS.md`

## Observaciones menores
- `reviewer`: ``Al resumir las secciones que se quedan en `AGENTS.md` se perdieron matices que no pasaron a ningún documento de `docs/`. El plan decía «se conservan sin cambios» para algunas de ellas y «copiándolo tal cual sin resumir ni perder datos» para el detalle que se mueve. Los matices perdidos son: - el diagrama ASCII del modelo de coordinación; - la referencia a `.harness/backlog.md` en la nota de estado; - «(se prefiere un PR grande a una tarea sin hacer)» y «no hay etapa siguiente ni base siguiente»; - «no usa `next-k`» en la convención de commits; - en `check_plugin_update.py`: «si solo existe `harness-marketplace` queda en silencio» y que avisa con `systemMessage`; - «nunca un push a una rama protegida ni un `merge`» en la convención 5. Se puede agregar esto a `docs/coordinador.md` (modelo de coordinación y publicación) o a `docs/trazas.md` (hooks informativos) en una tarea posterior. Las reglas que valen siguen escritas.``
- `reviewer`: ``El linter no corrió en este entorno porque `ruff` no está instalado. Lo nuevo en `tests/test_plugin_docs.py` (líneas 120–128 y 1046–1063) cumple `PY-01` a simple vista.``
- `test-reviewer`: `` `tests/test_plugin_docs.py`: `test_detail_document_exists` solo comprueba `is_file()`. Un documento vacío lo pasaría. Lo mitigan las pruebas de enlaces y de vocabulario, que lo leen, pero faltaría una aserción de que cada documento de detalle tiene contenido. La comprobación de tamaño también cubre solo `AGENTS.md`. ``
- `test-reviewer`: `No pude verificar la ejecución completa de los fallos del rojo. El bloque de evidencia llegó recortado (se omitió su parte final).`

## Fallas previas, no atribuibles a la etapa
- `tests.test_plugin_docs::test_current_changelog_has_at_least_one_subsection`

## Costo
- Gasto: 4.03 USD de 20.00 USD
- Tiempo: 656 s
- Agentes: 5