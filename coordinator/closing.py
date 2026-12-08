"""How the coordinator closes a run: the summary, the push, the pull request, ``close`` and the totals.

``close_run`` does it all in one call and never raises an ``Exception`` (D101, D116): it writes and commits
the summary, publishes the branch when the ending allows it (D103), opens the pull request only for an
accepted run (D102), closes the job in ``board.json`` and records the totals. A failed publication never
changes the result (D105): it is a problem in the outcome and a gate in the trace.

``publish_checks`` decides whether the branch may be published (D104, D112); ``pull_request_args``,
``check_arguments`` and ``open_pull_request`` open the PR with ``gh``. Every command is an argument list
(never a shell), every value that came from a person or an agent is one ``--option=value`` token or goes by
stdin, and ``check_arguments`` refuses any ``merge`` or force-like token before something is launched (D111):
a merge is always a person's decision. The processes run with ``process_runner.run_process`` and inherit the
environment without reading any variable by name (``S-02``). Whatever ``gh`` or git print is cleaned by
``run_log.one_line`` before it reaches a message (``S-01``).

The messages a person reads are in Spanish; identifiers and docstrings are in English.
"""

import re
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

import board
import board_client
import briefs
import gates
import git_client
import process_runner
import request as request_module
import run_log
import spending
import summary

GATE_PUBLISH_CHECKS = "publish_checks"
PUBLISH_CHECKED = "rama de trabajo, configuración de git, rutas prohibidas, merges y HEAD esperado"
PUBLISH_TIMEOUT_S = 120
PR_TITLE_LIMIT = 200
PR_ERROR_LIMIT = 300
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

PHASE_CLOSING = "closing"
GATE_SUMMARY_COMMIT = "summary_commit"
GATE_PUSH = "push"
GATE_PULL_REQUEST = "pull_request"
SUMMARY_COMMIT_CHECKED = "commit del resumen en la rama de trabajo"
PUSH_CHECKED = "git push de la rama de trabajo a origin"
PULL_REQUEST_CHECKED = "gh pr create con el resumen como cuerpo"
SUMMARY_COMMIT_TEMPLATE = "docs{scope}: resumen de la tarea"
PROBLEM_LIMIT = 500
CLOSE_RESULT_BY_ENDING = {
    board.RESULT_APPROVED: board.RESULT_APPROVED,
    summary.RESULT_NOT_ACCEPTED: board.RESULT_ESCALATED,
    board.RESULT_STOPPED: board.RESULT_STOPPED,
}

