"""See the branch of a run working: ``launch.py probar`` and ``launch.py detener``.

``probar`` starts the application of a branch in an isolated container (same image, limits and
firewall as a run, no token) and prints its URL on ``127.0.0.1``. The only source of how to start
it is ``.fabrica/probar.json`` of the branch, read from the host repo with ``git show`` and
validated with ``schemas/probar.schema.json`` before Docker is touched. The code of the branch is
not trusted: the firewall is applied before cloning and installing, and ``install`` and ``command``
run as the unprivileged ``factory`` user. ``detener`` stops and removes a probe container, and only
those (names with the ``fabrica-probar-`` prefix).

Exit codes: ``0`` the app answered, ``2`` usage or invalid contract (nothing started), ``5``
infrastructure failure or the app never answered (the container is removed).
"""

import json
import os
import re
import shutil
import stat
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import board
import docker_command
import experiments
import plugin_snapshot
import rescue
import sandbox_config
import schema_check

GitRunner = Callable[[str, List[str]], str]
ContextFactory = Callable[[sandbox_config.SandboxConfig], experiments.Context]

EXIT_OK = 0
EXIT_USAGE = experiments.USAGE_ERROR_CODE
EXIT_INFRA = 5
PROBE_CONTAINER_PREFIX = "fabrica-probar-"
PROBE_DIR_NAME = "probar"
LOCAL_CONTRACT_DIR = f"{board.HARNESS_DIR_NAME}/{PROBE_DIR_NAME}/"
SNAPSHOT_DIR_NAME = experiments.SNAPSHOT_DIR_NAME
CONTRACT_PATH = ".fabrica/probar.json"
CONTRACT_SCHEMA = Path(__file__).resolve().parent.parent / "schemas" / "probar.schema.json"
BRANCH_REF_TEMPLATE = "refs/heads/{branch}"
CONTRACT_REF_TEMPLATE = "refs/heads/{branch}:{path}"
DEFAULT_READY_PATH = "/"
INSTALL_KEY = "install"
COMMAND_KEY = "command"
PORT_KEY = "port"
READY_PATH_KEY = "ready_path"
READY_PATH_PREFIX = "/"
APP_LOG_PATH = "/tmp/probar-app.log"
READY_ATTEMPTS = 30
READY_RETRY_S = 2.0
LOG_TAIL_LINES = 20
STOP_TIMEOUT_S = 60.0
TAIL_TIMEOUT_S = 30.0
URL_TEMPLATE = "http://127.0.0.1:{port}{path}"
ID_TIME_FORMAT = "%Y%m%d-%H%M%S"
ID_CHARACTERS = re.compile(r"[^A-Za-z0-9_.-]+")
ID_SLUG_MAX_LENGTH = 40
ID_SEPARATOR = "-"
SHELL_STEP_TEMPLATE = "cd {workdir} && ({script}) >> {log} 2>&1"

