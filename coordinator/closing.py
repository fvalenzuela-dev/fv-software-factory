"""How the coordinator closes a run: the summary, the push, the pull request, ``close`` and the totals.

``close_run`` does it all in one call and never raises an ``Exception`` (D101, D116): it writes and commits
the summary, publishes the branch when the ending allows it (D103), opens the pull request only for an
accepted run (D102), closes the job in ``board.json`` and records the totals. A failed publication never
changes the result (D105): it is a problem in the outcome and a gate in the trace.

``publish_checks`` decides whether the branch may be published (D104, D112); ``pull_request_args`` and
``open_pull_request`` open the PR with ``gh``. Every command is an argument list (never a shell), every
value that came from a person or an agent is one ``--option=value`` token or goes by stdin, and
``command_guard.check_arguments`` (re-exported here) refuses any ``merge`` or force-like token before
something is launched (D111): a merge is always a person's decision. The processes run with
``process_runner.run_process`` and inherit the environment without reading any variable by name (``S-02``). Whatever ``gh`` or git print is cleaned by
``run_log.one_line`` before it reaches a message (``S-01``).

The messages a person reads are in Spanish; identifiers and docstrings are in English.
"""

import datetime
import os
import re
import stat
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import board
import board_client
import briefs
import command_guard
import gates
import git_client
import process_runner
import request as request_module
import run_log
import spending
import summary
import versioning
from command_guard import check_arguments  # noqa: F401  (re-exported; open_pull_request calls it by this name)

GATE_PUBLISH_CHECKS = "publish_checks"
PUBLISH_CHECKED = "rama de trabajo, configuración de git, rutas prohibidas, merges y HEAD esperado"
PUBLISH_TIMEOUT_S = 120
PR_TITLE_LIMIT = 200
PR_ERROR_LIMIT = 300
PR_CLOSES_TEMPLATE = "\n\nCloses #{issue}"
PR_FOOTER = "\n\nAbierto por la fábrica: revíselo y únalo a mano.\n"
PR_URL_PATTERN = re.compile(r"https://[A-Za-z0-9.-]+/[^/\s]+/[^/\s]+/pull/\d+")
PR_TITLE_TEMPLATE = "{job_id}: {title}"
OPTION_TEMPLATE = "--{name}={value}"
BODY_FROM_STDIN = ["--body-file", "-"]
LAST_LINE_INDEX = -1
LIST_URL_QUERY = ".[].url"

BRANCH_MISMATCH_MESSAGE = "La rama actual es '{current}' y la del pedido es '{expected}'."
BRANCH_PROTECTED_MESSAGE = "La rama actual '{branch}' es protegida."
NO_START_DIGEST_MESSAGE = "No hay foto inicial de la configuración de git."
CONFIG_CHANGED_MESSAGE = "La configuración de git cambió desde el inicio de la corrida."
HEAD_MISMATCH_MESSAGE = "HEAD es {actual} y se esperaba {expected}."
MERGES_MESSAGE = "La rama tiene commits de merge: {shas}."
GIT_UNREADABLE_MESSAGE = "No se pudo leer git: {error}"
SHA_SEPARATOR = ", "
INVALID_BASE_MESSAGE = "invalid base branch: {error}"
REWRITTEN_MESSAGE = "La punta inicial de la rama continuada ya no es ancestro de HEAD (historia reescrita): {shas}."
LIST_NOT_RUN_MESSAGE = "No se pudo buscar el PR abierto: {error}"
LIST_TIMEOUT_MESSAGE = "Se agotó el tiempo de gh pr list."
LIST_FAILED_MESSAGE = "gh pr list falló (código {code}): {detail}"
LIST_NO_URL_MESSAGE = "gh pr list no devolvió la URL de un PR."
SAME_BRANCH_MESSAGE = "El PR apuntaría a la propia rama '{branch}'; no se abre ninguno."
PR_NOT_OPENED_MESSAGE = "No se pudo abrir el PR: {error}"
PR_UNAVAILABLE_MESSAGE = "gh no está disponible."
PR_TIMEOUT_MESSAGE = "Se agotó el tiempo de gh pr create."
PR_FAILED_MESSAGE = "gh pr create falló (código {code}): {detail}"
NO_URL_MESSAGE = "gh pr create no devolvió la URL del PR."
PR_OUTCOME_MESSAGES = command_guard.OutcomeMessages(
    timeout=PR_TIMEOUT_MESSAGE, unavailable=PR_UNAVAILABLE_MESSAGE, failed=PR_FAILED_MESSAGE,
)
LIST_OUTCOME_MESSAGES = command_guard.OutcomeMessages(
    timeout=LIST_TIMEOUT_MESSAGE, unavailable=PR_UNAVAILABLE_MESSAGE, failed=LIST_FAILED_MESSAGE,
)

