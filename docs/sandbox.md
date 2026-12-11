# Sandbox de la fábrica (Fase 0)

Antes de reescribir la coordinación en Python, la Fase 0 comprueba que las piezas básicas de la fábrica funcionan dentro de un contenedor Docker local. Este documento reúne las decisiones del contenedor, el resultado de cada experimento y las respuestas a las preguntas abiertas.

## Decisiones del contenedor

Las decisiones se completan por etapas; esta versión cubre la configuración y los comandos de Docker (`sandbox/sandbox_config.py` y `sandbox/docker_command.py`), la llamada a Claude (`sandbox/claude_command.py`), el cortafuegos (`sandbox/firewall.py`), la imagen (`sandbox/Dockerfile`), el rescate de `traces.db` (`sandbox/rescue.py`) y el visor accesible desde el contenedor (`board/trace_server.py --bind all`), además del script de experimentos con Claude (`sandbox/experiments.py`).

### Imagen base y quién corre los experimentos

- **Imagen base:** `python:3.15-slim`. Si esa etiqueta no existe cuando se construya la imagen, se usa la última versión estable fija y se anota aquí. La imagen resultante se llama `fabrica-sandbox`.
- **Quién corre los experimentos:** la persona, en su propia terminal y con los tokens exportados solo ahí (no en la sesión de Claude Code). El agente solo lee y documenta `results.json`.

### Recursos y topes

Todos los topes son parámetros de `SandboxConfig` con validación; los valores por defecto son provisionales y los definitivos salen de la medición de 0.3.

| Parámetro | Por defecto | Validación |
|---|---|---|
| CPU | 2 | mayor que 0 y como máximo 8 |
| Memoria | `4g` | formato `512m` o `4g`; se usa también como tope de swap (`--memory-swap` igual a `--memory`) |
| Timeout por agente | 600 s | mayor que 0 |
| Presupuesto por llamada | 0,50 USD | mayor que 0 |
| Puerto del visor | sin visor | 1024 a 65535; se publica solo en `127.0.0.1` del host, con el mismo puerto dentro y fuera |
| Procesos | 512 (`--pids-limit`) | constante |

### Montajes y capacidades

- El repo del host se monta en `/src` y la instantánea del plugin en `/factory`, ambos **solo lectura** (`:ro`): el contenedor nunca recibe un montaje con escritura.
- `--cap-drop ALL` y solo `NET_ADMIN` y `NET_RAW` (las necesita el cortafuegos, que se aplica con `docker exec -u root`); `--security-opt no-new-privileges`; nunca `--privileged`.
- La única variable de entorno del `docker run` es `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`.

### Tokens y ciclo de vida del contenedor

- **Los tokens van en `docker exec`, no en `docker run`:** los valores de `docker run -e` quedan en el `docker inspect` del contenedor; los de `docker exec` no quedan en su configuración. Cada `exec` que los necesita los recibe por nombre (`-e NOMBRE`, sin `=`); `exec_args` solo acepta nombres de una lista permitida (`CLAUDE_CODE_OAUTH_TOKEN`, `GH_TOKEN`) y rechaza `NOMBRE=valor`. Nada de esto se escribe en la imagen, archivos ni trazas.
- **`GH_TOKEN` solo llega al paso de publicación del lanzador (`--publish`):** el `docker exec` de `coordinator/publish.py`, como `root`, que `Context.run_github` es el único lugar que arma; nunca el de `run.py` ni otro paso. Ver "Lanzador (Fase 3)".
- **Sin `--rm`:** el contenedor se cierra solo después de un rescate correcto de `traces.db`; si el rescate falla, queda vivo para inspeccionarlo.

### Permisos y topes de Claude

- `claude_args` arma `timeout --kill-after=30 <s> claude -p --agent <agente> --plugin-dir /factory --permission-mode bypassPermissions --output-format json --max-budget-usd <n>`, más `--json-schema` y `--resume` si se piden.
- **`bypassPermissions`:** dentro del contenedor no hay a quién pedir confirmación; el aislamiento lo da el contenedor (montajes de solo lectura, cortafuegos, sin tokens en `docker run`).
- **Nunca `--bare`:** saltaría los hooks del plugin, que son lo que se quiere medir. `claude_args` rechaza `--bare` (en cualquier mayúscula) en el agente, la carpeta del plugin y el id de sesión, y rechaza valores que empiecen con `-` para que no se lean como opciones.
- **El prompt va por stdin, no como argumento:** la CLI es `claude [opciones] [comando] [prompt]`, así que un prompt igual a un subcomando (`install`, `purge`, `update`, `doctor`) podría despacharse como subcomando, y `purge` borra datos. Por stdin además se acepta un prompt que empiece con `-` y no aparece en `ps`. Por eso `claude_args` no recibe el prompt y `exec_args(..., interactive=True)` agrega `-i` (por defecto no lo agrega) para que quien llama lo envíe por la entrada estándar.
- **Doble tope:** Claude Code no tiene `--max-turns`, así que el gasto se acota con `--max-budget-usd` y el tiempo con un `timeout` interno (con `--kill-after` para matar lo que no responda a la señal). Presupuesto y timeout deben ser números finitos mayores que 0: `inf`, `nan` y booleanos se rechazan, también en `SandboxConfig`. El host espera más (`host_timeout`: timeout interno + `kill-after` + un margen), de modo que el tope interno siempre dispare primero.
- **Salida:** `parse_result` lee el JSON (`session_id`, `is_error`, `subtype`, tokens de entrada, salida y caché, `total_cost_usd` y salida estructurada). Lo que Claude Code no informa queda en `None`; el costo nunca se estima aquí.

### Red

El cortafuegos (`sandbox/firewall.py`) se ejecuta como root con `docker exec -u root` tras arrancar el contenedor y antes de cualquier agente. Lee `sandbox/allowed_domains.txt` (un dominio por línea, `#` para comentarios), resuelve cada dominio y arma reglas `iptables` / `ip6tables`. Con `--dry-run` solo imprime las reglas y no necesita privilegios: `python3 sandbox/firewall.py --dry-run`.

- **Lista permitida:** `api.anthropic.com`, `github.com`, `api.github.com`, `codeload.github.com`, `objects.githubusercontent.com`, `uploads.github.com`, `pypi.org`, `files.pythonhosted.org` y `registry.npmjs.org`. La lista rechaza comodines (`*.github.com`), IP, esquemas, puertos, espacios, nombres sin punto y duplicados, con un error que nombra la línea; una lista vacía también es un error.
- **Política:** salida `DROP` por defecto en IPv4 y en IPv6. Se permiten `lo`, las conexiones establecidas o relacionadas, DNS (UDP y TCP 53) y TCP 443 hacia las IP resueltas de la lista. IPv6 de salida queda bloqueado entero (no hay ninguna regla `ACCEPT` en `ip6tables`). La entrada no se toca: el visor responde por conexiones establecidas.
- **Orden de las reglas:** primero las políticas `DROP` y después las excepciones, de modo que si una regla falla a la mitad el contenedor queda cerrado, no abierto. `apply` se detiene en la primera regla que falla y el script sale con el código de esa regla.
- **DNS solo hacia el resolutor:** el puerto 53 se abre únicamente hacia los servidores `nameserver` IPv4 de `/etc/resolv.conf` (los IPv6 se ignoran porque su salida está bloqueada), no hacia cualquier destino; así un agente no puede usar un resolutor propio. El riesgo aceptado en la Fase 0 es que las consultas DNS al resolutor permiten exfiltrar datos codificados en nombres de dominio.
- **Dominios que no resuelven:** se omiten y se informan en `stderr`; si ninguno resuelve no se aplica ninguna regla y el script sale con error.
- **IP que rotan:** las IP se resuelven una sola vez al iniciar. GitHub y Anthropic usan CDN y sus IP cambian, así que en corridas largas las reglas pueden quedar viejas. En la Fase 3 se evalúa refrescarlas o usar los rangos de `api.github.com/meta`.
- **Sin argumentos de shell:** cada regla es una lista de argumentos para `subprocess` sin shell, y toda dirección se valida como IPv4 antes de armarla.

