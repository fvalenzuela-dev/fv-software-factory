"""The summary of a run: what was asked, what was done and, if it was not accepted, why.

``render_summary`` builds the Markdown that ``write_summary`` saves in ``docs/tareas/<id>.md`` (to be
committed on the working branch) and in a local copy under ``.harness/trabajos/<id>/``. Every
ending gets one, accepted or not (D14). Text that comes from the request, an agent or git is data:
it enters only through ``inline_code``, one value per bullet and on one line, so it can neither
start a heading or a bullet of its own nor open a link, an image or HTML (D108).

The text a person reads is in Spanish; identifiers and docstrings are in English.
"""

import os
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

import board
import briefs
import git_client
import request as request_module
import review_cycle
import review_round
import run_control
import run_log
import spending
import verdicts

SUMMARY_LIMIT = 60_000
MAX_COMMITS = 50
MAX_FILES = 100
MAX_PREVIOUS_FAILURES = 50
TITLE_LIMIT = 200
DESCRIPTION_LIMIT = 1_000
CRITERION_LIMIT = 500
FIELD_LIMIT = 300
OBSERVATION_LIMIT = 1_000
VERIFICATION_LIMIT = 500
BACKTICK = "`"
MIN_INLINE_FENCE_LENGTH = 1
SPACE = " "
LINE_BREAK = "\n"
EMPTY_VALUE = "(vacío)"
TEXT_ENCODING = "utf-8"
LONE_SURROGATE_HANDLER = "backslashreplace"
TEMP_PREFIX = ".summary-"
SUMMARY_DIR = "docs/tareas"
SUMMARY_FILE_TEMPLATE = "{job_id}.md"
LOCAL_FILE_NAME = "resumen.md"
PATH_TEMPLATE = SUMMARY_DIR + board.PATH_SEPARATOR + SUMMARY_FILE_TEMPLATE
RESULT_NOT_ACCEPTED = review_cycle.RESULT_NOT_ACCEPTED
REASON_PLANNER_FAILED = "planner_failed"
REASON_PLAN_INVALID = "plan_invalid"
REASON_PLAN_BLOCKED = "plan_blocked"
REASON_BOARD_FAILED = "board_failed"
REASON_SETUP_FAILED = "setup_failed"
REASON_FLOW_ERROR = "flow_error"
INTERRUPTED = "interrumpida"

RESULT_ACCEPTED_TEXT = "aceptada"
RESULT_NOT_ACCEPTED_TEXT = "no aceptada"
RESULT_STOPPED_TEXT = "cortada"
RESULT_TEXTS = {
    board.RESULT_APPROVED: RESULT_ACCEPTED_TEXT,
    RESULT_NOT_ACCEPTED: RESULT_NOT_ACCEPTED_TEXT,
    board.RESULT_STOPPED: RESULT_STOPPED_TEXT,
}
REASON_TEXTS = {
    board.REASON_THREE_REJECTIONS: "Tres devoluciones al implementer sin llegar a la aprobación.",
    board.REASON_MANUAL_REVIEW: "Un revisor pidió revisión manual.",
    board.REASON_LOW_CONFIDENCE: "Un revisor dudó (confianza menor que 0.7) o no respondió.",
    review_cycle.REASON_GATE_FAILED: "Una compuerta del coordinador falló.",
    review_cycle.REASON_REVIEW_FAILED: "La ronda de revisión no pudo completarse.",
    review_cycle.REASON_IMPLEMENTER_FAILED: "El implementer no entregó un resultado legible.",
    spending.STOP_BUDGET: "Se superó el tope de gasto de la corrida.",
    spending.STOP_TIME: "Se superó el tope de tiempo de la corrida.",
    run_control.STOP_EXTERNAL: "Una persona cortó la corrida.",
    REASON_PLANNER_FAILED: "El planner no entregó un resultado usable.",
    REASON_PLAN_INVALID: "El plan sigue siendo inválido después del reintento.",
    REASON_PLAN_BLOCKED: "El plan declara bloqueos: la corrida no puede empezar.",
    REASON_BOARD_FAILED: "No se pudo registrar el trabajo con board.py.",
    REASON_SETUP_FAILED: "No se pudo preparar el control de la corrida.",
    REASON_FLOW_ERROR: "La corrida tuvo un error inesperado.",
    INTERRUPTED: "La corrida se interrumpió desde la terminal.",
}
SPENDING_STOPS = (spending.STOP_BUDGET, spending.STOP_TIME)

