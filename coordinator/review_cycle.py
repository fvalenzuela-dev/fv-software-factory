"""Run the cycle of one job: the ``implementer``, the gates, the review rounds and the corrections.

``run_review_cycle`` launches the ``implementer`` with a new session, checks with git and with the
suite what it left (``check_implementation``) and, if no gate sends the work back or fails, opens a
review round (``review_round.run_review_round``). When the work goes back, either because a gate
returned it or because the reviewers rejected it, it resumes **the same session** of the
``implementer`` (``--resume``) with a correction brief. Gates and reviews add to one counter of
returns kept here (D87, D90): the third return ends the run as not accepted without launching again.

The cycle never closes the job, never calls ``next_k``, never pushes and never opens a pull request:
it returns a ``CycleOutcome`` and ``run_flow`` decides what follows. Whatever fails in git or in
``diff-check`` is never an approval. Texts that a person reads are in Spanish; internal
``ValueError`` messages stay in English. Text that comes from an agent only reaches a brief through
``briefs`` (``data_block``).
"""

import dataclasses
import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import agent_runner
import base_suite as base_suite_module
import board
import board_client
import briefs
import evidence
import gates
import git_client
import launcher as launcher_module
import review_round

IMPLEMENTER_AGENT = "implementer"
STEP_SUITE_BASE = base_suite_module.STEP_SUITE_BASE
STEP_SUITE_HEAD = "suite_head"
STEP_RED_GREEN = "red_green"
RESULT_NOT_ACCEPTED = "not_accepted"
REASON_GATE_FAILED = "gate_failed"
REASON_REVIEW_FAILED = "review_failed"
REASON_IMPLEMENTER_FAILED = "implementer_failed"
DECISION_ACTION = "action"
DECISION_REASONS = "reasons"
DECISION_REJECT = "reject"
DECISION_REJECT_REASON = "reason"
IMPLEMENTER_FAILED_MESSAGE = "El implementer no entregó una respuesta usable: {detail}"
NO_SESSION_DETAIL = "la respuesta no trae una sesión que reanudar"
TIMEOUT_DETAIL = "cortado por el tope de tiempo del agente"
THREE_RETURNS_MESSAGE = "El trabajo volvió {count} veces al implementer: se llegó al máximo."
DIFF_CHECK_FAILED_MESSAGE = "No se pudo medir el tamaño del cambio con board.py."
SEVERITY = {
    gates.OUTCOME_PASS: 0,
    gates.OUTCOME_FRICTION: 1,
    gates.OUTCOME_RETURN: 2,
    gates.OUTCOME_FAIL: 3,
}
REPORTED_OUTCOMES = (gates.OUTCOME_FRICTION, gates.OUTCOME_RETURN)


@dataclass(frozen=True)
class CycleSetup:
    """What stays the same in every pass of the cycle.

    Attributes:
        review: Setup of the review rounds (request, plan, base, reviewers).
        tdd: ``tdd`` of the plan in the complete path; ``None`` in the direct one (it is deduced from the commits).
        plan_files: ``stage.files`` of the plan in the complete path; ``None`` in the direct one.
        measure_timeout_s: Seconds each measure of the suite or of the evidence may take.
    """

    review: review_round.ReviewSetup
    tdd: Optional[bool]
    plan_files: Optional[Tuple[str, ...]]
    measure_timeout_s: float


@dataclass(frozen=True)
class CycleTools:
    """What the cycle shares with the rest of the run and what tests replace.

    Attributes:
        round: Tools of the review round (board, trace, log, launcher, git and root).
        measure_suite: ``evidence.measure_suite`` or a double.
        red_green_evidence: ``evidence.red_green_evidence`` or a double.
        base_suite: Measure of the base already started in the background, or ``None`` (the cycle measures it).
        wait_limit: Seconds left of the total time of the run, or ``None`` for no limit.
        stop_requested: Tells whether someone asked from outside to stop the run, or ``None``.
    """

    round: review_round.RoundTools
    measure_suite: Callable[..., evidence.SuiteReport] = evidence.measure_suite
    red_green_evidence: Callable[..., evidence.RedGreenReport] = evidence.red_green_evidence
    base_suite: Optional[base_suite_module.BackgroundSuite] = None
    wait_limit: Optional[Callable[[], float]] = None
    stop_requested: Optional[Callable[[], bool]] = None