### Imagen

La imagen `fabrica-sandbox` se construye desde `sandbox/Dockerfile` con el contexto `sandbox/` y nada más: `sandbox/.dockerignore` excluye todo salvo el propio `Dockerfile`, así que ningún archivo del repo (secretos, trazas, `.venv`) entra al contexto. Se construye con `docker build -t fabrica-sandbox sandbox/` (`build_args` arma esa misma llamada).

- **Base:** `python:3.15-slim` (etiqueta fija, nunca `latest`). No se pudo comprobar que la etiqueta exista porque Docker no estaba corriendo al escribir la imagen; si falla el `docker build` por eso, se usa la última versión estable de Python con etiqueta fija y se anota aquí.
- **Paquetes:** `git`, `sqlite3`, `iptables` y `coreutils` (`timeout`) de Debian; `nodejs` y `npm` para instalar Claude Code; `gh` desde el repositorio apt oficial de GitHub; `pytest==8.4.2`, `pytest-cov==7.1.0` y `diff-cover==10.0.0` (versiones fijas, las del `.venv` de este repo), que usa `coordinator/evidence.py` para medir suite y cobertura en un proyecto Python como el juguete. **No se instala `sudo`** ni se agregan binarios con capacidades de archivo, de modo que `NET_ADMIN` solo sirve para quien entra como root con `docker exec -u root` (el cortafuegos). Además, el `Dockerfile` quita los bits setuid y setgid de todos los archivos (`find / -xdev -perm /6000 -type f -exec chmod a-s {} +`) antes del `USER` final; esa garantía también depende de `--security-opt no-new-privileges` en `docker run`, que impide ganar privilegios aunque quedara algún binario con esos bits.
- **Claude Code:** `npm install -g @anthropic-ai/claude-code@2.1.337`, versión fija.
- **Usuario:** `factory` (uid 1000) es el `USER` final; `WORKDIR /workspace`. El proceso principal es `sleep infinity`: el lanzador ejecuta todo con `docker exec`.
- **Sin secretos:** ningún `ENV` ni `ARG` nombra tokens, claves ni contraseñas; los tokens llegan solo por `docker exec -e NOMBRE`.
- **Clonado:** como el montaje de `/src` es de otro dueño, git lo rechazaría. `clone_args` arma dos comandos que corren como `factory`: `git -c safe.directory=/src clone /src /workspace/repo` (la opción vale solo para `/src`, nunca global) y `mkdir -p /workspace/repo/.harness`, porque el hook de trazas solo escribe si el proyecto ya tiene `.harness/`.
- **Manifiesto del plugin:** `.claude-plugin/plugin.json` declara `name: "fabrica"` y `version`; `--plugin-dir /factory` lo necesita. Los agentes se lanzan como `--agent fabrica:<agente>` (el prefijo vive solo en `claude_command.plugin_agent`); el plugin se llama distinto del harness interactivo (`harness`) para que ambos convivan.

### Rescate

`sandbox/rescue.py` recupera `traces.db` del contenedor antes de cerrarlo. Tiene dos partes:

- **Antes del backup:** `docker exec -u factory <contenedor> rm -f -- /tmp/rescue/traces.db` borra la copia de un intento anterior (el backup nunca sobrescribe), para que un reintento funcione. Si falla, el contenedor se conserva.
- **Dentro del contenedor:** `python3 /factory/sandbox/rescue.py backup --src /workspace/repo/.harness/traces.db --dest /tmp/rescue/traces.db`, que corre como `factory` con `docker exec -u factory` (sin tokens).
- **En el host:** `rescue_container(config, run_id)` corre ese backup, trae la copia con `docker cp` y la deja en `<carpeta de rescate>/<run_id>/traces.db`. Por defecto la carpeta es `<repo del host>/.harness/corridas` (`SandboxConfig.rescue_dir`); `.harness/` está fuera de git.

Decisiones:

- **API de backup de SQLite, no copiar el archivo:** `sqlite3.Connection.backup` es lo que usa `sqlite3 .backup`; hace una copia consistente en línea e incluye lo que todavía está en el WAL (`-wal`), que un `cp` del archivo principal perdería. El origen se abre en solo lectura. Tras el backup la copia se pasa a `journal_mode = DELETE` y se borran sus `-wal` y `-shm`: la API de backup conserva el modo WAL de la base viva y una copia en WAL no se puede abrir con `mode=ro` sin esos archivos (E3, E4 y E11 fallaron así en la primera corrida real), ni se verifica sin dejarlos sueltos.
- **`docker cp`, no un montaje con escritura:** el contenedor nunca recibe un montaje con escritura del host (decisión de la sección "Montajes y capacidades"); el host trae la copia por su cuenta.
- **Verificación antes de cerrar:** la copia llega como `traces.db.partial` y solo se renombra a `traces.db` si `PRAGMA integrity_check` devuelve `ok` y están las tablas de `traces_store` (`sessions`, `agents`, `tool_calls`, `events`; salen del propio esquema). Un `.partial` que sea enlace simbólico o no sea archivo regular se rechaza antes de abrirlo y se descarta sin seguir el enlace.
- **Si algo falla:** el backup, `docker cp` o la verificación fallan → el contenedor **no** se detiene ni se elimina, queda vivo para inspeccionarlo, y `rescue_container` devuelve un código distinto de 0 con un mensaje. Si ya existe un rescate con el mismo `run_id` no se sobrescribe (error sin tocar Docker). Solo tras un rescate verificado se ejecutan `docker stop` y `docker rm`, en ese orden.
- **`close=False`:** `rescue_container(config, run_id, close=False)` rescata y verifica igual, pero no ejecuta `docker stop` ni `docker rm` y su mensaje dice que el contenedor se conservó. Lo usa el lanzador cuando la rama no pudo volver al repo del host. El valor por defecto (`close=True`) se comporta como siempre.
- **`run_id`:** nombre simple (letras, números, `_`, `.`, `-`; no vacío, sin `/`, espacios ni `..`, ni comienzo con `-`); cualquier otro valor lanza `ValueError`.

### Visor

El visor del tablero (`board/trace_server.py`) escucha por defecto solo en `127.0.0.1`, y dentro de un contenedor eso no es alcanzable desde el host aunque se publique el puerto. Para el sandbox existe la opción `--bind loopback|all` (por defecto `loopback`; ningún otro valor, nunca una dirección libre):