TITLE_FORMAT = "# {job_id}"
HEADING_FORMAT = "## {name}"
BULLET_FORMAT = "- {text}"
FACT_FORMAT = "- {name}: {value}"
NUMBERED_FACT_FORMAT = "- {name} {number}: {value}"
OBSERVATION_FORMAT = "- {reviewer}: {text}"
CHANGE_FORMAT = "- {status}: {path}"
MORE_FORMAT = "- y {count} más"
HEADING_REQUESTED = "Qué se pidió"
HEADING_DONE = "Qué se hizo"
HEADING_FILES = "Archivos"
HEADING_VERIFY = "Cómo verificarlo"
HEADING_WHY_NOT = "Por qué no se aceptó"
HEADING_MINOR = "Observaciones menores"
HEADING_PREVIOUS_FAILURES = "Fallas previas, no atribuibles a la etapa"
HEADING_MODIFIED_TESTS = "Pruebas existentes modificadas o borradas"
HEADING_COST = "Costo"
HEADING_CLOSING_PROBLEMS = "Problemas del cierre"
PROBLEM_BULLET = "- {problem}"
FACT_RESULT = "Resultado"
FACT_REASON = "Motivo"
FACT_BRANCH = "Rama"
FACT_PATH = "Camino"
FACT_BASE = "SHA base"
FACT_HEAD = "HEAD"
FACT_ROUNDS = "Rondas de revisión"
FACT_RETURNS = "Devoluciones"
FACT_TITLE = "Título"
FACT_DESCRIPTION = "Descripción"
FACT_CRITERION = "Criterio"
FACT_ISSUE = "Issue"
ISSUE_FORMAT = "#{number}"
FACT_DETAIL = "Detalle"
FACT_SPENT = "Gasto"
FACT_TIME = "Tiempo"
FACT_AGENTS = "Agentes"
SPENT_FORMAT = "{spent:.2f} USD de {budget:.2f} USD"
TIME_FORMAT = "{seconds} s"
COST_NOTE_FORMAT = "- {agent}: {text}"
COST_NOTE_TEXTS = {
    spending.SOURCE_ESTIMATED: "costo estimado con los tokens que informó Claude Code",
    spending.SOURCE_SESSION: "costo estimado con el uso de su sesión",
    spending.SOURCE_ASSUMED: "costo asumido igual al tope entregado",
}
STATUS_CHANGED = "cambiado"
STATUS_DELETED = "borrado"
NO_COMMITS_TEXT = "Sin commits."
NO_FILES_TEXT = "Sin archivos cambiados."
NO_VERIFICATION_TEXT = "Sin pasos de verificación."
COMMITS_UNREADABLE_TEXT = "No se pudo leer el historial de git."
FILES_UNREADABLE_TEXT = "No se pudo leer la lista de archivos."
CUT_MESSAGE = "(Resumen recortado: superó el tamaño máximo.)"
OUTSIDE_FOLDER_MESSAGE = "No se escribió {path}: la carpeta no es la esperada (¿hay un enlace simbólico?)."
WRITE_FAILED_MESSAGE = "No se pudo escribir {path}."


