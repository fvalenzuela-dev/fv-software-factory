"""Run one job from start to end: the branch, the planning, the review cycle and a closing that always happens.

``run_flow`` joins the pieces of the coordinator (D1, D2). It takes a photo of the repository and
creates the working branch (D122): a failure there raises the ``GitError`` and creates nothing, because
there is no job to close and the summary would land on the branch of the person. From the moment the
branch exists every ending goes through ``closing.close_run`` and ``RunControl.end`` runs afterwards,
always once (D101). An unexpected ``Exception`` ends the run as not accepted (``flow_error``) and an
interruption (``KeyboardInterrupt`` or ``SystemExit``, D116) closes it as stopped and is raised again
(D127). ``exit_code`` tells the person how the run went (D123). The messages a person reads are in
Spanish; internal errors stay in English.
"""

import datetime
from dataclasses import dataclass
from typing import Any, Callable, Optional, Tuple

import base_suite
import board
import closing
import evidence
import git_client
import planning
import process_runner
import request as request_module
import review_cycle
import review_round
import run_control
import run_log
import summary

STEP_CREATE_BRANCH = "create_branch"
FIRST_STAGE = 1
EXIT_OK = 0
EXIT_NOT_ACCEPTED = 1
EXIT_USAGE = 2
EXIT_STOPPED = 3
EXIT_PROBLEMS = 4

REASON_BOARD_FAILED = summary.REASON_BOARD_FAILED
REASON_SETUP_FAILED = summary.REASON_SETUP_FAILED
REASON_FLOW_ERROR = summary.REASON_FLOW_ERROR
INTERRUPTED = summary.INTERRUPTED

DATE_FORMAT = board.PLAN_DATE_FORMAT
ERROR_LIMIT = 300
JOB_START_FAILED_MESSAGE = "No se pudo crear el trabajo con board.py."
SETUP_FAILED_MESSAGE = "No se pudo preparar el control de la corrida: {detail}"
FLOW_ERROR_MESSAGE = "{kind}: {detail}"


def default_today() -> str:
    """Return today's date as ``yyyymmdd``, the form ``board.py plan-path`` takes."""
    return datetime.date.today().strftime(DATE_FORMAT)


@dataclass(frozen=True)
class FlowSetup:
    """What a run needs to know.

    Attributes:
        request: The validated request.
        root: Repository root, where the branch is created and the agents work.
        publish: Whether the branch may be pushed at all (``False`` keeps everything local).
    """

    request: request_module.Request
    root: str
    publish: bool


@dataclass(frozen=True)
class FlowTools:
    """The pieces of the run and what the tests replace.

    Attributes:
        board: Client of ``board.py``.
        trace: Writer of the run events.
        meter: Money and time of the run.
        control: ``RunControl`` of the run (``begin`` and ``end``).
        log: Log of the run that goes into the briefs.
        launcher: Launcher of the agents.
        git: The ``git_client`` module (or a double).
        runner: Process runner for ``git push`` and ``gh``.
        measure_suite: ``evidence.measure_suite`` or a double.
        red_green_evidence: ``evidence.red_green_evidence`` or a double.
        today: Returns the date as ``yyyymmdd``.
        planning: ``planning.run_planning`` or a double.
        cycle: ``review_cycle.run_review_cycle`` or a double.
        close: ``closing.close_run`` or a double.
    """

    board: Any
    trace: Any
    meter: Any
    control: Any
    log: run_log.RunLog
    launcher: Any
    git: Any = git_client
    runner: process_runner.ProcessRunner = process_runner.run_process
    measure_suite: Callable[..., evidence.SuiteReport] = evidence.measure_suite
    red_green_evidence: Callable[..., evidence.RedGreenReport] = evidence.red_green_evidence
    today: Callable[[], str] = default_today
    planning: Callable[..., Any] = planning.run_planning
    cycle: Callable[..., Any] = review_cycle.run_review_cycle
    close: Callable[..., Any] = closing.close_run


@dataclass(frozen=True)
class _Conducted:
    """How the conduct of the run ended and the steps to verify the work, for the closing."""

    ending: summary.RunEnding
    verification: Tuple[str, ...]


def _not_accepted(request: request_module.Request, base_sha: str, reason: str, detail: Tuple[str, ...]) -> _Conducted:
    """Return an ending that did not get to a plan: the verification is the acceptance of the request."""
    ending = summary.early_ending(summary.RESULT_NOT_ACCEPTED, reason, detail, base_sha)
    return _Conducted(ending, request.acceptance)


