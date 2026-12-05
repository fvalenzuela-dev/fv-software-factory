# Sandbox de la fábrica (Fase 0)

Antes de reescribir la coordinación en Python, la Fase 0 comprueba que las piezas básicas de la fábrica funcionan dentro de un contenedor Docker local. Este documento reúne las decisiones del contenedor, el resultado de cada experimento y las respuestas a las preguntas abiertas.

## Decisiones del contenedor

Pendiente: se completa en las etapas 3 a 8 (recursos y topes, montajes, capacidades, tokens, permisos de Claude, red, imagen, rescate y visor).

## Experimentos

| Id | Experimento | Estado | Detalle |
|---|---|---|---|
| E1 | Claude Code autenticado con la suscripción dentro del contenedor | pendiente | |
| E2 | El plugin y el agente se cargan | pendiente | |
| E3 | Los hooks de seguridad bloquean archivos de secretos, el volcado del entorno y bases remotas | pendiente | |
| E4 | `traces.db` registra la sesión, el agente y las herramientas, sin tokens | pendiente | |
| E5 | La salida JSON trae `session_id`, tokens y costo | pendiente | |
| E6 | `--json-schema` devuelve salida estructurada válida | pendiente | |
| E7 | `--resume` conserva el contexto de la sesión | pendiente | |
| E8 | `--max-budget-usd` corta la llamada | pendiente | |
| E9 | Git contra GitHub: push de rama y PR; `main` protegida rechaza el push | pendiente | |
| E10 | El visor responde desde el host y rechaza un `Host` ajeno | pendiente | |
| E11 | El rescate de `traces.db` abre en un visor local | pendiente | |
| E12 | El cortafuegos bloquea `example.com` y permite `api.github.com` | pendiente | |

## Preguntas de la medición (0.3)

1. **Token de larga duración:** pendiente (cómo se genera y cómo se revoca solo si se filtra).
2. **Condiciones de la suscripción:** pendiente (decisión de la persona).
3. **Tiempo y tokens de la corrida mínima:** pendiente (con los topes por defecto propuestos).

## Proyecto de juguete

`sandbox/toy_project/` es el contenido del repo de juguete `kuroroluzbell/fabrica-juguete`. Contiene:

- `text_tools.py`: `slugify(text: str) -> str` (minúsculas, sin tildes, espacios y signos convertidos en guiones, sin guiones repetidos ni en los extremos; `TypeError` si la entrada no es `str`).
- `tests/test_text_tools.py`: pruebas de `slugify`.
- `pyproject.toml`: metadatos mínimos con `requires-python = ">=3.15"` y la configuración de pytest del juguete.

El código es compatible con Python 3.9 para que la suite de este repo lo pruebe (`pytest.ini` incluye `sandbox/toy_project/tests`). Vive aquí para pasar por TDD y revisión, y para poder volver a sembrar el repo de juguete si se ensucia. Entra al repo de juguete en el experimento E9: el contenedor crea la rama `fase-0/juguete-base` con este contenido, hace push y abre un PR; el merge lo hace la persona.