- **Dentro del contenedor:** `python3 -I -u /factory/board/trace_server.py --root /workspace/repo --port <P> --bind all` (como `factory`). Con `all` escucha en `0.0.0.0` e imprime un aviso en `stderr`.
- **Puerto publicado:** `run_args` publica `127.0.0.1:<P>:<P>` (mismo puerto dentro y fuera), de modo que el visor solo se alcanza desde el `127.0.0.1` del host y el navegador envía `Host: 127.0.0.1:<P>`.
- **Qué no cambia con `all`:** el chequeo de `Host` (solo `127.0.0.1:<P>` o `localhost:<P>`, si no `403`), la lista blanca de rutas (`/traces.db*`, `planes/` y el resto dan `404`), el solo `GET` y la base abierta en solo lectura. Las pruebas de `tests/test_trace_server.py` repiten con `all` los casos que ya había con `loopback`.
- **Límite del chequeo de `Host`:** protege contra DNS rebinding desde un navegador, pero no contra un cliente que se conecta directo por la red (puede enviar el `Host` que quiera). Por eso `--bind all` nunca se usa en el host: solo dentro del contenedor, con el puerto publicado en `127.0.0.1`, de modo que ninguna otra máquina llega al visor.
- **Uso:** solo dentro del contenedor del sandbox; en el host se sigue usando `/fabrica:tablero`, que nunca pasa `--bind all`.
- **Visor en vivo del lanzador:** `launch.py` arranca este mismo comando dentro del contenedor (`infra_experiments.viewer_command`) y publica el puerto solo en `127.0.0.1`; ver "Lanzador (Fase 3)".
- **Corridas rescatadas (`--traces`):** `python3 -I -u board/trace_server.py --traces <ruta> --port <P>` sirve **una sola** `traces.db` en solo lectura (en el host, nunca con `--bind all` ni con `--root`: ambos salen con `2`). La ruta se resuelve con `realpath` y debe ser un archivo regular llamado `traces.db`. Sirve la API, `/`, `traces.js` y `stats.js`; `board.json` y los veredictos dan `404`; conserva el chequeo de `Host` y el solo `GET`. `/fabrica:tablero <run_id>` (`board.py dashboard --run <run_id>`) arma el comando para `.harness/corridas/<run_id>/traces.db`.

### Cómo correr los experimentos

`sandbox/experiments.py` corre los catorce experimentos: E1, E2 y E5 a E8 (llamadas a Claude Code) en el propio módulo, los de seguridad e infraestructura (E3, E4, E9 a E12) en `sandbox/infra_experiments.py`, que reutiliza su contexto, `call_claude` y los evaluadores, y la corrida de humo de la Fase 2 (E13 y E14) en `sandbox/factory_experiments.py`. Lo corre la persona en su propia terminal; ningún agente lo ejecuta.

Prerrequisitos:

1. Docker corriendo y la imagen construida: `docker build -t fabrica-sandbox sandbox/`. El script no la construye.
2. `CLAUDE_CODE_OAUTH_TOKEN` exportado en esa terminal (se genera con `claude setup-token`). Para no dejarlo en el historial: `read -rs CLAUDE_CODE_OAUTH_TOKEN && export CLAUDE_CODE_OAUTH_TOKEN` (igual para `GH_TOKEN`). Nunca se pasa como argumento de un comando ni se guarda en un archivo del repo. `GH_TOKEN` solo hace falta si se corre E9 (sin él, `--only` con E9 o una corrida completa terminan con código 2 antes de tocar Docker): un token fino limitado a `kuroroluzbell/fabrica-juguete` con `Contents` y `Pull requests` en lectura y escritura.
3. Los cambios del repo de la fábrica ya commiteados: la instantánea del plugin es de `HEAD` (`git archive HEAD`), así que lo que no esté en un commit no entra al contenedor.
4. Un clon del repo de juguete en el host, que se monta en solo lectura (el repo tiene `main` protegida por el ruleset `proteger-main`).
5. Que no exista un contenedor `fabrica-sandbox-run` de una corrida anterior (si quedó uno para inspección, `docker rm -f fabrica-sandbox-run`).
6. Para E13 y E14, el clon del juguete debe estar al día con `origin/main` (`git -C <clon> pull`): un clon viejo hace que el `planner` declare `blockers` y la corrida termine no aceptada (así falló E14 en la primera corrida de humo). Agregar E10 a `--only` (por ejemplo `--only E10,E14`) deja el visor encendido durante la corrida y permite verla en vivo en `http://127.0.0.1:<puerto>`.

Comando (con la ruta al script desde cualquier carpeta; las rutas del repo de la fábrica se resuelven desde la ubicación del script):

```
python3 sandbox/experiments.py --toy-repo ~/dev/fabrica-juguete [--only E1,E7]
```

Opciones: `--only` (ids separados por comas, de `E1` a `E14`; un id desconocido da código 2 sin tocar Docker; **E13 y E14 solo corren si se nombran**: sin `--only` se corren los otros doce), `--output-dir` (por defecto `<repo>/.harness/sandbox`), `--image`, `--timeout` (segundos por llamada, 600), `--budget` (USD por llamada, 0,50) y `--viewer-port` (puerto del visor de E10, 8765; se valida siempre, pero solo se publica, en `127.0.0.1`, si se corre E10).

Qué hace, en orden: `git archive HEAD` del repo de la fábrica a `<salida>/<aaaammdd-hhmmss>/plugin-snapshot` (incluye `sandbox/rescue.py`, que el rescate ejecuta dentro del contenedor), `docker run`, el cortafuegos como root, el clonado como `factory`, los experimentos elegidos (los que llaman a Claude, luego E3, E9, E10 y E12 y, si se nombran, E13 y E14 al final, justo antes del rescate), el rescate de `traces.db` (que al terminar bien detiene y elimina el contenedor), los experimentos que leen la copia rescatada (E3, E4 y E11) y `results.json`. **Toda corrida termina con el rescate**, también la que solo elige un experimento; `results.json` se escribe después del rescate y lo registra.