ERROR_MESSAGE = "error: {detail}"
CONTRACT_MISSING_MESSAGE = (
    "la rama {branch} no tiene {path}; agréguelo con command y port (y opcionalmente install y ready_path)"
)
CONTRACT_NOT_JSON_MESSAGE = "{path} de la rama {branch} no es JSON válido: {detail}"
CONTRACT_INVALID_MESSAGE = "{path} de la rama {branch} es inválido: {errors}"
LOCAL_CONTRACT_SYMLINK_MESSAGE = "{path} es un enlace simbólico; --contract solo acepta archivos regulares"
LOCAL_CONTRACT_NOT_FILE_MESSAGE = "{path} no existe o no es un archivo regular"
LOCAL_CONTRACT_OUTSIDE_MESSAGE = "{path} debe estar dentro de {folder}"
LOCAL_CONTRACT_NOT_JSON_MESSAGE = "{path} no es JSON válido: {detail}"
LOCAL_CONTRACT_INVALID_MESSAGE = "{path} es inválido: {errors}"
LOCAL_CONTRACT_UNREADABLE_MESSAGE = "no se pudo leer {path}: {detail}"
READY_PATH_MESSAGE = "ready_path debe empezar por /"
INVALID_CONFIG_MESSAGE = "configuración inválida: {detail}"
INVALID_NAME_MESSAGE = "{name} no es un contenedor de prueba (debe empezar por {prefix} y ser un nombre válido)"
STEP_FAILED_MESSAGE = "el paso '{step}' falló con el código {code}"
SNAPSHOT_FAILED_MESSAGE = "no se pudo crear la instantánea del plugin: {detail}"
NOT_READY_MESSAGE = "la aplicación no respondió en {path} tras {attempts} intentos; el contenedor se apagó y se borró"
STOP_FAILED_MESSAGE = "no se pudo borrar el contenedor {name} (código {code})"
LOG_HEADER_LINE = "Últimas líneas del registro de la aplicación:"
LOG_TEXT_LINE = "  {line}"
READY_LINE = "Prueba lista: {name}"
URL_LINE = "URL: {url}"
STOP_HINT_LINE = "Para apagarla y borrarla: python3 sandbox/launch.py detener {name}"
STOPPED_LINE = "Prueba detenida: {name}"


class ProbeError(Exception):
    """A probe request that cannot start; the message says what is wrong."""


def read_contract(
    repo: Path, branch: str, git: GitRunner, reference_template: str = CONTRACT_REF_TEMPLATE
) -> Dict[str, Any]:
    """Read and validate ``.fabrica/probar.json`` of ``branch`` from the host repo (no Docker).

    Args:
        repo: Project folder on the host.
        branch: Branch that exists in the host repo.
        git: Git runner of the host.
        reference_template: Where the file is read from (``{branch}`` and ``{path}``); by default
            the local branch, and the local mode also reads ``refs/remotes/origin/<branch>``.

    Returns:
        The decoded contract.

    Raises:
        ProbeError: If the file is missing, is not JSON or breaks the schema or the ``ready_path`` rule.
    """
    reference = reference_template.format(branch=branch, path=CONTRACT_PATH)
    try:
        text = git(str(repo), ["show", reference])
    except board.BoardError as error:
        raise ProbeError(CONTRACT_MISSING_MESSAGE.format(branch=branch, path=CONTRACT_PATH)) from error
    try:
        contract = json.loads(text)
    except ValueError as error:
        raise ProbeError(CONTRACT_NOT_JSON_MESSAGE.format(path=CONTRACT_PATH, branch=branch, detail=error)) from error
    errors = validate_contract(contract)
    if errors:
        raise ProbeError(
            CONTRACT_INVALID_MESSAGE.format(path=CONTRACT_PATH, branch=branch, errors="; ".join(errors))
        )
    return contract


def validate_contract(contract: Any) -> List[str]:
    """Validate a decoded contract with the schema and the ``ready_path`` rule.

    Args:
        contract: Decoded JSON of a probe contract.

    Returns:
        The reasons it is invalid, or an empty list.
    """
    errors = schema_check.check_json(schema_check.read_json(str(CONTRACT_SCHEMA)), contract)
    ready_path = contract.get("ready_path") if isinstance(contract, dict) else None
    if not errors and ready_path is not None and not ready_path.startswith(READY_PATH_PREFIX):
        errors = [READY_PATH_MESSAGE]
    return errors


