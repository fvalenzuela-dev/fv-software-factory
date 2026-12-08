"""Read the plan the ``planner`` wrote and run the planning phase of the complete path.

``run_planning`` launches the ``explorer`` and then the ``planner`` (D124), checks after each one that
the repository is untouched (D125), reads and judges the plan with one retry for each agent, and
registers the plan and its stage in ``board.json``. Any end before the review cycle is a
``summary.RunEnding`` the flow closes with.

``read_plan`` is the Python side of "the agent proposes, the code disposes" for the plan (D118, D119):
it reads the file the ``planner`` wrote, never follows a link, never reads more than
``MAX_PLAN_BYTES``, checks that the file is not the one that was there before the ``planner`` ran,
validates it with the plan schema and checks that its ``id`` and ``branch`` are the request's. It
collects every problem, never raises and never executes anything of the plan (it is text written by a
model). The messages a person reads are in Spanish; internal errors stay in English.
"""

import hashlib
import os
import stat
from dataclasses import dataclass
from typing import Any, List, NoReturn, Optional, Sequence, Tuple

import board
import briefs
import gates
import git_client
import launcher as launcher_module
import request as request_module
import review_cycle
import review_round
import run_log
import schema_check
import summary
import verdicts

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAN_SCHEMA_PATH = os.path.join(ROOT_DIR, "schemas", "plan.schema.json")
SCHEMA_CHECK_PATH = os.path.join(ROOT_DIR, "board", "schema_check.py")
MAX_PLAN_BYTES = 200_000
VALUE_LIMIT = 100

KEY_ID = "id"
KEY_BRANCH = "branch"
KEY_STAGE = schema_check.PLAN_STAGE
KEY_NAME = "name"
KEY_FILES = "files"
KEY_PATH = "path"
KEY_TESTS = schema_check.PLAN_TESTS
KEY_TDD = schema_check.PLAN_TDD
KEY_CRITICAL = schema_check.PLAN_CRITICAL
KEY_VERIFICATION = "verification"
KEY_BLOCKERS = "blockers"

MISSING_PLAN_MESSAGE = "El plan {path} no existe: el planner no lo escribió."
NOT_REGULAR_PLAN_MESSAGE = "El plan {path} no es un archivo regular (puede ser un enlace o una carpeta)."
PLAN_TOO_BIG_MESSAGE = "El plan {path} pesa más de {limit} bytes."
NOT_REWRITTEN_MESSAGE = "El planner no escribió el plan: {path} es el mismo archivo que había antes."
SCHEMA_UNAVAILABLE_MESSAGE = "No se pudo validar el plan: esquema no disponible ({detail})."
ID_MISMATCH_MESSAGE = "El id del plan es '{found}' y el del pedido es '{expected}'."
BRANCH_MISMATCH_MESSAGE = "La rama del plan es '{found}' y la del pedido es '{expected}'."
PLAN_PATH_FAILED_MESSAGE = "No se pudo pedir a board.py la ruta del plan."
JOB_START_FAILED_MESSAGE = "No se pudo registrar el plan y la etapa con board.py."
PLANNER_UNUSABLE_MESSAGE = "El planner no entregó una respuesta usable: {detail}"
EXPLORER_UNUSABLE_MESSAGE = "El explorer no entregó una respuesta usable: {detail}"
STAGE_SPEC_FORMAT = "{number}" + board.STAGE_SEPARATOR + "{name}"
EXPLORER_AGENT = "explorer"
PLANNER_AGENT = "planner"


@dataclass(frozen=True)
class Plan:
    """What the run needs from a valid plan.

    Attributes:
        path: Absolute path of the plan file.
        stage_name: ``stage.name``.
        files: Paths of ``stage.files``, in order.
        tdd: ``stage.tests.tdd``.
        critical: ``stage.tests.critical``.
        verification: ``stage.verification``.
        blockers: ``blockers`` of the plan; if not empty the run cannot start.
    """

    path: str
    stage_name: str
    files: Tuple[str, ...]
    tdd: bool
    critical: bool
    verification: Tuple[str, ...]
    blockers: Tuple[str, ...]