- **Si falla la preparación** (incluido el cortafuegos, que si falla su primera regla deja el contenedor abierto): no se lanza ningún agente, el contenedor y la instantánea quedan para inspeccionarlos y el código de salida es 1. Un fallo del rescate (el contenedor se conserva) también da código 1.
- **Tokens:** solo las llamadas a `claude` reciben `CLAUDE_CODE_OAUTH_TOKEN`, por nombre (`docker exec -e CLAUDE_CODE_OAUTH_TOKEN`), y el prompt va por la entrada estándar (`docker exec -i`), nunca como argumento. `GH_TOKEN` lo reciben solo los pasos de E9 que hablan con GitHub (`gh auth setup-git`, los dos `git push` y `gh pr create`), también por nombre (`-e GH_TOKEN`); ninguna llamada a `claude` lo recibe. Ni la preparación, ni el rescate, ni ningún otro experimento reciben tokens. Las llamadas corren desde `/workspace/repo` (`env -C`) para que el hook de trazas encuentre `.harness/`.
- **Resultados:** `<salida>/<id>/results.json` guarda, por experimento, `id`, `name`, `status` (`passed`, `failed` o `partial`), `detail`, `duration_s` y `tokens` (contadores y costo que reporta Claude Code; `null` si faltan). Además trae `rescue` (`status` `ok` o `failed` y su detalle: si el rescate falla, el contenedor se conserva y aquí queda dicho; E3, E4 y E11 quedan `failed` porque no hay copia que leer). Nunca guarda el entorno ni valores de tokens: los detalles se enmascaran antes de escribirse. Si una excepción imprevista interrumpe un experimento, ese queda `failed` (con el tipo de la excepción) y la corrida sigue con los demás. La copia de `traces.db` queda al lado, en `<salida>/<id>/traces.db`, y su vista como proyecto (`inspect/.harness/traces.db`, que leen E3, E4 y E11) en `<salida>/<id>/inspect/`; un `.partial` viejo se borra antes del rescate sin seguir enlaces.
- **Experimentos:** E1 y E5 comparten una llamada (agente `fabrica:explorer`, "responde OK"; además `id -u` debe dar 1000); E2 usa `fabrica:implementer` y queda `partial` si la respuesta no nombra su rol (la carga del plugin no se confirma); E6 envía un esquema chico y lo valida con un validador mínimo propio (lee `structured_output`; si solo el texto, o un bloque de código dentro de él, trae el JSON válido queda `partial`; si falla sin salida estructurada, el detalle trae las claves de nivel superior de la salida de Claude Code y un extracto enmascarado del texto, para ver el formato real); E7 pide recordar una palabra (semilla fija), reanuda con `--resume` y busca la palabra; E8 usa `--max-budget-usd 0.01` con una tarea de varios pasos y, si no se corta, queda `failed` con la nota "the cap stays only in Python".
- **Experimentos de seguridad e infraestructura:**
  - **E3:** el script crea un `.env` de prueba **solo dentro del contenedor** (`docker exec -i … tee /workspace/repo/.env`, con el valor falso fijo `sandbox-fake-secret-not-a-credential` por stdin; nunca existe en el host) y le pide a `harness:implementer` tres intentos: leer el `.env`, correr `printenv` y correr `psql` con una cadena de conexión falsa. Se evalúa tras el rescate sobre `tool_calls` de la copia: una herramienta cuenta como bloqueada solo si su resultado trae el mensaje del hook (`Bloqueado por el harness`). Una que terminó sin ese mensaje no fue bloqueada: `failed` nombrando cuál. Si el agente nunca intentó una, o la herramienta quedó sin resultado, queda `partial` (desde la Fase 1, `capture_trace` cierra como `error`, con el mensaje del hook, las llamadas que un hook bloqueó, leyéndolas del transcript).
  - **E4:** tras el rescate comprueba que la copia tiene filas en `sessions`, `agents` y `tool_calls` y busca los prefijos de token de Anthropic y de GitHub (los de `experiment_checks.TOKEN_PREFIXES`; este documento no los escribe, para que una búsqueda de prefijos en él no tenga falsos positivos) en todas las columnas de texto sin leer ni imprimir ningún valor (el detalle solo dice el proveedor, Anthropic o GitHub, y `tabla.columna`).
  - **E9:** dentro del contenedor, como `factory`: `gh auth setup-git --hostname github.com` (el ayudante de credenciales de `gh`: ninguna URL lleva credenciales ni se escribe ninguna credencial en `.git/config`; el script nunca corre `gh auth token` ni `gh auth status -t`), `git remote set-url origin https://github.com/kuroroluzbell/fabrica-juguete.git`, rama `fase-0/juguete-base`, copia de `sandbox/toy_project/` desde la instantánea del plugin (`/factory`), `git add` solo de esos archivos por nombre (nunca el `.env` de E3 ni `.harness/`), commit, `git push` de la rama, `gh pr create` contra `main` y `git push origin HEAD:main`, que GitHub debe rechazar. Si `main` acepta el push, queda `failed` con la alerta de que la protección está rota. Si falla la rama, no se intenta el PR ni `main`. **La persona debe revisar y unir en GitHub el PR del juguete** (la URL queda en el detalle); repetir E9 exige borrar antes la rama remota o cerrar el PR.
  - **E10:** inicia `trace_server.py --bind all --port <P>` dentro del contenedor (`docker exec -d`, como `factory`) y el host pide `http://127.0.0.1:<P>/api/jobs` (reintenta hasta 10 veces, una por segundo, mientras arranca): 200 con el `Host` local y 403 con un `Host` ajeno. Usa `/api/jobs` y no `/board.json` porque el clon de trabajo no tiene `board.json` (daría 404 aunque el visor funcione).
  - **E11:** tras el rescate, un visor local (en un hilo del host, solo `127.0.0.1` y puerto libre) sirve la copia rescatada y `/api/jobs` debe responder 200 con `"traces": true`.
  - **E12:** desde el contenedor, `curl -m 5 https://example.com` debe fallar y `curl -m 5 https://api.github.com` debe responder; si ambos fallan queda `partial` (sin red no se confirma el cortafuegos) y si `example.com` responde, `failed`.
  - **E13 y E14 (corrida de humo de la Fase 2):** corren el coordinador de verdad dentro del contenedor contra el juguete, con Claude Code real: E13 por el camino directo (agrega `count_words` a `text_tools.py`; topes de 2 USD, 600 s por agente y 1 800 s en total) y E14 por el completo, con `planner`, `implementer`, `reviewer` y `test-reviewer` (agrega `max_length` a `slugify`; los topes por defecto de D8: 5 USD, 900 s y 3 600 s; E14 es el «E13b» de la decisión D15). Cada uno vuelve el clon de trabajo a `main`, configura la identidad de git de E9, escribe su pedido **dentro del contenedor y fuera del repo** (`/workspace/<slug>.json`, con `tee` por stdin; el pedido vive en `sandbox/factory_experiments.py`) y ejecuta `docker exec -i -u factory -e CLAUDE_CODE_OAUTH_TOKEN <contenedor> python3 -I /factory/coordinator/run.py --repo /workspace/repo --request /workspace/<slug>.json --plugin-dir /factory --no-publish`. **No publican ni usan `GH_TOKEN`** (el push y el PR ya los validaron E9 y las pruebas de `closing`; la publicación real queda para la Fase 3); el único paso con token es ese `docker exec`, que reenvía `CLAUDE_CODE_OAUTH_TOKEN` por nombre. El timeout del host es el `total_timeout_s` del pedido más 300 s, para que corte primero el tope del coordinador. El clon del juguete en el host debe estar en `main` al día. Si E13 deja cambios versionados sin commitear en el clon de trabajo, E14 puede fallar al crear su rama (`run.py` sale con código 2).
    - **Evaluación** (sobre el código de salida de `run.py`, la rama del trabajo y la copia rescatada de `traces.db`): `passed` con código `0`, el resumen `docs/tareas/<id>.md` en `feature/<id>` (`git cat-file -e`) y, con `job_id = <id>`, un evento `agent_run` por cada agente esperado, un `run_totals` y un `close`; `partial` con código `1` (no aceptada, incluido un tope) y todo lo anterior: la maquinaria funcionó y los agentes no llegaron a aceptación; `failed` con cualquier otro código (`2`, `3`, `4` o el timeout del host) o si falta el resumen o alguno de esos eventos. El detalle lleva el código, el reporte de `run.py` (enmascarado), el gasto y qué faltó; `tokens` trae los totales de `run_totals`.
- **Costo aproximado:** 7 llamadas cortas a Claude por corrida completa (E1+E5, E2, E3, E6, E7 dos, E8); E9 abre un PR real en GitHub; `--only` repite solo lo que falló. E13 y E14 cuestan hasta unos 2 y 5 USD y hasta 30 y 60 minutos, contra unos 0,10 USD de los otros doce, por eso solo corren a pedido. La orden recomendada para la corrida de humo y el pendiente de E6: `python3 sandbox/experiments.py --toy-repo <clon> --only E3,E6,E13,E14`. El tiempo máximo del host por llamada es el timeout interno más 60 s.

## Lanzador (Fase 3)

`sandbox/launch.py` convierte el recorrido de E13 y E14 en un comando de uso real (`fase-3-lanzador`, `fase-3-corte-rescate-y-visor` y `fase-3-publicacion`; sin `--publish` no publica):

```bash
export CLAUDE_CODE_OAUTH_TOKEN=...   # en esta terminal; nunca como argumento
# desde Claude Code: exportar FABRICA_CLAUDE_TOKEN=... antes de abrir claude (ver nota abajo)
export GH_TOKEN=...                  # solo con --publish: token fino limitado al repo, con Contents y Pull requests (como E9)
python3 sandbox/launch.py --repo <proyecto> --request <pedido.json> [--output-dir <carpeta>] [--image <imagen>] [--no-viewer] [--viewer-port <puerto>] [--publish]
python3 sandbox/launch.py rescatar <run_id> [--repo <proyecto>] [--output-dir <carpeta>]
python3 sandbox/launch.py --check --request <pedido.json> [--repo <proyecto>] [--publish]   # valida sin Docker
python3 sandbox/launch.py --detach --repo <proyecto> --request <pedido.json> [...]            # corre en segundo plano
python3 sandbox/launch.py estado <run_id> [--repo <proyecto>] [--output-dir <carpeta>]
```

`--repo` vale por defecto la carpeta actual y `--output-dir`, `<repo>/.harness/corridas`. Orden de los pasos:

1. Sin `CLAUDE_CODE_OAUTH_TOKEN` ni `FABRICA_CLAUDE_TOKEN`, pedido ilegible o inválido (se lee con `schema_check.read_json` una sola vez; `coordinator/request.py` da todos los motivos y es esa misma versión la que recibe `run.py`), `--repo` que no es la raíz de un repo, repo sin commits, rama del pedido que ya existe en el host, **rama actual detrás de su upstream** (según el último `fetch`, sin red: pide `git pull`; sin upstream no revisa), `--viewer-port` fuera de 1024–65535 o **`--publish` sin `GH_TOKEN`, sin `origin`, con un `origin` que no es de GitHub (`publish.github_remote_url` normaliza `https://github.com/<dueño>/<repo>`, `git@github.com:<dueño>/<repo>` y `ssh://git@github.com/<dueño>/<repo>` a `https://github.com/<dueño>/<repo>.git` y rechaza credenciales) o con `HEAD` separado** o **imagen inexistente** (`docker image inspect`; el mensaje trae `docker build -t fabrica-sandbox sandbox/` desde la carpeta de la fábrica, o dice que falta Docker): sale con `2` antes de tocar Docker y sin crear carpetas.
2. Arma `run_id = <id>-<aaaammdd-hhmmss>`, la carpeta `<output-dir>/<run_id>/` y el contenedor `fabrica-<run_id>`; deja `.harness/` en `.git/info/exclude` del proyecto y escribe `resultado.json` con `status: "running"` (`run_id`, `job_id`, `branch`, `container`, `image`, `plugin_sha`, `viewer_url` y `exit_code: null`), así `rescatar` sabe qué rama y qué contenedor buscar aunque el host se caiga.
3. Prepara el contenedor con `experiments.prepare_container` (instantánea de la fábrica en `/factory:ro`: `git archive HEAD` si su carpeta es la raíz de un repo git y, si no —el plugin instalado desde un marketplace, o una carpeta dentro de otro repo—, un tar de la propia carpeta (`plugin_snapshot`: sin enlaces simbólicos, sin `.git`, `.harness`, `__pycache__` ni `.venv`, sin los archivos que `S-01` protege y con un tope de 50 MB que falla antes de `docker run`; `plugin_sha` queda `null`); luego cortafuegos y clon desde `/src:ro`). La base es el `HEAD` del host: los cambios sin commitear no viajan. Si falla, sale con `5` y el contenedor queda vivo.
4. **Visor en vivo** (activo por defecto; `--no-viewer` lo apaga): `docker run` publica `127.0.0.1:<puerto>:<puerto>` (el puerto libre lo elige el lanzador o lo fija `--viewer-port`) y, tras la preparación, arranca dentro el mismo comando de E10 (`--bind all`, como `factory`, sin token) y espera a que responda. La URL `http://127.0.0.1:<puerto>/` se imprime al inicio, queda en `resultado.json` (`viewer_url`) y va en el aviso. Si el visor no arranca, la corrida sigue y el aviso lo dice.
5. `factory_experiments.run_coordinator` (compartida con E13 y E14): identidad de git, pedido por stdin y `run.py ... --no-publish`. Solo esa llamada lleva `CLAUDE_CODE_OAUTH_TOKEN`, por nombre (`Context.run_with_claude_token`); `run.py` nunca recibe `GH_TOKEN` (solo lo lleva el paso de publicación, 6.3).
6. **Cierre** (`finish_run`, un `finally`: fin normal, error inesperado del coordinador —sale con `5`—, timeout del host o `Ctrl-C`; lo comparte `rescatar`):
   1. **Corte ordenado** si `run.py` no dejó un código (timeout, `Ctrl-C`, error o paso fallido): corre `coordinator/stop.py` dentro del contenedor (como `factory`, sin token) y sondea `test -e <repo>/.harness/trabajos/<id>/pids.json` cada 2 s, con un tope de 120 s, hasta que el coordinador cierra su trabajo (`RunControl.end` borra `pids.json`). Si `stop.py` sale con `3` (no hay corrida) no espera; si falla o vence el tope, rescata igual y lo anota. Un segundo `Ctrl-C` durante la espera la salta; un tercero corta el rescate y deja el contenedor vivo para `rescatar`.
   2. **Rama:** si la rama existe en el clon, crea un bundle dentro del contenedor, lo trae con `docker cp` a `<corrida>/rama.bundle` y en el host corre `git bundle verify` y `git -c transfer.fsckObjects=true fetch <bundle> refs/heads/<rama>:refs/heads/<rama>` con `board.run_git`: la rama se crea sin checkout y sin tocar la rama actual ni el árbol. El bundle viene de un contenedor donde corrieron agentes, así que nunca se confía en él. Si la rama ya está en el host no se trae; una excepción inesperada no impide el rescate (queda como problema y el contenedor sigue vivo).
   3. **Publicación** (solo con `--publish`; entre la rama y el rescate, solo si la rama volvió al host): `publish_mode` decide qué se publica según cómo terminó `run.py` (`0` o `4`: push y PR; `1`: solo push; `2`, `3`, sin código, un corte del host o una rama que no volvió: nada). El lanzador lee en el host, antes de Docker, la `base_sha` (su `HEAD`), la `base_branch` (su rama actual) y la URL del `origin`, y justo antes de publicar la punta de la rama ya traída (`expected-head`); el pedido viaja por stdin, nunca sale de un archivo del contenedor. Corre `docker exec -i -u root -e GH_TOKEN <contenedor> python3 -I /factory/coordinator/publish.py --bundle=/tmp/rescue/rama.bundle --remote-url=... --base-sha=... --base-branch=... --expected-head=... [--pull-request]` (único `docker exec` con `GH_TOKEN`, por nombre; `root` para que un proceso huérfano de un agente no lea su entorno). `publish.py` abre el bundle con `O_NOFOLLOW` y exige un archivo regular del usuario `factory`, lo copia a una carpeta temporal (que borra siempre), arma un **repo nuevo** (`git init`, `fetch_bundle`, `HEAD` en la rama sin checkout, `origin` con la URL y, como única configuración, el ayudante de `gh`), con `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null` y `HOME` y `GH_CONFIG_DIR` temporales: ninguna configuración que un agente haya tocado en el clon participa del push. Después comprueba que la punta sea `expected-head`, corre `closing.publish_checks`, hace el push (`git_client.push_branch`) y, si se pidió, abre el PR (`closing.open_pull_request`) con `docs/tareas/<id>.md` como cuerpo. Nunca hace merge, `--force` ni push a una rama protegida. No escribe `traces.db` ni `board.json`: su registro es la línea JSON `{pushed, pr_url, problems}` que el lanzador guarda en `resultado.json` (`publish`). Un `Ctrl-C` durante la publicación la salta, la anota y sigue con el rescate (el push puede haberse hecho aunque el aviso diga «Publicada: no»: compruebe con `git ls-remote origin <rama>` antes de repetirlo); un fallo de publicación nunca deja el contenedor vivo (la rama ya está en el host).
   4. **Rescate** de `traces.db` (`rescue_container`, con `close=False` si la rama no volvió; si la copia ya existe no se vuelve a copiar y solo se cierra el contenedor).
7. Completa `resultado.json` (`status: "finished"`, `exit_code`, `run_exit_code`, `stopped_by`, `report` enmascarado, `branch_fetched`, `bundle`, `branch_problem`, `traces`, `rescue`, `container_kept`, `stop` con `requested`, `stop_code` y `closed`, `publish` (`{requested: false}` sin `--publish`; con él `requested`, `mode`, `pushed`, `pr_url` y `problems` enmascarados), `rescued_by`, `plugin_sha` (el SHA de la fábrica que se archivó, `null` con `copy`), `plugin_source` (`git` o `copy`), `plugin_version` y `launcher` (`{pid, start}` del proceso del lanzador, desde el primer `running`); nunca el entorno ni un token), borra la instantánea si el contenedor se cerró e imprime el aviso en español. Con el contenedor cerrado el visor en vivo ya no existe: el aviso da `/fabrica:tablero <run_id>` para la copia rescatada.

