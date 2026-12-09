#!/usr/bin/env python3
"""Publish the work branch of a run from a new repository, in a step of its own (Phase 3, D164 to D172).

``python3 -I coordinator/publish.py --bundle <path> --remote-url <url> --base-sha <sha> --base-branch <branch>
--expected-head <sha> [--pull-request]`` reads the validated request from stdin and runs inside the container as
``root``, after ``run.py`` and with ``GH_TOKEN`` in its environment: the token never reaches an agent.

Nothing in the working clone is trusted: agents wrote there. The branch comes back through the bundle (opened
with ``O_NOFOLLOW`` and owned by the ``factory`` user, copied to a temporary folder), is fetched into a brand-new
repository with ``git_client.fetch_bundle`` (``bundle verify`` and ``transfer.fsckObjects``) and published from
there. That repository has no configuration of the clone: its only credential helper is the one of ``gh``, and
the process runs with ``GIT_CONFIG_NOSYSTEM``, ``GIT_CONFIG_GLOBAL=/dev/null`` and ``HOME`` and ``GH_CONFIG_DIR``
inside the temporary folder. The tip of the branch must be ``--expected-head`` (read on the host), then
``closing.publish_checks`` runs on the new repository and only then ``git_client.push_branch`` and, if asked,
``closing.open_pull_request``. It never merges, never forces and never pushes to a protected branch.

It writes neither ``traces.db`` nor ``board.json`` (as ``root`` it would leave files of ``root`` in the base of
``factory``): its only record is the JSON line it prints, ``{"pushed", "pr_url", "problems"}``. Exit codes: ``0``
what was asked was published, ``1`` something was not, ``2`` usage error or invalid data (nothing was launched).
"""

import argparse
import contextlib
import json
import os
import pwd
import re
import shutil
import stat
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, List, MutableMapping, Optional, Sequence, TextIO, Tuple

COORDINATOR_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(COORDINATOR_DIR)
for _folder in (
    COORDINATOR_DIR,
    os.path.join(ROOT_DIR, "board"),
    os.path.join(ROOT_DIR, "sandbox"),
    os.path.join(ROOT_DIR, "hooks", "scripts"),
):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import board  # noqa: E402
import closing  # noqa: E402
import docker_command  # noqa: E402
import gates  # noqa: E402
import git_client  # noqa: E402
import process_runner  # noqa: E402
import request as request_module  # noqa: E402
import run_log  # noqa: E402
import schema_check  # noqa: E402
import summary  # noqa: E402

EXIT_PUBLISHED = 0
EXIT_NOT_PUBLISHED = 1
EXIT_USAGE = 2
MAX_REQUEST_CHARS = 100_000
PROBLEM_LIMIT = closing.PROBLEM_LIMIT
TEMP_PREFIX = "factory-publish-"
BUNDLE_COPY_NAME = "rama.bundle"
REPO_DIR_NAME = "repo"
HOME_DIR_NAME = "home"
GH_CONFIG_DIR_NAME = "gh"
XDG_DIR_NAME = "xdg"
FULL_SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
GITHUB_NAME = r"[A-Za-z0-9_.-]+"
REMOTE_PATTERNS = tuple(
    re.compile(template.format(name=GITHUB_NAME))
    for template in (
        r"https://github\.com/({name})/({name})",
        r"git@github\.com:({name})/({name})",
        r"ssh://git@github\.com/({name})/({name})",
    )
)
GIT_SUFFIX = ".git"
DOT_NAMES = (".", "..")
REMOTE_URL_TEMPLATE = "https://github.com/{owner}/{repo}.git"
REMOTE_NAME = git_client.REMOTE_NAME
CREDENTIAL_KEY = "credential.https://github.com.helper"
CREDENTIAL_HELPER = "!gh auth git-credential"
INIT_ARGUMENTS = ["init", "--quiet", "--template="]
SYMBOLIC_REF_ARGUMENTS = ["symbolic-ref", "HEAD"]
BUNDLE_OPEN_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
COPY_MODE = "xb"