@dataclass(frozen=True)
class PlanReading:
    """What ``read_plan`` found: the plan, or every reason why there is none."""

    plan: Optional[Plan]
    errors: Tuple[str, ...]


def _regular_size(path: str) -> Optional[int]:
    """Return the size of a regular file that is not a link, or ``None`` for anything else."""
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return info.st_size if stat.S_ISREG(info.st_mode) else None


def file_digest(path: str) -> Optional[str]:
    """Return the sha256 of a regular file that is not a link and not larger than ``MAX_PLAN_BYTES``.

    Args:
        path: File to hash.

    Returns:
        The hexadecimal digest, or ``None`` if the file is missing, a link, a folder, too big or
        unreadable. It never raises.
    """
    size = _regular_size(path)
    if size is None or size > MAX_PLAN_BYTES:
        return None
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_PLAN_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_PLAN_BYTES:
        return None
    return hashlib.sha256(data).hexdigest()


def _file_problem(path: str) -> Optional[str]:
    """Return why the file cannot be read as a plan (missing, not regular or too big), or ``None``."""
    try:
        info = os.lstat(path)
    except OSError:
        return MISSING_PLAN_MESSAGE.format(path=path)
    if not stat.S_ISREG(info.st_mode):
        return NOT_REGULAR_PLAN_MESSAGE.format(path=path)
    if info.st_size > MAX_PLAN_BYTES:
        return PLAN_TOO_BIG_MESSAGE.format(path=path, limit=MAX_PLAN_BYTES)
    return None


def _identity_errors(data: Any, request: request_module.Request) -> List[str]:
    """Return the errors for an ``id`` or a ``branch`` that are not the request's."""
    if not isinstance(data, dict):
        return []
    errors = []
    for key, expected, message in (
        (KEY_ID, request.id, ID_MISMATCH_MESSAGE),
        (KEY_BRANCH, request.branch, BRANCH_MISMATCH_MESSAGE),
    ):
        found = data.get(key)
        if found != expected:
            errors.append(message.format(found=run_log.one_line(found, VALUE_LIMIT), expected=expected))
    return errors


def _build_plan(path: str, data: Any) -> Plan:
    """Build the ``Plan`` of a document that the schema already accepted."""
    stage = data[KEY_STAGE]
    tests = stage[KEY_TESTS]
    return Plan(
        path=path,
        stage_name=stage[KEY_NAME],
        files=tuple(item[KEY_PATH] for item in stage[KEY_FILES]),
        tdd=tests[KEY_TDD],
        critical=tests[KEY_CRITICAL],
        verification=tuple(stage[KEY_VERIFICATION]),
        blockers=tuple(data[KEY_BLOCKERS]),
    )


def read_plan(
    path: str,
    request: request_module.Request,
    before_digest: Optional[str],
    schema: Optional[Any] = None,
) -> PlanReading:
    """Read and validate the plan the ``planner`` wrote.

    Args:
        path: Where the plan must be.
        request: The validated request: the plan must carry its ``id`` and ``branch``.
        before_digest: ``file_digest`` of ``path`` before the ``planner`` ran, or ``None``; an equal
            digest means the ``planner`` did not write the plan in this run (D119).
        schema: Decoded plan schema; read from ``PLAN_SCHEMA_PATH`` when ``None``.

    Returns:
        The plan, or ``plan=None`` with every reason (Spanish). It never raises.
    """
    problem = _file_problem(path)
    if problem is not None:
        return PlanReading(None, (problem,))
    if before_digest is not None and file_digest(path) == before_digest:
        return PlanReading(None, (NOT_REWRITTEN_MESSAGE.format(path=path),))
    try:
        data = schema_check.read_json(path)
        if schema is None:
            schema = _read_schema()
    except ValueError as error:
        return PlanReading(None, (str(error),))
    errors = schema_check.check_plan(schema, data) + _identity_errors(data, request)
    if errors:
        return PlanReading(None, tuple(errors))
    return PlanReading(_build_plan(path, data), ())