PHASE_CLOSING = "closing"
GATE_SUMMARY_COMMIT = "summary_commit"
GATE_PUSH = "push"
GATE_PULL_REQUEST = "pull_request"
TRACE_STEP_SUMMARY = "summary"
TRACE_STEP_SUMMARY_COMMIT = "summary_commit"
TRACE_STEP_VERSION_COMMIT = "version_commit"
TRACE_STEP_PUSH = "push"
TRACE_STEP_PULL_REQUEST = "pull_request"
SUMMARY_COMMIT_CHECKED = "commit del resumen en la rama de trabajo"
PUSH_CHECKED = "git push de la rama de trabajo a origin"
PULL_REQUEST_CHECKED = "gh pr create con el resumen como cuerpo"
SUMMARY_COMMIT_TEMPLATE = "docs{scope}: resumen de la tarea"
GATE_VERSION_BUMP = "version_bump"
VERSION_BUMP_CHECKED = "versión del manifiesto y CHANGELOG.md al día en la rama de trabajo"
VERSION_COMMIT_TEMPLATE = "chore{scope}: versión {version}"
VERSION_NOT_BUMPED_MESSAGE = "No se subió la versión: {reason}"
UNREADABLE_LOCKFILE_MESSAGE = "no se pudo leer con confianza (enlace, demasiado grande o no UTF-8)"
MAX_VERSION_FILE_BYTES = 1_000_000
DATE_FORMAT = "%Y-%m-%d"
REPORT_VERSION = "Versión: {version}"
PROBLEM_LIMIT = 500
TEMP_PREFIX = ".version-"
CLOSE_RESULT_BY_ENDING = {
    board.RESULT_APPROVED: board.RESULT_APPROVED,
    summary.RESULT_NOT_ACCEPTED: board.RESULT_ESCALATED,
    board.RESULT_STOPPED: board.RESULT_STOPPED,
}

STEP_FAILED_MESSAGE = "Falló {step}: {error}"
STEP_PHASE = "el aviso de la fase de cierre"
STEP_COMMITS = "la lectura de los commits"
STEP_CHANGES = "la lectura de los archivos cambiados"
STEP_MODIFIED_TESTS = "la lectura de las pruebas existentes modificadas"
STEP_RENDER = "el armado del resumen"
STEP_WRITE = "la escritura del resumen"
STEP_COMMIT = "el commit del resumen"
STEP_VERSION = "la subida de la versión"
STEP_CHECKS = "la compuerta de publicación"
STEP_GATE = "el registro de una compuerta"
STEP_PUSH = "el push de la rama"
STEP_PULL_REQUEST = "la apertura del PR"
STEP_BOARD_TRACE = "el registro del error de board.py"
STEP_CLOSE = "el cierre del trabajo en board.json"
STEP_TOTALS = "el registro de los totales"
PUBLISH_BLOCKED_MESSAGE = "No se publicó la rama: {reasons}"
NO_BASE_BRANCH_MESSAGE = "No se abrió el PR: no se conoce la rama base."
UNKNOWN_RESULT_MESSAGE = "No se cerró el trabajo: el resultado '{result}' no tiene equivalente en el tablero."