@dataclass(frozen=True)
class ImplementationCheck:
    """What the gates found after an ``implementer`` ran.

    Attributes:
        gates: Every gate that ran, in order.
        outcome: The worst outcome (``fail`` over ``return`` over ``friction`` over ``pass``).
        head_sha: ``HEAD`` after the ``implementer``.
        diff: Result of ``diff-check``.
        suite: Suite measured at ``head_sha``, or ``None`` (no TDD, or a gate stopped before).
        red_green: Red/green evidence, or ``None`` (no ``test-reviewer``, or a gate stopped before).
    """

    gates: Tuple[gates.GateResult, ...]
    outcome: str
    head_sha: str
    diff: Dict[str, Any]
    suite: Optional[evidence.SuiteReport]
    red_green: Optional[evidence.RedGreenReport]


@dataclass(frozen=True)
class CycleOutcome:
    """How the cycle ended.

    Attributes:
        result: ``approved``, ``not_accepted`` or ``stopped``.
        reason: ``None`` if approved; otherwise a ``board`` reason of ``combine``, ``gate_failed``,
            ``review_failed``, ``implementer_failed`` or the stop reason of the launcher.
        detail: Reasons (Spanish) that explain it.
        review_rounds: Review rounds that ran.
        returns: Times the work went back to the ``implementer``.
        head_sha: Last ``HEAD`` known (the reviewed one if approved).
        last_round: The last review round, or ``None`` if none ran.
        previous_failures: Tests that already failed in the base commit (empty if it was green or not measured).
    """

    result: str
    reason: Optional[str]
    detail: Tuple[str, ...]
    review_rounds: int
    returns: int
    head_sha: str
    last_round: Optional[review_round.RoundResult]
    previous_failures: Tuple[str, ...] = ()


@dataclass
class _State:
    """What changes while the cycle runs."""

    head_sha: str
    session_id: Optional[str] = None
    returns: int = 0
    review_rounds: int = 0
    previous: Optional[review_round.RoundResult] = None
    base_suite: Optional[evidence.SuiteReport] = None
    previous_failures: Tuple[str, ...] = ()
    implementer_ran: bool = False


class _Finish(Exception):
    """Ends the cycle with ``outcome`` from any depth."""

    def __init__(self, outcome: CycleOutcome) -> None:
        super().__init__(outcome.reason)
        self.outcome = outcome


def _outcome(state: _State, result: str, reason: Optional[str] = None, detail: Sequence[str] = ()) -> CycleOutcome:
    """Build the outcome of the cycle from its state."""
    return CycleOutcome(
        result, reason, tuple(detail), state.review_rounds, state.returns, state.head_sha, state.previous,
        state.previous_failures,
    )


def _not_accepted(state: _State, reason: str, detail: Sequence[str]) -> CycleOutcome:
    """Build the outcome of a run that cannot be accepted."""
    return _outcome(state, RESULT_NOT_ACCEPTED, reason, detail)


def _worst(results: Sequence[gates.GateResult]) -> str:
    """Return the worst outcome of ``results``."""
    return max((item.outcome for item in results), key=SEVERITY.__getitem__)


def _reasons(check: ImplementationCheck, outcomes: Tuple[str, ...]) -> Tuple[str, ...]:
    """Return the reasons of the gates of ``check`` whose outcome is one of ``outcomes``."""
    return tuple(reason for item in check.gates if item.outcome in outcomes for reason in item.reasons)


def _note(
    tools: CycleTools, results: List[gates.GateResult], result: gates.GateResult, stage: Optional[int], iteration: int
) -> None:
    """Trace and log a gate and keep its result."""
    gates.record_gate(tools.round.trace, result, stage, iteration)
    tools.round.log.add_gate(result)
    results.append(result)


def _mark(step: Any, result: gates.GateResult) -> None:
    """Mark a step as failed when its gate sent the work back or ended the run."""
    if result.outcome in (gates.OUTCOME_RETURN, gates.OUTCOME_FAIL):
        step.fail(gates.REASON_SEPARATOR.join(result.reasons))


def _gated(
    tools: CycleTools,
    results: List[gates.GateResult],
    name: str,
    stage: Optional[int],
    iteration: int,
    compute: Callable[[], gates.GateResult],
) -> None:
    """Run ``compute`` as a traced step (failed if the gate says ``return`` or ``fail``) and note its gate."""
    with tools.round.trace.step(name, stage, iteration) as step:
        result = compute()
        _mark(step, result)
    _note(tools, results, result, stage, iteration)


