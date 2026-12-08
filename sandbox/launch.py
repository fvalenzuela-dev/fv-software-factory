"""Launcher of the factory (Phase 3, first request): one command runs a request inside the sandbox.

``python3 sandbox/launch.py --repo <project> --request <request.json>`` is run by a person in
their own terminal with ``CLAUDE_CODE_OAUTH_TOKEN`` exported there. In order it validates the
request and the project repo on the host (also that the base is not behind its upstream and that
the image exists), all before touching Docker, writes ``resultado.json`` with ``status: running``,
prepares the container with the machinery of ``experiments``, starts the live viewer (published
only on ``127.0.0.1``), runs ``coordinator/run.py`` with ``--no-publish`` through
``factory_experiments.run_coordinator``, brings the work branch back to the host repo as a git
bundle (verified, fetched without checkout), rescues ``traces.db`` and completes ``resultado.json``.
Nothing is published: no push, no pull request, no ``GH_TOKEN``.

Once the container started, the closing always runs (``finally``): a normal end, an error, a host
timeout or a ``Ctrl-C``. After a cut the launcher first runs ``coordinator/stop.py`` inside (no
token) and waits, with a cap, for the coordinator to close its job; a second ``Ctrl-C`` skips the
wait and a third one leaves the container alive for ``rescatar``. If the branch cannot come back or
the rescue fails, the container is kept and the notice gives its name. The token travels only by
name in the ``docker exec`` of ``run.py`` (``Context.run_with_claude_token``); the bundle comes from
a container where agents ran, so it is never trusted (``bundle verify``, ``transfer.fsckObjects``).

``python3 sandbox/launch.py rescatar <run_id>`` runs the same closing (``finish_run``) on a container
that stayed alive (or stopped) after a failure or a dead host; it needs no token and runs no agent.

Exit codes: ``0`` to ``4`` are the ones of ``run.py``; ``2`` is also a usage error before Docker;
``3`` is also a host timeout or ``Ctrl-C``; ``5`` is an infrastructure failure.
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

SANDBOX_DIR = Path(__file__).resolve().parent
ROOT_DIR = SANDBOX_DIR.parent
for _folder in (SANDBOX_DIR, ROOT_DIR / "board", ROOT_DIR / "coordinator", ROOT_DIR / "hooks" / "scripts"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import board  # noqa: E402
import docker_command  # noqa: E402
import experiments  # noqa: E402
import factory_experiments  # noqa: E402
import infra_experiments  # noqa: E402
import rescue  # noqa: E402
import request as request_module  # noqa: E402
import run_control  # noqa: E402
import run_log  # noqa: E402
import sandbox_config  # noqa: E402
import schema_check  # noqa: E402
import stop as stop_module  # noqa: E402
import traces_store  # noqa: E402

GitRunner = Callable[[str, List[str]], str]

EXIT_USAGE = experiments.USAGE_ERROR_CODE
EXIT_STOPPED = 3
EXIT_INFRA = 5
MAX_RUN_EXIT_CODE = 4
RESCUE_COMMAND = "rescatar"
CONTAINER_NAME_TEMPLATE = "fabrica-{run_id}"
RESULT_FILE_NAME = "resultado.json"
RESULT_TEMP_PREFIX = "resultado-"
STATUS_RUNNING = "running"
STATUS_FINISHED = "finished"
RESCUED_BY_RESCUE = RESCUE_COMMAND
BUNDLE_FILE_NAME = "rama.bundle"
BUNDLE_DIR = "/tmp/rescue"
BUNDLE_CONTAINER_PATH = f"{BUNDLE_DIR}/{BUNDLE_FILE_NAME}"
BRANCH_REF_TEMPLATE = "refs/heads/{branch}"
REFSPEC_TEMPLATE = "{ref}:{ref}"
FSCK_OPTION = "transfer.fsckObjects=true"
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
STOP_WAIT_CAP_S = 120.0
PIDS_PRESENT_CODE = 0
PIDS_GONE_CODE = 1
REPORT_LIMIT = 300
VIEWER_UP = "up"
VIEWER_FAILED = "failed"
VIEWER_OFF = "off"
COPIED_RESULT_TYPES = {
    "image": str,
    "plugin_sha": str,
    "viewer_url": str,
    "run_exit_code": int,
    "stopped_by": str,
}

BRANCH_EXISTS_MESSAGE = "la rama {branch} ya existe en {path}; elija otro slug o bórrela antes de lanzar"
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
    "falta {name} en el entorno; expórtela en esta terminal antes de lanzar (no se pasa como argumento)"
)
INVALID_REQUEST_MESSAGE = "pedido inválido ({path}): {reason}"
INVALID_CONFIG_MESSAGE = "configuración inválida: {detail}"
ERROR_MESSAGE = "error: {detail}"
BUNDLE_NOT_REGULAR_MESSAGE = "el bundle {path} no es un archivo regular"
BUNDLE_REJECTED_MESSAGE = "el bundle no pasó la verificación o el fetch: {detail}"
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
BRANCH_HOME_LINE = "Rama traída al repo local (sin checkout): {branch}"
BRANCH_MISSING_LINE = "La corrida no creó la rama {branch}."
BRANCH_STUCK_LINE = (
    "La rama {branch} no volvió al repo local; sigue en el contenedor {container}. "
    "Para traerla: python3 sandbox/launch.py " + RESCUE_COMMAND + " {run_id}"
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
BOARD_HINT_LINE = "Para ver la copia rescatada: /harness:tablero {run_id}"
CUT_SHORT_LINE = (
    "Se cortó el rescate: el contenedor {container} sigue vivo. Para recuperarlo: "
    "python3 sandbox/launch.py " + RESCUE_COMMAND + " {run_id}"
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
class Finish:
    """The three parts of the closing.

    Attributes:
        stop: The ordered stop.
        home: What happened to the branch.
        rescued: Result of the rescue.
    """

    stop: StopInfo
    home: BranchHome
    rescued: rescue.RescueResult

    @property
    def container_closed(self) -> bool:
        """Whether the container was stopped and removed."""
        return self.rescued.returncode == 0 and self.home.problem is None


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
    """

    ctx: experiments.Context
    repo: Path
    run_folder: Path
    run_id: str
    job_id: str
    branch: str
    base: Dict[str, Any]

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
    return f"{job_id}-{now.strftime(experiments.RUN_ID_FORMAT)}"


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

    The branch must not exist in ``root``: the refspec is explicit and nothing is checked out, so
    neither the current branch nor the working tree change.

    Args:
        root: Host repository.
        bundle: Bundle file brought from the container (not trusted).
        branch: Work branch contained in the bundle.
        git: Runs ``git -C <root> <args>`` and returns its output; defaults to ``board.run_git``
            (no shell, no hooks, no fsmonitor).

    Raises:
        LaunchError: If the bundle is not a regular file, fails ``bundle verify`` or the fetch.
    """
    if bundle.is_symlink() or not bundle.is_file():
        raise BundleRejectedError(BUNDLE_NOT_REGULAR_MESSAGE.format(path=bundle))
    ref = BRANCH_REF_TEMPLATE.format(branch=branch)
    try:
        git(root, ["bundle", "verify", str(bundle)])
    except board.BoardError as error:
        raise BundleRejectedError(BUNDLE_REJECTED_MESSAGE.format(detail=error)) from error
    try:
        git(root, ["-c", FSCK_OPTION, "fetch", "--no-tags", str(bundle), REFSPEC_TEMPLATE.format(ref=ref)])
    except board.BoardError as error:
        raise LaunchError(BUNDLE_REJECTED_MESSAGE.format(detail=error)) from error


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
    if not repo.is_dir():
        return NOT_A_FOLDER_ERROR.format(path=repo)
    try:
        git(str(repo), ["rev-parse", "--verify", "--quiet", "HEAD^{commit}"])
        top = git(str(repo), ["rev-parse", "--show-toplevel"]).strip()
    except board.BoardError:
        return NOT_A_REPO_MESSAGE.format(path=repo)
    if Path(top).resolve() != repo:
        return NOT_TOPLEVEL_MESSAGE.format(path=repo, top=top)
    if branch_exists(repo, branch, git):
        return BRANCH_EXISTS_MESSAGE.format(branch=branch, path=repo)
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

    Args:
        record: The run.
        git: Git runner of the host.

    Returns:
        What happened to the branch; its ``problem`` is masked.
    """
    if branch_exists(record.repo, record.branch, git):
        return BranchHome(exists=True, fetched=True)
    try:
        home = bring_branch_home(record.ctx, git, record.repo, record.run_folder, record.branch)
    except Exception as error:  # noqa: BLE001 - the rescue must still run
        return BranchHome(True, problem=describe_error(record.ctx, error))
    if home.problem:
        return replace(home, problem=record.ctx.mask(home.problem))
    return home