REPORT_RESULT = "Resultado: {result}"
REPORT_REASON = "Motivo: {reason}"
REPORT_BRANCH = "Rama: {branch}"
REPORT_PUBLISHED = "Publicada: {answer}"
REPORT_PULL_REQUEST = "PR: {url}"
REPORT_SUMMARY = "Resumen: {path}"
REPORT_SPENT = "Gasto: {spent}"
REPORT_PROBLEM = "Problema: {problem}"
ANSWER_YES = "sí"
ANSWER_NO = "no"
NO_PULL_REQUEST_TEXT = "sin PR"
NO_SUMMARY_TEXT = "no se escribió"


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
    ``HEAD`` is not ``expected_head`` or git cannot be read. In a correction run it also fails if ``base_sha``
    (the tip of the continued branch) is no longer an ancestor of ``expected_head``. A git error never passes.

    Args:
        request: The validated request.
        base_sha: Commit the run started from.
        start_config_digest: Digest of the git configuration before the run, or ``None`` if there is none.
        root: Repository root.
        expected_head: The commit that must be published (the summary commit, or the last one reviewed).
        git: Module with ``snapshot``, ``changed_paths``, ``merges`` and, for a correction run, ``rewritten``
            (replaced in tests).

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
    merges = _attempt(reasons, git.merges, root, base_sha, expected_head)
    if merges:
        reasons.append(MERGES_MESSAGE.format(shas=SHA_SEPARATOR.join(sha[:gates.SHORT_SHA_LENGTH] for sha in merges)))
    if request.is_correction:
        lost = _attempt(reasons, git.rewritten, root, base_sha, expected_head)
        if lost:
            reasons.append(REWRITTEN_MESSAGE.format(shas=SHA_SEPARATOR.join(sha[:gates.SHORT_SHA_LENGTH] for sha in lost)))
    outcome = gates.OUTCOME_FAIL if reasons else gates.OUTCOME_PASS
    return gates.GateResult(
        name=GATE_PUBLISH_CHECKS, outcome=outcome, reasons=tuple(reasons), checked=PUBLISH_CHECKED,
    )


def pull_request_body(request: request_module.Request, body: str) -> str:
    """Return the text sent to ``gh`` by stdin: the summary, the issue link if any, and the footer.

    Args:
        request: The validated request; its ``issue`` adds a ``Closes #<n>`` line.
        body: The summary text.

    Returns:
        ``body`` followed by ``Closes #<n>`` (only with an issue) and ``PR_FOOTER``.
    """
    closes = "" if request.issue is None else PR_CLOSES_TEMPLATE.format(issue=request.issue)
    return body + closes + PR_FOOTER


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
        *command_guard.GH_COMMAND_PREFIX,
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


def _clean_pr_error(text: str) -> str:
    """Return ``gh`` error text as one masked line of at most ``PR_ERROR_LIMIT`` characters."""
    return run_log.one_line(text, PR_ERROR_LIMIT)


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
        outcome = runner(args, cwd=root, stdin=pull_request_body(request, body), timeout_s=timeout_s, env=None)
    except ValueError as error:
        return None, (PR_NOT_OPENED_MESSAGE.format(error=run_log.one_line(error, PR_ERROR_LIMIT)),)
    problem = command_guard.outcome_problem(outcome, PR_OUTCOME_MESSAGES, _clean_pr_error)
    if problem is not None:
        return None, (problem,)
    url = _pull_request_url(outcome.stdout)
    if url is None:
        return None, (NO_URL_MESSAGE,)
    return url, ()


def pull_request_list_args(branch: str) -> List[str]:
    """Return the ``gh pr list`` command that prints the URL of the open pull request of ``branch``, if any."""
    return [
        *command_guard.GH_PR_LIST_PREFIX,
        OPTION_TEMPLATE.format(name="head", value=branch),
        OPTION_TEMPLATE.format(name="state", value="open"),
        OPTION_TEMPLATE.format(name="json", value="url"),
        OPTION_TEMPLATE.format(name="jq", value=LIST_URL_QUERY),
        OPTION_TEMPLATE.format(name="limit", value="1"),
    ]


