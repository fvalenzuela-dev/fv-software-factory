# notificacion-fin-corrida

- Resultado: aceptada
- Rama: `feature/notificacion-fin-corrida`
- Camino: `completo`
- SHA base: `df344f304d28c507f7f8292d1d1efd83b510c962`
- HEAD: `eab38039a8b8881fa8738fa914b23ea306a10a41`
- Rondas de revisión: 2
- Devoluciones: 1

## Qué se pidió
- Título: `Visor: notificación del sistema al terminar la corrida`
- Descripción: `Issue #23 de GitHub (kuroroluzbell/fv-software-factory). Cuando una corrida termina mientras el visor está abierto, el navegador debe mostrar una notificación del sistema que avise del fin, aunque la persona esté en otra pestaña u otra aplicación. Debe funcionar en Windows, Linux y macOS: se usa la API estándar Notification del navegador, sin nada propio de un sistema operativo. El visor ya detecta el fin en paintRunEnd de board/traces.js (pinta #traces-end y marca state.endSeen); se sirve en 127.0.0.1, que es contexto seguro, y el contenedor espera VIEWER_GRACE_S (10 s) antes de apagarlo. Propuesta: un botón 'Activar avisos' en board/dashboard.html que llama a Notification.requestPermission() solo tras un clic, oculto con el permiso concedido o sin soporte, con un texto si el permiso fue denegado; avisar solo en la transición (el trabajo se vio en running en esta página y luego pasó a terminado), nunca al abrir una corrida ya terminada ni al recargar después del fin; una sola notifica…[recortado 564]`
- Criterio 1: `Con el permiso concedido y un trabajo que pasa de running a terminado en la misma página, board/traces.js crea exactamente una Notification con título 'Corrida terminada', el resultado en español y la rama, con tag igual al id del trabajo.`
- Criterio 2: `Con un trabajo que ya estaba terminado al cargar la página, no se crea ninguna Notification.`
- Criterio 3: `Con el permiso denegado o sin window.Notification no se lanza ningún error y el aviso #traces-end se muestra igual que hoy.`
- Criterio 4: `board/dashboard.html tiene un botón 'Activar avisos' que llama a Notification.requestPermission() solo desde su manejador de clic y se oculta con el permiso concedido o sin soporte.`
- Criterio 5: `El texto de la notificación no inserta HTML ni usa recursos externos, y siguen pasando tests/test_traces_web.py y tests/test_dashboard_html.py.`
- Criterio 6: `Pruebas nuevas en TDD (T-12) en tests/test_traces_web.py y tests/test_dashboard_html.py, y README.md, AGENTS.md y CHANGELOG.md actualizados (R-09).`

## Qué se hizo
- `test(notificacion-fin-corrida-E1): 🔴 notificación del sistema al fin de la corrida`
- `feat(notificacion-fin-corrida-E1): 🟢 notificación del sistema al fin de la corrida`
- `refactor(notificacion-fin-corrida-E1): 🔵 revisión 1: extraer endSummaryText compartido por paintRunEnd y notifyRunEnd (R-10)`
- `refactor(notificacion-fin-corrida-E1): 🔵 revisión 1: ajustar prueba de paintRunEnd a endSummaryText`

## Archivos
- cambiado: `AGENTS.md`
- cambiado: `CHANGELOG.md`
- cambiado: `README.md`
- cambiado: `board/dashboard.html`
- cambiado: `board/traces.js`
- cambiado: `tests/test_dashboard_html.py`
- cambiado: `tests/test_traces_web.py`

## Cómo verificarlo
- `.venv/bin/python -m pytest tests/test_traces_web.py tests/test_dashboard_html.py`
- `.venv/bin/python -m pytest --cov=hooks/scripts --cov=board --cov=coordinator --cov-branch --cov-report=xml`
- `node --check board/traces.js (si node está disponible)`

## Observaciones menores
- `reviewer`: ``El commit `33732b9` dejó la suite en rojo (el propio implementer lo reconoce) y `eab3803` solo cambia pruebas, pero va etiquetado como `refactor`. Un commit 🔵 debería dejar la suite en verde por sí solo. Lo juzga el `test-reviewer` (`T-12`); en `HEAD` está corregido.``
- `reviewer`: ``Las menores de la ronda anterior siguen sin atender y no bloquean: `setupNotifyButton` usa `document.getElementById` en vez de `tracesElements` (`board/traces.js:313-314` en la ronda anterior), y la rama `catch` de `notifyRunEnd` tiene un `return` que sobra.``
- `test-reviewer`: ``T-02: sigue sin haber una prueba que ejecute `traces.js` con un `Notification` falso. Los mutantes que señalé antes (`!==` por `===`, quitar el `return` tras `notifiedJobs.has`, invertir `runningSeen`) no los detecta ninguna prueba. El `implementer` no la añadió porque amplía el alcance, y el plan fijó pruebas estructurales, así que no bloquea.``
- `test-reviewer`: `` `tests/test_traces_web.py` — `test_setup_notify_button_hides_on_grant_or_no_support_and_shows_denied_text` no distingue qué estado oculta qué elemento. ``
- `test-reviewer`: `` `test_paint_run_end_never_notifies` pasó en el rojo. Está justificada como prueba de caracterización. ``

## Costo
- Gasto: 4.64 USD de 20.00 USD
- Tiempo: 644 s
- Agentes: 8