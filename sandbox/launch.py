"""Launcher of the factory (Phase 3, first request): one command runs a request inside the sandbox.

``python3 sandbox/launch.py --repo <project> --request <request.json>`` is run by a person in
their own terminal with ``CLAUDE_CODE_OAUTH_TOKEN`` exported there. In order it validates the
request and the project repo on the host (before touching Docker), prepares the container with the
machinery of ``experiments``, runs ``coordinator/run.py`` with ``--no-publish`` through
``factory_experiments.run_coordinator``, brings the work branch back to the host repo as a git
bundle (verified, fetched without checkout), rescues ``traces.db`` and writes ``resultado.json``.
Nothing is published: no push, no pull request, no ``GH_TOKEN``.

Once the container started, the branch and the rescue always run (``finally``): a normal end, an
error, a host timeout or a ``Ctrl-C``. If the branch cannot come back or the rescue fails, the
container is kept and the notice gives its name. The token travels only by name in the
``docker exec`` of ``run.py`` (``Context.run_with_claude_token``); the bundle comes from a
container where agents ran, so it is never trusted (``bundle verify``, ``transfer.fsckObjects``).

Exit codes: ``0`` to ``4`` are the ones of ``run.py``; ``2`` is also a usage error before Docker;
``3`` is also a host timeout or ``Ctrl-C``; ``5`` is an infrastructure failure.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

SANDBOX_DIR = Path(__file__).resolve().parent
ROOT_DIR = SANDBOX_DIR.parent
for _folder in (SANDBOX_DIR, ROOT_DIR / "board", ROOT_DIR / "coordinator"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import board  # noqa: E402
import docker_command  # noqa: E402
import experiments  # noqa: E402
import factory_experiments  # noqa: E402
import rescue  # noqa: E402
import request as request_module  # noqa: E402
import sandbox_config  # noqa: E402

GitRunner = Callable[[str, List[str]], str]

EXIT_USAGE = experiments.USAGE_ERROR_CODE
EXIT_STOPPED = 3
EXIT_INFRA = 5
MAX_RUN_EXIT_CODE = 4
CONTAINER_NAME_TEMPLATE = "fabrica-{run_id}"
RESULT_FILE_NAME = "resultado.json"
BUNDLE_FILE_NAME = "rama.bundle"
BUNDLE_DIR = "/tmp/rescue"
BUNDLE_CONTAINER_PATH = f"{BUNDLE_DIR}/{BUNDLE_FILE_NAME}"
BRANCH_REF_TEMPLATE = "refs/heads/{branch}"
REFSPEC_TEMPLATE = "{ref}:{ref}"
FSCK_OPTION = "transfer.fsckObjects=true"
BRANCH_ABSENT_CODE = 1
STOPPED_BY_TIMEOUT = "timeout"
STOPPED_BY_INTERRUPT = "interrupt"

BRANCH_EXISTS_MESSAGE = "la rama {branch} ya existe en {path}; elija otro slug o bórrela antes de lanzar"
NOT_A_REPO_MESSAGE = "{path} no es un repositorio git con commits"
NOT_TOPLEVEL_MESSAGE = "{path} no es la raíz de su repositorio git (la raíz es {top}); use --repo con la raíz"
NOT_A_FOLDER_ERROR = "{path} no es una carpeta"
MISSING_TOKEN_MESSAGE = (
    "falta {name} en el entorno; expórtela en esta terminal antes de lanzar (no se pasa como argumento)"
)
UNREADABLE_REQUEST_MESSAGE = "no se pudo leer el pedido {path}: {detail}"
INVALID_REQUEST_MESSAGE = "pedido inválido ({path}): {reason}"
INVALID_CONFIG_MESSAGE = "configuración inválida: {detail}"
ERROR_MESSAGE = "error: {detail}"
BUNDLE_NOT_REGULAR_MESSAGE = "el bundle {path} no es un archivo regular"
BUNDLE_REJECTED_MESSAGE = "el bundle no pasó la verificación o el fetch: {detail}"
PREPARATION_KEPT_MESSAGE = "El contenedor {container} quedó vivo para inspeccionarlo (docker rm -f {container} lo elimina)."
UNEXPECTED_REPORT = "error inesperado al correr el coordinador ({kind})"
STEP_REPORT = "el paso '{step}' falló con el código {code}"
BUNDLE_STEP = "crear el bundle de la rama dentro del contenedor"
BUNDLE_DIR_STEP = "crear la carpeta del bundle dentro del contenedor"
BUNDLE_COPY_FAILED = "docker cp del bundle falló con el código {code}"
BRANCH_CHECK_FAILED = "no se pudo comprobar la rama dentro del contenedor (código {code})"

START_MESSAGE = (
    "Lanzando {run_id} en el contenedor {container}. "
    "Los cambios sin commitear de {repo} no viajan al contenedor."
)
RESULT_TEXTS = {
    0: "aceptada",
    1: "no aceptada",
    2: "el coordinador no pudo ejecutar el pedido",
    3: "cortada antes de terminar",
    4: "aceptada con problemas al publicar",
    EXIT_INFRA: "falla de infraestructura",
}
RESULT_LINE = "Resultado: {text}"
BRANCH_HOME_LINE = "Rama traída al repo local (sin checkout): {branch}"
BRANCH_MISSING_LINE = "La corrida no creó la rama {branch}."
BRANCH_STUCK_LINE = (
    "La rama {branch} no volvió al repo local; sigue en el contenedor {container}. "
    "Para traerla, desde la carpeta del proyecto: "
    "docker exec -u " + docker_command.FACTORY_USER + " {container} git -C " + docker_command.WORKSPACE_REPO
    + " bundle create " + BUNDLE_CONTAINER_PATH + " {ref} && docker cp {container}:" + BUNDLE_CONTAINER_PATH
    + " rama.bundle && git bundle verify rama.bundle && git -c " + FSCK_OPTION
    + " fetch rama.bundle {refspec}"
)
BRANCH_REJECTED_LINE = (
    "La rama {branch} no volvió al repo local: el bundle {bundle} no pasó la verificación y no se "
    "debe traer a mano; la rama sigue en el contenedor {container}."
)
TRACES_LINE = "Trazas: {path}"
NO_TRACES_LINE = "No se rescataron las trazas: {detail}"
CONTAINER_KEPT_LINE = "El contenedor {container} sigue vivo (docker rm -f {container} lo elimina)."
RESULT_FILE_LINE = "Detalle de la corrida: {path}"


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
    try:
        git(str(repo), ["rev-parse", "--verify", "--quiet", BRANCH_REF_TEMPLATE.format(branch=branch)])
    except board.BoardError:
        return None
    return BRANCH_EXISTS_MESSAGE.format(branch=branch, path=repo)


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
        outcome.report = UNEXPECTED_REPORT.format(kind=type(error).__name__)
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


def notice_lines(
    code: int, branch: str, container: str, home: BranchHome, rescued: rescue.RescueResult, result_path: Path
) -> List[str]:
    """Build the notice for the person, one line per fact.

    Args:
        code: Exit code of the launcher.
        branch: Work branch of the request.
        container: Name of the container.
        home: What happened to the branch.
        rescued: Result of the rescue.
        result_path: Where ``resultado.json`` was written.

    Returns:
        The lines to print.
    """
    ref = BRANCH_REF_TEMPLATE.format(branch=branch)
    lines = [RESULT_LINE.format(text=RESULT_TEXTS[code])]
    if home.fetched:
        lines.append(BRANCH_HOME_LINE.format(branch=branch))
    elif home.rejected:
        lines.append(BRANCH_REJECTED_LINE.format(branch=branch, bundle=home.bundle, container=container))
    elif home.exists:
        lines.append(
            BRANCH_STUCK_LINE.format(branch=branch, container=container, ref=ref, refspec=REFSPEC_TEMPLATE.format(ref=ref))
        )
    else:
        lines.append(BRANCH_MISSING_LINE.format(branch=branch))
    if rescued.path:
        lines.append(TRACES_LINE.format(path=rescued.path))
    else:
        lines.append(NO_TRACES_LINE.format(detail=rescued.message))
    if home.problem:
        lines.append(ERROR_MESSAGE.format(detail=home.problem))
    if home.problem or rescued.returncode:
        lines.append(CONTAINER_KEPT_LINE.format(container=container))
    lines.append(RESULT_FILE_LINE.format(path=result_path))
    return lines


def parse_arguments(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        argv: Arguments without the program name, or ``None`` for ``sys.argv``.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(description="Launch one request of the factory inside the sandbox.")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="project repo (default: current folder)")
    parser.add_argument("--request", type=Path, required=True, help="request JSON file")
    parser.add_argument(
        "--output-dir", type=Path, default=None, help="folder of the runs (default: <repo>/.harness/corridas)"
    )
    parser.add_argument("--image", default=sandbox_config.DEFAULT_IMAGE, help="sandbox image name")
    return parser.parse_args(argv)


def main(
    argv: Optional[Sequence[str]] = None,
    runner: Optional[experiments.CommandRunner] = None,
    environ: Optional[Mapping[str, str]] = None,
    now: Optional[Callable[[], datetime]] = None,
    clock: Optional[Callable[[], float]] = None,
    git: GitRunner = board.run_git,
) -> int:
    """Validate, launch the container, run the coordinator, bring the branch and rescue the traces.

    Args:
        argv: Command-line arguments, or ``None`` for ``sys.argv``.
        runner: Process executor; defaults to ``experiments.system_command_runner``.
        environ: Environment of the terminal; defaults to ``os.environ``.
        now: Wall clock used for the run id; defaults to ``datetime.now``.
        clock: Monotonic clock of the context; defaults to ``time.monotonic``.
        git: Host git runner; defaults to ``board.run_git``.

    Returns:
        The exit code described in the module docstring.
    """
    options = parse_arguments(argv)
    environ = os.environ if environ is None else environ
    if not environ.get(experiments.CLAUDE_TOKEN_NAME):
        print(ERROR_MESSAGE.format(detail=MISSING_TOKEN_MESSAGE.format(name=experiments.CLAUDE_TOKEN_NAME)), file=sys.stderr)
        return EXIT_USAGE
    try:
        data = json.loads(options.request.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(ERROR_MESSAGE.format(detail=UNREADABLE_REQUEST_MESSAGE.format(path=options.request, detail=error)), file=sys.stderr)
        return EXIT_USAGE
    try:
        parsed = request_module.parse_request(data)
    except request_module.RequestError as error:
        for reason in error.errors:
            print(ERROR_MESSAGE.format(detail=INVALID_REQUEST_MESSAGE.format(path=options.request, reason=reason)), file=sys.stderr)
        return EXIT_USAGE
    repo = options.repo.resolve()
    problem = check_host_repo(repo, parsed.branch, git)
    if problem:
        print(ERROR_MESSAGE.format(detail=problem), file=sys.stderr)
        return EXIT_USAGE
    run_id = run_id_for(parsed.id, (now or datetime.now)())
    container = CONTAINER_NAME_TEMPLATE.format(run_id=run_id)
    output_dir = options.output_dir or repo / sandbox_config.RESCUE_SUBDIR
    try:
        validated = sandbox_config.SandboxConfig(
            repo_path=repo,
            plugin_snapshot=repo,
            image=options.image,
            container_name=container,
            rescue_dir=output_dir,
        )
    except ValueError as error:
        print(ERROR_MESSAGE.format(detail=INVALID_CONFIG_MESSAGE.format(detail=error)), file=sys.stderr)
        return EXIT_USAGE
    run_folder = output_dir / run_id
    snapshot = run_folder / experiments.SNAPSHOT_DIR_NAME
    snapshot.mkdir(parents=True, exist_ok=True)
    board.ensure_git_exclude(str(repo))
    config = replace(validated, plugin_snapshot=snapshot)
    ctx = experiments.Context(config, runner or experiments.system_command_runner, environ, clock or time.monotonic)

    try:
        plugin_sha: Optional[str] = git(str(experiments.FACTORY_ROOT), ["rev-parse", "HEAD"]).strip()
    except board.BoardError:
        plugin_sha = None
    print(START_MESSAGE.format(run_id=run_id, container=container, repo=repo))
    failure = experiments.prepare_container(ctx, experiments.FACTORY_ROOT)
    if failure:
        print(failure, file=sys.stderr)
        print(PREPARATION_KEPT_MESSAGE.format(container=container), file=sys.stderr)
        return EXIT_INFRA

    try:
        outcome = execute_run(ctx, data, parsed.limits.total_timeout_s)
    finally:
        home = bring_branch_home(ctx, git, repo, run_folder, parsed.branch)
        rescued = rescue.rescue_container(
            config,
            run_id,
            lambda args: ctx.run_plain(args, experiments.RESCUE_TIMEOUT_S).returncode,
            close=home.problem is None,
        )
    code = exit_code_for(outcome, home, rescued)
    closed = rescued.returncode == 0 and home.problem is None
    result_path = run_folder / RESULT_FILE_NAME
    payload = {
        "run_id": run_id,
        "job_id": parsed.id,
        "branch": parsed.branch,
        "exit_code": code,
        "run_exit_code": outcome.run_code,
        "stopped_by": outcome.stopped_by,
        "report": ctx.mask(outcome.report),
        "branch_fetched": home.fetched,
        "bundle": str(home.bundle) if home.bundle else None,
        "traces": str(rescued.path) if rescued.path else None,
        "rescue": {
            "status": experiments.RESCUE_FAILED_STATUS if rescued.returncode else experiments.RESCUE_OK_STATUS,
            "detail": ctx.mask(rescued.message),
        },
        "container_kept": not closed,
        "plugin_sha": plugin_sha,
    }
    result_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if closed:
        experiments.discard_snapshot(snapshot)
    for line in notice_lines(code, parsed.branch, container, home, rescued, result_path):
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