def _measure(
    setup: CycleSetup,
    tools: CycleTools,
    results: List[gates.GateResult],
    commits: Sequence[git_client.Commit],
    tdd_required: bool,
    head_sha: str,
    round_k: int,
    iteration: int,
    base_suite: Optional[evidence.SuiteReport],
) -> Tuple[Optional[evidence.SuiteReport], Optional[evidence.RedGreenReport]]:
    """Measure the suite (if the work has TDD) and then the red/green evidence (if the ``test-reviewer`` takes part).

    The suite gate is added to ``results``; the evidence is only measured while no gate sent the work back.
    """
    review = setup.review
    suite = None
    red_green = None
    if tdd_required:
        with tools.round.trace.step(STEP_SUITE_HEAD, review.stage, iteration) as step:
            suite = tools.measure_suite(tools.round.root, head_sha, review.base_sha, setup.measure_timeout_s)
            suite_gate = gates.check_suite(suite, base=base_suite)
            _mark(step, suite_gate)
        _note(tools, results, suite_gate, review.stage, iteration)
    if review.with_test_reviewer and _worst(results) in gates.PASSING_OUTCOMES:
        with tools.round.trace.step(STEP_RED_GREEN, review.stage, iteration):
            pairs = gates.phase_pairs(commits, briefs.commit_scope(review.request), round_k)
            red_green = tools.red_green_evidence(tools.round.root, pairs, setup.measure_timeout_s)
    return suite, red_green


def check_implementation(
    setup: CycleSetup,
    tools: CycleTools,
    round_k: int,
    before: git_client.RepoSnapshot,
    iteration: int,
    base_suite: Optional[evidence.SuiteReport] = None,
) -> ImplementationCheck:
    """Run the gates over what an ``implementer`` left and measure what the reviewers will need.

    Args:
        setup: Setup of the cycle.
        tools: Tools of the cycle.
        round_k: Correction round: 0 for the first implementation, ``k`` of ``revisión <k>:`` after.
        before: Photo of the repository taken before launching the ``implementer``.
        iteration: Round number the gates are traced with.
        base_suite: The suite measured at the base commit, to tell the failures the stage added from the ones
            the base already had; ``None`` if there is none.

    Returns:
        The gates, the worst outcome and the measures. The suite and the evidence are only measured
        when no gate gave ``return`` or ``fail``.

    Raises:
        git_client.GitError: If git cannot answer or a measure cannot create its worktree.
        board_client.BoardCallError: If ``diff-check`` fails.
    """
    review = setup.review
    git, root, stage = tools.round.git, tools.round.root, review.stage
    results: List[gates.GateResult] = []
    after = git.snapshot(root)

    def untouched() -> gates.GateResult:
        ancestry = git.ancestry(root, before.head, after.head)
        return gates.check_untouched(before, after, review.branch, ancestry, git.dirty_paths(root), True)

    _gated(tools, results, gates.GATE_UNTOUCHED, stage, iteration, untouched)
    commits = git.commits(root, review.base_sha)
    tdd_required = gates.needs_tdd(commits) if setup.tdd is None else setup.tdd
    scope = briefs.commit_scope(review.request)
    _gated(
        tools, results, gates.GATE_TDD, stage, iteration,
        lambda: gates.check_tdd(commits, scope, tdd_required, round_k),
    )
    _gated(
        tools, results, gates.GATE_PATHS, stage, iteration,
        lambda: gates.check_paths(
            git.changed_paths(root, review.base_sha), setup.plan_files, review.request.allow_protected_paths,
        ),
    )
    mode = review.request.diff_mode
    diffs: List[Dict[str, Any]] = []

    def size() -> gates.GateResult:
        diffs.append(tools.round.board.diff_check(review.base_sha, mode))
        return gates.check_size(diffs[0], mode)

    _gated(tools, results, gates.GATE_SIZE, stage, iteration, size)
    diff = diffs[0]
    suite = None
    red_green = None
    if _worst(results) in gates.PASSING_OUTCOMES:
        suite, red_green = _measure(
            setup, tools, results, commits, tdd_required, after.head, round_k, iteration, base_suite
        )
    return ImplementationCheck(tuple(results), _worst(results), after.head, diff, suite, red_green)


def _set_status(tools: CycleTools, review: review_round.ReviewSetup, status: str) -> None:
    """Set the stage status in ``board.json`` (complete path only); a failure is traced and the cycle goes on."""
    if review.stage is not None:
        review_round.attempt(tools.round.trace, tools.round.board.stage_set, review.request.id, review.stage, status)