def rescue_traces(record: RunRecord, home: BranchHome) -> rescue.RescueResult:
    """Rescue ``traces.db`` (or, if it is already saved, only close the container).

    The container is closed only when the branch is home. A copy that already exists is never
    overwritten or copied again.

    Args:
        record: The run.
        home: What happened to the branch.

    Returns:
        The result of the rescue or of the closing.
    """
    ctx = record.ctx

    def run_command(args: List[str]) -> int:
        return ctx.run_plain(args, experiments.RESCUE_TIMEOUT_S).returncode

    saved = record.run_folder / traces_store.DB_FILE_NAME
    close = home.problem is None
    if not saved.exists():
        return rescue.rescue_container(ctx.config, record.run_id, run_command, close=close)
    if close:
        return rescue.close_container(ctx.config, run_command, saved)
    return rescue.RescueResult(0, rescue.RESCUED_KEPT_MESSAGE.format(path=saved), saved)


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


def finish_run(record: RunRecord, git: GitRunner, stop_needed: bool) -> Finish:
    """Close a run: ordered stop (if needed), branch home and rescue. Shared by the launcher and ``rescatar``.

    Args:
        record: The run.
        git: Git runner of the host.
        stop_needed: Whether the coordinator may still be running.

    Returns:
        What happened in each part.
    """
    stop = cut_coordinator(record) if stop_needed else StopInfo()
    home = recover_branch(record, git)
    return Finish(stop, home, rescue_traces(record, home))


