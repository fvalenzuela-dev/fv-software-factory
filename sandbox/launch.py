"""Launcher of the factory (Phase 3, first request): one command runs a request inside the sandbox.

``python3 sandbox/launch.py --repo <project> --request <request.json>`` is run by a person in
their own terminal with ``CLAUDE_CODE_OAUTH_TOKEN`` exported there. In order it validates the
request and the project repo on the host (also that the base is not behind its upstream and that
the image exists), all before touching Docker, writes ``resultado.json`` with ``status: running``,
prepares the container with the machinery of ``experiments``, starts the live viewer (published
only on ``127.0.0.1``), runs ``coordinator/run.py`` with ``--no-publish`` through
``factory_experiments.run_coordinator``, brings the work branch back to the host repo as a git
bundle (verified, fetched without checkout), rescues ``traces.db`` and completes ``resultado.json``.
Without ``--publish`` nothing is published: no push, no pull request, no ``GH_TOKEN``.

With ``--publish`` (it needs ``GH_TOKEN`` exported, an ``origin`` of GitHub and a branch checked out on the host,
all checked before Docker) the closing runs one more step between the branch and the rescue: ``coordinator/publish.py``
inside the container, as ``root``, in its own ``docker exec`` (``Context.run_github``). ``GH_TOKEN`` travels, by name,
only in that call, never in the one of ``run.py``. What is published depends on the ending (``publish_mode``): an
accepted run (``0`` or ``4``) pushes and opens the pull request, a not accepted one (``1``) only pushes, a cut or
unfinished one nothing. ``rescatar`` never publishes.

Once the container started, the closing always runs (``finally``): a normal end, an error, a host
timeout or a ``Ctrl-C``. After a cut the launcher first runs ``coordinator/stop.py`` inside (no
token) and waits, with a cap, for the coordinator to close its job; a second ``Ctrl-C`` skips the
wait and a third one leaves the container alive for ``rescatar``. If the branch cannot come back or
the rescue fails, the container is kept and the notice gives its name. The token travels only by
name in the ``docker exec`` of ``run.py`` (``Context.run_with_claude_token``); the bundle comes from
a container where agents ran, so it is never trusted (``bundle verify``, ``transfer.fsckObjects``).

``python3 sandbox/launch.py probar <PR | branch | run_id>`` starts the application of a branch on this machine
(``probar_local``); ``--aislado`` starts it in an isolated container (``probar``) and ``--terminar`` stops the
local one.

``python3 sandbox/launch.py corregir <PR | branch | run_id> "<observation>"`` (and ``probar --mal "<observation>"``,
for the branch of the local probe in progress) ends the local probe and writes ``.harness/pedidos/<id>.json``, the
request of a correction run: with ``continue_branch`` the coordinator continues that existing branch from its tip
(``check_continue_branch`` checks it on the host before Docker) and the publication does not open a second pull request.

``python3 sandbox/launch.py rescatar <run_id>`` runs the same closing (``finish_run``) on a container
that stayed alive (or stopped) after a failure or a dead host; it needs no token and runs no agent.

Exit codes: ``0`` to ``4`` are the ones of ``run.py``; ``2`` is also a usage error before Docker;
``3`` is also a host timeout or ``Ctrl-C``; ``4`` is also an accepted run whose publication failed;
``5`` is an infrastructure failure.
"""

import argparse
import json
import os
import shlex
import socket
import stat
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

