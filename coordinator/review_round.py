"""Run one review round: the reviewers one after another, each checked, saved, registered and combined.

``run_review_round`` opens the round in ``board.json``, launches the ``reviewer`` and then the
``test-reviewer`` (if it takes part), all of them even if one rejects (D11, D88), checks after each
one that the repository is untouched, reads its verdict, saves its text exactly as it came and
registers it, and finally asks ``board.py combine`` for the decision. It never decides what to do
with the decision, never closes the job and never launches the ``implementer``. Whatever fails in
``board.py`` or in git is traced and never turns into an approval: ``combine`` is the only one that
applies the table of the verdict contract.

The text of a reviewer is data: it is only written as bytes inside ``veredictos/`` and reaches the
next brief through ``briefs`` (``data_block``). The reasons a person reads are in Spanish; internal
``ValueError`` messages stay in English.
"""

import os
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import board
import board_client
import briefs
import evidence
import gates
import git_client
import launcher as launcher_module
import request as request_module
import run_log
import run_trace
import verdicts

STEP_REPO_UNTOUCHED = "repo_untouched"
STEP_COMBINE = "combine"
HEAD_MISMATCH_MESSAGE = "El HEAD del repositorio es {found} y la ronda revisa {expected}."
GIT_FAILED_MESSAGE = "No se pudo comprobar el repositorio: {detail}"
VERDICT_OUTSIDE_MESSAGE = (
    "La ruta del veredicto de {reviewer} sale de la carpeta de veredictos del trabajo; no se escribió nada."
)
VERDICT_WRITE_FAILED_MESSAGE = "No se pudo guardar el veredicto de {reviewer}."
COMBINE_FAILED_MESSAGE = "No se pudo combinar los veredictos de la ronda con board.py."
TEMP_PREFIX = ".verdict-"
TEXT_ENCODING = "utf-8"
LONE_SURROGATE_HANDLER = "backslashreplace"
NO_ANCESTRY = git_client.Ancestry(rewritten=(), merges=())