def _conduct(setup: FlowSetup, tools: FlowTools, base_sha: str) -> _Conducted:
    """Create the job, start the control and run the planning (complete path) and the review cycle."""
    request = setup.request
    done, _ = review_round.attempt(
        tools.trace, tools.board.job_start, request.id, request.title, request.path, request.branch
    )
    if not done:
        return _not_accepted(request, base_sha, REASON_BOARD_FAILED, (JOB_START_FAILED_MESSAGE,))
    try:
        tools.control.begin()
    except run_control.RunControlError as error:
        detail = SETUP_FAILED_MESSAGE.format(detail=run_log.one_line(error, ERROR_LIMIT))
        return _not_accepted(request, base_sha, REASON_SETUP_FAILED, (detail,))
    round_tools = review_round.RoundTools(
        tools.board, tools.trace, tools.log, tools.launcher, tools.git, setup.root
    )
    if request.path == request_module.PATH_DIRECT:
        review = review_round.ReviewSetup(request, None, base_sha, request.branch, False, False, None)
        cycle_setup = review_cycle.CycleSetup(review, None, None, request.limits.agent_timeout_s)
        return _run_cycle(tools, round_tools, cycle_setup, request.acceptance, None)
    background = base_suite.BackgroundSuite(
        setup.root, base_sha, request.limits.agent_timeout_s, tools.measure_suite, tools.trace, FIRST_STAGE
    )
    background.start()
    try:
        planned = tools.planning(request, base_sha, round_tools, tools.today())
        if planned.ending is not None:
            return _Conducted(planned.ending, request.acceptance)
        plan = planned.plan
        review = review_round.ReviewSetup(
            request, planned.plan_path, base_sha, request.branch, plan.critical, plan.tdd, None
        )
        cycle_setup = review_cycle.CycleSetup(review, plan.tdd, plan.files, request.limits.agent_timeout_s)
        return _run_cycle(tools, round_tools, cycle_setup, plan.verification, background)
    finally:
        background.cancel()


def _run_cycle(
    tools: FlowTools,
    round_tools: review_round.RoundTools,
    cycle_setup: review_cycle.CycleSetup,
    verification: Tuple[str, ...],
    background: Optional[base_suite.BackgroundSuite],
) -> _Conducted:
    """Run the review cycle with the suite of the base started in the background, if any."""
    limits = cycle_setup.review.request.limits
    cycle_tools = review_cycle.CycleTools(
        round_tools,
        tools.measure_suite,
        tools.red_green_evidence,
        base_suite=background,
        wait_limit=lambda: limits.total_timeout_s - tools.meter.elapsed_s,
        stop_requested=tools.control.stop_requested,
    )
    outcome = tools.cycle(cycle_setup, cycle_tools)
    return _Conducted(summary.ending_from_cycle(outcome), verification)


def run_flow(setup: FlowSetup, tools: FlowTools) -> closing.CloseOutcome:
    """Run a job from the branch to the closing.

    Args:
        setup: The request, the repository root and whether to publish.
        tools: The pieces of the run.

    Returns:
        What ``close_run`` did. The ending is ``approved``, ``not_accepted`` or ``stopped``; an
        unexpected ``Exception`` is ``not_accepted`` with ``flow_error`` (D127).

    Raises:
        git_client.GitError: If the photo or the creation of the branch fails; nothing was created
            (D122): no job, no closing and no ``end``.
        KeyboardInterrupt: After closing the run as stopped with the reason ``interrumpida``.
        SystemExit: Same as ``KeyboardInterrupt``.
    """
    request = setup.request
    before = tools.git.snapshot(setup.root)
    with tools.trace.step(STEP_CREATE_BRANCH, record_errors=False):
        begin = tools.git.continue_branch if request.is_correction else tools.git.start_branch
        base_sha = begin(setup.root, request.branch).base_sha
    interruption: Optional[BaseException] = None
    try:
        try:
            conducted = _conduct(setup, tools, base_sha)
        except Exception as error:
            kind = type(error).__name__
            detail = FLOW_ERROR_MESSAGE.format(kind=kind, detail=run_log.one_line(error, ERROR_LIMIT))
            conducted = _not_accepted(request, base_sha, REASON_FLOW_ERROR, (detail,))
        except (KeyboardInterrupt, SystemExit) as error:
            interruption = error
            ending = summary.early_ending(board.RESULT_STOPPED, INTERRUPTED, (), base_sha)
            conducted = _Conducted(ending, request.acceptance)
        close_setup = closing.CloseSetup(
            request, base_sha, before.branch, before.config_digest, conducted.verification, setup.publish
        )
        close_tools = closing.CloseTools(tools.board, tools.trace, tools.meter, setup.root, tools.runner, tools.git)
        outcome = tools.close(close_setup, conducted.ending, close_tools)
    finally:
        tools.control.end()
    if interruption is not None:
        raise interruption
    return outcome


def exit_code(outcome: closing.CloseOutcome) -> int:
    """Return the exit code of a run (D123).

    Args:
        outcome: What ``close_run`` did.

    Returns:
        ``0`` accepted without problems in the closing, ``4`` accepted with problems (the push or the
        pull request is missing), ``3`` cut from outside or interrupted, ``1`` anything else, including a
        spending or time cap and a result this function does not know.
    """
    result = outcome.ending.result
    if result == board.RESULT_APPROVED:
        return EXIT_PROBLEMS if outcome.problems else EXIT_OK
    if result == board.RESULT_STOPPED:
        return EXIT_STOPPED
    return EXIT_NOT_ACCEPTED