@dataclass(frozen=True)
class RunEnding:
    """How a run ended, in the terms the summary and the closing need.

    Attributes:
        result: ``approved``, ``not_accepted`` or ``stopped`` (cut from outside).
        reason: Why it was not accepted (a reason of the cycle, ``combine`` or a stop), or ``None``.
        detail: Reasons in Spanish that explain it.
        review_rounds: Review rounds that ran.
        returns: Times the work went back to the ``implementer``.
        head_sha: Last ``HEAD`` known.
        observations: Pairs ``(reviewer, observation)`` of the last round, blocking and minor.
        previous_failures: Tests that already failed in the base commit (not attributable to the stage).
    """

    result: str
    reason: Optional[str]
    detail: Tuple[str, ...]
    review_rounds: int
    returns: int
    head_sha: str
    observations: Tuple[Tuple[str, verdicts.Observation], ...]
    previous_failures: Tuple[str, ...] = ()


@dataclass(frozen=True)
class SummaryFiles:
    """What ``write_summary`` managed to write: both paths (``None`` if not written) and why not.

    Attributes:
        local: Path of the local copy under ``.harness/trabajos/<id>/``, or ``None`` if it was not written.
        tracked: Path of ``docs/tareas/<id>.md``, or ``None`` if it was not written.
        reasons: Why a file was skipped, in Spanish; empty if both were written.
    """

    local: Optional[str]
    tracked: Optional[str]
    reasons: Tuple[str, ...]


def _stopped_result(result: str, reason: Optional[str]) -> str:
    """Return ``result``, except that a stop because of the spending or time cap is not accepted (D103)."""
    if result == board.RESULT_STOPPED and reason in SPENDING_STOPS:
        return RESULT_NOT_ACCEPTED
    return result


def ending_from_cycle(outcome: review_cycle.CycleOutcome) -> RunEnding:
    """Turn the outcome of the review cycle into a ``RunEnding``.

    A stop because of the spending or time cap counts as not accepted (D103); only a cut from
    outside stays ``stopped``.

    Args:
        outcome: What ``review_cycle.run_review_cycle`` returned.

    Returns:
        The ending, with the observations of the last round (none if no round ran).
    """
    observations: Tuple[Tuple[str, verdicts.Observation], ...] = ()
    if outcome.last_round is not None:
        blocking, minor = review_round.round_observations(outcome.last_round)
        observations = tuple(blocking) + tuple(minor)
    return RunEnding(
        result=_stopped_result(outcome.result, outcome.reason), reason=outcome.reason,
        detail=tuple(outcome.detail), review_rounds=outcome.review_rounds, returns=outcome.returns,
        head_sha=outcome.head_sha, observations=observations, previous_failures=tuple(outcome.previous_failures),
    )


def early_ending(result: str, reason: Optional[str], detail: Sequence[str], head_sha: str) -> RunEnding:
    """Return the ending of a run that stopped before the review cycle (no rounds, returns or observations).

    Args:
        result: ``not_accepted`` or ``stopped``; a stop for the spending or time cap is not accepted (D103).
        reason: Why it ended.
        detail: Reasons in Spanish that explain it.
        head_sha: Last ``HEAD`` known.

    Returns:
        The ending.
    """
    return RunEnding(
        result=_stopped_result(result, reason), reason=reason, detail=tuple(detail), review_rounds=0,
        returns=0, head_sha=head_sha, observations=(),
    )


def inline_code(text: Any, limit: int) -> str:
    """Return ``text`` as one inline code span that it cannot close.

    Args:
        text: Value that comes from the request, an agent or git; it is cleaned, masked (``S-01``),
            put on one line and trimmed to ``limit``.
        limit: Maximum number of characters kept.

    Returns:
        The span, with backticks longer than any run in the text (and spaces inside when the text
        starts or ends with a backtick, as CommonMark asks). Links, images, HTML and headings stay
        inside the span as plain text. An empty value gives ``EMPTY_VALUE``.
    """
    line = run_log.one_line(text, limit)
    if not line:
        return EMPTY_VALUE
    fence = BACKTICK * briefs.fence_length(line, MIN_INLINE_FENCE_LENGTH)
    if line.startswith(BACKTICK) or line.endswith(BACKTICK):
        return fence + SPACE + line + SPACE + fence
    return fence + line + fence


def _heading(name: str) -> List[str]:
    """Return the lines that open a section: a blank line and the heading."""
    return ["", HEADING_FORMAT.format(name=name)]