def finish_or_cut(record: RunRecord, git: GitRunner, stop_needed: bool) -> Optional[Finish]:
    """Run ``finish_run``; a ``Ctrl-C`` that cuts the closing short leaves the container alive.

    Args:
        record: The run.
        git: Git runner of the host.
        stop_needed: Whether the coordinator may still be running.

    Returns:
        What the closing did, or ``None`` if it was cut short (the notice names ``rescatar``).
    """
    try:
        return finish_run(record, git, stop_needed)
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


def execute_run(ctx: experiments.Context, data: Dict[str, Any], total_timeout_s: float) -> RunOutcome:
    """Run the coordinator; a host timeout or ``Ctrl-C`` becomes an outcome instead of an exception.

    Args:
        ctx: Shared context.
        data: Request document sent to ``run.py``.
        total_timeout_s: ``limits.total_timeout_s`` of the request.

    Returns:
        The outcome of the run.
    """
    outcome = RunOutcome()
    try:
        coordinator = factory_experiments.run_coordinator(ctx, data, total_timeout_s)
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


def exit_code_for(outcome: RunOutcome, home: BranchHome, rescued: rescue.RescueResult) -> int:
    """Combine what happened into the exit code of the launcher.

    Args:
        outcome: What the coordinator run left.
        home: What happened to the branch.
        rescued: Result of the rescue.

    Returns:
        ``5`` if the branch or the rescue failed, ``3`` if the host cut the run, else the code of
        ``run.py`` (``5`` if it is not one of its codes).
    """
    if home.problem or rescued.returncode:
        return EXIT_INFRA
    if outcome.stopped_by:
        return EXIT_STOPPED
    if outcome.run_code is None or not 0 <= outcome.run_code <= MAX_RUN_EXIT_CODE:
        return EXIT_INFRA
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
    if not finish.container_closed:
        lines.append(CONTAINER_KEPT_LINE.format(container=container))
    lines.append(RESULT_FILE_LINE.format(path=record.result_path))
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
    return parser.parse_args(argv)