def unusable(launch: launcher_module.Launch) -> Optional[str]:
    """Return why the launch of an agent cannot be used, or ``None`` if it can.

    Args:
        launch: What the launcher returned for an agent that was not stopped.

    Returns:
        The failure of the launcher, the error of the run (a timeout as ``TIMEOUT_DETAIL``) or a note
        that there is no session; ``None`` if the run is healthy and has a session to resume.
    """
    if launch.failure is not None:
        return launch.failure
    if launch.run.error == agent_runner.ERROR_TIMEOUT:
        return TIMEOUT_DETAIL
    if launch.run.error is not None:
        return launch.run.error
    if launch.run.session_id is None:
        return NO_SESSION_DETAIL
    return None


def _implement(
    state: _State,
    setup: CycleSetup,
    tools: CycleTools,
    brief: str,
    resume: Optional[str],
    round_k: int,
    iteration: int,
) -> Tuple[launcher_module.Launch, ImplementationCheck]:
    """Launch the ``implementer`` and check what it left.

    Returns:
        The launch and what the gates found.

    Raises:
        _Finish: If the launcher asks to stop, the ``implementer`` gave nothing usable or ``diff-check`` failed.
        git_client.GitError: If git cannot answer.
    """
    review, round_tools = setup.review, tools.round
    before = round_tools.git.snapshot(round_tools.root)
    launch = round_tools.launcher.launch(
        IMPLEMENTER_AGENT, brief, resume=resume, stage=review.stage, iteration=iteration
    )
    state.implementer_ran = launch.run is not None
    if launch.stop is not None:
        raise _Finish(_outcome(state, board.RESULT_STOPPED, launch.stop))
    problem = unusable(launch)
    if problem is not None:
        message = IMPLEMENTER_FAILED_MESSAGE.format(detail=problem)
        raise _Finish(_not_accepted(state, REASON_IMPLEMENTER_FAILED, (message,)))
    state.session_id = launch.run.session_id
    try:
        check = check_implementation(setup, tools, round_k, before, iteration, state.base_suite)
    except board_client.BoardCallError as error:
        round_tools.trace.board_error(error)
        raise _Finish(_not_accepted(state, REASON_GATE_FAILED, (DIFF_CHECK_FAILED_MESSAGE,))) from error
    state.head_sha = check.head_sha
    return launch, check


def _decide(state: _State, review: review_round.ReviewSetup, tools: CycleTools, result: review_round.RoundResult) -> None:
    """Turn the result of a round into the end of the cycle; return only when the work must go back.

    Raises:
        _Finish: If the launcher asked to stop, the round failed or ``combine`` approved or rejected.
    """
    if result.stop is not None:
        raise _Finish(_outcome(state, board.RESULT_STOPPED, result.stop))
    if result.failure:
        raise _Finish(_not_accepted(state, REASON_REVIEW_FAILED, result.failure))
    decision = result.decision
    action = decision[DECISION_ACTION]
    if action == board.ACTION_APPROVE:
        _set_status(tools, review, board.STATUS_APPROVED)
        raise _Finish(_outcome(state, board.RESULT_APPROVED))
    if action == board.ACTION_REJECT:
        rejected = decision[DECISION_REJECT]
        reason = REASON_REVIEW_FAILED if rejected is None else rejected[DECISION_REJECT_REASON]
        raise _Finish(_not_accepted(state, reason, decision[DECISION_REASONS]))


def _go_back(
    state: _State, review: review_round.ReviewSetup, tools: CycleTools, iteration: int
) -> None:
    """Count a return and move the stage back to ``implementing``.

    Raises:
        _Finish: If this return reaches ``board.MAX_REJECTIONS``; nothing is launched again.
    """
    state.returns += 1
    if state.returns >= board.MAX_REJECTIONS:
        message = THREE_RETURNS_MESSAGE.format(count=state.returns)
        raise _Finish(_not_accepted(state, board.REASON_THREE_REJECTIONS, (message,)))
    _set_status(tools, review, board.STATUS_RETURNED)
    _set_status(tools, review, board.STATUS_IMPLEMENTING)
    tools.round.trace.phase(board.STATUS_RETURNED, review.stage, iteration)
    tools.round.trace.phase(board.PHASE_IMPLEMENTING, review.stage, state.review_rounds + 1)


def _base_failures(report: evidence.SuiteReport) -> Tuple[str, ...]:
    """Return the tests that fail in the base (empty if it was green, not measured or its list is unreadable)."""
    if report.status != evidence.STATUS_RED or report.failures is None:
        return ()
    return report.failures


def _never_stop() -> bool:
    """Stand-in for ``CycleTools.stop_requested`` when nobody can ask to stop."""
    return False


