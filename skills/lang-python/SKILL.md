---
name: lang-python
description: Reglas específicas de Python del harness (nombres, type hints, docstrings estilo Google, versión mínima, comandos de pruebas, cobertura y mutación con pytest, diff-cover y mutmut, linter y tipos). Cargar cuando el proyecto sea Python, es decir, cuando tenga pyproject.toml, requirements*.txt, setup.py, setup.cfg o Pipfile. Complementa a coding-standards y testing-standards sin reemplazarlas. La usan el planner, el implementer, el reviewer y el test-reviewer.
---

# Reglas de Python

Estas reglas son **obligatorias** en proyectos Python y complementan a `coding-standards` (`R-XX`) y `testing-standards` (`T-XX`); no las reemplazan.

- Los revisores citan el identificador (por ejemplo `PY-02`) en cada observación.
- Si el proyecto tiene configuración propia (linter, formateador, umbral de cobertura, runner de pruebas), **manda la del proyecto**, sin bajar el 80 % de `T-01`.
- Aplican al código nuevo o modificado de la etapa, igual que las reglas generales.

## Reglas generales que también aplican

No se repiten aquí; se cumplen tal como están en `coding-standards`:

- `R-01`: identificadores en inglés.
- `R-03`: sin código comentado.
- `R-04`: comentarios solo de documentación y en inglés; en Python el formato es el de `PY-03`.
- `R-05`, `R-06` y `R-07`: sin textos ni números en duro en comparaciones y retornos; constantes con nombre a nivel de módulo.
- `R-10`: sin código duplicado; la lógica repetida se extrae a una función o constante compartida.

```python
# Mal
if name == "fernando":
    ...

# Bien
OWNER_NAME = "fernando"

if name == OWNER_NAME:
    ...
```

---

## PY-01 · Nombres

| Elemento | Convención |
|---|---|
| Variables y funciones | `snake_case` |
| Clases y tipos | `PascalCase` |
| Constantes | `UPPER_SNAKE_CASE` |
| Archivos de código | `snake_case.py` |
| Módulos de prueba | `test_*.py` o `*_test.py` |

## PY-02 · Type hints obligatorios

Toda función, método y atributo de clase **nuevo o modificado** lleva anotaciones de tipo en los parámetros y en el retorno (incluido `-> None`).

```python
# Mal
def calculate_total(prices, tax):
    return sum(prices) * (1 + tax)

# Bien
def calculate_total(prices: list[float], tax: float) -> float:
    """Return the sum of prices with tax applied."""
    return sum(prices) * (1 + tax)
```

**Excepciones permitidas:**
- `self` y `cls`.
- En pruebas, las funciones de prueba y las fixtures pueden omitir el tipo de retorno.

## PY-03 · Docstrings estilo Google

Concreta el "formato estándar del lenguaje" de `R-04` para Python: docstrings estilo Google, en inglés, con las secciones `Args:`, `Returns:` y `Raises:` que apliquen.

```python
def divide(dividend: float, divisor: float) -> float:
    """Divide one number by another.

    Args:
        dividend: Number to be divided.
        divisor: Number to divide by.

    Returns:
        The quotient of the division.

    Raises:
        ZeroDivisionError: If ``divisor`` is zero.
    """
    return dividend / divisor
```

**Excepciones permitidas:**
- Si el proyecto ya usa otro estilo de forma consistente y configurado (por ejemplo `pydocstyle` con `convention = numpy`), manda el del proyecto.

## PY-04 · Versión mínima de Python

- Los proyectos **nuevos** declaran Python 3.15 o superior (`requires-python = ">=3.15"` en `pyproject.toml`).
- En proyectos **existentes** se respeta la versión que declara el proyecto y no se usan características de versiones posteriores (por ejemplo, en el harness, que promete Python 3.9, las anotaciones evaluadas usan `Optional[X]` y no `X | None`).

## PY-05 · Pruebas y cobertura sobre el diff

Es lo Python de `T-01`:

```bash
python -m pytest --cov --cov-branch --cov-report=xml
diff-cover coverage.xml --compare-branch=<base> --fail-under=80
```

- Se usa `python -m pytest` (no `pytest` a secas) y el intérprete del entorno del proyecto: `.venv/bin/python`, o `uv run` / `poetry run` si el proyecto los usa.
- `<base>` es la rama o el SHA contra el que se mide el diff.

## PY-06 · Herramientas por tipo de prueba

Es lo Python de `T-03`:

| Tipo de prueba | Herramienta |
|---|---|
| Unitarias | `pytest` |
| API (funcionales / integración) | `httpx` / `TestClient`, o el cliente de pruebas del framework |
| Integración con base de datos | Testcontainers para Python |
| Mutación | `mutmut` |

## PY-07 · Mutación con mutmut

Es lo Python de `T-11` (el umbral del 70 % y el principio general están allí):

- `mutmut` 2.x **modifica el archivo en su lugar**: se ejecuta solo sobre una **copia en el scratchpad**, nunca sobre el archivo real del repo.
- Al terminar no quedan `*.bak`, `mutmut_config.py`, `.mutmut-cache` ni procesos, y el árbol de trabajo no cambia.
- Nada de esperas como `until ! pgrep -f "mutmut run"; do …`: `pgrep -f` encuentra el propio bucle y nunca termina.
- El runner usa solo las pruebas unitarias del código cambiado.

## PY-08 · Linter, formato y tipos

- Se usan los que configure el proyecto (por ejemplo `ruff check`, `ruff format --check`, `mypy`), en modo verificación al revisar.
- Si el proyecto no tiene ninguno configurado, no se agrega uno en la etapa.

---

## Cómo agregar una regla

1. Asigna el siguiente identificador libre (`PY-09`, `PY-10`, …). **Nunca** reutilices ni renumeres identificadores existentes: los revisores y los planes los citan. Las skills de otros lenguajes usan su propio prefijo (`JS-`, `GO-`, …).
2. Usa esta estructura:

````markdown
## PY-XX · Título corto

Explicación de la regla en una o dos frases.

```python
# Mal
...

# Bien
...
```

**Excepciones permitidas** (si las hay):
- ...
````

3. Si una regla queda obsoleta, no la borres: márcala como `~~PY-XX · Título~~ (obsoleta desde AAAA-MM-DD, reemplazada por PY-YY)`.