def _read_schema() -> Any:
    """Read the plan schema; a failure is a ``ValueError`` in Spanish."""
    try:
        return schema_check.read_json(PLAN_SCHEMA_PATH)
    except ValueError as error:
        raise ValueError(SCHEMA_UNAVAILABLE_MESSAGE.format(detail=error)) from error


@dataclass(frozen=True)
class PlanningOutcome:
    """What the planning phase left.

    Attributes:
        plan: The valid plan, or ``None`` if the run ends here.
        plan_path: Absolute path of the plan, or ``None`` if it was never asked for.
        ending: How the run ends when it cannot go on; ``None`` if ``plan`` is valid.
    """

    plan: Optional[Plan]
    plan_path: Optional[str]
    ending: Optional[summary.RunEnding]


class _Finish(Exception):
    """Ends the planning phase with ``ending`` from any depth."""

    def __init__(self, ending: summary.RunEnding) -> None:
        super().__init__(ending.reason)
        self.ending = ending


@dataclass(frozen=True)
class _Phase:
    """What stays the same in the planning phase."""

    request: request_module.Request
    base_sha: str
    tools: review_round.RoundTools

    def end(self, result: str, reason: Optional[str], detail: Sequence[str] = ()) -> NoReturn:
        """End the phase with an early ending whose ``HEAD`` is the base."""
        raise _Finish(summary.early_ending(result, reason, detail, self.base_sha))

    def not_accepted(self, reason: str, detail: Sequence[str]) -> NoReturn:
        """End the phase as a run that cannot be accepted."""
        self.end(summary.RESULT_NOT_ACCEPTED, reason, detail)

    def note(self, result: gates.GateResult) -> None:
        """Trace and log a gate of the phase (it has no stage or iteration)."""
        gates.record_gate(self.tools.trace, result, None, None)
        self.tools.log.add_gate(result)


def _launch(phase: _Phase, agent: str, brief: str, resume: Optional[str] = None) -> launcher_module.Launch:
    """Launch a read-only agent and check that it left the repository as it was (D125).

    Raises:
        _Finish: If the launcher asks to stop or the agent touched the repository.
        git_client.GitError: If git cannot answer.
    """
    tools = phase.tools
    before = tools.git.snapshot(tools.root)
    launch = tools.launcher.launch(agent, brief, resume=resume)
    if launch.stop is not None:
        phase.end(board.RESULT_STOPPED, launch.stop)
    if launch.run is not None:
        touched = review_round.check_repo(tools, phase.request.branch, None, None, before)
        if touched:
            phase.not_accepted(review_cycle.REASON_GATE_FAILED, touched)
    return launch


def _explorer_report(phase: _Phase, launch: launcher_module.Launch) -> Tuple[verdicts.ExplorerReport, bool]:
    """Read and judge the report of the ``explorer``; return it and whether the launch was usable."""
    problem = review_cycle.unusable(launch)
    if problem is None:
        report = verdicts.read_explorer(review_round.answer_text(launch))
    else:
        report = verdicts.ExplorerReport(None, (EXPLORER_UNUSABLE_MESSAGE.format(detail=problem),))
    phase.note(gates.check_explorer(report))
    return report, problem is None


def _explore(phase: _Phase) -> Optional[str]:
    """Run the ``explorer`` (one retry if its report is unreadable) and return its findings, or ``None`` (D70)."""
    launch = _launch(phase, EXPLORER_AGENT, briefs.explorer_brief(phase.request, briefs.DEPTH_MEDIUM))
    report, usable = _explorer_report(phase, launch)
    if report.text is not None or not usable:
        return report.text
    retry = _launch(phase, EXPLORER_AGENT, briefs.explorer_retry_brief(report.problems), launch.run.session_id)
    return _explorer_report(phase, retry)[0].text


def _plan_gate(reading: PlanReading) -> gates.GateResult:
    """Return the ``plan`` gate of what ``read_plan`` found."""
    plan = reading.plan
    if plan is None:
        return gates.check_plan(reading.errors, (), None, None, ())
    return gates.check_plan((), plan.blockers, plan.tdd, plan.critical, plan.files)