def _base_report(setup: CycleSetup, tools: CycleTools, state: _State) -> evidence.SuiteReport:
    """Return the suite report of the base: awaited if it runs in the background, measured otherwise.

    Raises:
        _Finish: If the wait is cut by the total time or from outside; the measure is cancelled first.
        git_client.GitError: If the measure of the base fails in git.
    """
    running = tools.base_suite
    round_tools, review = tools.round, setup.review
    if running is None:
        with round_tools.trace.step(STEP_SUITE_BASE, review.stage):
            return tools.measure_suite(round_tools.root, review.base_sha, None, setup.measure_timeout_s)
    limit_s = math.inf if tools.wait_limit is None else tools.wait_limit()
    result = running.wait(limit_s, tools.stop_requested or _never_stop)
    if isinstance(result, str):
        running.cancel()
        raise _Finish(_outcome(state, board.RESULT_STOPPED, result))
    return result


def _run(setup: CycleSetup, tools: CycleTools, state: _State) -> CycleOutcome:
    """Run the passes of the cycle; every end of it is a ``_Finish``."""
    review, round_tools = setup.review, tools.round
    report = _base_report(setup, tools, state)
    state.base_suite = report
    state.previous_failures = _base_failures(report)
    review = dataclasses.replace(
        review, coverage_reference=evidence.coverage_reference(report), previous_failures=state.previous_failures
    )
    _set_status(tools, review, board.STATUS_IMPLEMENTING)
    round_tools.trace.phase(board.PHASE_IMPLEMENTING, review.stage, state.review_rounds + 1)
    brief = briefs.implementer_brief(
        review.request, review.plan_path, review.base_sha, setup.tdd, round_tools.log, state.previous_failures
    )
    resume = None
    round_k = gates.FIRST_ROUND
    while True:
        iteration = state.review_rounds + 1
        launch, check = _implement(state, setup, tools, brief, resume, round_k, iteration)
        if check.outcome == gates.OUTCOME_FAIL:
            raise _Finish(_not_accepted(state, REASON_GATE_FAILED, _reasons(check, (gates.OUTCOME_FAIL,))))
        blocking: List[Tuple[str, Any]] = []
        minor: List[Tuple[str, Any]] = []
        paths: List[str] = []
        if check.outcome != gates.OUTCOME_RETURN:
            result = review_round.run_review_round(
                review, iteration, check.head_sha, check.diff, review_round.answer_text(launch),
                check.suite, check.red_green, state.previous, round_tools,
            )
            state.review_rounds += 1
            state.previous = result
            _decide(state, review, tools, result)
            blocking, minor = review_round.round_observations(result)
            paths = [item.file for item in result.answers if item.file is not None]
        _go_back(state, review, tools, iteration)
        round_k = state.returns
        brief = briefs.implementer_fix_brief(
            review.request, round_k, check.head_sha, blocking, minor, _reasons(check, REPORTED_OUTCOMES),
            paths, round_tools.log,
        )
        resume = state.session_id


def _with_real_head(outcome: CycleOutcome, state: _State, tools: CycleTools) -> CycleOutcome:
    """Return ``outcome`` with the ``HEAD`` the repository has now, if an ``implementer`` ran.

    Whatever ended the cycle (a stop, a failed gate, a git error), the ``implementer`` may have left
    commits that the state never saw. If git cannot answer, the last known ``HEAD`` stays.
    """
    if not state.implementer_ran:
        return outcome
    try:
        head = tools.round.git.snapshot(tools.round.root).head
    except git_client.GitError:
        return outcome
    return dataclasses.replace(outcome, head_sha=head)


def run_review_cycle(setup: CycleSetup, tools: CycleTools) -> CycleOutcome:
    """Run the cycle of a job: implement, check, review and correct until it ends.

    Args:
        setup: What stays the same in every pass.
        tools: Tools of the cycle.

    Returns:
        How it ended: ``approved``; ``not_accepted`` (a failed gate, a failed round, a rejection or doubt
        of ``combine``, an ``implementer`` that gave nothing usable, or the third return); or ``stopped``
        (the stop mark, the budget or the time). A git error or a failing ``diff-check`` is
        ``not_accepted`` with ``gate_failed``, never an approval.

    Raises:
        ValueError: If the plan path and the request path do not match (see ``briefs``).
    """
    state = _State(setup.review.base_sha)
    try:
        outcome = _run(setup, tools, state)
    except _Finish as finish:
        outcome = finish.outcome
    except git_client.GitError as error:
        message = review_round.GIT_FAILED_MESSAGE.format(detail=error)
        outcome = _not_accepted(state, REASON_GATE_FAILED, (message,))
    return _with_real_head(outcome, state, tools)