@dataclass(frozen=True)
class ReviewSetup:
    """What stays the same in every round of a job.

    Attributes:
        request: The validated request.
        plan_path: Path of the plan in the complete path; ``None`` in the direct path.
        base_sha: ``HEAD`` before the work started.
        branch: Working branch the run owns.
        critical: Whether the plan marks the work as critical.
        with_test_reviewer: Whether the ``test-reviewer`` takes part (never in the direct path).
        coverage_reference: Global coverage before the work, or ``None``.
        previous_failures: Tests that already failed in the base commit (empty if none or not measured).

    Raises:
        ValueError: If the direct path asks for the ``test-reviewer``, which only the complete path has.
    """

    request: request_module.Request
    plan_path: Optional[str]
    base_sha: str
    branch: str
    critical: bool
    with_test_reviewer: bool
    coverage_reference: Optional[float]
    previous_failures: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Refuse a direct-path setup with the ``test-reviewer`` before any round is opened."""
        if self.request.path == request_module.PATH_DIRECT and self.with_test_reviewer:
            raise ValueError(briefs.DIRECT_WITH_TEST_REVIEWER_ERROR)

    @property
    def stage(self) -> Optional[int]:
        """Return the stage of the round: ``None`` in the direct path, the first one in the complete."""
        return None if self.request.path == request_module.PATH_DIRECT else board.FIRST_STAGE_NUMBER

    def reviewers(self) -> Tuple[str, ...]:
        """Return the reviewers of the round in launch order."""
        if self.with_test_reviewer:
            return (briefs.REVIEWER_AGENT, briefs.TEST_REVIEWER_AGENT)
        return (briefs.REVIEWER_AGENT,)


@dataclass(frozen=True)
class RoundTools:
    """What the round shares with the rest of the run and what tests replace.

    Attributes:
        board: Client of ``board.py``.
        trace: Writer of the run events.
        log: Log of the run that goes into the briefs.
        launcher: Launcher of the agents.
        git: The ``git_client`` module (or a double with ``snapshot`` and ``dirty_paths``).
        root: Repository root.
    """

    board: Any
    trace: Any
    log: run_log.RunLog
    launcher: Any
    git: Any
    root: str


@dataclass(frozen=True)
class ReviewerAnswer:
    """What one reviewer left: its final text, the verdict check and the file where it was saved."""

    name: str
    text: Optional[str]
    check: Optional[gates.VerdictCheck]
    file: Optional[str]


@dataclass(frozen=True)
class RoundResult:
    """Outcome of a round.

    Attributes:
        iteration: Round number.
        head_sha: Commit that was reviewed.
        answers: One answer per reviewer that was launched, in order.
        decision: The JSON of ``combine``, or ``None`` if the round did not get there.
        failure: Reasons (Spanish) why the round could not go on; empty if there were none.
        stop: Reason the launcher gave to stop the run, or ``None``.
    """

    iteration: int
    head_sha: str
    answers: Tuple[ReviewerAnswer, ...]
    decision: Optional[Dict[str, Any]]
    failure: Tuple[str, ...]
    stop: Optional[str]


def round_observations(
    result: RoundResult,
) -> Tuple[List[Tuple[str, verdicts.Observation]], List[Tuple[str, verdicts.Observation]]]:
    """Return the ``(reviewer, observation)`` pairs of a round: the blocking ones and the minor ones.

    Args:
        result: The round.

    Returns:
        Both lists in reviewer order, from the effective verdicts; answers without one are skipped.
    """
    blocking: List[Tuple[str, verdicts.Observation]] = []
    minor: List[Tuple[str, verdicts.Observation]] = []
    for item in result.answers:
        effective = None if item.check is None else item.check.effective
        if effective is None:
            continue
        blocking.extend((item.name, observation) for observation in effective.blocking)
        minor.extend((item.name, observation) for observation in effective.minor)
    return blocking, minor


def attempt(trace: Any, call: Callable[..., Any], *args: Any) -> Tuple[bool, Any]:
    """Call ``board.py`` through ``call``; trace a failure and return ``(False, None)`` instead of raising.

    Args:
        trace: Writer of the run events (``board_error``).
        call: The ``BoardClient`` method.
        *args: Its arguments.

    Returns:
        ``(True, result)``, or ``(False, None)`` after tracing a ``BoardCallError``.
    """
    try:
        return True, call(*args)
    except board_client.BoardCallError as error:
        trace.board_error(error)
        return False, None


def _re_review(previous: Optional[RoundResult], name: str) -> Optional[briefs.ReviewRound]:
    """Return what a re-review adds for reviewer ``name``, or ``None`` in the first round."""
    if previous is None:
        return None
    own = next((item.text for item in previous.answers if item.name == name), None)
    blocking, minor = round_observations(previous)
    return briefs.ReviewRound(previous.head_sha, own, blocking + minor)


def _brief(
    setup: ReviewSetup,
    name: str,
    head_sha: str,
    diff: Dict[str, Any],
    implementer_text: Any,
    suite: Optional[evidence.SuiteReport],
    red_green: Optional[evidence.RedGreenReport],
    previous: Optional[RoundResult],
    log: run_log.RunLog,
    modified_tests: Sequence[str] = (),
) -> str:
    """Return the brief of reviewer ``name``."""
    review = _re_review(previous, name)
    if name == briefs.TEST_REVIEWER_AGENT:
        return briefs.test_reviewer_brief(
            setup.request, setup.plan_path, setup.base_sha, head_sha, diff, setup.critical,
            setup.coverage_reference, implementer_text, log, review, name, suite, red_green, setup.previous_failures,
            modified_tests,
        )
    return briefs.reviewer_brief(
        setup.request, setup.plan_path, setup.base_sha, head_sha, diff, setup.critical,
        setup.with_test_reviewer, implementer_text, log, review, name, modified_tests,
    )


def _save_verdict(
    tools: RoundTools, setup: ReviewSetup, iteration: int, name: str, text: str
) -> Tuple[Optional[str], Tuple[str, ...]]:
    """Write ``text`` where ``verdict-path`` says, never outside the verdicts folder of the job.

    The folder of the path must be exactly ``board.verdicts_dir`` of the real root: a link in any
    step of ``.harness/trabajos/<id>/veredictos`` makes it differ and nothing is written.

    Args:
        tools: Tools of the round.
        setup: Setup of the round.
        iteration: Round number.
        name: Reviewer name.
        text: Final text of the reviewer, written as it is (lone surrogates as ``\\udXXX``).

    Returns:
        ``(path, ())`` when written; ``(None, ())`` if ``board.py`` could not give the path;
        ``(None, reasons)`` if the path is outside the folder or the write failed.
    """
    done, path = attempt(tools.trace, tools.board.verdict_path, setup.request.id, iteration, name, setup.stage)
    if not done:
        return None, ()
    expected = board.verdicts_dir(os.path.realpath(tools.root), setup.request.id)
    if os.path.realpath(os.path.dirname(path)) != expected or not os.path.basename(path):
        return None, (VERDICT_OUTSIDE_MESSAGE.format(reviewer=name),)
    content = text.encode(TEXT_ENCODING, LONE_SURROGATE_HANDLER)
    try:
        board.write_file_atomically(tools.root, path, content, TEMP_PREFIX)
    except board.BoardError:
        return None, (VERDICT_WRITE_FAILED_MESSAGE.format(reviewer=name),)
    return path, ()


def answer_text(launch: launcher_module.Launch) -> Optional[str]:
    """Return the final text of a launch, or ``None`` if the agent did not answer.

    Args:
        launch: What the launcher returned.

    Returns:
        The text of a run that ended without error and with a result; otherwise ``None``.
    """
    run = launch.run
    if run is None or run.error is not None or run.result is None:
        return None
    return run.result.result


def check_repo(
    tools: RoundTools, branch: str, stage: Optional[int], iteration: Optional[int], before: git_client.RepoSnapshot
) -> Tuple[str, ...]:
    """Check that a read-only agent left the repository as it was; trace and log the gate.

    Args:
        tools: Tools of the run (trace, log, git and root).
        branch: Working branch the run owns.
        stage: Stage number for the trace, if any.
        iteration: Round number for the trace, if any.
        before: Photo of the repository taken before launching the agent.

    Returns:
        The reasons of a ``fail``; empty otherwise. Git errors are for the caller.
    """
    after = tools.git.snapshot(tools.root)
    dirty = tools.git.dirty_paths(tools.root)
    result = gates.check_untouched(before, after, branch, NO_ANCESTRY, dirty, False)
    gates.record_gate(tools.trace, result, stage, iteration)
    tools.log.add_gate(result)
    return result.reasons if result.outcome == gates.OUTCOME_FAIL else ()


def _register(
    tools: RoundTools, setup: ReviewSetup, iteration: int, head_sha: str, name: str, text: str
) -> Tuple[ReviewerAnswer, Tuple[str, ...]]:
    """Read, check, save and register the verdict of one reviewer; return its answer and any failure."""
    check = gates.check_verdict(verdicts.parse_verdict(text), name)
    gates.record_gate(tools.trace, check.gate, setup.stage, iteration)
    tools.log.add_verdict(name, check)
    path, failure = _save_verdict(tools, setup, iteration, name, text)
    effective = check.effective
    if path is not None and effective is not None:
        attempt(
            tools.trace, tools.board.verdict, setup.request.id, name, effective.result,
            effective.confidence, path, head_sha, setup.stage,
        )
    return ReviewerAnswer(name, text, check, path), failure


def _review_one(
    tools: RoundTools,
    setup: ReviewSetup,
    name: str,
    iteration: int,
    head_sha: str,
    brief: str,
) -> Tuple[Optional[ReviewerAnswer], Tuple[str, ...], Optional[str]]:
    """Launch one reviewer and process what it left.

    Returns:
        Its answer (``None`` if the launcher refused to launch it), the failure reasons and the launcher's stop.
    """
    before = tools.git.snapshot(tools.root)
    if before.head != head_sha:
        return None, (HEAD_MISMATCH_MESSAGE.format(found=before.head, expected=head_sha),), None
    launch = tools.launcher.launch(name, brief, stage=setup.stage, iteration=iteration)
    if launch.run is None:
        not_launched = None if launch.stop is not None else ReviewerAnswer(name, None, None, None)
        return not_launched, (), launch.stop
    text = answer_text(launch)
    with tools.trace.step(STEP_REPO_UNTOUCHED, setup.stage, iteration) as step:
        touched = check_repo(tools, setup.branch, setup.stage, iteration, before)
        if touched:
            step.fail(gates.REASON_SEPARATOR.join(touched))
    if touched:
        return ReviewerAnswer(name, text, None, None), touched, launch.stop
    if text is None:
        return ReviewerAnswer(name, None, None, None), (), launch.stop
    answer, failure = _register(tools, setup, iteration, head_sha, name, text)
    return answer, failure, launch.stop


def run_review_round(
    setup: ReviewSetup,
    iteration: int,
    head_sha: str,
    diff: Dict[str, Any],
    implementer_text: Any,
    suite: Optional[evidence.SuiteReport],
    red_green: Optional[evidence.RedGreenReport],
    previous: Optional[RoundResult],
    tools: RoundTools,
) -> RoundResult:
    """Run one review round in series and return what happened.

    Args:
        setup: What stays the same in every round.
        iteration: Round number.
        head_sha: Commit under review (the repository must be there).
        diff: Result of ``diff-check``.
        implementer_text: Final report of the ``implementer``, or ``None``.
        suite: Suite measured at ``head_sha``, or ``None``.
        red_green: Red/green evidence, or ``None``.
        previous: The previous round, if this is a re-review.
        tools: Tools of the round.

    Returns:
        The round: ``failure`` if a reviewer touched the repository, git or the verdict folder
        failed, or the HEAD was not ``head_sha``; ``stop`` if the launcher asked to stop; otherwise
        the decision of ``combine`` (``None`` if ``combine`` failed, with ``failure`` set).

    Raises:
        ValueError: If the path of the request and the plan path do not match (see ``briefs``).
    """
    stage = setup.stage
    tools.trace.phase(board.PHASE_REVIEWING, stage, iteration)
    attempt(tools.trace, tools.board.review_start, setup.request.id, iteration, setup.base_sha, setup.reviewers(), stage)
    if stage is not None:
        attempt(tools.trace, tools.board.stage_set, setup.request.id, stage, board.STATUS_REVIEWING)
    try:
        modified_tests = tools.git.modified_existing_tests(tools.root, setup.base_sha)
    except git_client.GitError as error:
        return RoundResult(iteration, head_sha, (), None, (GIT_FAILED_MESSAGE.format(detail=error),), None)
    answers: List[ReviewerAnswer] = []
    for name in setup.reviewers():
        brief = _brief(
            setup, name, head_sha, diff, implementer_text, suite, red_green, previous, tools.log, modified_tests,
        )
        try:
            answer, failure, stop = _review_one(tools, setup, name, iteration, head_sha, brief)
        except git_client.GitError as error:
            return RoundResult(iteration, head_sha, tuple(answers), None, (GIT_FAILED_MESSAGE.format(detail=error),), None)
        if answer is not None:
            answers.append(answer)
        if failure or stop is not None:
            return RoundResult(iteration, head_sha, tuple(answers), None, failure, stop)
    with tools.trace.step(STEP_COMBINE, stage, iteration) as step:
        done, decision = attempt(tools.trace, tools.board.combine, setup.request.id)
        if not done:
            step.fail(COMBINE_FAILED_MESSAGE)
    failure = () if done else (COMBINE_FAILED_MESSAGE,)
    return RoundResult(iteration, head_sha, tuple(answers), decision, failure, None)