def open_pull_request_url(
    branch: str,
    root: str,
    timeout_s: float,
    runner: process_runner.ProcessRunner = process_runner.run_process,
) -> Tuple[Optional[str], Tuple[str, ...]]:
    """Look for the open pull request of ``branch`` with ``gh pr list``; it changes nothing.

    Args:
        branch: Working branch (the ``--head`` of the pull request).
        root: Repository root, where ``gh`` runs.
        timeout_s: Seconds before ``gh`` is stopped.
        runner: Process runner (replaced in tests).

    Returns:
        ``(url, ())`` when there is an open pull request, ``(None, ())`` when there is none, or
        ``(None, (reason,))`` when ``gh`` failed or printed something that is not a pull request URL.
    """
    try:
        args = pull_request_list_args(branch)
        check_arguments(args)
        outcome = runner(args, cwd=root, stdin=None, timeout_s=timeout_s, env=None)
    except ValueError as error:
        return None, (LIST_NOT_RUN_MESSAGE.format(error=run_log.one_line(error, PR_ERROR_LIMIT)),)
    problem = command_guard.outcome_problem(outcome, LIST_OUTCOME_MESSAGES, _clean_pr_error)
    if problem is not None:
        return None, (problem,)
    if not outcome.stdout.strip():
        return None, ()
    url = _pull_request_url(outcome.stdout)
    if url is None:
        return None, (LIST_NO_URL_MESSAGE,)
    return url, ()


def resolve_pull_request(
    request: request_module.Request,
    base_branch: str,
    body: str,
    root: str,
    timeout_s: float,
    runner: process_runner.ProcessRunner = process_runner.run_process,
) -> Tuple[Optional[str], Tuple[str, ...]]:
    """Return the pull request of the run: open it, or reuse the open one of a correction run.

    A normal run opens its pull request with ``open_pull_request``. A correction run (``continue_branch``)
    first looks for the open pull request of the branch: with one, its URL is the result and nothing is
    opened; without one, it is opened as usual unless the base branch is the branch itself; if the lookup
    fails there is a problem and no pull request is opened, so none is duplicated.

    Args:
        request: The validated request.
        base_branch: Branch the pull request targets.
        body: The summary text.
        root: Repository root, where ``gh`` runs.
        timeout_s: Seconds before each ``gh`` call is stopped.
        runner: Process runner (replaced in tests).

    Returns:
        ``(url, ())`` or ``(None, reasons)``, as ``open_pull_request``; ``(None, ())`` never happens.
    """
    if request.is_correction:
        existing, reasons = open_pull_request_url(request.branch, root, timeout_s, runner)
        if existing is not None or reasons:
            return existing, reasons
        if base_branch == request.branch:
            return None, (SAME_BRANCH_MESSAGE.format(branch=request.branch),)
    return open_pull_request(request, base_branch, body, root, timeout_s, runner)


@dataclass(frozen=True)
class CloseSetup:
    """What ``close_run`` needs to know about the run.

    Attributes:
        request: The validated request.
        base_sha: Commit the run started from.
        base_branch: Branch the pull request targets, or ``None`` if the first photo did not read it.
        start_config_digest: Digest of the git configuration before the run, or ``None`` if there is none.
        verification: Steps to verify the work, for the summary.
        publish: Whether the branch may be pushed at all (``False`` keeps everything local).
        publish_timeout_s: Seconds each of ``git push`` and ``gh`` may take.
    """

    request: request_module.Request
    base_sha: str
    base_branch: Optional[str]
    start_config_digest: Optional[str]
    verification: Tuple[str, ...]
    publish: bool = True
    publish_timeout_s: float = PUBLISH_TIMEOUT_S


def local_date() -> str:
    """Return today's local date as ``YYYY-MM-DD`` (the default clock of ``CloseTools``)."""
    return datetime.date.today().strftime(DATE_FORMAT)