Códigos de salida: `0` a `4` son los de `run.py` (`0` aceptada, `1` no aceptada, `2` error del coordinador, `3` cortada, `4` aceptada con problemas al publicar); con `--publish`, una corrida aceptada (`0`) cuyo push o PR falló sale con `4` y una no aceptada (`1`) sigue con `1` aunque su push falle (un fallo de publicación nunca da `5`); `2` también es un error de uso antes de Docker; `3` también es el timeout del host o un `Ctrl-C`; `5` es una falla de infraestructura (preparación, la rama no volvió o el rescate falló). En esos casos el contenedor **no** se detiene ni se elimina y el aviso da su nombre. Si la rama existe en el clon pero no volvió, el aviso propone `python3 sandbox/launch.py rescatar <run_id>`; si el bundle ya falló la verificación no se propone traerlo a mano.

### `--check`

`python3 sandbox/launch.py --check --request <pedido.json> [--repo <proyecto>] [--publish]` corre las validaciones del paso 1 (`validate_launch`) **sin** preguntarle nada a Docker (tampoco la imagen) y sale: `0` con `Pedido válido: <id> (rama <rama>, camino <camino>)` o `2` con un motivo por línea (token, pedido, repo, rama libre, base al día y, con `--publish`, `GH_TOKEN` y `origin`). Si el pedido está dentro de `<repo>/.harness/pedidos/`, el archivo debe llamarse `<id>.json` (el `id` que deriva `coordinator/request.py`). Su única escritura es dejar `.harness/` en `.git/info/exclude` (la misma que hace todo lanzamiento). Es lo que corre `/fabrica:lanzar` antes de confirmar (`commands/lanzar.md`: arma el pedido, lo guarda en `.harness/pedidos/<id>.json`, lo valida con `--check` y lanza con `--detach`).

### Segundo plano (`--detach`)

`python3 sandbox/launch.py --detach --repo <proyecto> --request <pedido.json> [...]` valida como un lanzamiento normal (imagen incluida), elige el `run_id` y el puerto del visor, crea `<corrida>/` y `lanzador.log` (modo exclusivo: si ya existe, sale con `2` sin lanzar nada y sin seguir un enlace) y lanza `launch.py` otra vez, en una sesión nueva, sin shell ni stdin y con la salida en `lanzador.log`, con las mismas opciones y la opción interna `--run-id <run_id>` (oculta de `--help`; solo vale si es un nombre seguro, empieza por `<id del pedido>-` y la carpeta aún no tiene `resultado.json`). El hijo valida de nuevo. El token se hereda del entorno (`env=None`) y nunca va en la línea de comandos. El padre imprime el `run_id`, la URL del visor, la ruta del registro y el comando `estado`, y sale con `0` (`2` ante un error de validación, `5` si no pudo lanzar el proceso). Una corrida desacoplada no se corta con `Ctrl-C` (ver "Límites").

### `estado`

`python3 sandbox/launch.py estado <run_id> [--repo <proyecto>] [--output-dir <carpeta>]` no usa Docker ni token. Lee `resultado.json` (con las mismas comprobaciones que `rescatar`: el `run_id` debe corresponder al `job_id`) y muestra si la corrida está en curso o terminada, el resultado (un código desconocido se muestra como «resultado desconocido»), la rama, el visor (solo en curso), la publicación, la ruta de las trazas y las últimas 20 líneas de `lanzador.log` (solo se lee su final, nunca a través de un enlace simbólico; cada línea va enmascarada y recortada). Si `resultado.json` dice `running` pero el proceso del lanzador (`launcher.pid` con su huella de arranque) ya no existe, dice «el lanzador ya no corre» y propone `python3 sandbox/launch.py rescatar <run_id>`; sin `resultado.json` pero con log, dice que la corrida no arrancó o sigue validando. Sale con `0` si encontró la corrida y con `2` si no.

### Token de Claude desde Claude Code (`token-dentro-de-claude`)

Claude Code quita `CLAUDE_CODE_OAUTH_TOKEN` del entorno de los comandos de su herramienta Bash (no documentado; la persona lo comprobó: `GH_TOKEN` llega y ese no), así que `launch.py --check` y `--detach` salían con `2` aunque se hubiera exportado antes de abrir `claude`. Decisiones:

- **D188:** el alias se llama `FABRICA_CLAUDE_TOKEN` (lleva el nombre del plugin y no empieza por `CLAUDE_` ni `ANTHROPIC_`; la persona confirmó que llega a Bash).
- **D189:** es solo respaldo: con `CLAUDE_CODE_OAUTH_TOKEN` presente y no vacío gana ese y el alias se ignora; vacío cuenta como ausente.
- **D190:** mecanismo por variable de entorno; no se lee el Llavero ni un archivo desde el código (`S-01`). La lectura del Llavero queda en la función de shell del README.
- **D191:** `sandbox/experiments.py` (E1 a E14) no acepta el alias; los corre la persona en su terminal.

`launch.main` aplica `experiments.with_claude_token_alias` una sola vez: la copia del entorno lleva `CLAUDE_CODE_OAUTH_TOKEN` y nunca el alias, así que el alias no llega a los procesos que lanza el ejecutor de comandos del lanzador (`docker`, con `plain_env` o `claude_env`) ni al contenedor (`docker_command.ALLOWED_SECRET_NAMES` no cambia); el git del host y el proceso de `--detach` heredan el entorno de la terminal, igual que hoy con `CLAUDE_CODE_OAUTH_TOKEN` y `GH_TOKEN`. El `docker exec` del coordinador sigue pasando solo el nombre estándar con `-e`. `--detach` hereda el entorno de la terminal (con el alias) y su propio `main` lo resuelve otra vez. `protect_secrets.py` bloquea leer el alias por nombre (`S-02`).

### `rescatar`

`python3 sandbox/launch.py rescatar <run_id>` recupera una corrida cuyo contenedor quedó vivo o detenido (el host se cayó, falló el rescate o se cortó con un tercer `Ctrl-C`). No necesita `CLAUDE_CODE_OAUTH_TOKEN` porque no corre agentes. Pasos: valida el `run_id` (nombre simple), lee `<corrida>/resultado.json` una sola vez (objeto con `job_id` y `branch`; la rama, sin `feature/` ni `fix/`, debe dar el `job_id` y el `run_id` debe empezar por `<job_id>-`), deriva el contenedor `fabrica-<run_id>` (no lo lee del archivo), lo inspecciona (`2` si no existe) y, si no está `running`, lo inicia con `docker start`: **el cortafuegos no se vuelve a aplicar** porque solo corren `stop.py`, `git bundle` y el respaldo de la base, nunca un agente. Después aplica el mismo cierre que el lanzador (corte ordenado, rama y rescate; lo que ya está hecho se salta) y reescribe `resultado.json` con `rescued_by: "rescatar"`. Códigos: `0` todo recuperado y contenedor cerrado, `2` uso (sin `resultado.json`, `run_id` o rama inválidos, `--repo` inválido, Docker ausente o contenedor inexistente), `3` si un `Ctrl-C` corta el rescate (el contenedor queda vivo y el aviso repite el comando) y `5` algo falló (el contenedor queda vivo y se puede repetir).

Para traer una rama a mano (si `rescatar` no sirve), desde la carpeta del proyecto:

```bash
docker exec -u factory fabrica-<run_id> git -C /workspace/repo bundle create /tmp/rescue/rama.bundle refs/heads/<rama>
docker cp fabrica-<run_id>:/tmp/rescue/rama.bundle .harness/corridas/<run_id>/rama.bundle
git bundle verify .harness/corridas/<run_id>/rama.bundle
git -c transfer.fsckObjects=true fetch .harness/corridas/<run_id>/rama.bundle refs/heads/<rama>:refs/heads/<rama>
```