DESCRIPTION = "Publica la rama de trabajo desde un repositorio nuevo armado con el bundle (paso aparte, con GH_TOKEN)."
BUNDLE_HELP = "Bundle de la rama dentro del contenedor."
REMOTE_URL_HELP = "URL del origin (solo GitHub): se normaliza a https://github.com/<dueño>/<repo>.git."
BASE_SHA_HELP = "Commit del que partió la corrida (40 caracteres hexadecimales)."
BASE_BRANCH_HELP = "Rama contra la que se abre el PR (vacía: se publica sin PR)."
EXPECTED_HEAD_HELP = "Punta que debe tener la rama del bundle (40 caracteres hexadecimales)."
PULL_REQUEST_HELP = "Abre el PR después del push."

INVALID_REMOTE_MESSAGE = (
    "la URL del remoto no es de GitHub: use https://github.com/<dueño>/<repo>, git@github.com:<dueño>/<repo> "
    "o ssh://git@github.com/<dueño>/<repo>, sin credenciales"
)
INVALID_SHA_MESSAGE = "{option} debe tener 40 caracteres hexadecimales en minúscula"
INVALID_BUNDLE_MESSAGE = "--bundle no puede estar vacío"
REQUEST_TOO_LARGE_MESSAGE = "el pedido por stdin supera {limit} caracteres"
INVALID_JSON_MESSAGE = "el pedido por stdin no es JSON válido: {detail}"
INVALID_REQUEST_MESSAGE = "pedido inválido: {detail}"
INVALID_BASE_BRANCH_MESSAGE = "--base-branch inválida: {detail}"
BUNDLE_NOT_REGULAR_MESSAGE = git_client.BUNDLE_NOT_REGULAR_MESSAGE
BUNDLE_OPEN_FAILED_MESSAGE = "no se pudo abrir el bundle {path}: {error}"
BUNDLE_OWNER_MESSAGE = "el bundle {path} no es del usuario de la fábrica"
TIP_MISMATCH_MESSAGE = "La punta de la rama en el bundle es {actual} y se esperaba {expected}."
NO_SUMMARY_BODY = "La rama no trae el resumen de la tarea (docs/tareas); revise sus commits."
STEP_PREPARE = "la preparación del repositorio de publicación"
STEP_SNAPSHOT = "la foto del repositorio de publicación"
STEP_TIP = "la lectura de la punta de la rama"
STEP_CHECKS = "la compuerta de publicación"
STEP_PUSH = "el push de la rama"
STEP_PULL_REQUEST = "la apertura del PR"


class PublishError(Exception):
    """The bundle cannot be used; the message is in Spanish and it is shown to the person."""


@dataclass(frozen=True)
class PublishInputs:
    """What to publish, all of it validated and read on the host (never from files of the container).

    Attributes:
        request: The validated request.
        bundle: Path of the bundle inside the container (not trusted).
        remote_url: URL of ``origin``.
        base_sha: Commit the run started from.
        base_branch: Branch the PR targets, or ``None`` if it is not known.
        expected_head: The commit the branch must end at.
        pull_request: Whether to open the PR after the push.
    """

    request: request_module.Request
    bundle: str
    remote_url: str
    base_sha: str
    base_branch: Optional[str]
    expected_head: str
    pull_request: bool


def factory_uid() -> int:
    """Return the uid of the ``factory`` user, the owner the bundle must have."""
    return pwd.getpwnam(docker_command.FACTORY_USER).pw_uid


@contextlib.contextmanager
def temporary_folder() -> Iterator[str]:
    """Create a temporary folder and remove it on exit, also if the block raises."""
    folder = tempfile.mkdtemp(prefix=TEMP_PREFIX)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@dataclass(frozen=True)
class PublishTools:
    """The borders of the step, replaced in tests so nothing real runs.

    Attributes:
        git: Module with ``snapshot``, ``changed_paths`` and ``merges`` (for ``closing.publish_checks``).
        run_git: Runs ``git -C <root> <args>`` and returns its output.
        runner: Process runner for ``git push`` and ``gh``.
        environ: Environment of this process; the isolated variables are set on it before anything is launched.
        factory_uid: Returns the uid the bundle must belong to.
        temp_folder: Context manager that yields the temporary folder.
    """

    git: Any = git_client
    run_git: Callable[[str, List[str]], str] = board.run_git
    runner: process_runner.ProcessRunner = process_runner.run_process
    environ: MutableMapping[str, str] = field(default_factory=lambda: os.environ)
    factory_uid: Callable[[], int] = factory_uid
    temp_folder: Callable[[], Any] = temporary_folder