@dataclass(frozen=True)
class CloseTools:
    """The doubles of the outside world that ``close_run`` uses.

    Attributes:
        board: Client of ``board.py`` (``close``).
        trace: ``RunTrace`` of the run (``phase``, ``gate``, ``board_error`` and ``totals``).
        meter: ``RunMeter`` of the run.
        root: Repository root.
        runner: Process runner for ``git push`` and ``gh``; the push and the PR always go through
            ``git_client.push_branch`` and ``open_pull_request``, so their guards are never skipped.
        git: Module with ``commits``, ``changed_paths``, ``commit_file``, ``commit_files``, ``snapshot`` and
            ``merges``.
        today: Clock for the date of the ``CHANGELOG.md`` section, ``YYYY-MM-DD``.
    """

    board: Any
    trace: Any
    meter: spending.RunMeter
    root: str
    runner: process_runner.ProcessRunner = process_runner.run_process
    git: Any = git_client
    today: Callable[[], str] = local_date


@dataclass(frozen=True)
class CloseOutcome:
    """What ``close_run`` did; ``ending`` is always the one that came in (D105).

    Attributes:
        ending: How the run ended, unchanged by anything the closing did.
        branch: Working branch of the run.
        summary_local: Path of the local copy of the summary relative to the repository, or ``None``.
        summary_tracked: Path of ``docs/tareas/<id>.md`` relative to the repository, or ``None``.
        summary_commit: Sha of the commit of the summary, or ``None``.
        pushed: Whether the branch was published.
        pr_url: URL of the pull request, or ``None``.
        board_closed: Whether the job was closed in ``board.json``.
        spent_usd: What the run spent.
        budget_usd: The spending cap of the run.
        problems: What went wrong in the closing, in Spanish, one line each and masked.
        version: The version the closing bumped to, or ``None`` if it did not bump.
        version_commit: Sha of the commit of the version, or ``None``.
    """

    ending: summary.RunEnding
    branch: str
    summary_local: Optional[str]
    summary_tracked: Optional[str]
    summary_commit: Optional[str]
    pushed: bool
    pr_url: Optional[str]
    board_closed: bool
    spent_usd: float
    budget_usd: float
    problems: Tuple[str, ...]
    version: Optional[str] = None
    version_commit: Optional[str] = None

    def report(self) -> List[str]:
        """Return the lines a person reads in the terminal, in Spanish and on one line each."""
        result = summary.RESULT_TEXTS.get(self.ending.result) or run_log.one_line(self.ending.result, PROBLEM_LIMIT)
        lines = [REPORT_RESULT.format(result=result)]
        if self.ending.reason is not None:
            known = summary.REASON_TEXTS.get(self.ending.reason)
            reason = known or run_log.one_line(self.ending.reason, PROBLEM_LIMIT)
            lines.append(REPORT_REASON.format(reason=reason))
        lines.append(REPORT_BRANCH.format(branch=run_log.one_line(self.branch, PROBLEM_LIMIT)))
        lines.append(REPORT_PUBLISHED.format(answer=ANSWER_YES if self.pushed else ANSWER_NO))
        url = NO_PULL_REQUEST_TEXT if self.pr_url is None else run_log.one_line(self.pr_url, PROBLEM_LIMIT)
        lines.append(REPORT_PULL_REQUEST.format(url=url))
        path = self.summary_tracked or self.summary_local or NO_SUMMARY_TEXT
        lines.append(REPORT_SUMMARY.format(path=run_log.one_line(path, PROBLEM_LIMIT)))
        spent = summary.SPENT_FORMAT.format(spent=self.spent_usd, budget=self.budget_usd)
        lines.append(REPORT_SPENT.format(spent=spent))
        if self.version is not None:
            lines.append(REPORT_VERSION.format(version=run_log.one_line(self.version, PROBLEM_LIMIT)))
        lines += [REPORT_PROBLEM.format(problem=run_log.one_line(problem, PROBLEM_LIMIT)) for problem in self.problems]
        return lines