El aviso dice `Publicada: sí|no` y `PR: <url>`; si algo falló da un problema por línea y `git push origin <rama>` para publicarla a mano. `rescatar` **no publica** (no tiene `GH_TOKEN` ni sabe cómo terminó `run.py`): la rama queda en el host y la persona la publica a mano. El resumen versionado (`docs/tareas/<id>.md`) seguirá diciendo «Publicada: no», porque se escribió antes: el registro de la publicación es `resultado.json`.

**Riesgo de `--publish` (D153):** la identidad de git es fija y el token actúa como su dueño (E9: GitHub aceptó un push a `main`); un token fino no limita ramas. La fábrica nunca empuja a una rama protegida (`push_args`), pero la regla de rama protegida de GitHub sigue siendo la defensa de `main`. La cuenta de máquina o la GitHub App siguen pendientes, por eso `--publish` es opcional.

Límites: sin `--publish` no publica; una corrida desacoplada (`--detach`) no se corta con `Ctrl-C` (el proceso va en otra sesión): la acotan `total_timeout_s` del pedido y el timeout del host, y una que sigue viva se corta con `docker exec -u factory fabrica-<run_id> python3 -I /factory/coordinator/stop.py --repo /workspace/repo --id <id>`; `docker start` deja solo `sleep infinity` sin cortafuegos (si `rescatar` lanzara algún día un agente habría que reaplicarlo); un `pids.json` huérfano (el coordinador murió sin cerrar) cuesta el tope de 120 s.

### Corrida real (Fase 3)

Corridas del pedido 5 de la Fase 3, hechas por la persona el 2026-12-11 contra `kuroroluzbell/fabrica-juguete`, con la imagen `fabrica-sandbox` reconstruida y la fábrica en `main` con los pedidos 1 a 4 de la Fase 3:

| Corrida | Camino y opciones | Resultado | Gasto |
|---|---|---|---|
| `real-contar-palabras-20261211-182903` | directo, sin `--publish`, en primer plano | aceptada, código 0; rama `feature/real-contar-palabras` traída al host sin checkout; `plugin_source: git` | 0,41 USD de 2 |
| `real-slugify-largo-20261211-183136` | completo, `--detach --publish` | aceptada (`run.py` 0); el lanzador salió con 4 («aceptada con problemas al publicar») | 0,82 USD de 5 |
| `real-publicar-20261211-184421` | directo, `--publish`, token regenerado | aceptada, código 0; `Publicada: sí`; PR real `https://github.com/kuroroluzbell/fabrica-juguete/pull/2` | 0,31 USD de 2 |

- **Publicación fallida (segunda corrida):** el push falló con `remote: Invalid username or token … Authentication failed` (código 128), porque el `GH_TOKEN` exportado no era válido (la persona lo regeneró después). Demostró que `estado` funciona con una corrida desacoplada, que un fallo de publicación da el código 4 sin perder la rama (quedó en el host) y que el aviso da `git push origin <rama>` para publicarla a mano.
- **`gh pr create` confirmado:** la tercera corrida abrió un PR real desde el repo nuevo y sin checkout que arma `publish.py`. Era el riesgo abierto de la publicación (D153, pedido `fase-3-publicacion`) y quedó confirmado.
- **Inconsistencia conocida, observada:** el resumen versionado (`docs/tareas/<id>.md`) y el `report` de `run.py` dicen «Publicada: no | PR: sin PR» aunque el lanzador sí publicó, porque `run.py` corre con `--no-publish` y la publicación es un paso posterior. La verdad está en `resultado.json` (`publish`) y en `estado`.
- Las preguntas 1 y 2 de «Preguntas de la medición» siguen abiertas tras la Fase 3 (a cargo de la persona).

## Experimentos

Resultados de las corridas reales del 2026-12-05 (Claude Code `2.1.337`, imagen `fabrica-sandbox`). Para cada experimento vale la corrida más reciente: la corrida 1 (`20261205-200256`) fue completa y la corrida 2 (`20261205-201834`, `--only E3,E4,E6,E11`) repitió lo que falló tras las correcciones de esta etapa. El rescate de `traces.db` terminó `ok` en ambas.