def _judge_plan(
    phase: _Phase, launch: launcher_module.Launch, path: str, digest: Optional[str]
) -> Tuple[gates.GateResult, PlanReading]:
    """Read the plan after a ``planner`` run and judge it; the run ends if the launch gave nothing usable."""
    problem = review_cycle.unusable(launch)
    if problem is not None:
        phase.not_accepted(summary.REASON_PLANNER_FAILED, (PLANNER_UNUSABLE_MESSAGE.format(detail=problem),))
    reading = read_plan(path, phase.request, digest)
    gate = _plan_gate(reading)
    phase.note(gate)
    return gate, reading


def _plan(phase: _Phase, today: str, findings: Optional[str]) -> Tuple[Plan, str]:
    """Run the ``planner`` (one retry if the plan is invalid) and return the valid plan and its path."""
    request, tools = phase.request, phase.tools
    done, path = review_round.attempt(tools.trace, tools.board.plan_path, request.branch, today)
    if not done:
        phase.not_accepted(summary.REASON_BOARD_FAILED, (PLAN_PATH_FAILED_MESSAGE,))
    digest = file_digest(path)
    brief = briefs.planner_brief(request, path, PLAN_SCHEMA_PATH, SCHEMA_CHECK_PATH, findings, tools.log)
    launch = _launch(phase, PLANNER_AGENT, brief)
    gate, reading = _judge_plan(phase, launch, path, digest)
    if gate.outcome == gates.OUTCOME_RETURN:
        fix = briefs.planner_fix_brief(path, PLAN_SCHEMA_PATH, SCHEMA_CHECK_PATH, reading.errors)
        launch = _launch(phase, PLANNER_AGENT, fix, launch.run.session_id)
        gate, reading = _judge_plan(phase, launch, path, digest)
    if gate.outcome == gates.OUTCOME_RETURN:
        phase.not_accepted(summary.REASON_PLAN_INVALID, gate.reasons)
    if gate.outcome == gates.OUTCOME_FAIL:
        phase.not_accepted(summary.REASON_PLAN_BLOCKED, gate.reasons)
    return reading.plan, path


def _run(phase: _Phase, today: str) -> PlanningOutcome:
    """Run the phase: the ``explorer``, the ``planner`` and the registration of the plan."""
    tools = phase.tools
    tools.trace.phase(board.PHASE_PLANNING)
    findings = _explore(phase)
    plan, path = _plan(phase, today, findings)
    request = phase.request
    stage = STAGE_SPEC_FORMAT.format(number=board.FIRST_STAGE_NUMBER, name=plan.stage_name)
    done, _ = review_round.attempt(
        tools.trace, tools.board.job_start, request.id, request.title, request.path, request.branch, path, (stage,)
    )
    if not done:
        phase.not_accepted(summary.REASON_BOARD_FAILED, (JOB_START_FAILED_MESSAGE,))
    return PlanningOutcome(plan, path, None)


def run_planning(
    request: request_module.Request, base_sha: str, tools: review_round.RoundTools, today: str
) -> PlanningOutcome:
    """Run the planning phase of the complete path.

    Args:
        request: The validated request.
        base_sha: ``HEAD`` when the run started; it is the ``head_sha`` of every early ending.
        tools: Tools of the run (board, trace, log, launcher, git and root).
        today: Date as ``yyyymmdd``, for the name of the plan.

    Returns:
        The valid plan and its path; or ``ending`` with why the run cannot go on: a stop of the
        launcher (a cap is not accepted, D103), a repository an agent touched or git that cannot
        answer (``gate_failed``), ``board.py`` that failed (``board_failed``), a ``planner`` without a
        usable answer (``planner_failed``), a plan that is invalid after the retry (``plan_invalid``) or
        that declares ``blockers`` (``plan_blocked``).
    """
    try:
        return _run(_Phase(request, base_sha, tools), today)
    except _Finish as finish:
        return PlanningOutcome(None, None, finish.ending)
    except git_client.GitError as error:
        message = review_round.GIT_FAILED_MESSAGE.format(detail=error)
        ending = summary.early_ending(summary.RESULT_NOT_ACCEPTED, review_cycle.REASON_GATE_FAILED, (message,), base_sha)
        return PlanningOutcome(None, None, ending)