STEP_FAILED_MESSAGE = "Falló {step}: {error}"
STEP_PHASE = "el aviso de la fase de cierre"
STEP_COMMITS = "la lectura de los commits"
STEP_CHANGES = "la lectura de los archivos cambiados"
STEP_RENDER = "el armado del resumen"
STEP_WRITE = "la escritura del resumen"
STEP_COMMIT = "el commit del resumen"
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
    merges = _attempt(reasons, git.merges, root, base_sha, expected_head)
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
        git: Module with ``commits``, ``changed_paths``, ``commit_file``, ``snapshot`` and ``merges``.
    """

    board: Any
    trace: Any
    meter: spending.RunMeter
    root: str
    runner: process_runner.ProcessRunner = process_runner.run_process
    git: Any = git_client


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
        lines += [REPORT_PROBLEM.format(problem=run_log.one_line(problem, PROBLEM_LIMIT)) for problem in self.problems]
        return lines


def _step(problems: List[str], step: str, call: Any, *arguments: Any, **keywords: Any) -> Any:
    """Return ``call(*arguments, **keywords)``; an ``Exception`` becomes a problem and the result is ``None``.

    ``KeyboardInterrupt`` and ``SystemExit`` are not ``Exception``: they go through (D116).
    """
    try:
        return call(*arguments, **keywords)
    except Exception as error:
        problems.append(STEP_FAILED_MESSAGE.format(step=step, error=run_log.one_line(error, PROBLEM_LIMIT)))
        return None


def _gate(
    problems: List[str], tools: CloseTools, name: str, passed: bool, checked: str, reason: Optional[str] = None,
) -> None:
    """Record a gate of the closing in the trace; a failing trace is a problem, not an exception."""
    _step(problems, STEP_GATE, tools.trace.gate, name=name, passed=passed, checked=checked, reason=reason)


def _commit_summary(problems: List[str], setup: CloseSetup, tools: CloseTools) -> Optional[str]:
    """Commit ``docs/tareas/<id>.md`` and return the sha, or ``None`` with a problem and a failed gate."""
    message = SUMMARY_COMMIT_TEMPLATE.format(scope=briefs.commit_scope(setup.request))
    sha = _step(
        problems, STEP_COMMIT, tools.git.commit_file, tools.root, summary.summary_path(setup.request), message,
    )
    _gate(problems, tools, GATE_SUMMARY_COMMIT, sha is not None, SUMMARY_COMMIT_CHECKED, None if sha else problems[-1])
    return sha


def _push(problems: List[str], setup: CloseSetup, tools: CloseTools, expected_head: str) -> bool:
    """Check the branch and push it; return whether it was published (a refusal is a problem)."""
    checks = _step(
        problems, STEP_CHECKS, publish_checks, setup.request, setup.base_sha, setup.start_config_digest,
        tools.root, expected_head, tools.git,
    )
    if checks is None:
        return False
    _step(problems, STEP_GATE, gates.record_gate, tools.trace, checks, None, None)
    if checks.outcome != gates.OUTCOME_PASS:
        reasons = run_log.one_line(gates.REASON_SEPARATOR.join(checks.reasons), PROBLEM_LIMIT)
        problems.append(PUBLISH_BLOCKED_MESSAGE.format(reasons=reasons))
        return False
    pushed = _step(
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
    opened = _step(
        problems, STEP_PULL_REQUEST, open_pull_request, setup.request, setup.base_branch, body, tools.root,
        setup.publish_timeout_s, tools.runner,
    )
    if opened is None:
        _gate(problems, tools, GATE_PULL_REQUEST, False, PULL_REQUEST_CHECKED, problems[-1])
        return None
    url, reasons = opened
    problems.extend(reasons)
    _gate(problems, tools, GATE_PULL_REQUEST, url is not None, PULL_REQUEST_CHECKED, problems[-1] if reasons else None)
    return url


def _close_board(problems: List[str], tools: CloseTools, job_id: str, result: str) -> bool:
    """Close the job in ``board.json``; a ``BoardCallError`` is traced and then raised for ``_step``."""
    try:
        tools.board.close(job_id, result)
    except board_client.BoardCallError as error:
        _step(problems, STEP_BOARD_TRACE, tools.trace.board_error, error)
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
    _step(problems, STEP_PHASE, tools.trace.phase, PHASE_CLOSING)
    commits = _step(problems, STEP_COMMITS, tools.git.commits, tools.root, setup.base_sha)
    changes = _step(problems, STEP_CHANGES, tools.git.changed_paths, tools.root, setup.base_sha)
    text = _step(
        problems, STEP_RENDER, summary.render_summary, request, ending, setup.base_sha, commits, changes,
        setup.verification, tools.meter,
    )
    files = None
    if text is not None:
        files = _step(problems, STEP_WRITE, summary.write_summary, tools.root, request, text)
    if files is not None:
        problems.extend(files.reasons)
    tracked = files is not None and files.tracked is not None
    summary_commit = _commit_summary(problems, setup, tools) if tracked else None
    pushed = False
    pr_url = None
    if setup.publish and ending.result != board.RESULT_STOPPED:
        pushed = _push(problems, setup, tools, summary_commit or ending.head_sha)
        if pushed and ending.result == board.RESULT_APPROVED:
            pr_url = _pull_request(problems, setup, tools, text or "")
    board_closed = False
    close_result = CLOSE_RESULT_BY_ENDING.get(ending.result)
    if close_result is None:
        problems.append(UNKNOWN_RESULT_MESSAGE.format(result=run_log.one_line(ending.result, PROBLEM_LIMIT)))
    else:
        board_closed = _step(problems, STEP_CLOSE, _close_board, problems, tools, request.id, close_result) is True
    _step(problems, STEP_TOTALS, tools.trace.totals, tools.meter)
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
    )