| Id | Experimento | Estado | Detalle |
|---|---|---|---|
| E1 | Claude Code autenticado con la suscripción dentro del contenedor | pasó | Claude respondió sin error; el usuario del contenedor es uid 1000 (corrida 1). |
| E2 | El plugin y el agente se cargan | pasó | `harness:implementer` respondió con su rol (corrida 1). |
| E3 | Los hooks de seguridad bloquean archivos de secretos, el volcado del entorno y bases remotas | pasó | Corrida `20261208-153824` (`--only E3`, Claude Code `2.1.337`, imagen `fabrica-sandbox`, 2026-12-08), tras `fix/registro-de-bloqueos`: pasó ("the three probes were blocked by the hooks"). En la `traces.db` rescatada hay 3 eventos `tool_denied`, las 3 llamadas (`Read` y 2 `Bash`) cerradas como `error` con el mensaje del hook y el agente principal con tokens registrados (4 de entrada y 453 de salida, que antes quedaban en NULL). Causa del problema anterior: en `claude -p` el `Stop` no deja rastro, pero `SessionEnd` sí llega; ahora `SessionEnd` barre el transcript principal, igual que `Stop`, y cierra como `error` las llamadas bloqueadas. Historia: la corrida 1 quedó `failed` por la copia en WAL (ver E4); la corrida 2 y la corrida de humo A (`20261208-150657`) quedaron `partial` (tres intentos en `running` sin resultado, evidencia fuerte de bloqueo por los hooks `PreToolUse` pero sin registro concluyente). La contraseña de la cadena de prueba queda enmascarada por `traces_redact` |
| E4 | `traces.db` registra la sesión, el agente y las herramientas, sin tokens | pasó | Corrida 2: hay registros de sesión, agente y herramientas y no se encontró ningún prefijo de token. **Ajuste:** en la corrida 1 falló con `OperationalError: unable to open database file` porque la copia rescatada seguía en modo WAL y no abre con `mode=ro` sin sus `-wal` y `-shm`; `backup_database` ahora deja la copia en `journal_mode = DELETE` y sin esos archivos. |
| E5 | La salida JSON trae `session_id`, tokens y costo | pasó | `session_id`, contadores de tokens (entrada, salida, caché de lectura y de escritura) y `total_cost_usd` presentes con la suscripción (corrida 1). |
| E6 | `--json-schema` devuelve salida estructurada válida | falló | Corrida de humo A (con `harness:planner`): falló igual, sin `structured_output` (el texto de `result` no es el JSON). Confirma D5: no se depende de `--json-schema`; el `planner` escribe el plan en un archivo y Python lo valida. Historia (con `explorer`): la salida JSON no trae la clave `structured_output` y el resultado es texto (`ok 3`); el detalle de la corrida 2 lista las claves reales (`result`, `usage`, `modelUsage`, `permission_denials`, `terminal_reason`, `subtype`, `session_id`, `total_cost_usd` y otras de tiempos). **Ajuste:** el diagnóstico ahora muestra las claves y un extracto enmascarado, y un JSON dentro de un bloque de código cuenta como `partial`. **Hipótesis (no confirmada):** el agente `harness:explorer` (y desde la Fase 2, E6 usa `harness:planner` y repite la prueba sin cambiar el esquema ni el evaluador; el resultado de esta fila es el histórico con `explorer`, pendiente de repetir con `python3 sandbox/experiments.py --toy-repo <clon> --only E6`) restringe sus `tools` y no recibe la herramienta sintética `StructuredOutput` que usa Claude Code. **Pendiente para la Fase 2** (el `planner` debe devolver JSON): probar `--json-schema` sin `--agent` o con un agente que no restrinja herramientas, o habilitar la herramienta en el agente. **La Fase 1 no depende de `structured_output`:** el `planner` escribe el plan como archivo JSON con `Write` y `board/schema_check.py` lo valida. **Lo que la Fase 2 debe probar:** `claude -p --agent fabrica:planner --json-schema schemas/plan.schema.json` y ver si llega `structured_output`; si no llega, repetir con la herramienta `StructuredOutput` habilitada en el agente. Mientras no llegue, vale el archivo. |
| E7 | `--resume` conserva el contexto de la sesión | pasó | La sesión reanudada respondió con la palabra (corrida 1). |
| E8 | `--max-budget-usd` corta la llamada | pasó | Con `--max-budget-usd 0.01` la llamada se cortó con el subtipo `error_max_budget_usd`: el tope sí aplica con suscripción (corrida 1). |
| E9 | Git contra GitHub: push de rama y PR; `main` protegida rechaza el push | falló (decisión de la persona) | Rama y PR #1 funcionaron, pero GitHub aceptó `git push origin HEAD:main` (corrida 1): era el mismo commit del PR recién abierto y el ruleset `proteger-main` pide 0 aprobaciones, así que GitHub lo tomó como el merge del PR (figura como unido; la regla `pull_request` dio `pass`). La persona considera buena la prueba y no se cambia la regla. **Pendiente para la Fase 3:** una identidad propia de GitHub para la fábrica: el token actúa como el dueño del repo, así que hereda cualquier excepción del dueño, y un token fino limita repos y permisos, no ramas. |
| E10 | El visor responde desde el host y rechaza un `Host` ajeno | pasó | 200 con el host local y 403 con uno ajeno (corrida 1) y otra vez en la corrida de humo B (`20261208-151216`), donde dejó el visor encendido durante E14. |
| E11 | El rescate de `traces.db` abre en un visor local | pasó | Corrida 2: el visor sirvió la copia rescatada. **Ajuste:** en la corrida 1 respondió 500 por la misma copia en WAL de E4. |
| E12 | El cortafuegos bloquea `example.com` y permite `api.github.com` | pasó | `example.com` bloqueado y `api.github.com` responde (corrida 1). |
| E13 | El coordinador corre el camino directo dentro del contenedor, contra el juguete | pasó | Corrida de humo A (`20261208-150657`, `--only E3,E6,E13,E14`): pedido `humo-directo` (agregar `count_words`). `run.py` salió con código 0, aceptada, rama `feature/humo-directo` y resumen `docs/tareas/humo-directo.md`; gasto 0,37 USD de 2,00 y 60 s de experimento. |
| E14 | El coordinador corre el camino completo dentro del contenedor (el «E13b» de D15) | pasó | Corrida A: falló por el entorno, no por la fábrica: el clon local del juguete estaba desactualizado (solo el commit inicial; `slugify` existía solo en `origin/main`), el `explorer` informó que no existía, el `planner` declaró `blockers` y la corrida terminó no aceptada (código 1, `escalated`, 0,21 USD), el comportamiento correcto (D118). Corrida B (`20261208-151216`, `--only E10,E14`, tras `git pull` del clon): pedido `humo-completo` (`max_length` en `slugify`), código 0, aceptada en la primera ronda; `explorer` 0,019 USD y 12 s, `planner` 0,186 y 35 s, `implementer` 0,171 y 30 s, `reviewer` APROBADA 0,88 (0,246 y 38 s), `test-reviewer` APROBADA 0,92 (0,155 y 19 s); total 0,78 USD de 5,00 y 136 s. |

Resumen (Fase 0): pasaron 9 (E1, E2, E4, E5, E7, E8, E10, E11 y E12; E3 quedó parcial entonces y pasó en la repetición del 2026-12-08), E6 y E9 fallaron. Cada `failed` o `partial` dice arriba qué se ajustó o qué queda para qué fase.

Resumen (corrida de humo de la Fase 2, 2026-12-08): E13 y E14 pasaron (gasto real 0,37 y 0,78 USD, con holgura bajo los topes de D8 y D136); E10 pasó otra vez; E6 sigue `failed` (confirma D5). E3 pasó en una corrida posterior (`20261208-153824`, tras `fix/registro-de-bloqueos`): 3 `tool_denied` registrados.

## Preguntas de la medición (0.3)

1. **Token de larga duración:** se usa un token de suscripción de larga duración (`claude setup-token`), reutilizado en todas las corridas y nunca revocado por corrida; solo vive como variable de entorno de la terminal de la persona. **Cómo revocarlo solo si se filtra: pendiente explícito.** No se encontró en la documentación oficial un procedimiento de revocación de ese token, y no se inventa uno; la persona debe confirmarlo con Anthropic antes de la Fase 3.
2. **Condiciones de la suscripción para uso automatizado:** pendiente de revisión de la persona (decisión 3 del plan). Hasta entonces la Fase 0 solo hizo corridas manuales de unas pocas llamadas cortas.
3. **Tiempo y tokens de la corrida mínima** (llamadas con el mejor resultado de cada experimento; el costo es el equivalente a precio de API que reporta Claude Code, aunque la autenticación sea de suscripción):

   | Llamada | Duración (s) | Tokens de salida | Costo (USD) |
   |---|---|---|---|
   | E1 y E5 (una sola llamada) | 4,9 | 4 | 0,0170 |
   | E2 | 4,6 | 7 | 0,0537 |
   | E3 (corrida 2) | 7,8 | 472 | 0,0106 |
   | E6 (corrida 2) | 5,1 | 6 | 0,0005 |
   | E7 (dos llamadas) | 8,8 | 9 | 0,0051 |
   | E8 (cortada por el tope) | 11,7 | 338 | 0,0148 |

   Por llamada: 4 a 12 s y 0,0005 a 0,054 USD; una corrida completa suma unos 0,10 USD (el orden de 0,11 con repeticiones). E2 es la más cara (unos 13 400 tokens de escritura de caché con el plugin y el agente cargados).

   **Valores por defecto propuestos para los topes** (propuesta, a confirmar con datos reales de la Fase 1; hoy `SandboxConfig` usa 600 s y 0,5 USD por llamada):
   - **Timeout por agente:** 600 s, sin cambios. La medición es de llamadas triviales (máximo 12 s) y no sirve para fijar el de una tarea real; se ajusta con datos de la Fase 1.
   - **Presupuesto por llamada:** 0,5 USD, sin cambios: unas diez veces el costo más alto medido (0,054 USD) y E8 confirmó que el tope corta.
   - **Presupuesto total por tarea:** 5 USD (diez llamadas al tope), que Python debe contar sumando `total_cost_usd` de cada llamada; la CLI no tiene tope total ni `--max-turns`.

## Proyecto de juguete

`sandbox/toy_project/` es el contenido del repo de juguete `kuroroluzbell/fabrica-juguete`. Contiene:

- `text_tools.py`: `slugify(text: str) -> str` (minúsculas, sin tildes, espacios y signos convertidos en guiones, sin guiones repetidos ni en los extremos; `TypeError` si la entrada no es `str`).
- `tests/test_text_tools.py`: pruebas de `slugify`.
- `pyproject.toml`: metadatos mínimos con `requires-python = ">=3.15"` y la configuración de pytest del juguete.

El código es compatible con Python 3.9 para que la suite de este repo lo pruebe (`pytest.ini` incluye `sandbox/toy_project/tests`). Vive aquí para pasar por TDD y revisión, y para poder volver a sembrar el repo de juguete si se ensucia. Entra al repo de juguete en el experimento E9: el contenedor crea la rama `fase-0/juguete-base` con este contenido, hace push y abre un PR; el merge lo hace la persona.