def parse_rescue_arguments(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line of ``rescatar``.

    Args:
        argv: Arguments after the ``rescatar`` word.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(
        prog="launch.py " + RESCUE_COMMAND, description="Rescue the branch and traces of a run that stayed alive."
    )
    parser.add_argument("run_id", help="identifier of the run (its folder under .harness/corridas)")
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


def launch_run(options: argparse.Namespace, services: Services) -> int:
    """Validate, launch the container, run the coordinator, bring the branch and rescue the traces.

    Args:
        options: Parsed options of a launch.
        services: Borders of the launcher.

    Returns:
        The exit code described in the module docstring.
    """
    if not services.environ.get(experiments.CLAUDE_TOKEN_NAME):
        print(ERROR_MESSAGE.format(detail=MISSING_TOKEN_MESSAGE.format(name=experiments.CLAUDE_TOKEN_NAME)), file=sys.stderr)
        return EXIT_USAGE
    try:
        data = schema_check.read_json(str(options.request))
    except ValueError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_USAGE
    try:
        parsed = request_module.parse_request(data)
    except request_module.RequestError as error:
        for reason in error.errors:
            print(ERROR_MESSAGE.format(detail=INVALID_REQUEST_MESSAGE.format(path=options.request, reason=reason)), file=sys.stderr)
        return EXIT_USAGE
    repo = options.repo.resolve()
    git = services.git
    problem = check_host_repo(repo, parsed.branch, git) or check_base_freshness(repo, git)
    if problem:
        print(ERROR_MESSAGE.format(detail=problem), file=sys.stderr)
        return EXIT_USAGE
    run_id = run_id_for(parsed.id, services.now())
    container = CONTAINER_NAME_TEMPLATE.format(run_id=run_id)
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    viewer_port = None if options.no_viewer else options.viewer_port or services.pick_port()
    try:
        validated = sandbox_config.SandboxConfig(
            repo_path=repo,
            plugin_snapshot=repo,
            image=options.image,
            container_name=container,
            rescue_dir=output_dir,
            viewer_port=viewer_port,
        )
    except ValueError as error:
        print(ERROR_MESSAGE.format(detail=INVALID_CONFIG_MESSAGE.format(detail=error)), file=sys.stderr)
        return EXIT_USAGE
    problem = check_image(services.context(validated))
    if problem:
        print(ERROR_MESSAGE.format(detail=problem), file=sys.stderr)
        return EXIT_USAGE
    run_folder = output_dir / run_id
    snapshot = run_folder / experiments.SNAPSHOT_DIR_NAME
    snapshot.mkdir(parents=True, exist_ok=True)
    board.ensure_git_exclude(str(repo))
    ctx = services.context(replace(validated, plugin_snapshot=snapshot))

    try:
        plugin_sha: Optional[str] = git(str(experiments.FACTORY_ROOT), ["rev-parse", "HEAD"]).strip()
    except board.BoardError:
        plugin_sha = None
    viewer_url = None if viewer_port is None else board.DASHBOARD_URL_TEMPLATE.format(host=board.DASHBOARD_HOST, port=viewer_port)
    base = {
        "run_id": run_id,
        "job_id": parsed.id,
        "branch": parsed.branch,
        "container": container,
        "image": options.image,
        "plugin_sha": plugin_sha,
        "viewer_url": viewer_url,
    }
    record = RunRecord(ctx, repo, run_folder, run_id, parsed.id, parsed.branch, base)
    save_result(record, {**base, "status": STATUS_RUNNING, "exit_code": None})
    print(START_MESSAGE.format(run_id=run_id, container=container, repo=repo))
    if viewer_url:
        print(VIEWER_LINE.format(url=viewer_url))
    failure = experiments.prepare_container(ctx, experiments.FACTORY_ROOT)
    if failure:
        print(failure, file=sys.stderr)
        print(PREPARATION_KEPT_MESSAGE.format(container=container), file=sys.stderr)
        return EXIT_INFRA
    viewer = VIEWER_OFF
    if viewer_port is not None:
        viewer = VIEWER_UP if start_viewer(ctx, viewer_port) else VIEWER_FAILED

    outcome = RunOutcome()
    finish: Optional[Finish] = None
    try:
        outcome = execute_run(ctx, data, parsed.limits.total_timeout_s)
    finally:
        finish = finish_or_cut(record, git, outcome.run_code is None)
    if finish is None:
        return EXIT_STOPPED
    code = exit_code_for(outcome, finish.home, finish.rescued)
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
    if expected != job_id or not run_id.startswith(job_id + "-"):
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
    run_id = options.run_id
    try:
        rescue.check_run_id(run_id)
    except ValueError as error:
        print(ERROR_MESSAGE.format(detail=RESCUE_RUN_ID_MESSAGE.format(detail=error)), file=sys.stderr)
        return EXIT_USAGE
    repo = options.repo.resolve()
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    run_folder = output_dir / run_id
    try:
        stored, job_id, branch = read_stored_result(run_folder / RESULT_FILE_NAME, run_id)
    except LaunchError as error:
        print(ERROR_MESSAGE.format(detail=error), file=sys.stderr)
        return EXIT_USAGE
    container = CONTAINER_NAME_TEMPLATE.format(run_id=run_id)
    try:
        config = sandbox_config.SandboxConfig(
            repo_path=repo, plugin_snapshot=repo, container_name=container, rescue_dir=output_dir
        )
    except ValueError as error:
        print(ERROR_MESSAGE.format(detail=INVALID_CONFIG_MESSAGE.format(detail=error)), file=sys.stderr)
        return EXIT_USAGE
    ctx = services.context(config)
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
    record = RunRecord(ctx, repo, run_folder, run_id, job_id, branch, base)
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
) -> int:
    """Run ``launch.py [rescatar <run_id>] ...``: a launch by default, a rescue with ``rescatar``.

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

    Returns:
        The exit code described in the module docstring.
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    services = Services(
        runner=runner or experiments.system_command_runner,
        environ=os.environ if environ is None else environ,
        now=now or datetime.now,
        clock=clock or time.monotonic,
        git=git,
        fetch=fetch,
        sleep=sleep,
        pick_port=pick_port,
    )
    if arguments and arguments[0] == RESCUE_COMMAND:
        return rescue_run(parse_rescue_arguments(arguments[1:]), services)
    return launch_run(parse_arguments(arguments), services)


if __name__ == "__main__":
    sys.exit(main())