def run_step(problems: List[str], step: str, call: Any, *arguments: Any, **keywords: Any) -> Any:
    """Return ``call(*arguments, **keywords)``; an ``Exception`` becomes a problem and the result is ``None``.

    ``KeyboardInterrupt`` and ``SystemExit`` are not ``Exception``: they go through (D116).
    """
    try:
        return call(*arguments, **keywords)
    except Exception as error:
        problems.append(STEP_FAILED_MESSAGE.format(step=step, error=run_log.one_line(error, PROBLEM_LIMIT)))
        return None


def _mark_failed(step: Any, problems: List[str], done: bool) -> None:
    """Mark the step as failed, with the last problem as its detail, unless the step ``done``."""
    if not done:
        step.fail(problems[-1] if problems else None)


def _gate(
    problems: List[str], tools: CloseTools, name: str, passed: bool, checked: str, reason: Optional[str] = None,
) -> None:
    """Record a gate of the closing in the trace; a failing trace is a problem, not an exception."""
    run_step(problems, STEP_GATE, tools.trace.gate, name=name, passed=passed, checked=checked, reason=reason)


def _commit_summary(problems: List[str], setup: CloseSetup, tools: CloseTools) -> Optional[str]:
    """Commit ``docs/tareas/<id>.md`` and return the sha, or ``None`` with a problem and a failed gate."""
    message = SUMMARY_COMMIT_TEMPLATE.format(scope=briefs.commit_scope(setup.request))
    with tools.trace.step(TRACE_STEP_SUMMARY_COMMIT) as step:
        sha = run_step(
            problems, STEP_COMMIT, tools.git.commit_file, tools.root, summary.summary_path(setup.request), message,
        )
        _mark_failed(step, problems, sha is not None)
    _gate(problems, tools, GATE_SUMMARY_COMMIT, sha is not None, SUMMARY_COMMIT_CHECKED, None if sha else problems[-1])
    return sha


def _read_project_file(root: str, relative: str) -> Optional[str]:
    """Return the text of a file of the project, or ``None`` if it is missing or cannot be trusted.

    A file is trusted only if it is a regular file whose real path is exactly ``<real root>/<relative>`` (no link
    in any part of the path), is not bigger than ``MAX_VERSION_FILE_BYTES`` and is UTF-8.
    """
    path = os.path.join(root, relative)
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_VERSION_FILE_BYTES:
            return None
        if os.path.realpath(path) != os.path.join(os.path.realpath(root), relative):
            return None
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _plan_version(
    root: str, kind: str, date: str,
) -> Union[versioning.VersionBump, versioning.VersionProblem]:
    """Read the manifests, their lockfiles and ``CHANGELOG.md`` and return ``versioning.plan_bump`` of them.

    A lockfile that exists but cannot be trusted (a link, too big, not UTF-8) is a ``VersionProblem``: it is never
    skipped, so the bump cannot leave it out of step with the manifest.
    """
    paths = (*versioning.MANIFESTS, *versioning.LOCKFILES, versioning.CHANGELOG_PATH)
    files: Dict[str, Optional[str]] = {path: _read_project_file(root, path) for path in paths}
    for path in versioning.LOCKFILES:
        if files[path] is None and os.path.lexists(os.path.join(root, path)):
            return versioning.VersionProblem(
                versioning.FILE_PROBLEM_MESSAGE.format(path=path, reason=UNREADABLE_LOCKFILE_MESSAGE),
            )
    return versioning.plan_bump(files, kind, date)


def _write_and_commit_version(
    setup: CloseSetup, tools: CloseTools, plan: versioning.VersionBump,
) -> str:
    """Write the files of the bump and commit them in one commit; return the sha."""
    for relative, text in plan.files.items():
        board.write_file_atomically(tools.root, os.path.join(tools.root, relative), text.encode("utf-8"), TEMP_PREFIX)
    message = VERSION_COMMIT_TEMPLATE.format(scope=briefs.commit_scope(setup.request), version=plan.version)
    return tools.git.commit_files(tools.root, list(plan.files), message)


