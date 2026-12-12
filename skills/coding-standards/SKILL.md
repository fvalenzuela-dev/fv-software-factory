---
name: coding-standards
description: Reglas de código obligatorias del harness (idioma de identificadores y comentarios, mensajes al usuario, código comentado, literales en comparaciones y retornos, convenciones de nombres, que remite a la skill del lenguaje, y sin código duplicado) y documentación viva (README.md, AGENTS.md y el detalle en docs/ al día en cada cambio). Define también qué skill de lenguaje cargar según los manifiestos del proyecto. Cargar SIEMPRE antes de escribir, modificar, documentar o revisar código. La usan el implementer al programar, los revisores al verificar, y el planner y el test-reviewer para detectar el lenguaje.
---

# Reglas de código

Estas reglas son **obligatorias** para todo código que se escriba o modifique con el harness.

- El **implementer** las aplica al escribir código.
- Los **revisores** las verifican y citan su identificador (por ejemplo `R-05`) en cada observación.

Cada regla tiene un identificador fijo. Para agregar reglas nuevas, ver la sección [Cómo agregar una regla](#cómo-agregar-una-regla).

## Alcance

- `R-01` a `R-08` y `R-10` aplican al **código nuevo o modificado** en la etapa en curso.
- `R-09` aplica al **cambio completo** de la etapa (código, configuración y documentación).
- No se corrige código existente fuera del alcance de la etapa, aunque no cumpla las reglas. Si se detecta, se informa como observación `[menor]`.

---

## Lenguaje del proyecto

Cada lenguaje con skill propia (`lang-<lenguaje>`) agrega reglas específicas con su prefijo (`PY-XX` en Python). Esta tabla es el **único lugar** que dice qué skill cargar; los agentes la consultan, no la copian.

| Manifiestos | Lenguaje | Skill |
|---|---|---|
| `pyproject.toml`, `requirements*.txt`, `setup.py`, `setup.cfg`, `Pipfile` | Python | `lang-python` |
| `package.json` | JavaScript / TypeScript | sin skill: convención oficial del lenguaje y respaldo de `testing-standards` |
| `pom.xml`, `build.gradle*` | Java / Kotlin | sin skill: convención oficial del lenguaje y respaldo de `testing-standards` |
| `*.csproj`, `*.sln` | C# / .NET | sin skill: convención oficial del lenguaje y respaldo de `testing-standards` |
| `go.mod` | Go | sin skill: convención oficial del lenguaje y respaldo de `testing-standards` |
| `composer.json` | PHP | sin skill: convención oficial del lenguaje y respaldo de `testing-standards` |
| `Gemfile` | Ruby | sin skill: convención oficial del lenguaje y respaldo de `testing-standards` |

**Procedimiento de detección:**

1. Busca los manifiestos en la raíz y en las carpetas que toca la etapa (monorepos).
2. Carga con la herramienta `Skill` **solo** las skills de los lenguajes encontrados: varias si el proyecto mezcla lenguajes, ninguna si el lenguaje no tiene skill.

**Para agregar un lenguaje:** crea `skills/lang-<lenguaje>/SKILL.md` y cambia su fila en esta tabla (un solo lugar).

---

## R-01 · Identificadores en inglés

Variables, constantes, funciones, métodos, clases, interfaces, tipos, enums, archivos de código, tablas, columnas y endpoints se nombran **siempre en inglés**.

```python
# Mal
def calcular_total(precio_unitario, cantidad): ...

# Bien
def calculate_total(unit_price, quantity): ...
```

## R-02 · Idioma de los mensajes al usuario

| Capa | Idioma | Tono |
|---|---|---|
| **Backend** (respuestas de API, errores, logs, excepciones) | Inglés | Claro y técnico |
| **Frontend** (textos visibles en la interfaz) | Español neutro | Formal (usar "usted" o formas impersonales) |
| **Mensajes de hooks del harness** (texto de bloqueo que devuelve un hook) | Español neutro | Claro y directo; dice qué se bloqueó y cómo reescribir la acción |

Los mensajes de los hooks del harness no son "backend": los lee el agente y se muestran a la persona en Claude Code, por eso se tratan como mensajes al usuario y van en español neutro.

```ts
// Frontend — Mal
const SAVE_SUCCESS_MESSAGE = 'Listo, ya guardamos tus datos 👍';

// Frontend — Bien
const SAVE_SUCCESS_MESSAGE = 'Los datos se guardaron correctamente.';
```

```java
// Backend — Bien
private static final String USER_NOT_FOUND_MESSAGE = "User not found";
```

## R-03 · Prohibido el código comentado

No se deja código comentado (bloques desactivados, versiones anteriores, `console.log` comentados, etc.). Si no se usa, se elimina; el historial queda en git.

```js
// Mal
// const oldTotal = items.reduce((a, b) => a + b.price, 0);
const total = calculateTotal(items);

// Bien
const total = calculateTotal(items);
```

## R-04 · Comentarios solo de documentación y en inglés

- Los comentarios se escriben **en inglés**.
- Deben **documentar** el bloque al que pertenecen, usando el formato estándar del lenguaje: docstrings en Python, JSDoc/TSDoc en JavaScript/TypeScript, Javadoc en Java/Kotlin, XML doc en C#, comentarios de doc en Go, etc.
- Explican **qué hace y por qué**, no repiten línea por línea lo que el código ya dice.
- Nada de comentarios conversacionales, notas personales ni texto en español dentro del código.

```python
# Mal
# aqui sumamos los precios
total = sum(prices)

# Bien
def calculate_total(prices: list[float]) -> float:
    """Return the sum of all item prices, excluding taxes."""
    return sum(prices)
```

## R-05 · Sin literales en comparaciones

Los textos y números que se usan en una comparación se declaran antes como **constantes con nombre**.

```python
# Mal
if message == "mensaje aceptado":
    ...
if retries > 3:
    ...

# Bien
ACCEPTED_MESSAGE = "mensaje aceptado"
MAX_RETRIES = 3

if message == ACCEPTED_MESSAGE:
    ...
if retries > MAX_RETRIES:
    ...
```

**Excepciones permitidas** (valores cuyo significado es obvio):
- `0` y `1` usados como índices, contadores o para verificar vacío.
- `null` / `None` / `undefined`, `true` / `false`.
- Cadena vacía `""` para verificar vacío.
- **Código de pruebas:** dentro de los tests se permiten literales en comparaciones y aserciones (`assert total == 30`). Ver también R-06.

## R-06 · Sin literales en retornos de mensajes

Los mensajes que se devuelven (respuestas, errores, textos) se asignan antes a una **constante o variable con nombre**, nunca se retornan como literal directo.

```js
// Mal
return 'User created successfully';

// Bien
const USER_CREATED_MESSAGE = 'User created successfully';
return USER_CREATED_MESSAGE;
```

**Excepciones permitidas:**
- **Código de pruebas:** dentro de los tests se permiten literales en los valores devueltos por dobles de prueba (mocks, stubs, fakes) y en los valores esperados de las aserciones.

## R-07 · Ubicación de las constantes

- Las constantes de R-05 y R-06 se declaran a **nivel de módulo o de clase**, no dentro de la función en cada llamada.
- Si el proyecto ya tiene un archivo o módulo de constantes o de mensajes (por ejemplo `constants.ts`, `messages.py` o archivos de i18n), se usa ese.
- No se duplican: si la constante ya existe, se reutiliza.

## R-08 · Convenciones de nombres según el lenguaje

Se sigue la skill del lenguaje detectado (sección "Lenguaje del proyecto"). Si el lenguaje no tiene skill, se usa la convención oficial o más aceptada del lenguaje. Si el proyecto tiene un linter o formateador configurado, **manda la configuración del proyecto**. En SQL, tablas y columnas van en `snake_case`.

## R-09 · Documentación viva

Todo cambio documentable deja `README.md` y `AGENTS.md` al día **en la misma etapa** que lo introduce.

```markdown
<!-- Mal: se agrega el comando `npm run seed` y ningún archivo lo menciona -->

<!-- Bien -->
README.md  → en "Uso": "Cargue datos de ejemplo con `npm run seed`."
AGENTS.md  → en "Comandos": "- `npm run seed`: carga datos de ejemplo."
```

- **Es documentable:** comportamiento visible para quien usa el proyecto, comandos o scripts, configuración y variables de entorno, instalación y dependencias, estructura de carpetas, convenciones de código o de trabajo, comandos de build/test/lint y, en el harness, agentes, skills, hooks y comandos.
- **No lo es:** refactor interno sin efecto visible, cambios solo en pruebas, correcciones que no alteran lo documentado y formato. La etapa lo declara con una línea: "sin cambios de documentación — <motivo>".
- **`README.md`** (para personas): qué es el proyecto, cómo instalarlo, configurarlo y usarlo, y cómo correr lo básico.
- **`AGENTS.md`** (para agentes de IA): lo esencial (convenciones, estructura, comandos de build/test/lint, reglas y restricciones) y un índice de dónde está cada cosa. Cuando el detalle técnico de cada módulo haría crecer `AGENTS.md`, ese detalle vive en documentos de `docs/` enlazados desde `AGENTS.md`, y se actualiza allí.
- **`AGENTS.md` es la fuente única para agentes de IA** (estándar abierto que leen Codex, Gemini CLI, Claude y otros). `CLAUDE.md`, `GEMINI.md` y similares solo lo referencian (en `CLAUDE.md`, la línea `@AGENTS.md`) y, como mucho, agregan lo exclusivo de su herramienta. Si el proyecto tiene instrucciones generales en `CLAUDE.md`, se mueven a `AGENTS.md`. No se crea un `CLAUDE.md` o `GEMINI.md` que el proyecto no tenga.
- **Si el archivo no existe, se crea** con lo mínimo que exige el cambio, no con toda la documentación del proyecto.
- **Breve y sin duplicar:** un dato vive en un solo archivo y el otro lo enlaza. Se actualiza la sección afectada; no se reescribe el archivo.
- **Ubicación:** en la raíz del repositorio; si el cambio cae en un subproyecto con su propio `README.md` o `AGENTS.md`, se actualiza ese.
- **Idioma:** el que ya use la documentación del proyecto; si no hay ninguna, español neutro.

**Excepciones permitidas:**
- Las de "No lo es", siempre con la declaración "sin cambios de documentación".

## R-10 · Sin código duplicado

La lógica repetida se extrae a una función, método o constante compartida. Cuenta como duplicado el mismo bloque de lógica (cálculo, validación, transformación, armado de mensajes o consultas) en dos o más lugares del código nuevo o modificado, o el código nuevo que repite lógica que ya existe en el proyecto en vez de reutilizarla.

```python
EMAIL_SEPARATOR = "@"

# Mal: la misma validación copiada en dos funciones
def create_user(email):
    if EMAIL_SEPARATOR not in email or len(email) > MAX_EMAIL_LENGTH:
        raise ValueError(INVALID_EMAIL_MESSAGE)

def update_user(email):
    if EMAIL_SEPARATOR not in email or len(email) > MAX_EMAIL_LENGTH:
        raise ValueError(INVALID_EMAIL_MESSAGE)

# Bien
def validate_email(email):
    if EMAIL_SEPARATOR not in email or len(email) > MAX_EMAIL_LENGTH:
        raise ValueError(INVALID_EMAIL_MESSAGE)

def create_user(email):
    validate_email(email)

def update_user(email):
    validate_email(email)
```

**Cómo lo verifica el `reviewer`:** compara los bloques del diff entre sí y busca (`grep`) en el proyecto la función o la lógica equivalente antes de aceptar una nueva. La observación cita los dos lugares (`archivo:línea`).

**Excepciones permitidas:**
- **Código de pruebas:** la repetición en Arrange que hace legible cada prueba (se pueden usar fixtures, pero no se exige).
- **Código generado** (migraciones, clientes generados).
- **Coincidencias triviales:** una o dos líneas, llamadas o firmas parecidas, sin lógica.
- **Independencia por diseño:** duplicación entre módulos o servicios que deben mantenerse independientes, justificada en el plan.
- **Código existente fuera del alcance** de la etapa: se informa como observación `[menor]` (ver "Alcance").

---

## Cómo agregar una regla

1. Asigna el siguiente identificador libre (`R-11`, `R-12`, …). **Nunca** reutilices ni renumeres identificadores existentes: los revisores y los planes los citan.
2. Usa esta estructura:

````markdown
## R-XX · Título corto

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

3. Si una regla queda obsoleta, no la borres: márcala como `~~R-XX · Título~~ (obsoleta desde AAAA-MM-DD, reemplazada por R-YY)`.
