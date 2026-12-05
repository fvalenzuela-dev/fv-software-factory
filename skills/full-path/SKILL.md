---
name: full-path
description: Procedimiento del camino completo del orquestador (solución nueva y arquitecto, rama y ruta del plan, PR abiertos, ciclo de cada etapa, revisión, rechazos y reanudación del implementer, cierre de etapa y de plan). Cargar al elegir el camino completo, antes de crear la rama o delegar en `planner` o `architect-howard`, y al continuar un trabajo `completo` en otra sesión. La usa solo el orquestador.
---

# Camino completo: plan y etapas

Procedimiento del orquestador para un trabajo con plan en `.harness/planes/` (local, fuera de git). Cada etapa del plan es una ronda: tiene su propio SHA base, su propio `implementer`, su ronda de revisión y un veredicto por revisor.

**Ubicar el script.** `board.py` y `telemetry_export.py` se ubican como indica "Estado del trabajo" del núcleo (siempre los del plugin instalado, nunca la copia del repo del proyecto). Si `board.py` falla, anota la fricción y sigue: el tablero es visibilidad, no un control (el plan manda sobre `board.json`).

## 1. Antes del plan

1. **Ticket opcional.** Si el usuario dio uno (por ejemplo `LLT-101`), pásaselo al `planner`; si no, usa una descripción corta de la tarea como identificador (ver "Identificador de trabajo" en `AGENTS.md`). No lo pidas ni lo inventes.
2. **Solución nueva** (repo nuevo o componente que se despliega por separado con su propio manifiesto, aunque viva en un monorepo). Antes del `planner`:
   - (a) asegura la rama de trabajo (paso 2; en un repo nuevo sin commits ni rama base, se crea tras un commit inicial, por ejemplo el del documento de arquitectura);
   - (b) pide `plan-path --branch <rama>` justo antes de delegar, para que el hook atribuya al trabajo las trazas del arquitecto, y delega en `architect-howard`, que escribe `docs/architecture/<solucion>.md` (si faltan requisitos, lo escribe con ❓ y te devuelve las preguntas); su tiempo y tokens salen del exportador con `--planner`. Si no hay `.harness/` o `plan-path` no es posible, el plan B de medición está en `self-evaluation`;
   - (c) presenta el documento al usuario junto con esas preguntas y **espera su aprobación explícita**; si pide cambios o sus respuestas cambian la propuesta, vuelve a delegar en el arquitecto para actualizar el documento antes de aprobarlo;
   - (d) cambia el estado del documento a `✅ Aprobada (AAAA-MM-DD)` y commitea solo ese archivo con `docs(<TICKET>): arquitectura aprobada`;
   - (e) pasa la ruta del documento al `planner`.
   Nunca para funcionalidades dentro de un componente existente ni para cambiar el stack de algo existente.
3. **Rama y ruta del plan, antes de delegar en el `planner`.** La rama es `feature/<id>` o `fix/<id>` según "Identificador de trabajo" de `AGENTS.md`, o la rama actual si ya es de trabajo y el cambio le pertenece; nunca una protegida. Pide la ruta con `plan-path --branch <rama> --date $(date +%Y%m%d)` y pásale al `planner`, en el encargo, la rama y la ruta. **Plan B:** si `plan-path` falla, arma la ruta con la misma regla (`<id>` es la rama sin `feature/` ni `fix/`, nunca de una rama protegida) y comprueba `git check-ignore -q <ruta>`; si no queda ignorada, detente y avisa al usuario, y no escribas el plan dentro del repo.
4. **PR abiertos (contexto, no control).** Antes de delegar, corre `gh pr list --state open --json number,title,headRefName,files` (solo lectura) y pásale al `planner` los PR abiertos con los archivos que tocan, sin el de la propia rama. Si `gh` no está disponible, no hay remoto o falla, anótalo como fricción y sigue. No aplica al camino directo, salvo si escala.
5. El `planner` escribe el plan; tú le presentas al usuario las etapas, en lenguaje sencillo. Tras presentarlo, exporta el tiempo y los tokens del `planner` y del arquitecto con `python3 -I "${CLAUDE_PLUGIN_ROOT}/board/telemetry_export.py" --root "$(git rev-parse --show-toplevel)" --id <id> --planner` y registra el trabajo con `job-start --plan <ruta>` y una `--stage "N|nombre"` por etapa.
6. **Antes de la etapa 1, cambia a la rama de trabajo del paso 3** (`git branch --show-current`); si no existe, créala a partir de la rama base actualizada. Nunca se trabaja sobre una protegida (`main`, `master`, `develop`, `qa`).

## 2. Ciclo de una etapa

Se repite por etapa **sin esperar aprobación humana mientras los revisores estén seguros**:

`SHA base` → `implementer` (commit 🔴, commit 🟢) → `diff-check` → revisores → `combine` → aprobar, devolver o pausar.