def read_local_contract(repo: Path, path: Path) -> Dict[str, Any]:
    """Read and validate a contract file that lives in ``<repo>/.harness/probar/`` (no Docker).

    Only a regular file is accepted: not a symbolic link, not a directory and not a path that
    leaves the folder (for example with ``..``).

    Args:
        repo: Project folder on the host.
        path: Path given to ``--contract``.

    Returns:
        The decoded contract.

    Raises:
        ProbeError: If the path is not an allowed regular file, is not JSON or is invalid.
    """
    if os.path.islink(path):
        raise ProbeError(LOCAL_CONTRACT_SYMLINK_MESSAGE.format(path=path))
    folder = os.path.realpath(repo / board.HARNESS_DIR_NAME / PROBE_DIR_NAME)
    real = os.path.realpath(path)
    if os.path.commonpath([folder, real]) != folder or real == folder:
        raise ProbeError(LOCAL_CONTRACT_OUTSIDE_MESSAGE.format(path=path, folder=LOCAL_CONTRACT_DIR))
    try:
        if not stat.S_ISREG(os.lstat(real).st_mode):
            raise ProbeError(LOCAL_CONTRACT_NOT_FILE_MESSAGE.format(path=path))
        text = Path(real).read_text(encoding="utf-8")
    except OSError as error:
        raise ProbeError(LOCAL_CONTRACT_UNREADABLE_MESSAGE.format(path=path, detail=error)) from error
    try:
        contract = json.loads(text)
    except ValueError as error:
        raise ProbeError(LOCAL_CONTRACT_NOT_JSON_MESSAGE.format(path=path, detail=error)) from error
    errors = validate_contract(contract)
    if errors:
        raise ProbeError(LOCAL_CONTRACT_INVALID_MESSAGE.format(path=path, errors="; ".join(errors)))
    return contract


def branch_slug(branch: str) -> str:
    """Make a branch name safe for a container name or a folder name (one level, no separators).

    Args:
        branch: Branch name, possibly with ``/`` or other characters that are not safe.

    Returns:
        The branch with each run of unsafe characters replaced by one separator, trimmed and cut to
        ``ID_SLUG_MAX_LENGTH`` characters.
    """
    return ID_CHARACTERS.sub(ID_SEPARATOR, branch).strip(ID_SEPARATOR + ".")[:ID_SLUG_MAX_LENGTH]


def probe_id(branch: str, now: datetime) -> str:
    """Build the container name of a probe: prefix, the branch made safe and a timestamp.

    Args:
        branch: Branch being probed.
        now: Wall-clock time of the start.

    Returns:
        A name that is valid for Docker and starts with ``PROBE_CONTAINER_PREFIX``.
    """
    slug = branch_slug(branch)
    return f"{PROBE_CONTAINER_PREFIX}{slug}{ID_SEPARATOR}{now.strftime(ID_TIME_FORMAT)}"


def check_probe_name(name: str) -> None:
    """Accept only the name of a probe container (never a run container or any other).

    Args:
        name: Container name given to ``detener``.

    Raises:
        ProbeError: If it lacks the prefix, has nothing after it or is not a valid container name.
    """
    valid = (
        name.startswith(PROBE_CONTAINER_PREFIX)
        and len(name) > len(PROBE_CONTAINER_PREFIX)
        and sandbox_config.CONTAINER_NAME_PATTERN.fullmatch(name) is not None
    )
    if not valid:
        raise ProbeError(INVALID_NAME_MESSAGE.format(name=name, prefix=PROBE_CONTAINER_PREFIX))


def probe_folder(output_dir: Path, name: str) -> Path:
    """Return the folder that holds the plugin snapshot of the probe ``name``."""
    return output_dir / PROBE_DIR_NAME / name


def stop_probe(ctx: experiments.Context, folder: Path) -> int:
    """Stop and remove the probe container and delete its plugin snapshot.

    Args:
        ctx: Context of the probe container.
        folder: Folder of the probe (see ``probe_folder``).

    Returns:
        The exit code of ``docker rm``.
    """
    ctx.run_plain(docker_command.stop_args(ctx.config), STOP_TIMEOUT_S)
    removed = ctx.run_plain(docker_command.remove_args(ctx.config), STOP_TIMEOUT_S)
    shutil.rmtree(folder, ignore_errors=True)
    return removed.returncode


