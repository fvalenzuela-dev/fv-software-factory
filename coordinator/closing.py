"""What the coordinator publishes when a run ends: the checks before a push and the pull request.

``publish_checks`` decides whether the branch may be published (D104, D112); ``pull_request_args``,
``check_arguments`` and ``open_pull_request`` open the PR with ``gh``. Every command is an argument list
(never a shell), every value that came from a person or an agent is one ``--option=value`` token or goes by
stdin, and ``check_arguments`` refuses any ``merge`` or force-like token before something is launched (D111):
a merge is always a person's decision. The processes run with ``process_runner.run_process`` and inherit the
environment; nobody reads ``GH_TOKEN`` here (``S-02``). Whatever ``gh`` or git print is cleaned by
``run_log.one_line`` before it reaches a message (``S-01``).

The messages a person reads are in Spanish; identifiers and docstrings are in English.
"""

import re
from typing import Any, List, Optional, Sequence, Tuple

import board
import gates
import git_client
import process_runner
import request as request_module
import run_log

GATE_PUBLISH_CHECKS = "publish_checks"
PUBLISH_CHECKED = "rama de trabajo, configuración de git, rutas prohibidas, merges y HEAD esperado"
PUBLISH_TIMEOUT_S = 120
PR_TITLE_LIMIT = 200
PR_ERROR_LIMIT = 300
HEAD_REFERENCE = "HEAD"
PR_FOOTER = "\n\nAbierto por la fábrica: revíselo y únalo a mano.\n"
PR_URL_PATTERN = re.compile(r"https://[A-Za-z0-9.-]+/[^/\s]+/[^/\s]+/pull/\d+")
PR_TITLE_TEMPLATE = "{job_id}: {title}"
OPTION_TEMPLATE = "--{name}={value}"
MERGE_TOKEN = "merge"
FORBIDDEN_OPTIONS = ("--force", "-f", "--auto", "--admin", "--mirror", "--all", "--tags", "--delete", "-d")
GH_COMMAND = "gh"
GH_SUBCOMMANDS = ["pr", "create"]
GH_COMMAND_PREFIX = [GH_COMMAND, *GH_SUBCOMMANDS]
BODY_FROM_STDIN = ["--body-file", "-"]
COMMAND_PREVIEW_TOKENS = 3
LAST_LINE_INDEX = -1

BRANCH_MISMATCH_MESSAGE = "La rama actual es '{current}' y la del pedido es '{expected}'."
BRANCH_PROTECTED_MESSAGE = "La rama actual '{branch}' es protegida."
NO_START_DIGEST_MESSAGE = "No hay foto inicial de la configuración de git."
CONFIG_CHANGED_MESSAGE = "La configuración de git cambió desde el inicio de la corrida."
HEAD_MISMATCH_MESSAGE = "HEAD es {actual} y se esperaba {expected}."
MERGES_MESSAGE = "La rama tiene commits de merge: {shas}."
GIT_UNREADABLE_MESSAGE = "No se pudo leer git: {error}"
SHA_SEPARATOR = ", "
FORBIDDEN_TOKEN_MESSAGE = "forbidden argument: {token}"
NOT_PR_CREATE_MESSAGE = "only 'gh pr create' is allowed, got: {command}"
INVALID_BASE_MESSAGE = "invalid base branch: {error}"
PR_NOT_OPENED_MESSAGE = "No se pudo abrir el PR: {error}"
PR_UNAVAILABLE_MESSAGE = "gh no está disponible."
PR_TIMEOUT_MESSAGE = "Se agotó el tiempo de gh pr create."
PR_FAILED_MESSAGE = "gh pr create falló (código {code}): {detail}"
NO_URL_MESSAGE = "gh pr create no devolvió la URL del PR."


def _attempt(reasons: List[str], call: Any, *arguments: Any) -> Any:
    """Return ``call(*arguments)``; a ``GitError`` becomes a reason and the result is ``None``."""
    try:
        return call(*arguments)
    except git_client.GitError as error:
        reasons.append(GIT_UNREADABLE_MESSAGE.format(error=run_log.one_line(error, PR_ERROR_LIMIT)))
        return None


def _photo_reasons(
    photo: git_client.RepoSnapshot, request: request_module.Request, start_config_digest: Optional[str],
    expected_head: str,
) -> List[str]:
    """Return what is wrong in the photo of the repository: branch, configuration and ``HEAD``."""
    reasons = []
    if photo.branch != request.branch:
        reasons.append(BRANCH_MISMATCH_MESSAGE.format(current=photo.branch, expected=request.branch))
    if photo.branch in board.PROTECTED_BRANCHES:
        reasons.append(BRANCH_PROTECTED_MESSAGE.format(branch=photo.branch))
    if start_config_digest is None:
        reasons.append(NO_START_DIGEST_MESSAGE)
    elif start_config_digest != photo.config_digest:
        reasons.append(CONFIG_CHANGED_MESSAGE)
    if photo.head != expected_head:
        reasons.append(HEAD_MISMATCH_MESSAGE.format(
            actual=photo.head[:gates.SHORT_SHA_LENGTH], expected=expected_head[:gates.SHORT_SHA_LENGTH],
        ))
    return reasons