def _bump_version(problems: List[str], setup: CloseSetup, tools: CloseTools) -> Optional[Tuple[str, str]]:
    """Bump the version of the project in its own commit; return ``(version, sha)`` or ``None`` with a problem.

    Nothing is written unless the whole bump is valid. A problem never changes the result of the run (D105).
    """
    with tools.trace.step(TRACE_STEP_VERSION_COMMIT) as step:
        plan = run_step(problems, STEP_VERSION, _plan_version, tools.root, setup.request.kind, tools.today())
        if isinstance(plan, versioning.VersionProblem):
            problems.append(VERSION_NOT_BUMPED_MESSAGE.format(reason=run_log.one_line(plan.reason, PROBLEM_LIMIT)))
            plan = None
        sha = None
        if plan is not None:
            sha = run_step(problems, STEP_VERSION, _write_and_commit_version, setup, tools, plan)
        done = sha is not None
        _mark_failed(step, problems, done)
    _gate(problems, tools, GATE_VERSION_BUMP, done, VERSION_BUMP_CHECKED, None if done else problems[-1])
    return (plan.version, sha) if done else None


def _push(problems: List[str], setup: CloseSetup, tools: CloseTools, expected_head: str) -> bool:
    """Check the branch and push it as a traced step; return whether it was published (a refusal is a problem)."""
    with tools.trace.step(TRACE_STEP_PUSH) as step:
        done = _check_and_push(problems, setup, tools, expected_head)
        _mark_failed(step, problems, done)
    return done


def _check_and_push(problems: List[str], setup: CloseSetup, tools: CloseTools, expected_head: str) -> bool:
    """Check the branch and push it; return whether it was published (a refusal is a problem)."""
    checks = run_step(
        problems, STEP_CHECKS, publish_checks, setup.request, setup.base_sha, setup.start_config_digest,
        tools.root, expected_head, tools.git,
    )
    if checks is None:
        return False
    run_step(problems, STEP_GATE, gates.record_gate, tools.trace, checks, None, None)
    if checks.outcome != gates.OUTCOME_PASS:
        reasons = run_log.one_line(gates.REASON_SEPARATOR.join(checks.reasons), PROBLEM_LIMIT)
        problems.append(PUBLISH_BLOCKED_MESSAGE.format(reasons=reasons))
        return False
    pushed = run_step(
        problems, STEP_PUSH, git_client.push_branch, tools.root, setup.request.branch, setup.publish_timeout_s,
        tools.runner,
    )
    if pushed is not None and not pushed.pushed:
        problems.append(pushed.reason)
    done = pushed is not None and pushed.pushed
    _gate(problems, tools, GATE_PUSH, done, PUSH_CHECKED, None if done else problems[-1])
    return done


def _pull_request(problems: List[str], setup: CloseSetup, tools: CloseTools, body: str) -> Optional[str]:
    """Open the pull request and return its URL, or ``None`` with a problem."""
    if setup.base_branch is None:
        problems.append(NO_BASE_BRANCH_MESSAGE)
        return None
    with tools.trace.step(TRACE_STEP_PULL_REQUEST) as step:
        opened = run_step(
            problems, STEP_PULL_REQUEST, resolve_pull_request, setup.request, setup.base_branch, body, tools.root,
            setup.publish_timeout_s, tools.runner,
        )
        if opened is None:
            _mark_failed(step, problems, False)
            url, reasons = None, ()
        else:
            url, reasons = opened
            problems.extend(reasons)
            if url is None:
                step.fail(gates.REASON_SEPARATOR.join(reasons) or None)
    if opened is None:
        _gate(problems, tools, GATE_PULL_REQUEST, False, PULL_REQUEST_CHECKED, problems[-1])
        return None
    _gate(problems, tools, GATE_PULL_REQUEST, url is not None, PULL_REQUEST_CHECKED, problems[-1] if reasons else None)
    return url