def wait_ready(ctx: experiments.Context, url: str) -> bool:
    """Poll ``url`` until the app answers with any HTTP status or the attempts run out.

    Args:
        ctx: Context with the fetcher and the sleeper.
        url: Address on the host loopback.

    Returns:
        ``True`` if the app answered.
    """
    for attempt in range(READY_ATTEMPTS):
        if ctx.fetch(url, None).status:
            return True
        if attempt < READY_ATTEMPTS - 1:
            ctx.sleep(READY_RETRY_S)
    return False


def app_log_tail(ctx: experiments.Context) -> List[str]:
    """Return the last lines of the log of the app (install and command), or none if unreadable."""
    command = ["tail", "-n", str(LOG_TAIL_LINES), APP_LOG_PATH]
    output = ctx.run_in_container(command, TAIL_TIMEOUT_S, user=docker_command.FACTORY_USER)
    return output.stdout.splitlines() if output.returncode == 0 else []


def shell_command(script: str) -> List[str]:
    """Wrap ``script`` so it runs in the clone with its output appended to the app log."""
    step = SHELL_STEP_TEMPLATE.format(workdir=docker_command.WORKSPACE_REPO, script=script, log=APP_LOG_PATH)
    return ["sh", "-c", step]


def fail_and_clean(ctx: experiments.Context, folder: Path, detail: str, show_log: bool) -> int:
    """Report an infrastructure failure, show the app log if asked, and remove the container.

    Args:
        ctx: Context of the probe container.
        folder: Folder of the probe.
        detail: What failed.
        show_log: Whether to print the end of the app log (the container must still exist).

    Returns:
        ``EXIT_INFRA``.
    """
    print(ERROR_MESSAGE.format(detail=detail), file=sys.stderr)
    if show_log:
        lines = app_log_tail(ctx)
        if lines:
            print(LOG_HEADER_LINE, file=sys.stderr)
            for line in lines:
                print(LOG_TEXT_LINE.format(line=line), file=sys.stderr)
    stop_probe(ctx, folder)
    return EXIT_INFRA


def run_probe(
    branch: str,
    repo: Path,
    output_dir: Path,
    context_for: ContextFactory,
    git: GitRunner,
    now: Callable[[], datetime],
    pick_port: Callable[[], int],
    contract_path: Optional[Path] = None,
) -> int:
    """Start the app of ``branch`` in an isolated container and print its URL.

    Args:
        branch: Branch that exists in the host repo.
        repo: Project folder on the host.
        output_dir: Folder of the runs; the snapshot of the probe lives under it.
        context_for: Builds the context of a container from its settings.
        git: Git runner of the host.
        now: Wall clock, for the container name.
        pick_port: Chooses the free host port.
        contract_path: Contract file inside ``<repo>/.harness/probar/`` that replaces the
            ``.fabrica/probar.json`` of the branch; ``None`` reads the one of the branch.

    Returns:
        ``0`` if the app answered, ``2`` for a usage or contract error (nothing started), ``5``
        for an infrastructure failure or an app that never answered (the container is removed).
    """
    try:
        if contract_path is None:
            contract = read_contract(repo, branch, git)
        else:
            contract = read_local_contract(repo, contract_path)
    except ProbeError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_USAGE
    name = probe_id(branch, now())
    folder = probe_folder(output_dir, name)
    snapshot = folder / SNAPSHOT_DIR_NAME
    snapshot.mkdir(parents=True, exist_ok=True)
    board.ensure_git_exclude(str(repo))
    try:
        config = sandbox_config.SandboxConfig(
            repo_path=repo, plugin_snapshot=snapshot, container_name=name, rescue_dir=output_dir
        )
    except ValueError as error:
        shutil.rmtree(folder, ignore_errors=True)
        print(ERROR_MESSAGE.format(detail=INVALID_CONFIG_MESSAGE.format(detail=error)), file=sys.stderr)
        return EXIT_USAGE
    ctx = context_for(config)
    source = plugin_snapshot.snapshot_source(experiments.FACTORY_ROOT, git)
    failure = experiments.snapshot_plugin(ctx, experiments.FACTORY_ROOT, source)
    if failure:
        print(ERROR_MESSAGE.format(detail=failure), file=sys.stderr)
        shutil.rmtree(folder, ignore_errors=True)
        return EXIT_INFRA
    return start_probe(ctx, contract, branch, folder, pick_port())