@dataclass(frozen=True)
class PublishReport:
    """What the step did.

    Attributes:
        pushed: Whether the branch was pushed.
        pr_url: URL of the pull request, or ``None``.
        problems: Why something asked for was not done, one line each.
    """

    pushed: bool
    pr_url: Optional[str]
    problems: Tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Whether everything that was asked for was done."""
        return self.pushed and not self.problems


def github_remote_url(text: str) -> str:
    """Normalize the URL of a GitHub remote to ``https://github.com/<owner>/<repo>.git``.

    Args:
        text: ``https://github.com/<owner>/<repo>``, ``git@github.com:<owner>/<repo>`` or
            ``ssh://git@github.com/<owner>/<repo>``, each with an optional ``.git``.

    Returns:
        The normalized URL.

    Raises:
        ValueError: If it is another host or form, has credentials, a port, an extra path or a ``.``/``..`` name.
    """
    for pattern in REMOTE_PATTERNS:
        match = pattern.fullmatch(text)
        if match is None:
            continue
        owner, repo = match.groups()
        repo = repo.removesuffix(GIT_SUFFIX)
        if repo and owner not in DOT_NAMES and repo not in DOT_NAMES:
            return REMOTE_URL_TEMPLATE.format(owner=owner, repo=repo)
    raise ValueError(INVALID_REMOTE_MESSAGE)


def isolated_environment(folder: str) -> dict:
    """Return the variables that cut the process off from every git or ``gh`` configuration outside ``folder``.

    No variable is read by name here (``S-02``): the result is only added to the environment.

    Args:
        folder: The temporary folder of the step.

    Returns:
        ``GIT_CONFIG_NOSYSTEM``, ``GIT_CONFIG_GLOBAL``, ``GIT_TERMINAL_PROMPT``, ``HOME``, ``GH_CONFIG_DIR`` and
        ``XDG_CONFIG_HOME``.
    """
    return {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "HOME": os.path.join(folder, HOME_DIR_NAME),
        "GH_CONFIG_DIR": os.path.join(folder, GH_CONFIG_DIR_NAME),
        "XDG_CONFIG_HOME": os.path.join(folder, XDG_DIR_NAME),
    }


def copy_bundle(
    source: str, destination: str, owner_uid: int, fstat: Callable[[int], Any] = os.fstat,
) -> None:
    """Copy a bundle that an agent could have touched, refusing links and files that are not the factory's.

    The file is opened with ``O_NOFOLLOW`` (and ``O_NONBLOCK``, so a named pipe cannot hang the open) and
    inspected through the open descriptor, so nothing can change between the check and the read.

    Args:
        source: Bundle path inside the container.
        destination: Where the copy goes (it must not exist).
        owner_uid: The uid the bundle must belong to (a hard link to a file of ``root`` does not pass).
        fstat: Returns the status of a descriptor; replaced in tests.

    Raises:
        PublishError: If it cannot be opened, is a link, is not a regular file or has another owner.
    """
    try:
        descriptor = os.open(source, BUNDLE_OPEN_FLAGS)
    except OSError as error:
        raise PublishError(BUNDLE_OPEN_FAILED_MESSAGE.format(path=source, error=error.strerror)) from error
    try:
        status = fstat(descriptor)
        if not stat.S_ISREG(status.st_mode):
            raise PublishError(BUNDLE_NOT_REGULAR_MESSAGE.format(path=source))
        if status.st_uid != owner_uid:
            raise PublishError(BUNDLE_OWNER_MESSAGE.format(path=source))
    except BaseException:
        os.close(descriptor)
        raise
    with os.fdopen(descriptor, "rb") as handle, open(destination, COPY_MODE) as target:
        shutil.copyfileobj(handle, target)


def prepare_publish_repo(
    folder: str, bundle: str, branch: str, remote_url: str, git: Callable[[str, List[str]], str] = board.run_git,
) -> str:
    """Build the repository the branch is published from, without any file of the branch on disk.

    Args:
        folder: Temporary folder; the repository is created inside it.
        bundle: Copy of the bundle (not trusted: ``fetch_bundle`` verifies it).
        branch: Work branch contained in the bundle.
        remote_url: URL of ``origin`` (already validated).
        git: Runs ``git -C <root> <args>``.

    Returns:
        The path of the new repository: ``HEAD`` points at the branch, there is no checkout, ``origin`` is the
        URL and the only configuration is the credential helper of ``gh``.

    Raises:
        git_client.GitError: If the bundle is rejected or the fetch fails.
        board.BoardError: If another git command fails.
    """
    repo = os.path.join(folder, REPO_DIR_NAME)
    os.mkdir(repo)
    git(repo, INIT_ARGUMENTS)
    git_client.fetch_bundle(repo, bundle, branch, git)
    git(repo, [*SYMBOLIC_REF_ARGUMENTS, git_client.HEADS_PREFIX + branch])
    git(repo, ["remote", "add", REMOTE_NAME, remote_url])
    git(repo, ["config", "--local", CREDENTIAL_KEY, CREDENTIAL_HELPER])
    return repo


def _step(problems: List[str], step: str, call: Callable[..., Any], *arguments: Any) -> Any:
    """Return ``call(*arguments)``; an ``Exception`` becomes a one-line problem and the result is ``None``.

    ``KeyboardInterrupt`` and ``SystemExit`` go through.
    """
    try:
        return call(*arguments)
    except Exception as error:
        problems.append(closing.STEP_FAILED_MESSAGE.format(step=step, error=run_log.one_line(error, PROBLEM_LIMIT)))
        return None


def _prepare(folder: str, inputs: PublishInputs, tools: PublishTools) -> str:
    """Copy the bundle and build the repository; return its path."""
    local = os.path.join(folder, BUNDLE_COPY_NAME)
    copy_bundle(inputs.bundle, local, tools.factory_uid())
    return prepare_publish_repo(folder, local, inputs.request.branch, inputs.remote_url, tools.run_git)


def _summary_body(repo: str, inputs: PublishInputs, tools: PublishTools) -> str:
    """Return the summary committed in the branch, cleaned and trimmed, or the fixed text if there is none."""
    path = summary.summary_path(inputs.request)
    try:
        text = tools.run_git(repo, ["show", f"{inputs.expected_head}:{path}"])
    except (board.BoardError, ValueError):
        return NO_SUMMARY_BODY
    return run_log.clean_text(text, summary.SUMMARY_LIMIT)


def publish(inputs: PublishInputs, tools: PublishTools) -> PublishReport:
    """Publish the branch of the bundle and, if asked, open the pull request.

    It never raises an ``Exception`` and never merges: each step that fails leaves a one-line problem and the
    steps after it do not run. The temporary folder is removed on every exit.

    Args:
        inputs: What to publish.
        tools: The borders of the step.

    Returns:
        What was done and the problems of what was not.
    """
    problems: List[str] = []
    branch = inputs.request.branch
    with tools.temp_folder() as folder:
        tools.environ.update(isolated_environment(folder))
        repo = _step(problems, STEP_PREPARE, _prepare, folder, inputs, tools)
        if repo is None:
            return PublishReport(False, None, tuple(problems))
        photo = _step(problems, STEP_SNAPSHOT, tools.git.snapshot, repo)
        tip = _step(
            problems, STEP_TIP, tools.run_git, repo, ["rev-parse", "--verify", git_client.HEADS_PREFIX + branch],
        )
        if photo is None or tip is None:
            return PublishReport(False, None, tuple(problems))
        if tip.strip() != inputs.expected_head:
            problems.append(TIP_MISMATCH_MESSAGE.format(
                actual=tip.strip()[:gates.SHORT_SHA_LENGTH], expected=inputs.expected_head[:gates.SHORT_SHA_LENGTH],
            ))
            return PublishReport(False, None, tuple(problems))
        checks = _step(
            problems, STEP_CHECKS, closing.publish_checks, inputs.request, inputs.base_sha, photo.config_digest,
            repo, inputs.expected_head, tools.git,
        )
        if checks is None:
            return PublishReport(False, None, tuple(problems))
        if checks.outcome != gates.OUTCOME_PASS:
            reasons = run_log.one_line(gates.REASON_SEPARATOR.join(checks.reasons), PROBLEM_LIMIT)
            problems.append(closing.PUBLISH_BLOCKED_MESSAGE.format(reasons=reasons))
            return PublishReport(False, None, tuple(problems))
        pushed = _step(problems, STEP_PUSH, git_client.push_branch, repo, branch, closing.PUBLISH_TIMEOUT_S, tools.runner)
        if pushed is None:
            return PublishReport(False, None, tuple(problems))
        if not pushed.pushed:
            problems.append(pushed.reason)
            return PublishReport(False, None, tuple(problems))
        url = None
        if inputs.pull_request and not inputs.base_branch:
            problems.append(closing.NO_BASE_BRANCH_MESSAGE)
        elif inputs.pull_request:
            opened = _step(
                problems, STEP_PULL_REQUEST, closing.open_pull_request, inputs.request, inputs.base_branch,
                _summary_body(repo, inputs, tools), repo, closing.PUBLISH_TIMEOUT_S, tools.runner,
            )
            if opened is not None:
                url = opened[0]
                problems.extend(opened[1])
        return PublishReport(True, url, tuple(problems))


def render_report(report: PublishReport) -> dict:
    """Return the JSON document of the report; every problem is masked, on one line and trimmed."""
    return {
        "pushed": report.pushed,
        "pr_url": report.pr_url,
        "problems": [run_log.one_line(problem, PROBLEM_LIMIT) for problem in report.problems],
    }


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("--bundle", required=True, help=BUNDLE_HELP)
    parser.add_argument("--remote-url", required=True, help=REMOTE_URL_HELP)
    parser.add_argument("--base-sha", required=True, help=BASE_SHA_HELP)
    parser.add_argument("--base-branch", default="", help=BASE_BRANCH_HELP)
    parser.add_argument("--expected-head", required=True, help=EXPECTED_HEAD_HELP)
    parser.add_argument("--pull-request", action="store_true", help=PULL_REQUEST_HELP)
    return parser


def read_inputs(options: argparse.Namespace, stdin: TextIO) -> PublishInputs:
    """Read the request from ``stdin`` once and validate every input before anything is launched.

    Args:
        options: Parsed command line.
        stdin: Where the request document comes from (the host validated it first).

    Returns:
        The validated inputs.

    Raises:
        ValueError: With a Spanish message if anything is invalid.
    """
    if not options.bundle:
        raise ValueError(INVALID_BUNDLE_MESSAGE)
    for option, value in (("--base-sha", options.base_sha), ("--expected-head", options.expected_head)):
        if not FULL_SHA_PATTERN.fullmatch(value):
            raise ValueError(INVALID_SHA_MESSAGE.format(option=option))
    remote_url = github_remote_url(options.remote_url)
    if options.base_branch:
        try:
            git_client.check_branch_name(options.base_branch)
        except git_client.GitError as error:
            raise ValueError(INVALID_BASE_BRANCH_MESSAGE.format(detail=error)) from error
    text = stdin.read(MAX_REQUEST_CHARS + 1)
    if len(text) > MAX_REQUEST_CHARS:
        raise ValueError(REQUEST_TOO_LARGE_MESSAGE.format(limit=MAX_REQUEST_CHARS))
    try:
        data = json.loads(text, parse_constant=schema_check.reject_constant)
    except (ValueError, RecursionError) as error:
        raise ValueError(INVALID_JSON_MESSAGE.format(detail=error)) from error
    try:
        parsed = request_module.parse_request(data)
    except request_module.RequestError as error:
        raise ValueError(INVALID_REQUEST_MESSAGE.format(detail=error)) from error
    return PublishInputs(
        request=parsed, bundle=options.bundle, remote_url=remote_url, base_sha=options.base_sha,
        base_branch=options.base_branch or None, expected_head=options.expected_head,
        pull_request=options.pull_request,
    )


def main(
    argv: Optional[Sequence[str]] = None,
    stdin: Optional[TextIO] = None,
    environ: Optional[MutableMapping[str, str]] = None,
) -> int:
    """Run the step: validate, publish and print one JSON line.

    Args:
        argv: Command-line arguments, or ``None`` for ``sys.argv``.
        stdin: Where the request comes from; defaults to ``sys.stdin``.
        environ: Environment the isolated variables are set on; defaults to ``os.environ``.

    Returns:
        ``0`` if what was asked was published, ``1`` if not, ``2`` for a usage error.
    """
    options = build_parser().parse_args(argv)
    try:
        inputs = read_inputs(options, sys.stdin if stdin is None else stdin)
    except ValueError as error:
        print(error, file=sys.stderr)
        return EXIT_USAGE
    tools = PublishTools() if environ is None else PublishTools(environ=environ)
    report = publish(inputs, tools)
    print(json.dumps(render_report(report), ensure_ascii=False))
    return EXIT_PUBLISHED if report.ok else EXIT_NOT_PUBLISHED


if __name__ == "__main__":
    sys.exit(main())