def publish_checks(
    request: request_module.Request,
    base_sha: str,
    start_config_digest: Optional[str],
    root: str,
    expected_head: str,
    git: Any = git_client,
) -> gates.GateResult:
    """Decide whether the working branch may be published (D104, D112).

    It fails, with every reason, if the current branch is not the one of the request or is protected, the git
    configuration differs from the photo taken before the run (or there is none), ``<base>..HEAD`` changes a
    forbidden path (``.harness/``, ``.git``, a secret of ``S-01``, a link or a submodule) or has a merge,
    ``HEAD`` is not ``expected_head`` or git cannot be read. A git error never passes.

    Args:
        request: The validated request.
        base_sha: Commit the run started from.
        start_config_digest: Digest of the git configuration before the run, or ``None`` if there is none.
        root: Repository root.
        expected_head: The commit that must be published (the summary commit, or the last one reviewed).
        git: Module with ``snapshot``, ``changed_paths`` and ``merges`` (replaced in tests).

    Returns:
        A ``publish_checks`` gate: ``pass`` or ``fail``.
    """
    reasons: List[str] = []
    photo = _attempt(reasons, git.snapshot, root)
    if photo is not None:
        reasons += _photo_reasons(photo, request, start_config_digest, expected_head)
    changes = _attempt(reasons, git.changed_paths, root, base_sha)
    if changes is not None:
        reasons += gates.check_paths(changes, None).reasons
    merges = _attempt(reasons, git.merges, root, base_sha, HEAD_REFERENCE)
    if merges:
        reasons.append(MERGES_MESSAGE.format(shas=SHA_SEPARATOR.join(sha[:gates.SHORT_SHA_LENGTH] for sha in merges)))
    outcome = gates.OUTCOME_FAIL if reasons else gates.OUTCOME_PASS
    return gates.GateResult(
        name=GATE_PUBLISH_CHECKS, outcome=outcome, reasons=tuple(reasons), checked=PUBLISH_CHECKED,
    )


def check_arguments(args: Sequence[str]) -> None:
    """Refuse a command that merges, forces, mirrors or deletes (D111). Tokens are compared, not substrings.

    A token fails if it is exactly ``merge`` or is, or starts with, a forbidden option. The words inside a
    value are fine: ``--title=fusionar merge`` and ``--head=feature/merge-x`` are accepted. A ``gh``
    command must be ``gh pr create``.

    Args:
        args: The command that is about to be launched.

    Raises:
        ValueError: If a token is forbidden or a ``gh`` command is not ``gh pr create``.
    """
    for token in args:
        if token == MERGE_TOKEN or token.startswith(FORBIDDEN_OPTIONS):
            raise ValueError(FORBIDDEN_TOKEN_MESSAGE.format(token=token))
    if args and args[0] == GH_COMMAND and list(args[:len(GH_COMMAND_PREFIX)]) != GH_COMMAND_PREFIX:
        raise ValueError(NOT_PR_CREATE_MESSAGE.format(command=" ".join(args[:COMMAND_PREVIEW_TOKENS])))


def pull_request_args(request: request_module.Request, base_branch: str) -> List[str]:
    """Return the ``gh pr create`` command: every value is one ``--option=value`` token and the body is stdin.

    Args:
        request: The validated request (its title is text of a person: one line, masked and trimmed).
        base_branch: Branch the PR targets; it may be a protected one, since it is not a push target.

    Returns:
        The argument list for ``process_runner.run_process``.

    Raises:
        ValueError: If ``base_branch`` is empty or malformed.
    """
    try:
        git_client.check_branch_name(base_branch)
    except git_client.GitError as error:
        raise ValueError(INVALID_BASE_MESSAGE.format(error=error))
    title = run_log.one_line(PR_TITLE_TEMPLATE.format(job_id=request.id, title=request.title), PR_TITLE_LIMIT)
    return [
        *GH_COMMAND_PREFIX,
        OPTION_TEMPLATE.format(name="base", value=base_branch),
        OPTION_TEMPLATE.format(name="head", value=request.branch),
        OPTION_TEMPLATE.format(name="title", value=title),
        *BODY_FROM_STDIN,
    ]


def _pull_request_url(stdout: str) -> Optional[str]:
    """Return the last line of ``gh`` output if it is exactly a pull request URL, else ``None``."""
    lines = stdout.strip().splitlines()
    if not lines:
        return None
    last = lines[LAST_LINE_INDEX].strip()
    return last if PR_URL_PATTERN.fullmatch(last) else None


def open_pull_request(
    request: request_module.Request,
    base_branch: str,
    body: str,
    root: str,
    timeout_s: float,
    runner: process_runner.ProcessRunner = process_runner.run_process,
) -> Tuple[Optional[str], Tuple[str, ...]]:
    """Open the pull request with ``gh``, sending the summary by stdin; it never merges.

    Args:
        request: The validated request.
        base_branch: Branch the PR targets.
        body: The summary text (it goes by stdin, never as an argument), followed by ``PR_FOOTER``.
        root: Repository root, where ``gh`` runs.
        timeout_s: Seconds before ``gh`` is stopped.
        runner: Process runner (replaced in tests).

    Returns:
        ``(url, ())`` when ``gh`` printed a URL in its last line, or ``(None, (reason,))`` with a one-line
        masked reason in Spanish; it does not raise.
    """
    try:
        args = pull_request_args(request, base_branch)
        check_arguments(args)
        outcome = runner(args, cwd=root, stdin=body + PR_FOOTER, timeout_s=timeout_s, env=None)
    except ValueError as error:
        return None, (PR_NOT_OPENED_MESSAGE.format(error=run_log.one_line(error, PR_ERROR_LIMIT)),)
    if outcome.timed_out:
        return None, (PR_TIMEOUT_MESSAGE,)
    if outcome.returncode == process_runner.COMMAND_NOT_FOUND_CODE:
        return None, (PR_UNAVAILABLE_MESSAGE,)
    if outcome.returncode != 0:
        detail = run_log.one_line(outcome.stderr, PR_ERROR_LIMIT)
        return None, (PR_FAILED_MESSAGE.format(code=outcome.returncode, detail=detail),)
    url = _pull_request_url(outcome.stdout)
    if url is None:
        return None, (NO_URL_MESSAGE,)
    return url, ()