def start_probe(ctx: experiments.Context, contract: Dict[str, Any], branch: str, folder: Path, host_port: int) -> int:
    """Create the container, apply the firewall, clone the branch, install, start and wait for the app.

    Args:
        ctx: Context of the probe container whose plugin snapshot is ready.
        contract: Validated ``.fabrica/probar.json``.
        branch: Branch to clone.
        folder: Folder of the probe.
        host_port: Free host port to publish the app on (loopback only).

    Returns:
        ``0`` if the app answered, ``5`` otherwise (the container is removed).
    """
    config = ctx.config
    app_port = contract[PORT_KEY]
    steps = [
        ("docker run", docker_command.probe_run_args(config, host_port, app_port)),
        (
            "firewall",
            docker_command.exec_args(config, [rescue.CONTAINER_PYTHON, experiments.FIREWALL_SCRIPT], user=experiments.ROOT_USER),
        ),
        ("clone", docker_command.clone_branch_args(config, branch)),
    ]
    failure = experiments.run_preparation_steps(ctx, steps)
    if failure:
        return fail_and_clean(ctx, folder, failure, False)
    install = contract.get(INSTALL_KEY)
    if install:
        done = ctx.run_in_container(shell_command(install), experiments.PREPARATION_TIMEOUT_S, user=docker_command.FACTORY_USER)
        if done.returncode:
            return fail_and_clean(ctx, folder, STEP_FAILED_MESSAGE.format(step=INSTALL_KEY, code=done.returncode), True)
    started = ctx.run_in_container(
        shell_command(contract[COMMAND_KEY]), experiments.PREPARATION_TIMEOUT_S, user=docker_command.FACTORY_USER, detach=True
    )
    if started.returncode:
        return fail_and_clean(ctx, folder, STEP_FAILED_MESSAGE.format(step=COMMAND_KEY, code=started.returncode), True)
    ready_path = contract.get(READY_PATH_KEY, DEFAULT_READY_PATH)
    url = URL_TEMPLATE.format(port=host_port, path=ready_path)
    if not wait_ready(ctx, url):
        detail = NOT_READY_MESSAGE.format(path=ready_path, attempts=READY_ATTEMPTS)
        return fail_and_clean(ctx, folder, detail, True)
    name = config.container_name
    print(READY_LINE.format(name=name))
    print(URL_LINE.format(url=URL_TEMPLATE.format(port=host_port, path="")))
    print(STOP_HINT_LINE.format(name=name))
    return EXIT_OK


def run_stop(name: str, repo: Path, output_dir: Path, context_for: ContextFactory) -> int:
    """Stop and remove one probe container and its snapshot.

    Args:
        name: Container name; only ``fabrica-probar-`` names are accepted.
        repo: Project folder on the host.
        output_dir: Folder of the runs.
        context_for: Builds the context of a container from its settings.

    Returns:
        ``0`` if the container was removed, ``2`` for a name that is not a probe, ``5`` if
        ``docker rm`` failed.
    """
    try:
        check_probe_name(name)
        config = sandbox_config.SandboxConfig(
            repo_path=repo, plugin_snapshot=repo, container_name=name, rescue_dir=output_dir
        )
    except (ProbeError, ValueError) as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_USAGE
    code = stop_probe(context_for(config), probe_folder(output_dir, name))
    if code:
        print(ERROR_MESSAGE.format(detail=STOP_FAILED_MESSAGE.format(name=name, code=code)), file=sys.stderr)
        return EXIT_INFRA
    print(STOPPED_LINE.format(name=name))
    return EXIT_OK
