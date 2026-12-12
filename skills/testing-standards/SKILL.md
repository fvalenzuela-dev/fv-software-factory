---
name: testing-standards
description: Reglas de pruebas obligatorias del harness: TDD estricto (las pruebas se escriben primero y fallan por la razón correcta), cobertura mínima del 80 % sobre el código nuevo o modificado, tipo de prueba según el cambio (unitarias, integración, funcionales, end-to-end, carga, mutación) y calidad de las pruebas (aserciones reales, determinismo, regresión). Cargar SIEMPRE antes de escribir, planificar o revisar pruebas. La usan el planner, el implementer y el test-reviewer.
---

# Reglas de pruebas

El objetivo no es llegar a un número, sino tener **pruebas que fallen cuando el código está mal**. La cobertura es el piso; la calidad es lo que importa.

- El **planner** define qué tipos de prueba necesita cada etapa.
- El **implementer** escribe las pruebas **en la misma etapa** que el código y **antes** que él (TDD, ver `T-12`), nunca en una etapa aparte "de tests".
- El **test-reviewer** las verifica y cita el identificador (`T-XX`) en cada observación.

Para agregar reglas nuevas, ver [Cómo agregar una regla](#cómo-agregar-una-regla).

## Alcance

- Las reglas aplican al **código nuevo o modificado** en la etapa en curso.
- El código existente sin pruebas no se exige cubrir, salvo que la etapa lo modifique.

---

## T-01 · Cobertura mínima del 80 % sobre lo cambiado

- El código **nuevo o modificado** en la etapa debe tener al menos **80 % de cobertura de líneas y 80 % de ramas**.
- Se mide sobre el **diff**, no sobre todo el proyecto: así un proyecto antiguo con poca cobertura no bloquea cada cambio, pero todo lo nuevo nace cubierto.
- La cobertura **global** del proyecto no puede bajar respecto a la que tenía antes de la etapa.

Si el lenguaje tiene skill (ver `coding-standards` → Lenguaje del proyecto), sus comandos mandan; esta tabla es el respaldo para lenguajes sin skill.

| Stack | Cobertura | Cobertura sobre el diff |
|---|---|---|
| JavaScript / TypeScript | `jest --coverage` / `vitest run --coverage` | `diff-cover` sobre el reporte `lcov` / `cobertura` |
| Java / Kotlin | JaCoCo | `diff-cover` sobre el XML de JaCoCo |
| C# / .NET | `coverlet` | `diff-cover` sobre el reporte `cobertura` |
| Go | `go test -coverprofile=cover.out -covermode=atomic` | convertir con `gocover-cobertura` y usar `diff-cover` |

Si el proyecto ya tiene su propia herramienta o umbral configurado, se usa esa, siempre que el umbral no sea menor a 80 %.

## T-02 · Toda prueba tiene aserciones reales

Una prueba debe **fallar si el comportamiento cambia**. Están prohibidas:
- Pruebas sin aserciones o que solo verifican que "no lanza error" cuando hay un resultado que comprobar.
- Aserciones triviales (`assert True`, `expect(x).toBeDefined()` como única verificación).
- Snapshots como única aserción de lógica de negocio.

Pregunta de control: **"si rompo esta línea del código, ¿alguna prueba falla?"** Si la respuesta es no, la prueba no sirve aunque sume cobertura.

```python
# Mal: cubre la función, pero no verifica nada
def test_calculate_total():
    calculate_total([10, 20])

# Bien
def test_calculate_total_returns_sum_of_prices():
    prices = [10, 20]

    total = calculate_total(prices)

    assert total == 30
```

> En las pruebas se permiten literales en comparaciones y aserciones (excepción de `R-05` y `R-06` en `coding-standards`): el valor esperado a la vista hace la prueba más legible.

## T-03 · El tipo de prueba depende del cambio

Si el lenguaje tiene skill (ver `coding-standards` → Lenguaje del proyecto), sus herramientas mandan (en Python, `PY-06`); la columna "Herramientas sugeridas" es el respaldo para lenguajes sin skill.

| Si la etapa… | Pruebas obligatorias | Herramientas sugeridas |
|---|---|---|
| Agrega o cambia lógica (cálculos, reglas, validaciones) | Unitarias | La del proyecto (Jest, Vitest, JUnit, xUnit, `go test`) |
| Agrega o cambia un endpoint de API | **Funcionales/integración**: request → response real, códigos de estado, validación de entrada, errores, autenticación | Supertest, MockMvc/RestAssured, `WebApplicationFactory` |
| Persiste o consulta datos | Integración contra una base **del mismo motor** que producción | Testcontainers o el contenedor del proyecto |
| Cambia la interfaz | Pruebas de componente; **end-to-end** si toca un flujo crítico (login, pago, registro) | Testing Library, Playwright |
| Corrige un bug | Prueba de **regresión** (ver T-05) | La del proyecto |
| Afecta un endpoint crítico o de alto tráfico (el plan lo indica) | **Carga** (ver T-10) | k6 |
| Toca lógica crítica (el plan la marca como crítica) | **Mutación** (ver T-11) | Stryker, PIT, Stryker.NET |

Una etapa puede requerir varios tipos a la vez.

> `T-12` (TDD estricto) aplica a todas las filas salvo **Mutación**, porque `T-11` mide sobre pruebas que ya existen. En los demás tipos, la prueba se escribe primero y debe fallar antes de escribir el código.

## T-04 · Camino feliz, errores y bordes

Cada comportamiento nuevo se prueba en al menos tres situaciones, cuando aplique:
- **Camino feliz:** la entrada esperada produce el resultado esperado.
- **Errores:** entradas inválidas, recursos inexistentes, fallas de dependencias.
- **Bordes:** vacío, nulo, límites numéricos, máximos de longitud, duplicados.

## T-05 · Todo bug corregido trae su prueba de regresión

La prueba debe **fallar sin la corrección y pasar con ella**. Es la única forma de demostrar que el bug no vuelve.

## T-06 · Pruebas deterministas e independientes

- Sin `sleep` ni esperas fijas: se usan esperas por condición o relojes simulados.
- Fechas, horas y valores aleatorios controlados (relojes falsos, semillas fijas).
- Sin llamadas a servicios externos reales (APIs de terceros, correo, pagos).
- Cada prueba prepara y limpia sus propios datos; el orden de ejecución no importa.

## T-07 · Mocks solo en las fronteras

- Se simulan las dependencias **externas** (APIs de terceros, colas, correo, reloj).
- **No** se simula la unidad que se está probando ni la lógica propia del proyecto.
- La persistencia se prueba contra una base real del mismo motor (T-03), no con mocks del repositorio.
- Esa base debe ser **local y temporal**: SQLite o un contenedor de **Testcontainers** creado y destruido por la propia prueba. Nunca una base compartida, de desarrollo, de QA o de producción (regla de seguridad `S-03`). Las credenciales del contenedor se generan en la prueba; no se leen de archivos `.env`.

## T-08 · Nombres y estructura

- Nombres de pruebas **en inglés** (coherente con `R-01`) que describan el comportamiento: `test_returns_404_when_user_does_not_exist`, `it('rejects an expired token')`.
- Estructura **Arrange – Act – Assert**, con las tres partes separadas visualmente.
- Una prueba verifica un solo comportamiento.

## T-09 · Prohibido hacer trampa con la cobertura

- No se desactivan ni se saltan pruebas (`skip`, `xit`, `@Disabled`, `t.Skip`) para que la etapa pase.
- No se excluyen archivos del reporte de cobertura para llegar al umbral.
- No se escriben pruebas cuyo único fin es ejecutar líneas sin verificar nada (ver T-02).

Si una exclusión es legítima (código generado, configuración), se justifica en el plan.

## T-10 · Pruebas de carga

Se exigen cuando el plan marca un endpoint como **crítico o de alto tráfico**.

- Herramienta por defecto: **k6** (o la que ya use el proyecto).
- El script se guarda en el repositorio (por ejemplo `tests/load/<endpoint>.js`) y define **umbrales** que hacen fallar la prueba:

```js
export const options = {
  vus: 50,
  duration: '1m',
  thresholds: {
    http_req_duration: ['p(95)<300'],
    http_req_failed: ['rate<0.01'],
  },
};
```

- Los umbrales (latencia p95, tasa de error, usuarios concurrentes, duración) se definen **en el plan**, no se inventan al implementar.
- Se ejecutan **solo contra el entorno local**. Nunca contra producción ni contra entornos compartidos (staging, QA, desarrollo compartido), aunque se tenga acceso.

## T-11 · Pruebas de mutación en lógica crítica

Se exigen cuando el plan marca la etapa como **crítica** (cálculos de dinero, reglas de negocio centrales, autorización).

- La herramienta introduce pequeños errores en el código ("mutantes") y verifica que alguna prueba falle. Es la mejor forma de medir si las pruebas realmente protegen.
- Puntaje mínimo de mutación: **70 %** sobre los archivos de la etapa.
- Se ejecuta solo sobre los archivos modificados, para que sea rápido.
- **Runner solo con pruebas unitarias:** la mutación se mide con las pruebas unitarias del código cambiado; las end-to-end, de integración con git real o con `subprocess` quedan fuera del runner (por ruta de archivo o marcador). Cada mutante corre el runner completo y las pruebas lentas lo hacen pasar de décimas a segundos.
- **Nunca sobre el archivo real del repo:** la mutación se ejecuta sobre una **copia en el scratchpad** (por ejemplo `git archive HEAD | tar -x -C <scratchpad>/mut`). Ninguna herramienta de mutación corre sobre el archivo real: algunas lo modifican en su lugar y, si se cortan, lo dejan mutado (y un hook registrado podría ejecutarse mutado). Al terminar no deben quedar archivos de respaldo, de configuración ni de caché de la herramienta, procesos ni cambios en el árbol de trabajo. Si el lenguaje tiene skill, esta regla se concreta allí (en Python, `PY-07`). La copia reutiliza las dependencias con el mismo procedimiento que el rojo (reutilizar antes que reinstalar, sin tocar el repo del usuario); ver [`medicion-manual.md`](./medicion-manual.md).
- **Sin esperas en segundo plano que se encuentren a sí mismas:** no se dejan bucles que busquen el proceso por su línea de comandos (por ejemplo con `pgrep -f`), porque encuentran el propio bucle y nunca terminan. Se espera con el comando en primer plano o con el aviso de finalización de la herramienta.
- **Cuándo se corre en la revisión:** al final, tras evaluar TDD, cobertura y calidad; si la etapa ya tiene una observación bloqueante, se omite en esa ronda. En una re-revisión solo se repite si cambiaron archivos de código o de pruebas de la etapa (o si no se corrió antes); si no, se reutiliza el puntaje anterior. Una etapa crítica no se aprueba sin un puntaje medido.
- **Omisión permitida:** si el plan indica que una etapa no es crítica, la mutación puede omitirse (por ejemplo, etapas que solo cambian textos).

## T-12 · TDD estricto: prueba primero, que falle por la razón correcta

Todo código nuevo o modificado se desarrolla en ciclo **🔴 rojo → 🟢 verde → 🔵 refactor**:
- 🔴 **Rojo:** se escriben solo las pruebas, se ejecutan y se confirma que fallan por la razón correcta.
- 🟢 **Verde:** se escribe el código mínimo que hace pasar las pruebas; toda la suite queda en verde.
- 🔵 **Refactor (opcional):** se mejora el código sin cambiar su comportamiento; la suite sigue en verde.

### Razón correcta del rojo

| Cuenta como rojo válido | No cuenta |
|---|---|
| Un fallo de aserción (`assert total == 30` y el resultado es otro) | Un error de sintaxis (`SyntaxError`) en la prueba o en el código |
| Un `ImportError` (incluye `ModuleNotFoundError`), `AttributeError` o `NameError` que nombre **exactamente** el módulo, función o símbolo que la etapa va a crear (por ejemplo `AttributeError: module 'pricing' has no attribute 'calculate_total'`) | Un error de fixture, de dependencias o de entorno (fixture rota, paquete no instalado, base de datos inaccesible) |
| Un `TypeError` o error de firma que nombre **exactamente** el parámetro o la firma que la etapa cambia (por ejemplo `unexpected keyword argument 'tax'`) | Que fallen pruebas que ya existían y **no se tocaron** |
| Un error de clave o de campo ausente (por ejemplo `KeyError: 'etapa'`) que nombre **exactamente** la clave nueva del contrato de datos que la etapa agrega, o el rechazo de la opción de línea de comandos nueva que nombra **exactamente** esa opción | Cualquier otro error de clave, de campo o de argumentos |
| En lenguajes compilados o tipados, el error de compilación o de tipos que nombra **exactamente** el símbolo nuevo: TS `TS2305` / `Cannot find name`, Java `cannot find symbol`, Go `undefined: X`, C# `CS0103` / `CS0117` | Cualquier otro error de compilación |

- **Todas** las pruebas nuevas deben fallar en el rojo, salvo las de caracterización (ver Casos especiales). Una prueba existente que se **modifica** en el commit rojo porque cambia el comportamiento cuenta como nueva y debe fallar por una razón válida de la tabla.
- Pruebas parametrizadas: se cuenta cada caso (cada id de pytest, cada `it.each`, cada `[Theory]` con `InlineData`); los casos que pasen se justifican como caracterización.
- Un error de recolección o de compilación detiene toda la suite: para ver el resultado de cada prueba, ejecutar solo los archivos nuevos o, en pytest, usar `--continue-on-collection-errors`.
- Sugerencia: cuando se agregan funciones a un módulo existente, preferir `import modulo` y llamar `modulo.funcion(...)`, para que cada prueba falle por separado en vez de romper todo el archivo con un `ImportError`.

### Evidencia en commits

El orden rojo → verde queda demostrado en el historial, con un ámbito por etapa `<TICKET>-E<N>`, para que los revisores encuentren los commits con `git log --grep` (sin ticket, `<TICKET>` es la descripción corta del plan):

| Fase | Mensaje | Contenido |
|---|---|---|
| 🔴 Rojo | `test(<TICKET>-E<N>): 🔴 <descripción>` | Solo pruebas (y datos o fixtures de prueba) |
| 🟢 Verde | `feat(<TICKET>-E<N>): 🟢 <descripción>` (o `fix(...)` si corrige un bug) | El código mínimo que hace pasar las pruebas |
| 🔵 Refactor (opcional) | `refactor(<TICKET>-E<N>): 🔵 <descripción>` | Sin cambio de comportamiento; la suite sigue verde |
| Excepción (sin código) | `docs(<TICKET>-E<N>): <descripción>` o `chore(<TICKET>-E<N>): <descripción>` | Documentación o configuración |
| Camino directo (sin plan) | Mismos mensajes, con el ámbito `<id>` sin `-E<N>`: `test(<id>): 🔴 …`, `feat(<id>): 🟢 …` | Igual que en las filas anteriores |
| Corrección tras rechazo o devolución de una persona | Igual, con la descripción empezando por `revisión <k>:` | Nuevos commits encima (ver Casos especiales), sin reescribir historia |

- Refactor: puede ir dentro del commit verde o en un tercer commit, siempre con la suite verde.
- Está **prohibido** `--amend`, `rebase` y `push --force` sobre estos commits: borrarían la prueba de que hubo rojo.
  - Esto incluye el commit rojo **antes de cerrarlo** y sin publicar: un `--amend` del rojo también está prohibido. Si el rojo está mal (por ejemplo, falla por una razón inválida), se corrige con un **commit nuevo** de pruebas encima, no reescribiéndolo.
- Cuenta como "solo pruebas": archivos de prueba (`tests/`, `test/`, `__tests__/`, `test_*.py`, `*_test.*`, `*.test.*`, `*.spec.*`, `conftest.py` en cualquier ruta), fixtures y datos de prueba, la configuración que solo usan las pruebas (`pytest.ini`, configuración de coverage o de mutmut, `jest.config.*` y similares) y dependencias de desarrollo que solo usan las pruebas.

### Casos especiales

- **Correcciones tras un rechazo o una devolución de una persona:** `<k>` es el número de ronda de corrección de la etapa, que fija el orquestador (no confundir con el `i<k>` de los archivos de veredicto); la descripción de **toda** corrección, también la de forma, empieza por `revisión <k>:`. Nunca se reescribe la historia.
  - Bug: primero un commit rojo con la prueba y luego el verde.
  - Prueba faltante sobre comportamiento que **ya funciona** (cobertura, bordes): un commit `test(<TICKET>-E<N>): revisión <k>: <descripción>` **sin** 🔴, porque no puede haber rojo. El `implementer` la justifica como prueba de caracterización y el `test-reviewer` comprueba que pasa y, si puede, que falla al mutar la línea que cubre.
  - Forma (nombres, docstrings, `R-XX`): basta un commit `refactor(<TICKET>-E<N>): 🔵 revisión <k>: <descripción>` con la suite verde.
  - Etapas sin código: otro commit `docs(<TICKET>-E<N>): revisión <k>: <descripción>`.
- **Prueba de caracterización:** prueba sobre comportamiento que ya existe; pasa desde el inicio y no lleva 🔴. Se justifica en el reporte del `implementer`.
- **Refactor puro** (sin cambio de comportamiento): no lleva rojo; la suite pasa antes y después (el "antes" es la base de la etapa, ya aprobada). Usa `refactor(<TICKET>-E<N>): 🔵 …`. Si antes hacen falta pruebas de caracterización, van en un commit `test(...)` previo, sin 🔴.
- **Escalamiento del camino directo:** si un cambio directo crece y pasa al flujo completo, los commits ya hechos se **conservan** (nunca `reset`, `rebase` ni `--amend`). Los commits con ámbito `(<id>)` sin `-E<N>` cuentan como commits de la etapa 1 del plan, cuyo SHA base es el del camino directo; el orquestador lo dice en el encargo a los revisores, que los buscan por `(<id>)` además de `(<id>-E1)`. Lo que el plan descarte se deshace con commits nuevos encima.
- **Excepciones:** etapas solo de documentación o de configuración sin código (un commit `docs` o `chore` por iteración). En proyectos sin git, el `implementer` pega la salida de la ejecución roja en su reporte y el revisor baja la confianza.

### Cómo se verifica

El `test-reviewer` juzga que cada prueba nueva falle por una razón válida, con la evidencia que mide el coordinador; cuando esa medición falta, el procedimiento manual está en [`medicion-manual.md`](./medicion-manual.md).

En el **camino directo** no participa el `test-reviewer`: verifica el `reviewer` con el alcance básico (hay un 🔴 antes de su 🟢, el 🔴 solo tiene pruebas con aserciones reales y la suite pasa en `HEAD`), sin reejecutar el rojo ni medir cobertura sobre el diff. El `implementer` sigue obligado a todo lo anterior.

Para que la revisión sea ágil, el rojo se verifica con solo las pruebas nuevas, el verde de cada 🟢 con las pruebas de su 🔴, y la suite completa se corre una sola vez por ronda de revisión de la etapa, en el estado final (`HEAD`). Esto no cambia la obligación del `implementer` de dejar toda la suite verde en el 🟢 y en el 🔵.

---

## Cómo agregar una regla

1. Asigna el siguiente identificador libre (`T-13`, `T-14`, …). **Nunca** reutilices ni renumeres identificadores existentes.
2. Usa esta estructura:

````markdown
## T-XX · Título corto

Explicación de la regla en una o dos frases.

```<lenguaje>
// Mal
...

// Bien
...
```

**Excepciones permitidas** (si las hay):
- ...
````

3. Si una regla queda obsoleta, no la borres: márcala como `~~T-XX · Título~~ (obsoleta desde AAAA-MM-DD, reemplazada por T-YY)`.