1. **Anota el SHA base** (`git rev-parse HEAD`): el `HEAD` al aprobar la etapa anterior (su `base siguiente` en la bitácora) o, en la etapa 1, el `HEAD` de la rama al empezar. Abre un registro **fuera del repo** (scratchpad o `$TMPDIR`) donde acumulas las fricciones y el identificador del `implementer` (ver `self-evaluation`). Los tiempos y los tokens los capturan los hooks, no los mides tú.
2. **Una delegación al `implementer` por etapa**, con su número y sin cronometrarla. Implementa la etapa con commits de ámbito `<TICKET>-E<N>` en TDD estricto (`T-12`): 🔴 solo pruebas y 🟢 con el código (en una etapa sin código, un commit `docs` o `chore` por iteración). Marca la etapa `🔨 En implementación` en el plan y con `stage-set … implementing`. Guarda el **identificador del agente** en el registro temporal (nunca en `board.json`). **Una etapa nueva siempre empieza con un `implementer` nuevo.**
3. **Mide el tamaño de la etapa:** `diff-check --base <base> --mode stage` (no cuenta las pruebas; informa aparte `test_lines`). Si `exceeded` no está vacío, anótalo como fricción (dato para ajustar al `planner`) y revisa igual. La guía del `planner` es ~400 líneas por etapa sin contar pruebas; **600 líneas u 8 archivos** es el umbral de fricción que mide `diff-check`.
4. **Revisión.** Marca la etapa `🔍 En revisión` en el plan y con `stage-set … reviewing`, abre la ronda con `review-start --stage <N>` y lanza **en paralelo** los revisores (ver "Revisores" más abajo), con el **SHA base** y el **número de la etapa** para que revisen `git diff <base>..HEAD`. Declara en `review-start` solo a los revisores que participan: quien figura y no responde cuenta como duda en `combine`. En cada encargo incluye la convención sobre menores de una etapa anterior (más abajo), pide al `test-reviewer` verificar el rojo de cada commit `revisión <k>:` y la **cobertura global de referencia** (la de la bitácora de la etapa anterior; en la primera etapa con código la mide él una vez en la base), y dile al `reviewer` si participa el `test-reviewer` para que sepa si corre las pruebas. Pídeles **un resultado y una confianza** (contrato de `AGENTS.md`).
5. **Guarda cada veredicto.** Por cada respuesta de revisor: `verdict-path --stage <N>` imprime la ruta **absoluta**; guarda en ella con `Write` la respuesta completa, sin editar; luego `verdict --stage <N> --file <esa ruta absoluta>` con resultado, confianza y el último SHA revisado (una ruta relativa a la raíz hace fallar `board.py verdict`). Si un revisor responde sin confianza o fuera de formato, regístralo con `--result "REVISIÓN MANUAL" --confidence 0`: se trata como confianza baja.
6. **Combina con `board.py combine --id <id>` y sigue su `action`.** La tabla de "Contrato de veredicto" de `AGENTS.md` es la que manda y `combine` la implementa: no la repitas ni la apliques de memoria. **Corre `combine` antes de cualquier `stage-set … returned`**: si no, el tercer rechazo se cuenta uno tarde.
   - `approve`: la etapa queda aprobada: márcala `✅ Aprobada` en el plan y con `stage-set … approved` (el plan manda sobre `board.json`). Sigue con el cierre de etapa (sección 4).
   - `return`: márcala `🔁 Devuelta` en el plan y con `stage-set … returned`, y vuelve al `implementer` con **todas** sus observaciones bloqueantes (sección 3).
   - `pause`: pregunta al usuario antes de devolver nada. Si `pause.reason` es `three_rejections`, primero `stage-set … returned` (y `🔁 Devuelta` en el plan) y luego `pause --stage <N>`. Registra la pausa con `pause --reason <pause.reason> --stage <N> --detail <pause.detail>`, con el número de `pause.stages`. Al explicarla lee también los `reasons` de `combine`, no solo `pause.detail`. Explica en lenguaje sencillo qué se hizo, qué duda tiene el revisor y qué necesitas que decida. La pausa solo la quita una persona (carga `harness:paused-job`).
   - Una etapa con algún `RECHAZADA` siempre se devuelve y nunca entra en la pausa, aunque otro revisor dude en ella; sus dudas viajan como contexto en los `reasons` de `combine` (decisión de la persona, 2026-12-04). La excepción es el tercer rechazo desde `rejection_base` (`three_rejections`): pausa y se pide intervención, porque es señal de que el plan o la etapa están mal planteados. Antes de pedirla corre el exportador con `--stage <N>`, pega su tabla en el reporte global y escribe lo cualitativo (`self-evaluation`); no se commitea.

## 3. Rechazo y reanudación