SANDBOX_DIR = Path(__file__).resolve().parent
ROOT_DIR = SANDBOX_DIR.parent
for _folder in (SANDBOX_DIR, ROOT_DIR / "board", ROOT_DIR / "coordinator", ROOT_DIR / "hooks" / "scripts"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import board  # noqa: E402
import claude_command  # noqa: E402
import closing  # noqa: E402
import correction  # noqa: E402
import docker_command  # noqa: E402
import experiments  # noqa: E402
import factory_experiments  # noqa: E402
import git_client  # noqa: E402
import infra_experiments  # noqa: E402
import launch_steps  # noqa: E402
import plugin_snapshot  # noqa: E402
import probar  # noqa: E402
import probar_local  # noqa: E402
import publish as publish_module  # noqa: E402
import rescue  # noqa: E402
import run_flow  # noqa: E402
import request as request_module  # noqa: E402
import run_control  # noqa: E402
import run_log  # noqa: E402
import sandbox_config  # noqa: E402
import schema_check  # noqa: E402
import stop as stop_module  # noqa: E402
import traces_store  # noqa: E402

GitRunner = Callable[[str, List[str]], str]
SpawnFunction = Callable[[List[str], BinaryIO], int]
TokenReader = Callable[[int], Optional[str]]
LAUNCH_SCRIPT = Path(__file__).resolve()

EXIT_USAGE = experiments.USAGE_ERROR_CODE
EXIT_STOPPED = run_flow.EXIT_STOPPED
EXIT_INFRA = probar.EXIT_INFRA
MAX_RUN_EXIT_CODE = run_flow.EXIT_PROBLEMS
RESCUE_COMMAND = "rescatar"
STATUS_COMMAND = "estado"
PROBE_COMMAND = "probar"
CORRECT_COMMAND = "corregir"
STOP_PROBE_COMMAND = "detener"
RESCUE_DESCRIPTION = "Rescue the branch and traces of a run that stayed alive."
STATUS_DESCRIPTION = "Show the state of a run, without Docker or a token."
PROBE_DESCRIPTION = (
    "Start the application of a pull request, branch or run on this machine (in this same folder) and print "
    "its URL; --aislado uses an isolated container instead and --terminar stops the local one."
)
CORRECT_DESCRIPTION = (
    "Write the request of a correction run for the branch of a pull request, branch or run: it continues "
    "that branch instead of creating one (it ends the local probe in progress first)."
)
PROBE_MAL_DESCRIPTION = (
    "end the local probe in progress and write the correction request of its branch, with this observation"
)
PROBE_TERMINATE_TARGET_ERROR = "--terminar does not take a target or --aislado"
PROBE_MAL_ERROR = "--mal does not take a target, --aislado or --terminar"
PROBE_TARGET_REQUIRED_ERROR = "the following arguments are required: target"
STOP_PROBE_DESCRIPTION = "Stop and remove a probe container started by probar."
CONTAINER_NAME_TEMPLATE = "fabrica-{run_id}"
RUN_ID_SEPARATOR = "-"
RESULT_FILE_NAME = "resultado.json"
LOG_FILE_NAME = "lanzador.log"
REQUEST_FILE_TEMPLATE = "{id}.json"
LAUNCHER_KEY = "launcher"
LOG_TAIL_BYTES = 64 * 1024
STATUS_LOG_LINES = 20
STATE_RUNNING = "en curso"
STATE_FINISHED = "terminada"
STATE_LAUNCHER_GONE = "el lanzador ya no corre"
STATE_UNKNOWN = "estado desconocido"
PYTHON_COMMAND = "python3"
ISOLATED_FLAG = "-I"
RESULT_TEMP_PREFIX = "resultado-"
REQUEST_TEMP_PREFIX = "pedido-"
STATUS_RUNNING = "running"
STATUS_FINISHED = "finished"
RESCUED_BY_RESCUE = RESCUE_COMMAND
BUNDLE_FILE_NAME = "rama.bundle"
BUNDLE_DIR = "/tmp/rescue"
BUNDLE_CONTAINER_PATH = f"{BUNDLE_DIR}/{BUNDLE_FILE_NAME}"
BRANCH_REF_TEMPLATE = "refs/heads/{branch}"
REMOTE_BRANCH_REF_TEMPLATE = "refs/remotes/origin/{branch}"
START_TIP_KEY = "start_tip"
SUMMARY_PATH_TEMPLATE = "docs/tareas/{job_id}.md"
SUMMARY_FILE_REF_TEMPLATE = "refs/heads/{branch}:" + SUMMARY_PATH_TEMPLATE
REASON_SEPARATOR = "; "
LOCAL_COPY_ARGS_TEMPLATE = ["branch", "--no-track", "{branch}", REMOTE_BRANCH_REF_TEMPLATE]
BRANCH_ABSENT_CODE = 1
STOPPED_BY_TIMEOUT = "timeout"
STOPPED_BY_INTERRUPT = "interrupt"
UPSTREAM_ARGS = ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"]
BEHIND_ARGS = ["rev-list", "--count", "HEAD..@{upstream}"]
IMAGE_INSPECT_ARGS = ["docker", "image", "inspect", "--format", "{{.Id}}"]
IMAGE_TIMEOUT_S = 60.0
CONTAINER_STATE_ARGS = ["docker", "container", "inspect", "--format", "{{.State.Status}}"]
CONTAINER_RUNNING_STATE = "running"
STATE_TIMEOUT_S = 60.0
STOP_SCRIPT = f"{docker_command.PLUGIN_MOUNT_POINT}/coordinator/stop.py"
PIDS_FILE_TEMPLATE = f"{docker_command.HARNESS_DIR}/{board.JOBS_DIR_NAME}/{{job_id}}/{run_control.PIDS_FILE_NAME}"
STOP_TIMEOUT_S = 60.0
STOP_NOT_RUNNING_CODE = stop_module.EXIT_NO_RUN
STOP_POLL_S = 2.0
VIEWER_GRACE_S = 10.0
BOARD_SCRIPT = f"{docker_command.PLUGIN_MOUNT_POINT}/board/board.py"
RUN_END_COMMAND = "run-end"
STOP_WAIT_CAP_S = 120.0
PIDS_PRESENT_CODE = 0
PIDS_GONE_CODE = 1
REPORT_LIMIT = 300
EXIT_PUBLISH_PROBLEM = run_flow.EXIT_PROBLEMS
MODE_NONE = "none"
MODE_PUSH = "push"
MODE_PULL_REQUEST = "pull_request"
PUBLISH_MODES = (MODE_NONE, MODE_PUSH, MODE_PULL_REQUEST)
ACCEPTED_RUN_CODES = (run_flow.EXIT_OK, run_flow.EXIT_PROBLEMS)
NOT_ACCEPTED_RUN_CODE = run_flow.EXIT_NOT_ACCEPTED
PUBLISH_SCRIPT = f"{docker_command.PLUGIN_MOUNT_POINT}/coordinator/publish.py"
PUBLISH_USER = "root"
PUBLISH_HOST_MARGIN_S = 60.0
PUBLISH_HOST_TIMEOUT_S = 2 * closing.PUBLISH_TIMEOUT_S + PUBLISH_HOST_MARGIN_S
PUBLISH_OUTPUT_LIMIT = 20_000
MAX_PUBLISH_PROBLEMS = 20
PULL_REQUEST_FLAG = "--pull-request"
ORIGIN_ARGS = ["remote", "get-url", git_client.REMOTE_NAME]
BASE_BRANCH_ARGS = ["symbolic-ref", "--short", "HEAD"]
BASE_SHA_ARGS = ["rev-parse", "HEAD"]
TIP_ARGS_TEMPLATE = ["rev-parse", "--verify", BRANCH_REF_TEMPLATE]
ANSWER_YES = "sí"
ANSWER_NO = "no"
VIEWER_UP = "up"
VIEWER_FAILED = "failed"
VIEWER_OFF = "off"
COPIED_RESULT_TYPES = {
    "image": str,
    "plugin_sha": str,
    "plugin_source": str,
    "plugin_version": str,
    "viewer_url": str,
    "run_exit_code": int,
    "stopped_by": str,
}

BRANCH_EXISTS_MESSAGE = "la rama {branch} ya existe en {path}; elija otro slug o bórrela antes de lanzar"
CONTINUE_NO_REMOTE_MESSAGE = (
    "la rama {branch} no está en origin de {path} (según el último fetch); haga git fetch o suba la rama "
    "antes de corregirla"
)
CONTINUE_NO_LOCAL_MESSAGE = (
    "la rama {branch} no tiene copia local en {path}; créela con git branch {branch} origin/{branch} "
    "o use launch.py corregir, que la crea"
)
CONTINUE_DIFFERENT_MESSAGE = (
    "la copia local de {branch} es distinta de origin/{branch} en {path} (atrasada, adelantada o divergente); "
    "sincronícela (git pull o git push) antes de corregirla"
)
CONTINUE_IN_USE_MESSAGE = (
    "la rama {branch} es la rama actual de {path}: git no puede traer el resultado a una rama en uso; "
    "cambie de rama (por ejemplo git switch main) y vuelva a lanzar"
)
CONTINUE_SUMMARY_EXISTS_MESSAGE = (
    "{summary} ya existe en la punta de {branch}: el resumen de esta corrida lo pisaría; use otro slug"
)
CORRECT_BRANCH_MISSING_MESSAGE = "la rama {branch} no existe ni en {path} ni en origin"
NO_PROBE_FOR_MAL_MESSAGE = (
    "no hay una prueba local en curso: use launch.py corregir <PR | rama | run_id> \"<observación>\""
)
NOT_A_REPO_MESSAGE = "{path} no es un repositorio git con commits"
NOT_TOPLEVEL_MESSAGE = "{path} no es la raíz de su repositorio git (la raíz es {top}); use --repo con la raíz"
NOT_A_FOLDER_ERROR = "{path} no es una carpeta"
STALE_BASE_MESSAGE = (
    "la rama actual de {path} está {count} commit(s) detrás de su upstream (según el último fetch); "
    "haga git pull y vuelva a lanzar"
)
DOCKER_MISSING_MESSAGE = "Docker no está instalado o no responde; instálelo e inicie su servicio antes de lanzar"
IMAGE_MISSING_MESSAGE = (
    "la imagen {image} no existe; constrúyala desde la carpeta de la fábrica ({factory}) con: {command}"
)
MISSING_TOKEN_MESSAGE = (
    "falta {name} en el entorno; expórtela en esta terminal o, si lanza desde Claude Code (que puede quitarla "
    "del entorno de sus comandos), exporte {alias} antes de abrir claude (nunca como argumento)"
)
INVALID_REQUEST_MESSAGE = "pedido inválido ({path}): {reason}"
INVALID_CONFIG_MESSAGE = "configuración inválida: {detail}"
ERROR_MESSAGE = "error: {detail}"
RUN_END_PROBLEM_MESSAGE = "no se pudo dejar el aviso de fin para el visor (código {code}); la página no mostrará el resultado"
NO_ORIGIN_MESSAGE = "el repo no tiene un remoto origin; --publish lo necesita para publicar"
DETACHED_HEAD_MESSAGE = "el repo está en HEAD separado; --publish necesita una rama actual contra la que abrir el PR"
PUBLISH_UNREADABLE_MESSAGE = "la publicación no entregó un resultado legible (código {code})"
PUBLISH_TIMEOUT_MESSAGE = "se agotó el tiempo de la publicación; la rama ya está en el repo local"
PUBLISH_INTERRUPTED_MESSAGE = "la publicación se interrumpió desde la terminal; la rama ya está en el repo local"
PREPARATION_KEPT_MESSAGE = "El contenedor {container} quedó vivo para inspeccionarlo (docker rm -f {container} lo elimina)."
ERROR_DETAIL_TEMPLATE = "{kind}: {detail}"
STEP_REPORT = "el paso '{step}' falló con el código {code}"
BUNDLE_STEP = "crear el bundle de la rama dentro del contenedor"
BUNDLE_DIR_STEP = "crear la carpeta del bundle dentro del contenedor"
BUNDLE_COPY_FAILED = "docker cp del bundle falló con el código {code}"
BRANCH_CHECK_FAILED = "no se pudo comprobar la rama dentro del contenedor (código {code})"
RESULT_WRITE_FAILED_MESSAGE = "no se pudo escribir {path}: {detail}"
RESCUE_RUN_ID_MESSAGE = "run_id inválido: {detail}"
RESCUE_RESULT_INVALID_MESSAGE = "{path} no describe una corrida válida: {detail}"
RESCUE_NOT_AN_OBJECT = "no es un objeto JSON"
RESCUE_FIELDS_MISSING = "faltan job_id o branch"
RESCUE_MISMATCH = "la rama {branch} no corresponde al trabajo {job_id} de la corrida {run_id}"
CONTAINER_MISSING_MESSAGE = "el contenedor {container} no existe; no hay nada que rescatar"
CONTAINER_START_FAILED_MESSAGE = "no se pudo iniciar el contenedor {container} (código {code})"
RUN_ID_MISMATCH_MESSAGE = "el run_id {run_id} no corresponde al trabajo {job_id} del pedido"
RUN_ID_TAKEN_MESSAGE = "la corrida ya tiene un resultado en {path}; elija otro run_id"
REQUEST_NAME_MESSAGE = (
    "el pedido está en {folder}, donde cada archivo se llama como su trabajo: renómbrelo a {expected}"
)
LOG_EXISTS_MESSAGE = "ya existe {path}; la corrida ya fue lanzada o el registro quedó de otra"
DETACH_FAILED_MESSAGE = "no se pudo lanzar el proceso en segundo plano: {detail}"
RUN_NOT_FOUND_MESSAGE = "no hay ninguna corrida {run_id} en {path}"
PROBE_BRANCH_MISSING_MESSAGE = "la rama {branch} no existe en {path}"
PROBE_TARGET_MESSAGE = "{target} no es una corrida con resultado en {path} ni una rama que exista en {repo}"

CHECK_OK_LINE = "Pedido válido: {id} (rama {branch}, camino {path})"
DETACHED_LINE = "Corrida {run_id} lanzada en segundo plano."
LOG_LINE = "Registro del lanzador: {path}"
STATUS_HINT_LINE = "Para ver el estado: {command}"
STATUS_HEADLINE = "Corrida {run_id}: {state}"
UNKNOWN_RESULT_TEXT = "resultado desconocido"
BRANCH_LINE = "Rama: {branch}"
NO_CONTAINER_LINE = "No se creó el contenedor: la instantánea del plugin falló antes de docker run; no hay nada que rescatar."
NOT_STARTED_LINE = "La corrida {run_id} no arrancó o sigue validando; solo hay registro del lanzador."
LOG_HEADER_LINE = "Últimas líneas del registro del lanzador:"
LOG_TEXT_LINE = "  {line}"
LOG_LINK_LINE = "El registro del lanzador es un enlace simbólico; no se lee."

START_MESSAGE = (
    "Lanzando {run_id} en el contenedor {container}. "
    "Los cambios sin commitear de {repo} no viajan al contenedor."
)
RESCUE_START_MESSAGE = "Rescatando la corrida {run_id} del contenedor {container}."
RESULT_TEXTS = {
    0: "aceptada",
    1: "no aceptada",
    2: "el coordinador no pudo ejecutar el pedido",
    3: "cortada antes de terminar",
    4: "aceptada con problemas al publicar",
    EXIT_INFRA: "falla de infraestructura",
}
RESULT_LINE = "Resultado: {text}"
RESCUE_RESULT_TEXTS = {0: "corrida rescatada", EXIT_INFRA: "el rescate falló"}
RESCUE_RESULT_LINE = "Rescate: {text}"
PUBLISHED_LINE = "Publicada: {answer}"
PR_LINE = "PR: {url}"
NOT_PUBLISHED_LINE = "No se publicó: la corrida no terminó con un resultado que se publique o la rama no volvió."
PUSH_HINT_LINE = "Para publicarla a mano, desde el repo local: git push origin {branch}"
BRANCH_HOME_LINE = "Rama traída al repo local (sin checkout): {branch}"
BRANCH_MISSING_LINE = "La corrida no creó la rama {branch}."
RESCUE_COMMAND_LINE = "python3 " + str(LAUNCH_SCRIPT) + " " + RESCUE_COMMAND + " {run_id}"
BRANCH_STUCK_LINE = (
    "La rama {branch} no volvió al repo local; sigue en el contenedor {container}. "
    "Para traerla: " + RESCUE_COMMAND_LINE
)
LAUNCHER_GONE_LINE = (
    "La corrida no avanza. Para traer la rama y las trazas del contenedor: " + RESCUE_COMMAND_LINE
)
BRANCH_REJECTED_LINE = (
    "La rama {branch} no volvió al repo local: el bundle {bundle} no pasó la verificación y no se "
    "debe traer a mano; la rama sigue en el contenedor {container}."
)
STOP_CLOSED_LINE = "El coordinador cerró su trabajo antes del rescate."
STOP_NOT_CLOSED_LINE = (
    "El coordinador no confirmó el cierre de su trabajo (se espera hasta {seconds} s); se rescató igual."
)
TRACES_LINE = "Trazas: {path}"
NO_TRACES_LINE = "No se rescataron las trazas: {detail}"
CONTAINER_KEPT_LINE = "El contenedor {container} sigue vivo (docker rm -f {container} lo elimina)."
RESULT_FILE_LINE = "Detalle de la corrida: {path}"
VIEWER_LINE = "Visor en vivo: {url}"
VIEWER_FAILED_LINE = "El visor en vivo no arrancó; la corrida siguió sin él."
VIEWER_STOPPED_LINE = "El visor en vivo se apagó con el contenedor."
BOARD_HINT_LINE = "Para ver la copia rescatada: /" + claude_command.PLUGIN_NAME + ":tablero {run_id}"
CUT_SHORT_LINE = (
    "Se cortó el rescate: el contenedor {container} sigue vivo. Para recuperarlo: " + RESCUE_COMMAND_LINE
)


@dataclass(frozen=True)
class BranchHome:
    """What happened to the work branch after the run.

    Attributes:
        exists: Whether the branch existed in the clone inside the container.
        fetched: Whether it is now a branch of the host repo.
        bundle: Host path of the bundle copy, if it was brought.
        problem: Why the branch could not come back, or ``None``.
        rejected: Whether the bundle came back but failed verification or the fetch.
    """

    exists: bool
    fetched: bool = False
    bundle: Optional[Path] = None
    problem: Optional[str] = None
    rejected: bool = False


@dataclass
class StopInfo:
    """What the ordered stop did.

    Attributes:
        requested: Whether ``stop.py`` was run.
        stop_code: Exit code of ``stop.py`` (``None`` if it was not run or the stop was interrupted).
        closed: Whether the coordinator closed its job (its ``pids.json`` is gone); ``None`` if no stop.
    """

    requested: bool = False
    stop_code: Optional[int] = None
    closed: Optional[bool] = None


@dataclass(frozen=True)
class Publication:
    """What the publication step did.

    Attributes:
        requested: Whether ``--publish`` was given.
        mode: ``none``, ``push`` or ``pull_request`` (``publish_mode``).
        pushed: Whether the branch was pushed.
        pr_url: URL of the pull request, or ``None``.
        problems: Why something that was asked for was not done (masked, one line each).
    """

    requested: bool = False
    mode: str = MODE_NONE
    pushed: bool = False
    pr_url: Optional[str] = None
    problems: Tuple[str, ...] = ()

    @property
    def failed(self) -> bool:
        """Whether a publication was due and did not complete (the push, or the PR of a ``pull_request`` mode)."""
        if self.mode == MODE_NONE:
            return False
        return not self.pushed or (self.mode == MODE_PULL_REQUEST and self.pr_url is None)

    def payload(self) -> Dict[str, Any]:
        """Return the ``publish`` block of ``resultado.json`` (the problems are already masked)."""
        if not self.requested:
            return {"requested": False}
        return {
            "requested": True,
            "mode": self.mode,
            "pushed": self.pushed,
            "pr_url": self.pr_url,
            "problems": list(self.problems),
        }


@dataclass(frozen=True)
class PublishPlan:
    """What the host read before Docker to publish later (never taken from files of the container).

    Attributes:
        base_sha: ``HEAD`` of the host repo when the run was launched.
        base_branch: Branch checked out on the host: the target of the pull request.
        remote_url: Normalized URL of ``origin``.
    """

    base_sha: str
    base_branch: str
    remote_url: str


@dataclass(frozen=True)
class Finish:
    """The three parts of the closing.

    Attributes:
        stop: The ordered stop.
        home: What happened to the branch.
        rescued: Result of the rescue.
        publication: What the publication step did (not requested unless ``--publish``).
        run_end_problem: Why the end notice for the live viewer was not left (masked), or ``None``.
    """

    stop: StopInfo
    home: BranchHome
    rescued: rescue.RescueResult
    publication: Publication = Publication()
    run_end_problem: Optional[str] = None

    @property
    def container_closed(self) -> bool:
        """Whether the container was stopped and removed."""
        return self.rescued.returncode == 0 and self.home.problem is None


def spawn_detached(command: List[str], log: BinaryIO) -> int:
    """Start ``command`` in a new session, without a shell or stdin, with its output in ``log``.

    The environment is inherited as it is (``env=None``): the tokens of the terminal, or their aliases, reach
    the process, whose own ``main`` resolves them again, and it never travels in the command line.

    Args:
        command: Program and arguments.
        log: Open binary file that receives the standard output and error of the process.

    Returns:
        The process id; the caller does not wait for the process.

    Raises:
        OSError: If the process cannot start.
    """
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
    return process.pid


@dataclass(frozen=True)
class Services:
    """The borders of the launcher, injected so no test touches Docker, the network or the clock."""

    runner: experiments.CommandRunner
    environ: Mapping[str, str]
    now: Callable[[], datetime]
    clock: Callable[[], float]
    git: GitRunner
    fetch: experiments.HttpFetcher
    sleep: Callable[[float], None]
    pick_port: Callable[[], int]
    spawn: SpawnFunction = spawn_detached
    read_start_token: TokenReader = run_control.read_start_token
    local: probar_local.LocalBorders = field(default_factory=probar_local.LocalBorders)

    def context(self, config: sandbox_config.SandboxConfig) -> experiments.Context:
        """Build the shared context of the experiments machinery for ``config``."""
        return experiments.Context(
            config, self.runner, self.environ, self.clock, fetch=self.fetch, sleep=self.sleep
        )


@dataclass(frozen=True)
class RunRecord:
    """A run whose container exists: what the closing and the result file need.

    Attributes:
        ctx: Context of its container.
        repo: Project folder on the host.
        run_folder: ``<output dir>/<run id>``.
        run_id: Identifier of the run.
        job_id: ``id`` of the request.
        branch: Work branch of the request.
        base: Fixed part of ``resultado.json``.
        publish: What to publish after the run, or ``None`` without ``--publish``.
        start_tip: Tip of the branch when a correction run was launched, or ``None`` for any other run.
    """

    ctx: experiments.Context
    repo: Path
    run_folder: Path
    run_id: str
    job_id: str
    branch: str
    base: Dict[str, Any]
    publish: Optional[PublishPlan] = None
    start_tip: Optional[str] = None

    @property
    def container(self) -> str:
        """Name of the container."""
        return self.ctx.config.container_name

    @property
    def result_path(self) -> Path:
        """Where ``resultado.json`` lives."""
        return self.run_folder / RESULT_FILE_NAME


class LaunchError(Exception):
    """A launcher step failed; the message says why (in Spanish, it is shown to the person)."""


class BundleRejectedError(LaunchError):
    """The bundle is not a regular file or failed ``git bundle verify``: it must not be fetched by hand."""


def run_id_for(job_id: str, now: datetime) -> str:
    """Return ``<job id>-<yyyymmdd-hhmmss>``, unique per launch of the same request.

    Args:
        job_id: ``id`` of the request (ticket and slug).
        now: Start time of the launch.

    Returns:
        The run id; it is also part of the container name and the run folder.
    """
    return f"{job_id}{RUN_ID_SEPARATOR}{now.strftime(experiments.RUN_ID_FORMAT)}"


def run_id_matches(run_id: str, job_id: str) -> bool:
    """Tell whether ``run_id`` belongs to the job ``job_id`` (it starts with ``<job id>-``).

    Args:
        run_id: Identifier of a run.
        job_id: ``id`` of the request.

    Returns:
        ``True`` if the run id was built for that job.
    """
    return run_id.startswith(job_id + RUN_ID_SEPARATOR)


def pick_free_port() -> int:
    """Ask the system for a free loopback port (it can be taken again before ``docker run``).

    Returns:
        A port number.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((docker_command.VIEWER_BIND_ADDRESS, 0))
        return int(probe.getsockname()[1])


def describe_error(ctx: experiments.Context, error: BaseException) -> str:
    """Describe an unexpected error as ``<type>: <message>``: masked, on one line and trimmed.

    Args:
        ctx: Context that knows the secret values to mask.
        error: The exception; its traceback is never kept.

    Returns:
        A short, safe text.
    """
    text = ERROR_DETAIL_TEMPLATE.format(kind=type(error).__name__, detail=error)
    return run_log.one_line(ctx.mask(text), REPORT_LIMIT)


def import_bundle(root: str, bundle: Path, branch: str, git: GitRunner = board.run_git) -> None:
    """Verify a bundle that came from the container and fetch its branch without checkout.

    A thin wrapper of ``git_client.fetch_bundle``, the only importer of bundles.

    Args:
        root: Host repository.
        bundle: Bundle file brought from the container (not trusted).
        branch: Work branch contained in the bundle.
        git: Runs ``git -C <root> <args>`` and returns its output; defaults to ``board.run_git``.

    Raises:
        BundleRejectedError: If the bundle is not a regular file or fails ``bundle verify``.
        LaunchError: If the fetch fails.
    """
    try:
        git_client.fetch_bundle(root, bundle, branch, git)
    except git_client.GitError as error:
        raise (BundleRejectedError if error.rejected else LaunchError)(str(error)) from error


def branch_exists(repo: Path, branch: str, git: GitRunner) -> bool:
    """Tell whether ``branch`` already exists in the host repo.

    Args:
        repo: Project folder on the host.
        branch: Work branch of the request.
        git: Git runner of the host.

    Returns:
        ``True`` if ``refs/heads/<branch>`` resolves.
    """
    try:
        git(str(repo), ["rev-parse", "--verify", "--quiet", BRANCH_REF_TEMPLATE.format(branch=branch)])
    except board.BoardError:
        return False
    return True


def check_host_repo(repo: Path, branch: str, git: GitRunner) -> Optional[str]:
    """Check that the project is a git repo with commits and that the work branch is free.

    Args:
        repo: Project folder on the host.
        branch: Work branch of the request.
        git: Git runner of the host.

    Returns:
        The reason to stop, or ``None`` if the project can be launched.
    """
    problem = check_repo_root(repo, git)
    if problem is None and branch_exists(repo, branch, git):
        return BRANCH_EXISTS_MESSAGE.format(branch=branch, path=repo)
    return problem


def check_repo_root(repo: Path, git: GitRunner) -> Optional[str]:
    """Check that ``repo`` is the root of a git repo with commits.

    Args:
        repo: Project folder on the host.
        git: Git runner of the host.

    Returns:
        The reason to stop, or ``None`` if it is.
    """
    if not repo.is_dir():
        return NOT_A_FOLDER_ERROR.format(path=repo)
    try:
        git(str(repo), ["rev-parse", "--verify", "--quiet", "HEAD^{commit}"])
        top = git(str(repo), ["rev-parse", "--show-toplevel"]).strip()
    except board.BoardError:
        return NOT_A_REPO_MESSAGE.format(path=repo)
    if Path(top).resolve() != repo:
        return NOT_TOPLEVEL_MESSAGE.format(path=repo, top=top)
    return None


def ref_tip(repo: Path, ref: str, git: GitRunner) -> Optional[str]:
    """Return the commit that the full ref name ``ref`` points to in the host repo, or ``None`` if it does not exist."""
    try:
        return git(str(repo), ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]).strip()
    except board.BoardError:
        return None


def summary_exists(repo: Path, branch: str, job_id: str, git: GitRunner) -> bool:
    """Tell whether ``docs/tareas/<job_id>.md`` exists in the tip of ``branch`` (``cat-file -e``; it is a blob)."""
    try:
        git(str(repo), ["cat-file", "-e", SUMMARY_FILE_REF_TEMPLATE.format(branch=branch, job_id=job_id)])
    except board.BoardError:
        return False
    return True


def check_continue_branch(repo: Path, branch: str, git: GitRunner, job_id: str) -> Optional[str]:
    """Check, with local git only (no network), that a correction run can continue ``branch``.

    The branch must be in ``origin`` (as of the last fetch), have a local copy equal to ``origin/<branch>``,
    not be the branch checked out in the host (git cannot fetch a bundle into the current branch) and not
    already have the summary ``docs/tareas/<job_id>.md`` that this run would write.

    Args:
        repo: Project folder on the host.
        branch: Branch of the request (its ``continue_branch``).
        git: Git runner of the host.
        job_id: Id of the correction request.

    Returns:
        The reason to stop, or ``None`` if the run can continue the branch.
    """
    problem = check_repo_root(repo, git)
    if problem:
        return problem
    remote_tip = ref_tip(repo, REMOTE_BRANCH_REF_TEMPLATE.format(branch=branch), git)
    if remote_tip is None:
        return CONTINUE_NO_REMOTE_MESSAGE.format(branch=branch, path=repo)
    local_tip = ref_tip(repo, BRANCH_REF_TEMPLATE.format(branch=branch), git)
    if local_tip is None:
        return CONTINUE_NO_LOCAL_MESSAGE.format(branch=branch, path=repo)
    if local_tip != remote_tip:
        return CONTINUE_DIFFERENT_MESSAGE.format(branch=branch, path=repo)
    try:
        current = git(str(repo), BASE_BRANCH_ARGS).strip()
    except board.BoardError:
        current = None
    if current == branch:
        return CONTINUE_IN_USE_MESSAGE.format(branch=branch, path=repo)
    if summary_exists(repo, branch, job_id, git):
        return CONTINUE_SUMMARY_EXISTS_MESSAGE.format(
            summary=SUMMARY_PATH_TEMPLATE.format(job_id=job_id), branch=branch
        )
    return None


def check_base_freshness(repo: Path, git: GitRunner) -> Optional[str]:
    """Check that the current branch is not behind its upstream, using the last ``fetch`` (no network).

    Args:
        repo: Project folder on the host.
        git: Git runner of the host.

    Returns:
        The reason to stop, or ``None`` if there is no upstream or the branch is not behind it.
    """
    try:
        git(str(repo), UPSTREAM_ARGS)
        behind = int(git(str(repo), BEHIND_ARGS).strip())
    except (board.BoardError, ValueError):
        return None
    return STALE_BASE_MESSAGE.format(path=repo, count=behind) if behind else None


def missing_token_message(name: str) -> str:
    """Return the message for a missing token, naming it and the alias that backs it up.

    Args:
        name: Standard name of the token, a key of ``experiments.TOKEN_ALIASES``.

    Returns:
        The message, with no placeholder left.
    """
    return MISSING_TOKEN_MESSAGE.format(name=name, alias=experiments.TOKEN_ALIASES[name])


def build_publish_plan(
    repo: Path, environ: Mapping[str, str], git: GitRunner, continued_branch: Optional[str] = None
) -> PublishPlan:
    """Read, before Docker, what ``--publish`` needs: the token, the origin and the base of the host repo.

    Args:
        repo: Project folder on the host.
        environ: Environment already resolved by ``experiments.with_token_aliases`` (only checked for
            ``GH_TOKEN``, never copied).
        git: Git runner of the host.
        continued_branch: Branch that a correction run continues; its tip is then the base sha, since
            only the commits after it are the run's own. ``None`` takes the ``HEAD`` of the host.

    Returns:
        The plan; the URL is normalized by ``publish.github_remote_url`` (the only validation of it).

    Raises:
        LaunchError: If ``GH_TOKEN`` is missing, there is no ``origin`` or it is not GitHub, or ``HEAD`` is detached.
    """
    if not environ.get(experiments.GITHUB_TOKEN_NAME):
        raise LaunchError(missing_token_message(experiments.GITHUB_TOKEN_NAME))
    try:
        origin = git(str(repo), ORIGIN_ARGS).strip()
    except board.BoardError as error:
        raise LaunchError(NO_ORIGIN_MESSAGE) from error
    try:
        remote_url = publish_module.github_remote_url(origin)
    except ValueError as error:
        raise LaunchError(str(error)) from error
    try:
        base_branch = git(str(repo), BASE_BRANCH_ARGS).strip()
    except board.BoardError as error:
        raise LaunchError(DETACHED_HEAD_MESSAGE) from error
    base_args = BASE_SHA_ARGS if continued_branch is None else [
        argument.format(branch=continued_branch) for argument in TIP_ARGS_TEMPLATE
    ]
    return PublishPlan(git(str(repo), base_args).strip(), base_branch, remote_url)


def check_image(ctx: experiments.Context) -> Optional[str]:
    """Check that the sandbox image exists (no token reaches this process).

    Args:
        ctx: Context whose settings name the image.

    Returns:
        The reason to stop (with the build command), or ``None`` if the image exists.
    """
    config = ctx.config
    code = ctx.run_plain([*IMAGE_INSPECT_ARGS, config.image], IMAGE_TIMEOUT_S).returncode
    if not code:
        return None
    if code == experiments.COMMAND_NOT_FOUND_CODE:
        return DOCKER_MISSING_MESSAGE
    return IMAGE_MISSING_MESSAGE.format(
        image=config.image, factory=experiments.FACTORY_ROOT, command=" ".join(docker_command.build_args(config))
    )


def bring_branch_home(
    ctx: experiments.Context, git: GitRunner, repo: Path, run_folder: Path, branch: str
) -> BranchHome:
    """Bring the work branch from the clone to the host repo through a verified bundle.

    Args:
        ctx: Shared context (its container is still running).
        git: Git runner of the host.
        repo: Project folder on the host.
        run_folder: Folder of the run; the bundle is copied there.
        branch: Work branch of the request.

    Returns:
        What happened; ``problem`` says why the branch could not come back.
    """
    ref = BRANCH_REF_TEMPLATE.format(branch=branch)
    clone = ["git", "-C", docker_command.WORKSPACE_REPO]
    check = ctx.run_in_container(
        [*clone, "rev-parse", "--verify", "--quiet", ref],
        factory_experiments.STEP_TIMEOUT_S,
        user=docker_command.FACTORY_USER,
    )
    if check.returncode == BRANCH_ABSENT_CODE:
        return BranchHome(exists=False)
    if check.returncode:
        return BranchHome(True, problem=BRANCH_CHECK_FAILED.format(code=check.returncode))
    failed = factory_experiments.run_steps(
        ctx,
        [
            (BUNDLE_DIR_STEP, ["mkdir", "-p", BUNDLE_DIR], None),
            (BUNDLE_STEP, [*clone, "bundle", "create", BUNDLE_CONTAINER_PATH, ref], None),
        ],
    )
    if failed:
        return BranchHome(True, problem=STEP_REPORT.format(step=failed[0], code=failed[1].returncode))
    bundle = run_folder / BUNDLE_FILE_NAME
    copied = ctx.run_plain(
        ["docker", "cp", f"{ctx.config.container_name}:{BUNDLE_CONTAINER_PATH}", str(bundle)],
        experiments.RESCUE_TIMEOUT_S,
    )
    if copied.returncode:
        return BranchHome(True, problem=BUNDLE_COPY_FAILED.format(code=copied.returncode))
    try:
        import_bundle(str(repo), bundle, branch, git)
    except LaunchError as error:
        return BranchHome(True, bundle=bundle, problem=str(error), rejected=isinstance(error, BundleRejectedError))
    return BranchHome(True, True, bundle)


def recover_branch(record: RunRecord, git: GitRunner) -> BranchHome:
    """Bring the branch home unless it is already there; an unexpected error is a problem, not a crash.

    In a correction run the branch always exists in the host, so it counts as home only once its tip is no
    longer the one of the launch; otherwise the bundle is brought (a fetch without ``+``: only a fast-forward).

    Args:
        record: The run.
        git: Git runner of the host.

    Returns:
        What happened to the branch; its ``problem`` is masked.
    """
    if record.start_tip is None:
        if branch_exists(record.repo, record.branch, git):
            return BranchHome(exists=True, fetched=True)
    else:
        tip = ref_tip(record.repo, BRANCH_REF_TEMPLATE.format(branch=record.branch), git)
        if tip is not None and tip != record.start_tip:
            return BranchHome(exists=True, fetched=True)
    try:
        home = bring_branch_home(record.ctx, git, record.repo, record.run_folder, record.branch)
    except Exception as error:  # noqa: BLE001 - the rescue must still run
        return BranchHome(True, problem=describe_error(record.ctx, error))
    if home.problem:
        return replace(home, problem=record.ctx.mask(home.problem))
    return home


def rescue_traces(record: RunRecord, home: BranchHome, close: bool = True) -> rescue.RescueResult:
    """Rescue ``traces.db`` (or, if it is already saved, only close the container).

    The container is closed only when the branch is home and ``close`` is true. A copy that already
    exists is never overwritten or copied again.

    Args:
        record: The run.
        home: What happened to the branch.
        close: Whether to stop and remove the container after the rescue (``False`` leaves it alive).

    Returns:
        The result of the rescue or of the closing.
    """
    ctx = record.ctx
    run_command = container_command_runner(ctx)
    saved = record.run_folder / traces_store.DB_FILE_NAME
    close = close and home.problem is None
    if not saved.exists():
        return rescue.rescue_container(ctx.config, record.run_id, run_command, close=close)
    if close:
        return rescue.close_container(ctx.config, run_command, saved)
    return rescue.RescueResult(0, rescue.RESCUED_KEPT_MESSAGE.format(path=saved), saved)


def container_command_runner(ctx: experiments.Context) -> Callable[[List[str]], int]:
    """Return the runner that ``rescue`` uses: one host command, its exit code.

    Args:
        ctx: Shared context.

    Returns:
        The runner, with the rescue timeout.
    """

    def run_command(args: List[str]) -> int:
        return ctx.run_plain(args, experiments.RESCUE_TIMEOUT_S).returncode

    return run_command


def publish_mode(outcome: "RunOutcome", home: BranchHome) -> str:
    """Decide what to publish from how the run ended (D167).

    Args:
        outcome: What the coordinator run left.
        home: What happened to the branch.

    Returns:
        ``pull_request`` for an accepted run (``0`` or ``4``), ``push`` for a not accepted one (``1``) and
        ``none`` for anything else: a cut or unfinished run, a code that is not one of ``run.py``, a branch that
        did not come back or that was already on the host (it did not come in a bundle).
    """
    if outcome.stopped_by or not home.fetched or home.bundle is None:
        return MODE_NONE
    if outcome.run_code in ACCEPTED_RUN_CODES:
        return MODE_PULL_REQUEST
    if outcome.run_code == NOT_ACCEPTED_RUN_CODE:
        return MODE_PUSH
    return MODE_NONE


def is_pull_request_url(url: Any) -> bool:
    """Tell whether ``url`` is ``None`` or the address of a pull request (the shape ``closing`` reads)."""
    return url is None or (isinstance(url, str) and closing.PR_URL_PATTERN.fullmatch(url) is not None)


def clean_problems(ctx: experiments.Context, problems: Sequence[str]) -> Tuple[str, ...]:
    """Keep at most ``MAX_PUBLISH_PROBLEMS`` problems, each masked, on one line and trimmed.

    Args:
        ctx: Context that masks secrets.
        problems: Texts that came from a file or a process of the container (not trusted).

    Returns:
        The cleaned problems.
    """
    return tuple(run_log.one_line(ctx.mask(problem), REPORT_LIMIT) for problem in problems[:MAX_PUBLISH_PROBLEMS])


def read_publication(ctx: experiments.Context, output: experiments.CommandOutput, mode: str) -> Publication:
    """Read the JSON line that ``publish.py`` printed, as untrusted input (read once, capped and typed).

    Args:
        ctx: Context that masks secrets.
        output: What the ``docker exec`` of ``publish.py`` returned.
        mode: What was asked for.

    Returns:
        The publication; an output that is too long, not JSON or of the wrong shape is a problem.
    """
    unreadable = Publication(True, mode, False, None, (PUBLISH_UNREADABLE_MESSAGE.format(code=output.returncode),))
    lines = output.stdout.strip().splitlines()
    if len(output.stdout) > PUBLISH_OUTPUT_LIMIT or not lines:
        return unreadable
    try:
        data = json.loads(lines[-1], parse_constant=schema_check.reject_constant)
    except (ValueError, RecursionError):
        return unreadable
    if not isinstance(data, dict):
        return unreadable
    pushed, url, problems = data.get("pushed"), data.get("pr_url"), data.get("problems")
    if not isinstance(pushed, bool) or not is_pull_request_url(url) or not isinstance(problems, list):
        return unreadable
    if not all(isinstance(problem, str) for problem in problems):
        return unreadable
    return Publication(True, mode, pushed, url, clean_problems(ctx, problems))


def publish_branch(record: RunRecord, mode: str, data: Dict[str, Any], git: GitRunner) -> Publication:
    """Run ``publish.py`` inside the container as ``root`` with ``GH_TOKEN`` (the only call that carries it).

    The request, the base and the URL come from the host; ``expected-head`` is the tip of the branch that the
    host just fetched from the verified bundle. A ``Ctrl-C``, a host timeout or any error is a problem, never an
    exception: the rescue must still run.

    Args:
        record: The run (its ``publish`` plan is set when ``--publish`` was given).
        mode: ``publish_mode`` of this run.
        data: The request document, validated by the host; it goes to ``publish.py`` by stdin.
        git: Git runner of the host.

    Returns:
        What the step did; nothing is launched when ``--publish`` was not given or the mode is ``none``.
    """
    plan = record.publish
    if plan is None:
        return Publication()
    if mode == MODE_NONE:
        return Publication(requested=True, mode=mode)
    ctx = record.ctx

    def failed(problem: str) -> Publication:
        return Publication(True, mode, False, None, (problem,))

    try:
        tip = git(str(record.repo), [part.format(branch=record.branch) for part in TIP_ARGS_TEMPLATE]).strip()
        command = [
            rescue.CONTAINER_PYTHON,
            "-I",
            PUBLISH_SCRIPT,
            f"--bundle={BUNDLE_CONTAINER_PATH}",
            f"--remote-url={plan.remote_url}",
            f"--base-sha={plan.base_sha}",
            f"--base-branch={plan.base_branch}",
            f"--expected-head={tip}",
            *([PULL_REQUEST_FLAG] if mode == MODE_PULL_REQUEST else []),
        ]
        output = ctx.run_github(
            command, PUBLISH_HOST_TIMEOUT_S, user=PUBLISH_USER, stdin=json.dumps(data, ensure_ascii=False)
        )
    except KeyboardInterrupt:
        return failed(PUBLISH_INTERRUPTED_MESSAGE)
    except Exception as error:  # noqa: BLE001 - a failed publication must not stop the rescue
        return failed(describe_error(ctx, error))
    if output.returncode == experiments.COMMAND_TIMEOUT_CODE:
        return failed(PUBLISH_TIMEOUT_MESSAGE)
    return read_publication(ctx, output, mode)


def wait_for_close(record: RunRecord) -> bool:
    """Poll until the ``pids.json`` of the job is gone (the coordinator closed), up to the cap.

    Args:
        record: The run.

    Returns:
        ``True`` if the file disappeared; ``False`` at the cap or if the probe cannot tell.
    """
    ctx = record.ctx
    pids = PIDS_FILE_TEMPLATE.format(job_id=record.job_id)
    started = ctx.clock()
    while ctx.clock() - started < STOP_WAIT_CAP_S:
        probe = ctx.run_in_container(
            ["test", "-e", pids], factory_experiments.STEP_TIMEOUT_S, user=docker_command.FACTORY_USER
        )
        if probe.returncode == PIDS_GONE_CODE:
            return True
        if probe.returncode != PIDS_PRESENT_CODE:
            return False
        ctx.sleep(STOP_POLL_S)
    return False


def cut_coordinator(record: RunRecord) -> StopInfo:
    """Run ``stop.py`` inside the container (no token) and wait for the coordinator to close its job.

    A ``Ctrl-C`` here skips the wait.

    Args:
        record: The run.

    Returns:
        What happened; the rescue goes on whatever the answer.
    """
    info = StopInfo(requested=True)
    command = [
        rescue.CONTAINER_PYTHON,
        "-I",
        STOP_SCRIPT,
        "--repo",
        docker_command.WORKSPACE_REPO,
        "--id",
        record.job_id,
    ]
    try:
        info.stop_code = record.ctx.run_in_container(
            command, STOP_TIMEOUT_S, user=docker_command.FACTORY_USER
        ).returncode
        if info.stop_code:
            info.closed = info.stop_code == STOP_NOT_RUNNING_CODE
        else:
            info.closed = wait_for_close(record)
    except KeyboardInterrupt:
        info.closed = False
    return info


def run_end_command(job_id: str, run_id: str, pr_url: Optional[str]) -> List[str]:
    """Build the command that leaves the end notice of the run in ``traces.db`` (``board.py run-end``).

    Args:
        job_id: Job of the run.
        run_id: Identifier of the run (what ``/fabrica:tablero`` takes).
        pr_url: URL of the pull request, or ``None``.

    Returns:
        The command to run inside the container; options are glued to their value.
    """
    return [
        rescue.CONTAINER_PYTHON,
        "-I",
        BOARD_SCRIPT,
        f"--root={docker_command.WORKSPACE_REPO}",
        RUN_END_COMMAND,
        f"--id={job_id}",
        f"--run-id={run_id}",
        *([f"--pr-url={pr_url}"] if pr_url else []),
    ]


def record_run_end(record: RunRecord, publication: Publication) -> Optional[str]:
    """Leave the end notice for the live viewer; a failure is a masked problem, never an exception.

    Args:
        record: The run.
        publication: What the publication step did (its ``pr_url`` goes into the notice).

    Returns:
        ``None`` if the notice was left, otherwise why it was not.
    """
    ctx = record.ctx
    try:
        output = ctx.run_in_container(
            run_end_command(record.job_id, record.run_id, publication.pr_url),
            factory_experiments.STEP_TIMEOUT_S,
            user=docker_command.FACTORY_USER,
        )
    except Exception as error:  # noqa: BLE001 - the rescue and the closing must go on
        return describe_error(ctx, error)
    if output.returncode:
        return ctx.mask(RUN_END_PROBLEM_MESSAGE.format(code=output.returncode))
    return None


def wait_viewer_grace(record: RunRecord) -> None:
    """Give the page of the live viewer time to poll and show the end notice; a ``Ctrl-C`` skips the rest.

    Args:
        record: The run (its context provides the clock and the sleep).
    """
    ctx = record.ctx
    started = ctx.clock()
    try:
        while ctx.clock() - started < VIEWER_GRACE_S:
            ctx.sleep(STOP_POLL_S)
    except KeyboardInterrupt:
        return


def finish_with_viewer_grace(
    record: RunRecord, stop: StopInfo, home: BranchHome, publication: Publication
) -> Finish:
    """Leave the end notice, rescue without closing, wait the grace and only then close the container.

    Args:
        record: The run.
        stop: The ordered stop.
        home: What happened to the branch (it came home without problems).
        publication: What the publication step did.

    Returns:
        What happened in each part.
    """
    problem = record_run_end(record, publication)
    rescued = rescue_traces(record, home, close=False)
    if rescued.returncode == 0 and rescued.path is not None:
        wait_viewer_grace(record)
        rescued = rescue.close_container(record.ctx.config, container_command_runner(record.ctx), rescued.path)
    return Finish(stop, home, rescued, publication, problem)


def finish_run(
    record: RunRecord,
    git: GitRunner,
    stop_needed: bool,
    publish: Optional[Callable[[BranchHome], Publication]] = None,
    viewer_grace: bool = False,
) -> Finish:
    """Close a run: ordered stop, branch home, publication (if asked) and rescue. Shared with ``rescatar``.

    Args:
        record: The run.
        git: Git runner of the host.
        stop_needed: Whether the coordinator may still be running.
        publish: Publishes the branch once it is home; ``None`` (always in ``rescatar``) publishes nothing.
        viewer_grace: Whether the live viewer is up and the run ended by itself: the end notice is left
            and the container stays alive for ``VIEWER_GRACE_S`` after the rescue (``rescatar`` never asks).

    Returns:
        What happened in each part.
    """
    stop = cut_coordinator(record) if stop_needed else StopInfo()
    home = recover_branch(record, git)
    publication = Publication() if publish is None else publish(home)
    if viewer_grace and home.problem is None:
        return finish_with_viewer_grace(record, stop, home, publication)
    return Finish(stop, home, rescue_traces(record, home), publication)


def finish_or_cut(
    record: RunRecord,
    git: GitRunner,
    stop_needed: bool,
    publish: Optional[Callable[[BranchHome], Publication]] = None,
    viewer_grace: bool = False,
) -> Optional[Finish]:
    """Run ``finish_run``; a ``Ctrl-C`` that cuts the closing short leaves the container alive.

    Args:
        record: The run.
        git: Git runner of the host.
        stop_needed: Whether the coordinator may still be running.
        publish: Publishes the branch once it is home, or ``None``.
        viewer_grace: See ``finish_run``.

    Returns:
        What the closing did, or ``None`` if it was cut short (the notice names ``rescatar``).
    """
    try:
        return finish_run(record, git, stop_needed, publish, viewer_grace)
    except KeyboardInterrupt:
        print(CUT_SHORT_LINE.format(container=record.container, run_id=record.run_id))
        return None


@dataclass
class RunOutcome:
    """What the coordinator run left, before the branch and the rescue.

    Attributes:
        run_code: Exit code of ``run.py``, or ``None`` if it did not finish with one.
        report: What ``run.py`` printed (or the failed step), in one line.
        stopped_by: ``timeout`` or ``interrupt`` if the host cut the run short.
    """

    run_code: Optional[int] = None
    report: str = ""
    stopped_by: Optional[str] = None


def execute_run(
    ctx: experiments.Context,
    data: Dict[str, Any],
    total_timeout_s: float,
    steps: Optional[Sequence[launch_steps.LaunchStep]] = None,
) -> RunOutcome:
    """Run the coordinator; a host timeout or ``Ctrl-C`` becomes an outcome instead of an exception.

    Args:
        ctx: Shared context.
        data: Request document sent to ``run.py``.
        total_timeout_s: ``limits.total_timeout_s`` of the request.
        steps: Preparation steps the launcher measured, delivered to ``run.py`` for the traces.

    Returns:
        The outcome of the run.
    """
    outcome = RunOutcome()
    try:
        coordinator = factory_experiments.run_coordinator(ctx, data, total_timeout_s, steps)
    except subprocess.TimeoutExpired:
        outcome.stopped_by = STOPPED_BY_TIMEOUT
    except KeyboardInterrupt:
        outcome.stopped_by = STOPPED_BY_INTERRUPT
    except Exception as error:  # noqa: BLE001 - any failure of the run must still reach the branch and the rescue
        outcome.report = describe_error(ctx, error)
    else:
        if coordinator.output is None:
            returncode = coordinator.failed_output.returncode if coordinator.failed_output else 0
            outcome.report = STEP_REPORT.format(step=coordinator.failed_label, code=returncode)
        else:
            outcome.run_code = coordinator.output.returncode
            outcome.report = factory_experiments.report_line(coordinator.output)
    return outcome


def exit_code_for(
    outcome: RunOutcome, home: BranchHome, rescued: rescue.RescueResult, publication: Publication = Publication()
) -> int:
    """Combine what happened into the exit code of the launcher.

    Args:
        outcome: What the coordinator run left.
        home: What happened to the branch.
        rescued: Result of the rescue.
        publication: What the publication step did.

    Returns:
        ``5`` if the branch or the rescue failed, ``3`` if the host cut the run, else the code of
        ``run.py`` (``5`` if it is not one of its codes); an accepted run (``0``) whose publication failed
        gives ``4`` (D168), and a not accepted one keeps ``1``.
    """
    if home.problem or rescued.returncode:
        return EXIT_INFRA
    if outcome.stopped_by:
        return EXIT_STOPPED
    if outcome.run_code is None or not run_flow.EXIT_OK <= outcome.run_code <= MAX_RUN_EXIT_CODE:
        return EXIT_INFRA
    if publication.failed and outcome.run_code == run_flow.EXIT_OK:
        return EXIT_PUBLISH_PROBLEM
    return outcome.run_code


def save_result(record: RunRecord, payload: Dict[str, Any]) -> None:
    """Write ``resultado.json`` atomically; a failure is a warning, never a crash.

    Args:
        record: The run.
        payload: Document to store (no token: values come masked).
    """
    content = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        board.write_file_atomically(str(record.repo), str(record.result_path), content, RESULT_TEMP_PREFIX)
    except board.BoardError as error:
        print(ERROR_MESSAGE.format(detail=RESULT_WRITE_FAILED_MESSAGE.format(path=record.result_path, detail=error)), file=sys.stderr)


def result_payload(record: RunRecord, code: int, finish: Finish, rescued_by: Optional[str]) -> Dict[str, Any]:
    """Build the final ``resultado.json``.

    Args:
        record: The run.
        code: Exit code of the launcher.
        finish: What the closing did.
        rescued_by: ``rescatar`` when that command closed the run, else ``None``.

    Returns:
        The document; secrets are masked.
    """
    ctx = record.ctx
    home, rescued = finish.home, finish.rescued
    return {
        **record.base,
        "status": STATUS_FINISHED,
        "exit_code": code,
        "branch_fetched": home.fetched,
        "bundle": str(home.bundle) if home.bundle else None,
        "branch_problem": home.problem,
        "traces": str(rescued.path) if rescued.path else None,
        "rescue": {
            "status": experiments.RESCUE_FAILED_STATUS if rescued.returncode else experiments.RESCUE_OK_STATUS,
            "detail": ctx.mask(rescued.message),
        },
        "container_kept": not finish.container_closed,
        "publish": finish.publication.payload(),
        "stop": asdict(finish.stop),
        "rescued_by": rescued_by,
    }


def notice_lines(
    headline: str,
    record: RunRecord,
    finish: Finish,
) -> List[str]:
    """Build the notice for the person, one line per fact.

    Args:
        headline: First line (the result of the run or of the rescue).
        record: The run.
        finish: What the closing did.

    Returns:
        The lines to print.
    """
    branch, container = record.branch, record.container
    home, rescued, stop = finish.home, finish.rescued, finish.stop
    lines = [headline]
    if home.fetched:
        lines.append(BRANCH_HOME_LINE.format(branch=branch))
    elif home.rejected:
        lines.append(BRANCH_REJECTED_LINE.format(branch=branch, bundle=home.bundle, container=container))
    elif home.exists:
        lines.append(BRANCH_STUCK_LINE.format(branch=branch, container=container, run_id=record.run_id))
    else:
        lines.append(BRANCH_MISSING_LINE.format(branch=branch))
    if stop.requested:
        lines.append(
            STOP_CLOSED_LINE if stop.closed else STOP_NOT_CLOSED_LINE.format(seconds=int(STOP_WAIT_CAP_S))
        )
    if rescued.path:
        lines.append(TRACES_LINE.format(path=rescued.path))
    else:
        lines.append(NO_TRACES_LINE.format(detail=rescued.message))
    if home.problem:
        lines.append(ERROR_MESSAGE.format(detail=home.problem))
    lines += publication_lines(finish.publication, branch)
    if finish.run_end_problem:
        lines.append(ERROR_MESSAGE.format(detail=finish.run_end_problem))
    if not finish.container_closed:
        lines.append(CONTAINER_KEPT_LINE.format(container=container))
    lines.append(RESULT_FILE_LINE.format(path=record.result_path))
    return lines


def publication_lines(publication: Publication, branch: str) -> List[str]:
    """Build the publication part of the notice.

    Args:
        publication: What the publication step did.
        branch: Work branch of the request.

    Returns:
        The lines to print (none without ``--publish``).
    """
    if not publication.requested:
        return []
    lines = [PUBLISHED_LINE.format(answer=ANSWER_YES if publication.pushed else ANSWER_NO)]
    if publication.pr_url:
        lines.append(PR_LINE.format(url=publication.pr_url))
    if publication.mode == MODE_NONE:
        lines.append(NOT_PUBLISHED_LINE)
    lines += [ERROR_MESSAGE.format(detail=problem) for problem in publication.problems]
    if publication.failed and not publication.pushed:
        lines.append(PUSH_HINT_LINE.format(branch=branch))
    return lines


def viewer_lines(state: str, url: Optional[str], run_id: str, container_closed: bool) -> List[str]:
    """Build the viewer part of the notice.

    Args:
        state: ``up``, ``failed`` or ``off``.
        url: Address of the live viewer.
        run_id: Identifier of the run.
        container_closed: Whether the container is gone (so the viewer is too).

    Returns:
        The lines to print (none without a viewer).
    """
    if state == VIEWER_FAILED:
        return [VIEWER_FAILED_LINE]
    if state != VIEWER_UP:
        return []
    if container_closed:
        return [VIEWER_STOPPED_LINE, BOARD_HINT_LINE.format(run_id=run_id)]
    return [VIEWER_LINE.format(url=url)]


def start_viewer(ctx: experiments.Context, port: int) -> bool:
    """Start the viewer inside the container (no token) and wait for it to answer.

    Args:
        ctx: Shared context of the prepared container.
        port: Port of the viewer, already published on loopback by ``docker run``.

    Returns:
        ``True`` if it answered; ``False`` otherwise (the run goes on without it).
    """
    started = ctx.run_in_container(
        infra_experiments.viewer_command(port),
        infra_experiments.START_TIMEOUT_S,
        user=docker_command.FACTORY_USER,
        detach=True,
    )
    if started.returncode:
        return False
    return bool(infra_experiments.wait_for_viewer(ctx, infra_experiments.VIEWER_URL.format(port=port)).status)


def add_repo_option(parser: argparse.ArgumentParser) -> None:
    """Add the options shared by the launch and the rescue commands."""
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="project repo (default: current folder)")
    parser.add_argument(
        "--output-dir", type=Path, default=None, help="folder of the runs (default: <repo>/.harness/corridas)"
    )


def parse_arguments(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    """Parse the command line of a launch.

    Args:
        argv: Arguments without the program name, or ``None`` for ``sys.argv``.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(description="Launch one request of the factory inside the sandbox.")
    add_repo_option(parser)
    parser.add_argument("--request", type=Path, required=True, help="request JSON file")
    parser.add_argument("--image", default=sandbox_config.DEFAULT_IMAGE, help="sandbox image name")
    parser.add_argument("--no-viewer", action="store_true", help="do not start the live viewer")
    parser.add_argument("--viewer-port", type=int, default=None, help="host port of the live viewer (default: a free one)")
    parser.add_argument(
        "--publish", action="store_true", help="push the branch and open the pull request (needs GH_TOKEN exported)"
    )
    parser.add_argument("--run-id", default=None, help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="validate the request and the repo without Docker and exit"
    )
    mode.add_argument(
        "--detach", action="store_true", help="run in the background (log in the run folder; see the estado command)"
    )
    return parser.parse_args(argv)


def parse_run_arguments(command: str, description: str, argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line of a command that works on one run (``rescatar`` and ``estado``).

    Args:
        command: The command word (the program is shown as ``launch.py <command>``).
        description: What the command does, for ``--help``.
        argv: Arguments after the command word.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(prog="launch.py " + command, description=description)
    parser.add_argument("run_id", help="identifier of the run (its folder under .harness/corridas)")
    add_repo_option(parser)
    return parser.parse_args(argv)


def parse_rescue_arguments(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line of ``rescatar`` (arguments after the ``rescatar`` word)."""
    return parse_run_arguments(RESCUE_COMMAND, RESCUE_DESCRIPTION, argv)


def parse_status_arguments(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line of ``estado`` (arguments after the ``estado`` word)."""
    return parse_run_arguments(STATUS_COMMAND, STATUS_DESCRIPTION, argv)


def parse_probe_arguments(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line of ``probar`` (arguments after the ``probar`` word).

    Args:
        argv: Arguments after the command word.

    Returns:
        The parsed options. ``target`` is required unless ``--terminar`` is given; ``--terminar`` takes
        neither a target nor ``--aislado`` (a usage error otherwise, exit code ``2``).
    """
    parser = argparse.ArgumentParser(prog="launch.py " + PROBE_COMMAND, description=PROBE_DESCRIPTION)
    parser.add_argument(
        "target",
        nargs="?",
        help="pull request number, branch of the host repo or run id (its folder under .harness/corridas)",
    )
    parser.add_argument(
        "--contract",
        type=Path,
        default=None,
        help="contract file inside <repo>/.harness/probar/ used instead of .fabrica/probar.json of the branch",
    )
    parser.add_argument(
        "--aislado", action="store_true", help="run the application in an isolated Docker container"
    )
    parser.add_argument(
        "--terminar", action="store_true", help="stop the local probe in progress and return to the previous branch"
    )
    parser.add_argument("--mal", default=None, metavar="OBSERVATION", help=PROBE_MAL_DESCRIPTION)
    add_repo_option(parser)
    options = parser.parse_args(argv)
    if options.mal is not None and (options.target is not None or options.aislado or options.terminar):
        parser.error(PROBE_MAL_ERROR)
    if options.terminar and (options.target is not None or options.aislado):
        parser.error(PROBE_TERMINATE_TARGET_ERROR)
    if not options.terminar and options.mal is None and options.target is None:
        parser.error(PROBE_TARGET_REQUIRED_ERROR)
    return options


def parse_correct_arguments(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line of ``corregir`` (arguments after the ``corregir`` word)."""
    parser = argparse.ArgumentParser(prog="launch.py " + CORRECT_COMMAND, description=CORRECT_DESCRIPTION)
    parser.add_argument("target", help="pull request number, branch of the host repo or run id")
    parser.add_argument("observation", help="what is wrong and must be corrected")
    add_repo_option(parser)
    return parser.parse_args(argv)


def parse_stop_probe_arguments(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line of ``detener`` (arguments after the ``detener`` word)."""
    parser = argparse.ArgumentParser(prog="launch.py " + STOP_PROBE_COMMAND, description=STOP_PROBE_DESCRIPTION)
    parser.add_argument("container", help="name of the probe container printed by probar (fabrica-probar-...)")
    add_repo_option(parser)
    return parser.parse_args(argv)


def conclude(record: RunRecord, finish: Finish, code: int, headline: str, rescued_by: Optional[str]) -> List[str]:
    """Write the final ``resultado.json`` and clean the plugin snapshot of a closed container.

    Args:
        record: The run.
        finish: What the closing did.
        code: Exit code of the launcher.
        headline: First line of the notice.
        rescued_by: Who closed the run.

    Returns:
        The lines of the notice.
    """
    save_result(record, result_payload(record, code, finish, rescued_by))
    if finish.container_closed:
        experiments.discard_snapshot(record.run_folder / experiments.SNAPSHOT_DIR_NAME)
    return notice_lines(headline, record, finish)


def publisher_for(
    record: RunRecord, outcome: RunOutcome, data: Dict[str, Any], git: GitRunner
) -> Optional[Callable[[BranchHome], Publication]]:
    """Return the publication step of this run, or ``None`` without ``--publish``.

    Args:
        record: The run.
        outcome: What the coordinator run left (read when the branch is home).
        data: The request document.
        git: Git runner of the host.

    Returns:
        A function that takes what happened to the branch and publishes it.
    """
    if record.publish is None:
        return None
    return lambda home: publish_branch(record, publish_mode(outcome, home), data, git)


class RequestRejectedError(LaunchError):
    """The request has errors; ``reasons`` has every one of them (one line each)."""

    def __init__(self, reasons: Sequence[str]) -> None:
        super().__init__("\n".join(reasons))
        self.reasons = tuple(reasons)


@dataclass(frozen=True)
class LaunchInputs:
    """What every launch needs, validated before Docker.

    Attributes:
        data: The request document.
        parsed: The request, parsed.
        repo: Project folder on the host (resolved).
        plan: What ``--publish`` needs, or ``None`` without it.
        config: Validated sandbox settings (the plugin snapshot is still the repo, a placeholder).
        run_id: Identifier of the run.
        output_dir: Folder of the runs.
        viewer_port: Host port of the live viewer, or ``None`` without a viewer.
    """

    data: Dict[str, Any]
    parsed: request_module.Request
    repo: Path
    plan: Optional[PublishPlan]
    config: sandbox_config.SandboxConfig
    run_id: str
    output_dir: Path
    viewer_port: Optional[int]


def print_launch_error(error: LaunchError) -> None:
    """Print every reason of a launch error to ``stderr``, one ``error:`` line each."""
    reasons = error.reasons if isinstance(error, RequestRejectedError) else (str(error),)
    for reason in reasons:
        print(ERROR_MESSAGE.format(detail=reason), file=sys.stderr)


def check_safe_run_id(run_id: str) -> None:
    """Require a run id that is safe to use as a folder name (the one rule of ``rescue.check_run_id``).

    Args:
        run_id: Identifier of a run.

    Raises:
        LaunchError: If it is not safe.
    """
    try:
        rescue.check_run_id(run_id)
    except ValueError as error:
        raise LaunchError(RESCUE_RUN_ID_MESSAGE.format(detail=error)) from error


@dataclass(frozen=True)
class RunLocation:
    """Where the run named on the command line lives.

    Attributes:
        run_id: Identifier of the run (a safe folder name).
        repo: Project folder on the host (resolved).
        output_dir: Folder of the runs.
        run_folder: ``<output dir>/<run id>``.
        config: Validated sandbox settings of the run's container.
    """

    run_id: str
    repo: Path
    output_dir: Path
    run_folder: Path
    config: sandbox_config.SandboxConfig


def run_location(options: argparse.Namespace) -> RunLocation:
    """Resolve the run that ``rescatar`` or ``estado`` was asked about.

    Args:
        options: Parsed options with ``run_id``, ``repo`` and ``output_dir``.

    Returns:
        Where the run lives and its validated settings.

    Raises:
        LaunchError: If the run id is not safe or the settings are invalid.
    """
    run_id = options.run_id
    check_safe_run_id(run_id)
    repo = options.repo.resolve()
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    try:
        config = sandbox_config.SandboxConfig(
            repo_path=repo,
            plugin_snapshot=repo,
            container_name=CONTAINER_NAME_TEMPLATE.format(run_id=run_id),
            rescue_dir=output_dir,
        )
    except ValueError as error:
        raise LaunchError(INVALID_CONFIG_MESSAGE.format(detail=error)) from error
    return RunLocation(run_id, repo, output_dir, output_dir / run_id, config)


def checked_run_id(run_id: str, job_id: str, output_dir: Path) -> str:
    """Accept the run id that a detached launch received only if it is safe, of this job and unused.

    Args:
        run_id: The value of ``--run-id``.
        job_id: ``id`` of the request.
        output_dir: Folder of the runs.

    Returns:
        ``run_id`` itself.

    Raises:
        LaunchError: If it is not a safe folder name, does not start with ``<job id>-`` or its
            folder already has a ``resultado.json``.
    """
    check_safe_run_id(run_id)
    if not run_id_matches(run_id, job_id):
        raise LaunchError(RUN_ID_MISMATCH_MESSAGE.format(run_id=run_id, job_id=job_id))
    result_path = output_dir / run_id / RESULT_FILE_NAME
    if os.path.lexists(result_path):
        raise LaunchError(RUN_ID_TAKEN_MESSAGE.format(path=result_path))
    return run_id


def validate_launch(options: argparse.Namespace, services: Services, check_docker: bool = True) -> LaunchInputs:
    """Validate everything a launch needs before touching Docker (the only place that does).

    In order: the Claude token, the request file, the request, the host repo (free branch, base
    not behind its upstream), what ``--publish`` needs, the run id (the given ``--run-id`` or a new
    one) and the sandbox settings, and that the image exists (unless ``check_docker`` is false).

    Args:
        options: Parsed options of a launch.
        services: Borders of the launcher.
        check_docker: Whether to ask Docker if the image exists (``--check`` does not).

    Returns:
        The validated inputs.

    Raises:
        LaunchError: With the reason (``RequestRejectedError`` carries every reason of the request).
    """
    if not services.environ.get(experiments.CLAUDE_TOKEN_NAME):
        raise LaunchError(missing_token_message(experiments.CLAUDE_TOKEN_NAME))
    try:
        data = schema_check.read_json(str(options.request))
    except ValueError as error:
        raise LaunchError(str(error)) from error
    try:
        parsed = request_module.parse_request(data)
    except request_module.RequestError as error:
        raise RequestRejectedError(
            [INVALID_REQUEST_MESSAGE.format(path=options.request, reason=reason) for reason in error.errors]
        ) from error
    repo = options.repo.resolve()
    git = services.git
    if parsed.is_correction:
        problem = check_continue_branch(repo, parsed.branch, git, parsed.id)
    else:
        problem = check_host_repo(repo, parsed.branch, git)
    problem = problem or check_base_freshness(repo, git)
    if problem:
        raise LaunchError(problem)
    plan = build_publish_plan(repo, services.environ, git, parsed.continue_branch) if options.publish else None
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    if options.run_id is None:
        run_id = run_id_for(parsed.id, services.now())
    else:
        run_id = checked_run_id(options.run_id, parsed.id, output_dir)
    viewer_port = None if options.no_viewer else options.viewer_port or services.pick_port()
    try:
        config = sandbox_config.SandboxConfig(
            repo_path=repo,
            plugin_snapshot=repo,
            image=options.image,
            container_name=CONTAINER_NAME_TEMPLATE.format(run_id=run_id),
            rescue_dir=output_dir,
            viewer_port=viewer_port,
        )
    except ValueError as error:
        raise LaunchError(INVALID_CONFIG_MESSAGE.format(detail=error)) from error
    problem = check_image(services.context(config)) if check_docker else None
    if problem:
        raise LaunchError(problem)
    return LaunchInputs(data, parsed, repo, plan, config, run_id, output_dir, viewer_port)


def launch_run(options: argparse.Namespace, services: Services) -> int:
    """Validate, launch the container, run the coordinator, bring the branch and rescue the traces.

    Args:
        options: Parsed options of a launch.
        services: Borders of the launcher.

    Returns:
        The exit code described in the module docstring.
    """
    try:
        inputs = validate_launch(options, services)
    except LaunchError as error:
        print_launch_error(error)
        return EXIT_USAGE
    data, parsed, repo, plan = inputs.data, inputs.parsed, inputs.repo, inputs.plan
    run_id, output_dir, viewer_port = inputs.run_id, inputs.output_dir, inputs.viewer_port
    container = inputs.config.container_name
    git = services.git
    run_folder = output_dir / run_id
    snapshot = run_folder / experiments.SNAPSHOT_DIR_NAME
    snapshot.mkdir(parents=True, exist_ok=True)
    board.ensure_git_exclude(str(repo))
    ctx = services.context(replace(inputs.config, plugin_snapshot=snapshot))

    source = plugin_snapshot.snapshot_source(experiments.FACTORY_ROOT, git)
    plugin_sha: Optional[str] = None
    if source == plugin_snapshot.SOURCE_GIT:
        try:
            plugin_sha = git(str(experiments.FACTORY_ROOT), ["rev-parse", "HEAD"]).strip()
        except board.BoardError:
            plugin_sha = None
    viewer_url = None if viewer_port is None else viewer_url_for(viewer_port)
    base = {
        "run_id": run_id,
        "job_id": parsed.id,
        "branch": parsed.branch,
        "container": container,
        "image": options.image,
        "plugin_sha": plugin_sha,
        "plugin_source": source,
        "plugin_version": plugin_snapshot.read_plugin_version(experiments.FACTORY_ROOT),
        "viewer_url": viewer_url,
        LAUNCHER_KEY: {"pid": os.getpid(), "start": services.read_start_token(os.getpid())},
    }
    start_tip = ref_tip(repo, BRANCH_REF_TEMPLATE.format(branch=parsed.branch), git) if parsed.is_correction else None
    if start_tip is not None:
        base = {**base, START_TIP_KEY: start_tip}
    record = RunRecord(ctx, repo, run_folder, run_id, parsed.id, parsed.branch, base, plan, start_tip)
    save_result(record, {**base, "status": STATUS_RUNNING, "exit_code": None})
    print(START_MESSAGE.format(run_id=run_id, container=container, repo=repo))
    if viewer_url:
        print(VIEWER_LINE.format(url=viewer_url))
    collector = launch_steps.StepCollector(services.now, ctx.clock)
    failure = experiments.snapshot_plugin(ctx, experiments.FACTORY_ROOT, source, collector)
    if failure:
        print(failure, file=sys.stderr)
        print(NO_CONTAINER_LINE, file=sys.stderr)
        save_result(record, {**base, "status": STATUS_FINISHED, "exit_code": EXIT_INFRA, "report": ctx.mask(failure)})
        experiments.discard_snapshot(snapshot)
        return EXIT_INFRA
    failure = experiments.start_container(ctx, collector)
    if failure:
        print(failure, file=sys.stderr)
        print(PREPARATION_KEPT_MESSAGE.format(container=container), file=sys.stderr)
        return EXIT_INFRA
    viewer = VIEWER_OFF
    if viewer_port is not None:
        mark = collector.begin()
        started = start_viewer(ctx, viewer_port)
        collector.end(launch_steps.STEP_VIEWER, mark, started)
        viewer = VIEWER_UP if started else VIEWER_FAILED

    outcome = RunOutcome()
    finish: Optional[Finish] = None
    try:
        outcome = execute_run(ctx, data, parsed.limits.total_timeout_s, collector.steps)
    finally:
        grace = viewer == VIEWER_UP and outcome.run_code is not None and outcome.stopped_by is None
        finish = finish_or_cut(
            record, git, outcome.run_code is None, publisher_for(record, outcome, data, git), grace
        )
    if finish is None:
        return EXIT_STOPPED
    code = exit_code_for(outcome, finish.home, finish.rescued, finish.publication)
    record = replace(record, base={**base, "run_exit_code": outcome.run_code, "stopped_by": outcome.stopped_by, "report": ctx.mask(outcome.report)})
    lines = conclude(record, finish, code, RESULT_LINE.format(text=RESULT_TEXTS[code]), None)
    for line in lines + viewer_lines(viewer, viewer_url, run_id, finish.container_closed):
        print(line)
    return code


def typed_value(ctx: experiments.Context, value: Any, kind: type) -> Any:
    """Keep a value read from an untrusted ``resultado.json`` only if it has the expected type.

    Args:
        ctx: Context that masks secrets in text.
        value: The value found in the file.
        kind: ``str`` or ``int`` (a ``bool`` is not an ``int`` here).

    Returns:
        The value (text masked), or ``None`` if its type is not the expected one.
    """
    if isinstance(value, bool) or not isinstance(value, kind):
        return None
    return ctx.mask(value) if isinstance(value, str) else value


def read_stored_result(path: Path, run_id: str) -> Tuple[Dict[str, Any], str, str]:
    """Read and validate the ``resultado.json`` of a run (once, as untrusted input).

    Args:
        path: The file.
        run_id: Identifier of the run asked for.

    Returns:
        The document, its ``job_id`` and its ``branch``.

    Raises:
        LaunchError: If the file cannot be read or does not describe this run.
    """
    try:
        stored = schema_check.read_json(str(path))
    except ValueError as error:
        raise LaunchError(str(error)) from error
    if not isinstance(stored, dict):
        raise LaunchError(RESCUE_RESULT_INVALID_MESSAGE.format(path=path, detail=RESCUE_NOT_AN_OBJECT))
    job_id, branch = stored.get("job_id"), stored.get("branch")
    if not isinstance(job_id, str) or not isinstance(branch, str):
        raise LaunchError(RESCUE_RESULT_INVALID_MESSAGE.format(path=path, detail=RESCUE_FIELDS_MISSING))
    try:
        expected = board.plan_job_id(branch)
    except board.BoardError as error:
        raise LaunchError(RESCUE_RESULT_INVALID_MESSAGE.format(path=path, detail=error)) from error
    if expected != job_id or not run_id_matches(run_id, job_id):
        detail = RESCUE_MISMATCH.format(branch=branch, job_id=job_id, run_id=run_id)
        raise LaunchError(RESCUE_RESULT_INVALID_MESSAGE.format(path=path, detail=detail))
    return stored, job_id, branch


def rescue_run(options: argparse.Namespace, services: Services) -> int:
    """Rescue a run whose container stayed alive or stopped, from its ``resultado.json``.

    No token is needed and no agent runs, so the firewall is not applied again after ``docker start``.

    Args:
        options: Parsed options of ``rescatar``.
        services: Borders of the launcher.

    Returns:
        ``0`` if everything was recovered and the container closed, ``2`` for a usage error, ``5`` if
        something failed (the container stays alive).
    """
    try:
        location = run_location(options)
        stored, job_id, branch = read_stored_result(location.run_folder / RESULT_FILE_NAME, location.run_id)
    except LaunchError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_USAGE
    run_id, repo, output_dir, run_folder = location.run_id, location.repo, location.output_dir, location.run_folder
    container = location.config.container_name
    ctx = services.context(location.config)
    state = ctx.run_plain([*CONTAINER_STATE_ARGS, container], STATE_TIMEOUT_S)
    if state.returncode:
        missing = (
            DOCKER_MISSING_MESSAGE
            if state.returncode == experiments.COMMAND_NOT_FOUND_CODE
            else CONTAINER_MISSING_MESSAGE.format(container=container)
        )
        print(ERROR_MESSAGE.format(detail=missing), file=sys.stderr)
        return EXIT_USAGE
    print(RESCUE_START_MESSAGE.format(run_id=run_id, container=container))
    if state.stdout.strip() != CONTAINER_RUNNING_STATE:
        started = ctx.run_plain(["docker", "start", container], experiments.RESCUE_TIMEOUT_S)
        if started.returncode:
            message = CONTAINER_START_FAILED_MESSAGE.format(container=container, code=started.returncode)
            print(ERROR_MESSAGE.format(detail=message), file=sys.stderr)
            return EXIT_INFRA
    report = stored.get("report")
    base = {
        "run_id": run_id,
        "job_id": job_id,
        "branch": branch,
        "container": container,
        **{key: typed_value(ctx, stored.get(key), kind) for key, kind in COPIED_RESULT_TYPES.items()},
        "report": ctx.mask(report) if isinstance(report, str) else "",
    }
    start_tip = stored.get(START_TIP_KEY)
    start_tip = start_tip if isinstance(start_tip, str) else None
    if start_tip is not None:
        base = {**base, START_TIP_KEY: start_tip}
    record = RunRecord(ctx, repo, run_folder, run_id, job_id, branch, base, None, start_tip)
    finish = finish_or_cut(record, services.git, True)
    if finish is None:
        return EXIT_STOPPED
    code = exit_code_for(RunOutcome(run_code=0), finish.home, finish.rescued)
    lines = conclude(record, finish, code, RESCUE_RESULT_LINE.format(text=RESCUE_RESULT_TEXTS[code]), RESCUED_BY_RESCUE)
    if finish.container_closed:
        lines.append(BOARD_HINT_LINE.format(run_id=run_id))
    for line in lines:
        print(line)
    return code


def check_request_name(request_path: Path, inputs: LaunchInputs) -> None:
    """Require that a request kept in ``<repo>/.harness/pedidos/`` is named after its job.

    Args:
        request_path: The request file.
        inputs: What the validation read (the repo and the job id).

    Raises:
        LaunchError: If the file is in that folder under a name other than ``<id>.json``.
    """
    folder = (inputs.repo / board.HARNESS_DIR_NAME / board.REQUESTS_DIR_NAME).resolve()
    expected = REQUEST_FILE_TEMPLATE.format(id=inputs.parsed.id)
    resolved = request_path.resolve()
    if resolved.parent == folder and resolved.name != expected:
        raise LaunchError(REQUEST_NAME_MESSAGE.format(folder=folder, expected=expected))


def check_request(options: argparse.Namespace, services: Services) -> int:
    """Validate a request with everything a launch checks except Docker, and leave ``.harness/`` out of git.

    Its only write is the ``.git/info/exclude`` entry that every launch also makes.

    Args:
        options: Parsed options of ``--check``.
        services: Borders of the launcher.

    Returns:
        ``0`` if the request can be launched, ``2`` with every reason otherwise.
    """
    try:
        inputs = validate_launch(options, services, check_docker=False)
        check_request_name(options.request, inputs)
    except LaunchError as error:
        print_launch_error(error)
        return EXIT_USAGE
    board.ensure_git_exclude(str(inputs.repo))
    parsed = inputs.parsed
    print(CHECK_OK_LINE.format(id=parsed.id, branch=parsed.branch, path=parsed.path))
    return 0


def detached_command(options: argparse.Namespace, inputs: LaunchInputs) -> List[str]:
    """Build the command of the process that runs the launch in the background.

    The same options as this process, absolute, without ``--detach`` and with the run id and the
    viewer port that were already chosen. The tokens are never part of it.

    Args:
        options: Parsed options of ``--detach``.
        inputs: What the validation read.

    Returns:
        The program and its arguments.
    """
    command = [
        sys.executable,
        ISOLATED_FLAG,
        str(LAUNCH_SCRIPT),
        "--repo",
        str(inputs.repo),
        "--request",
        str(options.request.resolve()),
        "--image",
        options.image,
        "--run-id",
        inputs.run_id,
    ]
    if options.output_dir:
        command += ["--output-dir", str(options.output_dir.resolve())]
    if options.publish:
        command.append("--publish")
    if inputs.viewer_port is None:
        command.append("--no-viewer")
    else:
        command += ["--viewer-port", str(inputs.viewer_port)]
    return command


def viewer_url_for(port: int) -> str:
    """Return the address of the live viewer published on loopback at ``port``."""
    return board.DASHBOARD_URL_TEMPLATE.format(host=board.DASHBOARD_HOST, port=port)


def report_detach_failure(ctx: experiments.Context, error: OSError) -> int:
    """Print why the background process could not be prepared or started and return ``EXIT_INFRA``."""
    detail = DETACH_FAILED_MESSAGE.format(detail=describe_error(ctx, error))
    print(ERROR_MESSAGE.format(detail=detail), file=sys.stderr)
    return EXIT_INFRA


def detach_run(options: argparse.Namespace, services: Services) -> int:
    """Validate like a launch (image included), then run the launch in a new process and return at once.

    The parent chooses the run id and the viewer port, creates the run folder and the log (in
    exclusive mode, so an existing file or link is never followed) and starts ``launch.py`` again with
    ``--run-id``. The child validates again, which also closes the window between the two validations.

    Args:
        options: Parsed options of ``--detach``.
        services: Borders of the launcher.

    Returns:
        ``0`` once the process started, ``2`` for a usage error (nothing was started), ``5`` if the
        process could not start.
    """
    try:
        inputs = validate_launch(options, services)
    except LaunchError as error:
        print_launch_error(error)
        return EXIT_USAGE
    ctx = services.context(inputs.config)
    run_folder = inputs.output_dir / inputs.run_id
    log_path = run_folder / LOG_FILE_NAME
    board.ensure_git_exclude(str(inputs.repo))
    try:
        run_folder.mkdir(parents=True, exist_ok=True)
        log = log_path.open("xb")
    except FileExistsError:
        print(ERROR_MESSAGE.format(detail=LOG_EXISTS_MESSAGE.format(path=log_path)), file=sys.stderr)
        return EXIT_USAGE
    except OSError as error:
        return report_detach_failure(ctx, error)
    with log:
        try:
            services.spawn(detached_command(options, inputs), log)
        except OSError as error:
            return report_detach_failure(ctx, error)
    status_command = [PYTHON_COMMAND, str(LAUNCH_SCRIPT), STATUS_COMMAND, inputs.run_id, "--repo", str(inputs.repo)]
    if options.output_dir:
        status_command += ["--output-dir", str(options.output_dir.resolve())]
    print(DETACHED_LINE.format(run_id=inputs.run_id))
    if inputs.viewer_port is not None:
        print(VIEWER_LINE.format(url=viewer_url_for(inputs.viewer_port)))
    print(LOG_LINE.format(path=log_path))
    print(STATUS_HINT_LINE.format(command=shlex.join(status_command)))
    return 0


def read_log_tail(path: Path) -> Tuple[Optional[str], List[str]]:
    """Read the last lines of ``lanzador.log``: only its end, never through a link, one safe line each.

    Args:
        path: Where the log of the launcher is.

    Returns:
        A notice (only for a symbolic link, which is not read) and the last ``STATUS_LOG_LINES``
        lines, masked and trimmed to ``REPORT_LIMIT``; both empty if there is no regular file.
    """
    try:
        info = os.lstat(path)
    except OSError:
        return None, []
    if stat.S_ISLNK(info.st_mode):
        return LOG_LINK_LINE, []
    if not stat.S_ISREG(info.st_mode):
        return None, []
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None, []
    with os.fdopen(descriptor, "rb") as log:
        opened = os.fstat(log.fileno())
        if not stat.S_ISREG(opened.st_mode):
            return None, []
        start = max(0, opened.st_size - LOG_TAIL_BYTES)
        log.seek(start)
        data = log.read(LOG_TAIL_BYTES)
    lines = data.decode("utf-8", errors="replace").splitlines()
    if start:
        lines = lines[1:]
    kept = [line for line in lines if line.strip()][-STATUS_LOG_LINES:]
    return None, [run_log.one_line(line, REPORT_LIMIT) for line in kept]


def launcher_is_alive(stored: Dict[str, Any], read_start_token: TokenReader) -> bool:
    """Tell whether the launcher process of a run that says ``running`` still exists.

    A run from before ``launcher`` was stored, or whose start fingerprint could not be read when it
    started (``None``), cannot be checked and counts as alive. Otherwise the stored fingerprint must be
    text and equal to the one the system gives now for that pid.

    Args:
        stored: The ``resultado.json`` document.
        read_start_token: Gives the start fingerprint of a pid, or ``None``.

    Returns:
        ``False`` if the process is gone, was replaced by another one or the field is malformed.
    """
    if LAUNCHER_KEY not in stored:
        return True
    block = stored[LAUNCHER_KEY]
    pid = block.get("pid") if isinstance(block, dict) else None
    start = block.get("start") if isinstance(block, dict) else None
    if isinstance(pid, bool) or not isinstance(pid, int):
        return False
    if start is None:
        return True
    return isinstance(start, str) and read_start_token(pid) == start


def stored_publication(ctx: experiments.Context, block: Any) -> Publication:
    """Rebuild the publication of a stored run, keeping only values of the expected type.

    Args:
        ctx: Context that masks secrets in text.
        block: The ``publish`` value of the ``resultado.json``.

    Returns:
        The publication (not requested if the block is missing or not an object).
    """
    if not isinstance(block, dict) or block.get("requested") is not True:
        return Publication()
    problems = block.get("problems")
    texts = [item for item in (problems if isinstance(problems, list) else []) if isinstance(item, str)]
    mode = block.get("mode")
    url = block.get("pr_url")
    return Publication(
        requested=True,
        mode=mode if mode in PUBLISH_MODES else MODE_NONE,
        pushed=block.get("pushed") is True,
        pr_url=typed_value(ctx, url, str) if is_pull_request_url(url) else None,
        problems=clean_problems(ctx, texts),
    )


def status_lines(
    ctx: experiments.Context, stored: Dict[str, Any], run_id: str, branch: str, alive: bool
) -> List[str]:
    """Build the part of ``estado`` that comes from ``resultado.json``.

    Args:
        ctx: Context that masks secrets in text.
        stored: The validated ``resultado.json`` document.
        run_id: Identifier of the run.
        branch: Work branch of the run.
        alive: Whether the launcher is still running (only matters for a run that says ``running``).

    Returns:
        The lines to print; every text from the file goes through ``typed_value`` and one line.
    """
    status = typed_value(ctx, stored.get("status"), str)
    running = status == STATUS_RUNNING
    if running:
        state = STATE_RUNNING if alive else STATE_LAUNCHER_GONE
    else:
        state = STATE_FINISHED if status == STATUS_FINISHED else STATE_UNKNOWN
    lines = [STATUS_HEADLINE.format(run_id=run_id, state=state)]
    if status == STATUS_FINISHED:
        text = RESULT_TEXTS.get(typed_value(ctx, stored.get("exit_code"), int), UNKNOWN_RESULT_TEXT)
        lines.append(RESULT_LINE.format(text=text))
    lines.append(BRANCH_LINE.format(branch=run_log.one_line(branch, REPORT_LIMIT)))
    viewer_url = typed_value(ctx, stored.get("viewer_url"), str)
    if running and alive and viewer_url:
        lines.append(VIEWER_LINE.format(url=run_log.one_line(viewer_url, REPORT_LIMIT)))
    lines += publication_lines(stored_publication(ctx, stored.get("publish")), branch)
    traces = typed_value(ctx, stored.get("traces"), str)
    if traces:
        lines.append(TRACES_LINE.format(path=run_log.one_line(traces, REPORT_LIMIT)))
    if running and not alive:
        lines.append(LAUNCHER_GONE_LINE.format(run_id=run_id))
    return lines


def status_run(options: argparse.Namespace, services: Services) -> int:
    """Show the state of a run from its ``resultado.json`` and the end of its ``lanzador.log``.

    It never calls Docker and needs no token. A run that says ``running`` whose launcher process is
    gone is reported as such, with the command that recovers it.

    Args:
        options: Parsed options of ``estado``.
        services: Borders of the launcher.

    Returns:
        ``0`` if the run was found (even if it did not start yet), ``2`` otherwise.
    """
    try:
        location = run_location(options)
    except LaunchError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_USAGE
    run_id, output_dir, run_folder = location.run_id, location.output_dir, location.run_folder
    result_path = run_folder / RESULT_FILE_NAME
    notice, log_lines = read_log_tail(run_folder / LOG_FILE_NAME)
    lines: List[str] = []
    if os.path.lexists(result_path):
        try:
            stored, _, branch = read_stored_result(result_path, run_id)
        except LaunchError as error:
            print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
            return EXIT_USAGE
        alive = launcher_is_alive(stored, services.read_start_token)
        lines = status_lines(services.context(location.config), stored, run_id, branch, alive)
    elif notice or log_lines:
        lines = [NOT_STARTED_LINE.format(run_id=run_id)]
    else:
        print(ERROR_MESSAGE.format(detail=RUN_NOT_FOUND_MESSAGE.format(run_id=run_id, path=output_dir)), file=sys.stderr)
        return EXIT_USAGE
    if notice:
        lines.append(notice)
    if log_lines:
        lines += [LOG_HEADER_LINE] + [LOG_TEXT_LINE.format(line=line) for line in log_lines]
    for line in lines:
        print(line)
    return 0


def resolve_probe_branch(options: argparse.Namespace, services: Services) -> str:
    """Turn the target of ``probar`` into a branch that exists in the host repo.

    A run id with a ``resultado.json`` gives the branch of that run; anything else is taken as a
    branch name.

    Args:
        options: Parsed options of ``probar`` (``target``, ``repo``, ``output_dir``).
        services: Borders of the launcher.

    Returns:
        The branch.

    Raises:
        LaunchError: If the result is invalid or the branch does not exist in the host repo.
    """
    target = options.target
    repo = options.repo.resolve()
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    branch = target
    result_path = output_dir / target / RESULT_FILE_NAME
    if board.is_safe_run_id(target) and os.path.lexists(result_path):
        branch = read_stored_result(result_path, target)[2]
    elif board.is_safe_run_id(target) and not branch_exists(repo, target, services.git):
        raise LaunchError(PROBE_TARGET_MESSAGE.format(target=target, path=output_dir, repo=repo))
    if not branch_exists(repo, branch, services.git):
        raise LaunchError(PROBE_BRANCH_MISSING_MESSAGE.format(branch=branch, path=repo))
    return branch


def stored_run_branch(options: argparse.Namespace, target: str) -> Optional[str]:
    """Give the branch of a run id that has a ``resultado.json``, or ``None`` for any other target.

    Args:
        options: Parsed options of ``probar`` (``repo``, ``output_dir``).
        target: What the person typed.

    Returns:
        The branch stored in the result.

    Raises:
        probar_local.LocalError: If the result exists but is invalid.
    """
    repo = options.repo.resolve()
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    result_path = output_dir / target / RESULT_FILE_NAME
    if not (board.is_safe_run_id(target) and os.path.lexists(result_path)):
        return None
    try:
        return read_stored_result(result_path, target)[2]
    except LaunchError as error:
        raise probar_local.LocalError(str(error)) from error


def probe_run(options: argparse.Namespace, services: Services) -> int:
    """Run ``probar``: start the app locally (default), in a container (``--aislado``) or stop the local one.

    Args:
        options: Parsed options of ``probar``.
        services: Borders of the launcher.

    Returns:
        The exit code of ``probar_local.run_local`` or ``run_terminate``, or of ``probar.run_probe`` with
        ``--aislado`` (``2`` also if the target cannot be resolved).
    """
    if options.mal is not None:
        return correct_probe(options, services)
    if options.terminar:
        return probar_local.run_terminate(options.repo.resolve(), services.local)
    if not options.aislado:
        return probar_local.run_local(
            options.target,
            options.repo.resolve(),
            options.contract,
            services.local,
            lambda target: stored_run_branch(options, target),
        )
    try:
        branch = resolve_probe_branch(options, services)
    except LaunchError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_USAGE
    repo = options.repo.resolve()
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    return probar.run_probe(
        branch, repo, output_dir, services.context, services.git, services.now, services.pick_port, options.contract
    )


def ensure_local_branch(repo: Path, branch: str, git: GitRunner) -> None:
    """Make sure ``branch`` has a local copy: create it from ``origin/<branch>`` without checkout or upstream.

    It is the only write of ``corregir`` in the repo of the host and it never moves an existing branch.

    Args:
        repo: Project folder on the host.
        branch: Branch to correct.
        git: Git runner of the host.

    Raises:
        LaunchError: If the name is not a working branch or the branch exists neither locally nor in origin.
    """
    try:
        git_client.check_work_branch(branch)
    except git_client.GitError as error:
        raise LaunchError(str(error)) from error
    if ref_tip(repo, BRANCH_REF_TEMPLATE.format(branch=branch), git) is not None:
        return
    if ref_tip(repo, REMOTE_BRANCH_REF_TEMPLATE.format(branch=branch), git) is None:
        raise LaunchError(CORRECT_BRANCH_MISSING_MESSAGE.format(branch=branch, path=repo))
    try:
        git(str(repo), [part.format(branch=branch) for part in LOCAL_COPY_ARGS_TEMPLATE])
    except board.BoardError as error:
        raise LaunchError(str(error)) from error


def correction_exists(repo: Path, branch: str, job_id: str, git: GitRunner) -> bool:
    """Tell whether the request file or the summary of the correction ``job_id`` already exists."""
    request_file = repo / board.HARNESS_DIR_NAME / board.REQUESTS_DIR_NAME / REQUEST_FILE_TEMPLATE.format(id=job_id)
    if request_file.exists():
        return True
    return summary_exists(repo, branch, job_id, git)


def write_correction_request(repo: Path, branch: str, observation: str, git: GitRunner) -> Path:
    """Build the correction request of ``branch``, validate it and save it in ``.harness/pedidos/<id>.json``.

    Args:
        repo: Project folder on the host.
        branch: Branch to correct.
        observation: What is wrong.
        git: Git runner of the host.

    Returns:
        The path of the saved request.

    Raises:
        LaunchError: If the branch cannot be corrected, the observation is blank or the request is invalid.
    """
    ensure_local_branch(repo, branch, git)
    try:
        original_id = board.plan_job_id(branch)
        original = correction.original_request(repo, original_id, branch, git)
        ticket = None if original is None else original.ticket
        base = original_id if original is None or original.slug is None else original.slug

        def taken(slug: str) -> bool:
            job_id = slug if ticket is None else f"{ticket}-{slug}"
            return correction_exists(repo, branch, job_id, git)

        data = correction.build_correction_request(
            branch, observation, original, correction.correction_slug(base, taken)
        )
        parsed = request_module.parse_request(data)
    except (board.BoardError, correction.CorrectionError) as error:
        raise LaunchError(str(error)) from error
    except request_module.RequestError as error:
        raise LaunchError(REASON_SEPARATOR.join(error.errors)) from error
    path = repo / board.HARNESS_DIR_NAME / board.REQUESTS_DIR_NAME / REQUEST_FILE_TEMPLATE.format(id=parsed.id)
    content = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        board.write_file_atomically(str(repo), str(path), content, REQUEST_TEMP_PREFIX)
    except board.BoardError as error:
        raise LaunchError(str(error)) from error
    return path


def finish_correction(repo: Path, services: Services, branch: str, observation: str) -> int:
    """Write the correction request of ``branch`` and print its path.

    Args:
        repo: Project folder on the host.
        services: Borders of the launcher.
        branch: Branch to correct.
        observation: What is wrong (already checked as not blank).

    Returns:
        ``0`` with the request written (its path is the only line printed), or ``2`` with the reason.
    """
    try:
        path = write_correction_request(repo, branch, observation, services.git)
    except LaunchError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_USAGE
    print(path)
    return 0


def checked_observation(observation: str) -> Optional[str]:
    """Return the observation without surrounding whitespace, or ``None`` after printing why it is blank."""
    try:
        return correction.check_observation(observation)
    except correction.CorrectionError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return None


def correct_run(options: argparse.Namespace, services: Services) -> int:
    """Run ``corregir``: end the local probe and write the correction request of a PR, branch or run.

    Args:
        options: Parsed options of ``corregir`` (``target``, ``observation``, ``repo``, ``output_dir``).
        services: Borders of the launcher.

    Returns:
        ``0`` with the path of the request printed, or the code of ``finish_correction`` / ``2``.
    """
    observation = checked_observation(options.observation)
    if observation is None:
        return EXIT_USAGE
    repo = options.repo.resolve()
    code = probar_local.run_terminate(repo, services.local)
    if code:
        return code
    try:
        branch = probar_local.resolve_local_branch(
            options.target, repo, services.local, lambda target: stored_run_branch(options, target)
        )
    except probar_local.LocalError as error:
        probar_local.print_error(error)
        return EXIT_USAGE
    return finish_correction(repo, services, branch, observation)


def correct_probe(options: argparse.Namespace, services: Services) -> int:
    """Run ``probar --mal``: correct the branch of the local probe in progress.

    Args:
        options: Parsed options of ``probar`` (``mal``, ``repo``).
        services: Borders of the launcher.

    Returns:
        ``0`` with the path of the request printed, or ``2`` if there is no probe, its state is unreadable or
        the observation is blank (nothing changes), or the code of ``run_terminate`` if it failed.
    """
    observation = checked_observation(options.mal)
    if observation is None:
        return EXIT_USAGE
    try:
        branch = probar_local.probe_branch(options.repo.resolve())
    except probar_local.LocalError as error:
        probar_local.print_error(error)
        return EXIT_USAGE
    if branch is None:
        print(ERROR_MESSAGE.format(detail=NO_PROBE_FOR_MAL_MESSAGE), file=sys.stderr)
        return EXIT_USAGE
    repo = options.repo.resolve()
    code = probar_local.run_terminate(repo, services.local)
    if code:
        return code
    return finish_correction(repo, services, branch, observation)


def probe_stop(options: argparse.Namespace, services: Services) -> int:
    """Run ``detener``: stop and remove one probe container.

    Args:
        options: Parsed options of ``detener``.
        services: Borders of the launcher.

    Returns:
        The exit code of ``probar.run_stop``.
    """
    repo = options.repo.resolve()
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    return probar.run_stop(options.container, repo, output_dir, services.context)


def main(
    argv: Optional[Sequence[str]] = None,
    runner: Optional[experiments.CommandRunner] = None,
    environ: Optional[Mapping[str, str]] = None,
    now: Optional[Callable[[], datetime]] = None,
    clock: Optional[Callable[[], float]] = None,
    git: GitRunner = board.run_git,
    fetch: experiments.HttpFetcher = experiments.system_http_fetch,
    sleep: Callable[[float], None] = time.sleep,
    pick_port: Callable[[], int] = pick_free_port,
    spawn: SpawnFunction = spawn_detached,
    read_start_token: TokenReader = run_control.read_start_token,
    local: Optional[probar_local.LocalBorders] = None,
) -> int:
    """Run ``launch.py [rescatar|estado <run_id>|probar <target>|detener <id>] ...``: a launch by default, a rescue, the state of a run or a probe.

    Args:
        argv: Command-line arguments, or ``None`` for ``sys.argv``.
        runner: Process executor; defaults to ``experiments.system_command_runner``.
        environ: Environment of the terminal; defaults to ``os.environ``.
        now: Wall clock used for the run id; defaults to ``datetime.now``.
        clock: Monotonic clock of the context; defaults to ``time.monotonic``.
        git: Host git runner; defaults to ``board.run_git``.
        fetch: HTTP fetcher that probes the live viewer.
        sleep: Waits some seconds (viewer and ordered stop polls).
        pick_port: Chooses the host port of the live viewer.
        spawn: Starts the detached process of ``--detach``.
        read_start_token: Gives the start fingerprint of a process (``estado`` checks the launcher with it).
        local: Borders of the local mode of ``probar``; defaults to the real ones, with ``git``,
            ``sleep`` and ``read_start_token`` of this call.

    Returns:
        The exit code described in the module docstring.
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    services = Services(
        runner=runner or experiments.system_command_runner,
        environ=experiments.with_token_aliases(os.environ if environ is None else environ),
        now=now or datetime.now,
        clock=clock or time.monotonic,
        git=git,
        fetch=fetch,
        sleep=sleep,
        pick_port=pick_port,
        spawn=spawn,
        read_start_token=read_start_token,
        local=local or probar_local.LocalBorders(git=git, sleep=sleep, read_start_token=read_start_token),
    )
    if arguments and arguments[0] == RESCUE_COMMAND:
        return rescue_run(parse_rescue_arguments(arguments[1:]), services)
    if arguments and arguments[0] == STATUS_COMMAND:
        return status_run(parse_status_arguments(arguments[1:]), services)
    if arguments and arguments[0] == PROBE_COMMAND:
        return probe_run(parse_probe_arguments(arguments[1:]), services)
    if arguments and arguments[0] == CORRECT_COMMAND:
        return correct_run(parse_correct_arguments(arguments[1:]), services)
    if arguments and arguments[0] == STOP_PROBE_COMMAND:
        return probe_stop(parse_stop_probe_arguments(arguments[1:]), services)
    options = parse_arguments(arguments)
    if options.check:
        return check_request(options, services)
    if options.detach:
        return detach_run(options, services)
    return launch_run(options, services)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[attr-defined]
    sys.exit(main())