def _fact(name: str, value: str) -> str:
    """Return one bullet ``- name: value`` (``value`` is already inline code or a constant)."""
    return FACT_FORMAT.format(name=name, value=value)


def _reason_line(ending: RunEnding) -> List[str]:
    """Return the line with why the run did not end accepted, or nothing."""
    if ending.reason is None:
        return []
    text = REASON_TEXTS.get(ending.reason) or inline_code(ending.reason, FIELD_LIMIT)
    return [_fact(FACT_REASON, text)]


def _limited_items(items: Sequence[str], maximum: int) -> List[str]:
    """Return the first ``maximum`` bullets and, if there are more, a line with how many were left out."""
    lines = [BULLET_FORMAT.format(text=item) for item in items[:maximum]]
    if len(items) > maximum:
        lines.append(MORE_FORMAT.format(count=len(items) - maximum))
    return lines


def _header(request: request_module.Request, ending: RunEnding, base_sha: str) -> List[str]:
    """Return the title and the facts of the run."""
    result = RESULT_TEXTS.get(ending.result) or inline_code(ending.result, FIELD_LIMIT)
    return [
        TITLE_FORMAT.format(job_id=request.id),
        "",
        _fact(FACT_RESULT, result),
        *_reason_line(ending),
        _fact(FACT_BRANCH, inline_code(request.branch, FIELD_LIMIT)),
        _fact(FACT_PATH, inline_code(request.path, FIELD_LIMIT)),
        _fact(FACT_BASE, inline_code(base_sha, FIELD_LIMIT)),
        _fact(FACT_HEAD, inline_code(ending.head_sha, FIELD_LIMIT)),
        _fact(FACT_ROUNDS, str(ending.review_rounds)),
        _fact(FACT_RETURNS, str(ending.returns)),
    ]


def _requested(request: request_module.Request) -> List[str]:
    """Return the section of what was asked."""
    lines = _heading(HEADING_REQUESTED)
    lines.append(_fact(FACT_TITLE, inline_code(request.title, TITLE_LIMIT)))
    lines.append(_fact(FACT_DESCRIPTION, inline_code(request.description, DESCRIPTION_LIMIT)))
    if request.issue is not None:
        lines.append(_fact(FACT_ISSUE, ISSUE_FORMAT.format(number=request.issue)))
    for number, criterion in enumerate(request.acceptance, start=1):
        lines.append(NUMBERED_FACT_FORMAT.format(
            name=FACT_CRITERION, number=number, value=inline_code(criterion, CRITERION_LIMIT),
        ))
    return lines


def _done(commits: Optional[Sequence[git_client.Commit]]) -> List[str]:
    """Return the section of the commits of the run (or why they are missing)."""
    lines = _heading(HEADING_DONE)
    if commits is None:
        return lines + [BULLET_FORMAT.format(text=COMMITS_UNREADABLE_TEXT)]
    if not commits:
        return lines + [BULLET_FORMAT.format(text=NO_COMMITS_TEXT)]
    subjects = [inline_code(item.subject, FIELD_LIMIT) for item in commits]
    return lines + _limited_items(subjects, MAX_COMMITS)


def _files(changes: Optional[Sequence[git_client.ChangedPath]]) -> List[str]:
    """Return the section of the changed files (or why they are missing)."""
    lines = _heading(HEADING_FILES)
    if changes is None:
        return lines + [BULLET_FORMAT.format(text=FILES_UNREADABLE_TEXT)]
    if not changes:
        return lines + [BULLET_FORMAT.format(text=NO_FILES_TEXT)]
    entries = [
        CHANGE_FORMAT.format(
            status=STATUS_DELETED if item.deleted else STATUS_CHANGED, path=inline_code(item.path, FIELD_LIMIT),
        )
        for item in changes[:MAX_FILES]
    ]
    if len(changes) > MAX_FILES:
        entries.append(MORE_FORMAT.format(count=len(changes) - MAX_FILES))
    return lines + entries