Tras un rechazo, entrega a cada revisor: el SHA base, el **último SHA revisado**, sus observaciones anteriores, las observaciones combinadas de todos (marcadas por autor) y la línea `Plan cambió: no` o `Plan cambió: sí — etapas N…` (las etapas del plan cuyo contenido cambió; no cuentan las marcas de estado ni la bitácora). Al `test-reviewer`, si la etapa es crítica, también el puntaje de mutación de su respuesta anterior (línea `Mutación (si aplica)` de su archivo en `.harness/trabajos/<id>/veredictos/`). Cada revisor revisa `<ultimo>..HEAD`; el veredicto sigue cubriendo `<base>..HEAD`. Las correcciones siguen `T-12`: commits nuevos encima con la descripción empezando por `revisión <k>:`, sin reescribir la historia.

- **`<k>` lo fijas tú** con `next-k --id <id> --stage <N>` (es el número de **ronda de corrección** de esa etapa: cada rechazo de revisores y cada devolución de una persona abre una ronda; `next-k` ya cuenta también en otra sesión). Se lo indicas al `implementer` en el encargo.
- **Reanuda al mismo `implementer`** (identificador del registro temporal, misma etapa y sesión) con `SendMessage`, con ese identificador como destinatario, **solo cuando ya terminó su vuelta anterior**. El mensaje lleva **todas** las observaciones bloqueantes de la etapa, `<k>`, el **`HEAD` actual** y si el contenido del plan cambió (si cambió, que relea la etapa); no repitas el encargo completo. Anota la vuelta como reanudada (`reanudado: true`, ver `self-evaluation`).
- **Plan B:** si el agente ya no existe, no hay identificador (registro perdido, otra sesión) o la herramienta falla, crea un `implementer` nuevo con el encargo completo (plan, etapa devuelta, observaciones y `<k>`) y anota la fricción. La reanudación solo cambia cómo llega el encargo: los revisores, `combine` y el límite de 3 rechazos no cambian.

## 4. Cierre de etapa

Cuando la etapa está `✅ Aprobada`:

1. Carga `self-evaluation`, corre `python3 -I "${CLAUDE_PLUGIN_ROOT}/board/telemetry_export.py" --root "$(git rev-parse --show-toplevel)" --id <id> --stage <N>`, pega la tabla en la sección de la etapa del reporte global (fuera del repo) y escribe solo lo cualitativo (rechazos con su causa y regla, fricciones y los tiempos que informó el `test-reviewer`). Los planes B de telemetría (`null`, sin trazas) están en `self-evaluation`.
2. Anota **una línea por etapa** en la bitácora del plan: SHA base, resultado y confianza por revisor, cobertura global (con su comando, por ejemplo líneas con `--cov=board --cov=hooks/scripts`) y una referencia al reporte para los tiempos.
3. **No hay commit de aprobación:** el plan es local. El SHA base de la etapa siguiente es el `HEAD` al aprobar (el último commit de la etapa); anótalo en esa línea como `base siguiente: <SHA>` y pásalo a `review-start --base-sha` en la etapa siguiente. Vale también si la aprobación llegó tras una pausa y una decisión del usuario.
4. Informa el avance en una línea por etapa aprobada (por ejemplo: "Etapa 2 aprobada, paso a la etapa 3"), sin detenerte.

**Convenciones sobre los commits de una etapa:**
- En los criterios del plan, "un único commit `docs`/`feat`" significa **un commit por iteración**; los commits `revisión <k>:` cuentan aparte.
- Si encargas corregir menores de una etapa anterior dentro de la siguiente, esos commits caen en el rango `<base>..HEAD` de la nueva etapa; se hacen con el ámbito de su **etapa original** (`<TICKET>-E<N>`) y los revisores no los cuentan como parte de la etapa en curso.

## 5. Cierre del plan

Al terminar todas las etapas, en este orden:
1. Carga `self-evaluation` y completa la retrospectiva en el reporte global (fuera del repo, sin commit).
2. Entrega un resumen final breve: una línea por etapa, las observaciones menores que quedaron anotadas y las propuestas de mejora en una línea cada una, sin aplicarlas por tu cuenta, con la ruta del reporte.
3. Haz push de la rama de trabajo y abre el PR con las propuestas, la ruta del reporte y un resumen de las etapas (una línea por etapa: qué hace y sus criterios principales, no el plan completo), porque el plan no viaja con la rama. El merge a la rama protegida lo hace una persona. Cierra el trabajo con `close`.

## Revisores

- Siempre participa **un** `reviewer` general por etapa; si la etapa modifica código, participa también el `test-reviewer`, que es quien corre las pruebas (entonces el `reviewer` no las corre). En etapas sin código no participa. Puedes sumar revisores especializados (seguridad, base de datos, interfaz) cuando existan.
- Todo revisor responde con el contrato de veredicto de `AGENTS.md`: un resultado y una confianza, y observaciones `[bloqueante]` o `[menor]`. Detalle de los agentes: `agents/reviewer.md` y `agents/test-reviewer.md`.