def _close_board(problems: List[str], tools: CloseTools, job_id: str, result: str) -> bool:
    """Close the job in ``board.json``; a ``BoardCallError`` is traced and then raised for ``run_step``."""
    try:
        tools.board.close(job_id, result)
    except board_client.BoardCallError as error:
        run_step(problems, STEP_BOARD_TRACE, tools.trace.board_error, error)
        raise
    return True


def close_run(setup: CloseSetup, ending: summary.RunEnding, tools: CloseTools) -> CloseOutcome:
    """Close the run: summary, commit, publication, ``close`` and totals, in that order (D101).

    It never raises an ``Exception`` (D116): each step that fails leaves a problem and the next one runs.
    ``KeyboardInterrupt`` and ``SystemExit`` go through. The branch is pushed unless the run was cut from
    outside (D103) or ``setup.publish`` is off, and only after ``publish_checks`` passes (D104); the pull
    request is opened only for an accepted run whose push worked. A failed publication is a problem and a
    gate, never a different result (D105).

    Args:
        setup: What the closing needs about the run.
        ending: How the run ended; it is returned unchanged.
        tools: The runner, git, board, trace and meter.

    Returns:
        What was done and what went wrong.
    """
    problems: List[str] = []
    request = setup.request
    run_step(problems, STEP_PHASE, tools.trace.phase, PHASE_CLOSING)
    bumped = _bump_version(problems, setup, tools) if ending.result == board.RESULT_APPROVED else None
    version, version_commit = bumped if bumped is not None else (None, None)
    commits = run_step(problems, STEP_COMMITS, tools.git.commits, tools.root, setup.base_sha)
    changes = run_step(problems, STEP_CHANGES, tools.git.changed_paths, tools.root, setup.base_sha)
    modified_tests = run_step(
        problems, STEP_MODIFIED_TESTS, tools.git.modified_existing_tests, tools.root, setup.base_sha,
    )
    files = None
    with tools.trace.step(TRACE_STEP_SUMMARY) as step:
        text = run_step(
            problems, STEP_RENDER, summary.render_summary, request, ending, setup.base_sha, commits, changes,
            setup.verification, tools.meter, tuple(problems), modified_tests,
        )
        if text is not None:
            files = run_step(problems, STEP_WRITE, summary.write_summary, tools.root, request, text)
        _mark_failed(step, problems, files is not None)
    if files is not None:
        problems.extend(files.reasons)
    tracked = files is not None and files.tracked is not None
    summary_commit = _commit_summary(problems, setup, tools) if tracked else None
    pushed = False
    pr_url = None
    if setup.publish and ending.result != board.RESULT_STOPPED:
        pushed = _push(problems, setup, tools, summary_commit or version_commit or ending.head_sha)
        if pushed and ending.result == board.RESULT_APPROVED:
            pr_url = _pull_request(problems, setup, tools, text or "")
    board_closed = False
    close_result = CLOSE_RESULT_BY_ENDING.get(ending.result)
    if close_result is None:
        problems.append(UNKNOWN_RESULT_MESSAGE.format(result=run_log.one_line(ending.result, PROBLEM_LIMIT)))
    else:
        board_closed = run_step(problems, STEP_CLOSE, _close_board, problems, tools, request.id, close_result) is True
    run_step(problems, STEP_TOTALS, tools.trace.totals, tools.meter)
    local_written = files is not None and files.local is not None
    return CloseOutcome(
        ending=ending,
        branch=request.branch,
        summary_local=summary.local_relative(request) if local_written else None,
        summary_tracked=summary.summary_path(request) if tracked else None,
        summary_commit=summary_commit,
        pushed=pushed,
        pr_url=pr_url,
        board_closed=board_closed,
        spent_usd=tools.meter.spent_usd,
        budget_usd=request.limits.budget_usd,
        problems=tuple(problems),
        version=version,
        version_commit=version_commit,
    )