def _verification(steps: Sequence[str]) -> List[str]:
    """Return the section of how to verify the work."""
    lines = _heading(HEADING_VERIFY)
    if not steps:
        return lines + [BULLET_FORMAT.format(text=NO_VERIFICATION_TEXT)]
    return lines + [BULLET_FORMAT.format(text=inline_code(step, VERIFICATION_LIMIT)) for step in steps]


def _observation_lines(ending: RunEnding, tag: str) -> List[str]:
    """Return one bullet per observation of the last round with ``tag``, in order."""
    return [
        OBSERVATION_FORMAT.format(
            reviewer=inline_code(reviewer, FIELD_LIMIT), text=inline_code(item.text, OBSERVATION_LIMIT),
        )
        for reviewer, item in ending.observations
        if item.tag == tag
    ]


def _why_not(ending: RunEnding) -> List[str]:
    """Return the section of why the run was not accepted: the detail and the blocking observations."""
    lines = _heading(HEADING_WHY_NOT)
    lines += [_fact(FACT_DETAIL, inline_code(item, OBSERVATION_LIMIT)) for item in ending.detail]
    return lines + _observation_lines(ending, verdicts.TAG_BLOCKING)


def _previous_failures(ending: RunEnding) -> List[str]:
    """Return the section of the tests that already failed in the base, or nothing if there are none."""
    if not ending.previous_failures:
        return []
    items = [inline_code(item, FIELD_LIMIT) for item in ending.previous_failures]
    return _heading(HEADING_PREVIOUS_FAILURES) + _limited_items(items, MAX_PREVIOUS_FAILURES)


def _modified_tests(modified_tests: Optional[Sequence[str]]) -> List[str]:
    """Return the section of the existing tests modified or deleted, or nothing if there are none."""
    if not modified_tests:
        return []
    items = [inline_code(item, FIELD_LIMIT) for item in modified_tests]
    return _heading(HEADING_MODIFIED_TESTS) + _limited_items(items, MAX_FILES)


def _cost(request: request_module.Request, meter: spending.RunMeter) -> List[str]:
    """Return the section of what the run cost: money, time, agents and how each unreported cost was calculated."""
    spent = SPENT_FORMAT.format(spent=meter.spent_usd, budget=request.limits.budget_usd)
    notes = [
        COST_NOTE_FORMAT.format(agent=inline_code(charge.agent, FIELD_LIMIT), text=COST_NOTE_TEXTS[charge.source])
        for charge in meter.charges
        if charge.source in COST_NOTE_TEXTS
    ]
    return _heading(HEADING_COST) + [
        _fact(FACT_SPENT, spent),
        _fact(FACT_TIME, TIME_FORMAT.format(seconds=int(meter.elapsed_s))),
        _fact(FACT_AGENTS, str(len(meter.charges))),
    ] + notes


def _fit(lines: List[str]) -> str:
    """Join ``lines`` and, if the text goes over ``SUMMARY_LIMIT``, drop whole lines from the end and say so."""
    text = LINE_BREAK.join(lines)
    if len(text) <= SUMMARY_LIMIT:
        return text
    kept: List[str] = []
    size = len(CUT_MESSAGE)
    for line in lines:
        size += len(line) + len(LINE_BREAK)
        if size > SUMMARY_LIMIT:
            break
        kept.append(line)
    return LINE_BREAK.join(kept + [CUT_MESSAGE])


def render_summary(
    request: request_module.Request,
    ending: RunEnding,
    base_sha: str,
    commits: Optional[Sequence[git_client.Commit]],
    changes: Optional[Sequence[git_client.ChangedPath]],
    verification: Sequence[str],
    meter: spending.RunMeter,
    closing_problems: Sequence[str] = (),
    modified_tests: Optional[Sequence[str]] = None,
) -> str:
    """Return the Markdown summary of a run.

    Args:
        request: The validated request.
        ending: How the run ended.
        base_sha: Commit the run started from.
        commits: Commits of ``<base>..HEAD``, or ``None`` if git could not be read.
        changes: Files changed in ``<base>..HEAD``, or ``None`` if git could not be read.
        verification: Steps to verify the work (the plan or the acceptance criteria).
        meter: The ``RunMeter`` of the run (money, time and agents).
        closing_problems: What went wrong in the closing before the summary was written (for example, a
            version that was not bumped); a section lists them only if there are any.
        modified_tests: Existing test files modified or deleted in the run; a section lists them only if any.

    Returns:
        The document, never longer than ``SUMMARY_LIMIT`` characters. Every value that is not a
        constant of the coordinator is in its own bullet, as inline code, on one line.
    """
    lines = _header(request, ending, base_sha) + _requested(request) + _done(commits) + _files(changes)
    lines += _verification(verification)
    if ending.result != board.RESULT_APPROVED:
        lines += _why_not(ending)
    minor = _observation_lines(ending, verdicts.TAG_MINOR)
    if minor:
        lines += _heading(HEADING_MINOR) + minor
    if closing_problems:
        lines += _heading(HEADING_CLOSING_PROBLEMS)
        lines += [PROBLEM_BULLET.format(problem=inline_code(item, FIELD_LIMIT)) for item in closing_problems]
    lines += _previous_failures(ending)
    lines += _modified_tests(modified_tests)
    lines += _cost(request, meter)
    return _fit(lines)


def summary_path(request: request_module.Request) -> str:
    """Return the path of the summary inside the repository: ``docs/tareas/<id>.md``."""
    return PATH_TEMPLATE.format(job_id=request.id)


def _write(root: str, folder: str, path: str, shown_path: str, content: bytes) -> Tuple[Optional[str], Tuple[str, ...]]:
    """Write ``content`` to ``path`` only if the real folder of ``path`` is exactly ``folder``.

    Returns:
        ``(path, ())`` when written; ``(None, (reason,))`` if a link moved the folder or the write failed.
    """
    if os.path.realpath(os.path.dirname(path)) != folder:
        return None, (OUTSIDE_FOLDER_MESSAGE.format(path=shown_path),)
    try:
        board.write_file_atomically(root, path, content, TEMP_PREFIX)
    except board.BoardError:
        return None, (WRITE_FAILED_MESSAGE.format(path=shown_path),)
    return path, ()


def write_summary(root: str, request: request_module.Request, text: str) -> SummaryFiles:
    """Write the local copy first and then ``docs/tareas/<id>.md``, never through a link.

    Each folder must be exactly the expected one under the real path of ``root``: a symbolic link in
    ``docs/``, ``docs/tareas/`` or ``.harness/`` makes that file be skipped (D92). A link in place of
    the file itself is replaced, and its target is never written.

    Args:
        root: Repository root.
        request: The validated request.
        text: The summary.

    Returns:
        The paths written (``None`` for each one skipped) and the reasons in Spanish; it never raises.
    """
    real_root = os.path.realpath(root)
    content = text.encode(TEXT_ENCODING, LONE_SURROGATE_HANDLER)
    local_folder = os.path.dirname(board.verdicts_dir(real_root, request.id))
    local_path = os.path.join(root, board.HARNESS_DIR_NAME, board.JOBS_DIR_NAME, request.id, LOCAL_FILE_NAME)
    tracked_relative = summary_path(request)
    tracked_folder = os.path.join(real_root, *SUMMARY_DIR.split(board.PATH_SEPARATOR))
    tracked_path = os.path.join(root, *tracked_relative.split(board.PATH_SEPARATOR))
    local, local_reasons = _write(root, local_folder, local_path, local_relative(request), content)
    tracked, tracked_reasons = _write(root, tracked_folder, tracked_path, tracked_relative, content)
    return SummaryFiles(local=local, tracked=tracked, reasons=local_reasons + tracked_reasons)


def local_relative(request: request_module.Request) -> str:
    """Return the path of the local copy relative to the repository (for messages)."""
    return board.PATH_SEPARATOR.join((board.HARNESS_DIR_NAME, board.JOBS_DIR_NAME, request.id, LOCAL_FILE_NAME))
