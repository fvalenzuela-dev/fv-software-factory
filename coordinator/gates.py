"""The gates: pure decisions that check with data from git what an agent says it did.

"The agent proposes, the code disposes." Each gate receives data already read by
``git_client`` (or by ``board.py``) and returns a ``GateResult``; nothing here calls git or
starts a process. The outcome says what the coordinator does:

* ``pass``: nothing to report.
* ``friction``: it is noted and the reviewers are told.
* ``return``: the work goes back to the ``implementer`` as a blocking observation.
* ``fail``: the run ends as not accepted.
* ``omitted``: the reviewer's verdict is not registered; ``combine`` decides (a missing verdict).

The messages a person reads are in Spanish; identifiers and docstrings are in English.
"""

import re
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import board
import evidence
import git_client
import protect_secrets
import verdicts

OUTCOME_PASS = "pass"
OUTCOME_FRICTION = "friction"
OUTCOME_RETURN = "return"
OUTCOME_FAIL = "fail"
OUTCOME_OMITTED = "omitted"
PASSING_OUTCOMES = (OUTCOME_PASS, OUTCOME_FRICTION)
GATE_UNTOUCHED = "untouched"
GATE_TDD = "tdd"
GATE_PATHS = "paths"
GATE_SIZE = "size"
GATE_VERDICT = "verdict"
GATE_EXPLORER = "explorer"
GATE_SUITE = "suite"
GATE_PLAN = "plan"
SHORT_SHA_LENGTH = 7
REASON_SEPARATOR = " | "
TEST_ID_SEPARATOR = " "
LIST_SEPARATOR = verdicts.LIST_SEPARATOR

UNTOUCHED_CHECKED = "rama, refs ajenas, configuración de git, historia y árbol versionado"
UNTOUCHED_BRANCH_MESSAGE = "HEAD no está en la rama de trabajo '{branch}' (está en {current})."
UNTOUCHED_DETACHED = "HEAD desprendido"
UNTOUCHED_REF_CHANGED_MESSAGE = "La referencia {ref} cambió."
UNTOUCHED_REF_REMOVED_MESSAGE = "La referencia {ref} desapareció."
UNTOUCHED_REF_ADDED_MESSAGE = "Apareció la referencia {ref}."
UNTOUCHED_CONFIG_MESSAGE = "Cambió la configuración o los hooks de git."
UNTOUCHED_REWRITTEN_MESSAGE = "Se reescribió la historia: se perdieron los commits {shas}."
UNTOUCHED_MERGES_MESSAGE = "Hay commits de merge: {shas}."
UNTOUCHED_HEAD_MOVED_MESSAGE = "Un agente que no debía commitear movió HEAD a {sha}."
UNTOUCHED_DIRTY_MESSAGE = "Quedaron cambios versionados sin commitear: {paths}."

TDD_CHECKED = "asuntos, ámbitos, rondas y archivos de los commits de la etapa"
TDD_NO_COMMITS_MESSAGE = "La etapa no tiene commits."
TDD_INVALID_SUBJECT_MESSAGE = "El commit {sha} no tiene la forma tipo(ámbito): asunto con el ámbito {scope} y un tipo válido."
TDD_FUTURE_ROUND_MESSAGE = "El commit {sha} es de la ronda {commit_round}, pero la ronda actual es la {round_k}."
TDD_NO_ROUND_COMMITS_MESSAGE = "No hay commits de la ronda {round_k} (revisión {round_k}:)."
TDD_CODE_NOT_ALLOWED_MESSAGE = "El commit {sha} cambia código, pero la etapa no lleva TDD: solo se permiten docs y chore."
TDD_GREEN_WITHOUT_RED_MESSAGE = "El commit {sha} (verde) no tiene un rojo anterior en su ronda."
TDD_RED_WITHOUT_FILES_MESSAGE = "El commit rojo {sha} no tiene archivos."
TDD_RED_NOT_TESTS_MESSAGE = "El commit rojo {sha} toca archivos que no son de pruebas: {files}."
TDD_MISSING_PHASE_MESSAGE = "La primera ronda no tiene un commit {phase}."
TDD_PHASE_RED = "rojo"
TDD_PHASE_GREEN = "verde"
SUBJECT_PATTERN = re.compile(r"^(?P<type>[a-z]+)(?P<scope>\([^)]*\)): (?P<message>.*)$")
TYPE_TEST = "test"
CODE_TYPES = ("feat", "fix")
NON_CODE_TYPES = ("docs", "chore")
VALID_TYPES = (TYPE_TEST, "refactor") + CODE_TYPES + NON_CODE_TYPES
RED_MARK = "🔴"
FIRST_ROUND = 0

PATHS_CHECKED = "rutas cambiadas frente a las prohibidas y al plan"
PATHS_HARNESS_MESSAGE = "Se tocó una ruta del harness: {path}."
PATHS_GIT_MESSAGE = "Se tocó una ruta con un componente .git: {path}."
PATHS_SECRET_MESSAGE = "Se tocó un archivo que puede contener secretos (S-01): {path}."
PATHS_LINK_MESSAGE = "Se agregó o cambió un enlace simbólico o un submódulo: {path}."
PATHS_PROTECTED_MESSAGE = (
    "Se tocó una ruta protegida sin autorización del pedido: {path}. Deshaz ese cambio: el CI y la "
    "configuración de pruebas solo se modifican si el pedido lo pide."
)
PROTECTED_PATHS = (".github/workflows/", "pytest.ini", ".coveragerc", "tox.ini")
PATHS_OUTSIDE_PLAN_MESSAGE = "El archivo {path} no está en la lista del plan."
GIT_COMPONENT = ".git"
LINK_MODES = ("120000", "160000")
CURRENT_DIR_PREFIX = "./"

SIZE_CHECKED = "tamaño del cambio frente a los umbrales"
SIZE_EXCEEDED_MESSAGE = "Se superó el umbral de: {names}."

VERDICT_CHECKED = "resultado, observaciones, confianza, dudas y revisor del veredicto"
VERDICT_APPROVED_WITH_BLOCKING_MESSAGE = (
    "El revisor aprobó pero dejó observaciones bloqueantes: se registra como rechazo."
)
VERDICT_REJECTED_WITHOUT_BLOCKING_MESSAGE = "El revisor rechazó sin ninguna observación bloqueante."
VERDICT_MANUAL_WITH_BLOCKING_MESSAGE = "El revisor pidió revisión manual y dejó observaciones bloqueantes."
VERDICT_NO_DOUBTS_MESSAGE = "La confianza es baja y el revisor no explicó sus dudas."
VERDICT_REVIEWER_MISSING_MESSAGE = "El veredicto no dice quién es el revisor."
VERDICT_REVIEWER_MISMATCH_MESSAGE = "El veredicto dice que el revisor es '{declared}', pero se lanzó '{launched}'."

SUITE_CHECKED = "suite en HEAD, cobertura global y cobertura sobre el diff"
SUITE_RED_MESSAGE = "La suite falla en HEAD."
SUITE_NEW_FAILURES_MESSAGE = "La suite falla en HEAD con pruebas que no fallaban en la base: {tests}."
SUITE_PREVIOUS_FAILURES_MESSAGE = (
    "La suite falla en HEAD solo con fallas previas, no atribuibles a la etapa (ya fallaban en la base): {tests}."
)
SUITE_NOT_MEASURED_MESSAGE = "La suite no se midió: {reason}"
SUITE_LOW_DIFF_MESSAGE = "La cobertura sobre el diff es {percent} %, menor que el mínimo de {minimum} %."

PLAN_CHECKED = "forma, esquema, id, rama y bloqueos del plan"
PLAN_BLOCKED_MESSAGE = "El plan declara bloqueos: {blockers}"

EXPLORER_CHECKED = "secciones obligatorias del informe del explorer"
EXPLORER_UNREADABLE_MESSAGE = "La corrida sigue sin hallazgos del explorer: {problems}"


@dataclass(frozen=True)
class GateResult:
    """The result of one gate: its name, what to do, why (Spanish), what it checked and figures."""

    name: str
    outcome: str
    reasons: Tuple[str, ...]
    checked: str
    data: Dict[str, Any] = field(default_factory=dict)


def _short(sha: str) -> str:
    """Return the short form of a sha used in messages."""
    return sha[:SHORT_SHA_LENGTH]


def _decide(name: str, checked: str, fail: List[str], returned: List[str], friction: List[str],
            data: Optional[Dict[str, Any]] = None, omitted: Optional[List[str]] = None) -> GateResult:
    """Build a result: ``omitted`` beats ``fail``, then ``return`` and ``friction``; every reason is kept."""
    omitted = omitted or []
    if omitted:
        outcome = OUTCOME_OMITTED
    elif fail:
        outcome = OUTCOME_FAIL
    elif returned:
        outcome = OUTCOME_RETURN
    elif friction:
        outcome = OUTCOME_FRICTION
    else:
        outcome = OUTCOME_PASS
    return GateResult(name, outcome, tuple(omitted + fail + returned + friction), checked, data or {})


def check_untouched(
    before: git_client.RepoSnapshot,
    after: git_client.RepoSnapshot,
    branch: str,
    ancestry: git_client.Ancestry,
    dirty_paths: Sequence[str],
    commits_allowed: bool,
) -> GateResult:
    """Check that nobody but the agent's own commits touched the repository.

    Args:
        before: Photo taken before launching the agent.
        after: Photo taken when it came back.
        branch: Working branch the run owns.
        ancestry: Rewritten commits and merges between both heads (ignored without commits).
        dirty_paths: Tracked paths with uncommitted changes.
        commits_allowed: True for the ``implementer``; False for read-only agents.

    Returns:
        ``fail`` for another branch, a foreign ref, config or hooks, rewritten history, merges, a
        moved head without permission or dirty files for a read-only agent; ``return`` if the
        ``implementer`` left dirty files; otherwise ``pass``.
    """
    fail: List[str] = []
    returned: List[str] = []
    if after.branch != branch:
        current = after.branch or UNTOUCHED_DETACHED
        fail.append(UNTOUCHED_BRANCH_MESSAGE.format(branch=branch, current=current))
    own_ref = git_client.HEADS_PREFIX + branch
    for ref in sorted(set(before.refs) | set(after.refs)):
        if ref == own_ref or before.refs.get(ref) == after.refs.get(ref):
            continue
        if ref not in after.refs:
            fail.append(UNTOUCHED_REF_REMOVED_MESSAGE.format(ref=ref))
        elif ref not in before.refs:
            fail.append(UNTOUCHED_REF_ADDED_MESSAGE.format(ref=ref))
        else:
            fail.append(UNTOUCHED_REF_CHANGED_MESSAGE.format(ref=ref))
    if before.config_digest != after.config_digest:
        fail.append(UNTOUCHED_CONFIG_MESSAGE)
    if commits_allowed:
        if ancestry.rewritten:
            fail.append(UNTOUCHED_REWRITTEN_MESSAGE.format(shas=LIST_SEPARATOR.join(map(_short, ancestry.rewritten))))
        if ancestry.merges:
            fail.append(UNTOUCHED_MERGES_MESSAGE.format(shas=LIST_SEPARATOR.join(map(_short, ancestry.merges))))
    elif after.head != before.head:
        fail.append(UNTOUCHED_HEAD_MOVED_MESSAGE.format(sha=_short(after.head)))
    if dirty_paths:
        message = UNTOUCHED_DIRTY_MESSAGE.format(paths=LIST_SEPARATOR.join(dirty_paths))
        (returned if commits_allowed else fail).append(message)
    data = {"head_before": before.head, "head_after": after.head}
    return _decide(GATE_UNTOUCHED, UNTOUCHED_CHECKED, fail, returned, [], data)


def _commit_round(subject: str) -> int:
    """Return the round of a commit: its ``revisión <n>:`` mark or the first round."""
    match = board.REVISION_PATTERN.search(subject)
    return int(match.group(1)) if match else FIRST_ROUND


def needs_tdd(commits: Sequence[git_client.Commit]) -> bool:
    """Return True when any commit is not ``docs`` or ``chore`` (the direct path decides TDD this way)."""
    for item in commits:
        match = SUBJECT_PATTERN.match(item.subject)
        if not match or match.group("type") not in NON_CODE_TYPES:
            return True
    return False


def _red_problems(item: git_client.Commit) -> List[str]:
    """Return the reasons why a red commit is not made only of test files."""
    if not item.files:
        return [TDD_RED_WITHOUT_FILES_MESSAGE.format(sha=_short(item.sha))]
    others = [path for path in item.files if board.classify_path(path) != board.KIND_TEST]
    if others:
        return [TDD_RED_NOT_TESTS_MESSAGE.format(sha=_short(item.sha), files=LIST_SEPARATOR.join(others))]
    return []


def _is_red_subject(match: Optional["re.Match[str]"]) -> bool:
    """Return True for a parsed subject that is a red commit: type ``test`` with the red mark."""
    return bool(match) and match.group("type") == TYPE_TEST and match.group("message").startswith(RED_MARK)


def _scoped_subject(item: git_client.Commit, scope: str, round_k: int) -> Optional["re.Match[str]"]:
    """Return the parsed subject of ``item`` if it has ``scope`` and belongs to round ``round_k``, else ``None``."""
    match = SUBJECT_PATTERN.match(item.subject)
    if match and match.group("scope") == scope and _commit_round(item.subject) == round_k:
        return match
    return None


def phase_pairs(commits: Sequence[git_client.Commit], scope: str, round_k: int) -> List[evidence.PhasePair]:
    """Pair each red commit of a round with the first green commit after it.

    Args:
        commits: Commits oldest first.
        scope: Exact commit scope with its parentheses, as in ``check_tdd``.
        round_k: Round to pair (0 for the first implementation, ``k`` of ``revisión <k>:`` after).

    Returns:
        One ``PhasePair`` per red commit of the scope and round (a ``test`` commit without the red mark is a
        characterization test, not a red). ``green`` is the first ``feat``/``fix`` of the same scope and round
        after the red, or ``None``; ``later_files`` are the files of every commit after that green.
    """
    pairs: List[evidence.PhasePair] = []
    for index, item in enumerate(commits):
        if not _is_red_subject(_scoped_subject(item, scope, round_k)):
            continue
        green_index = None
        for later in range(index + 1, len(commits)):
            match = _scoped_subject(commits[later], scope, round_k)
            if match and match.group("type") in CODE_TYPES:
                green_index = later
                break
        if green_index is None:
            pairs.append(evidence.PhasePair(item, None, ()))
            continue
        later_files = tuple(path for later_commit in commits[green_index + 1:] for path in later_commit.files)
        pairs.append(evidence.PhasePair(item, commits[green_index], later_files))
    return pairs


def check_tdd(
    commits: Sequence[git_client.Commit], scope: str, tdd_required: bool, round_k: int,
) -> GateResult:
    """Check the TDD structure of ``<base>..HEAD`` (not that the tests fail for the right reason).

    Args:
        commits: Commits oldest first.
        scope: Exact commit scope with its parentheses, such as ``(id-E1)`` or ``(id)``.
        tdd_required: Whether the work has code; if not, only ``docs`` and ``chore`` are valid.
        round_k: Current round: 0 for the first implementation, ``k`` of ``revisión <k>:`` after.

    Returns:
        ``return`` with every violation (short sha in each reason), or ``pass``.
    """
    returned: List[str] = []
    rounds_with_commits: Set[int] = set()
    reds: Set[int] = set()
    greens: Set[int] = set()
    if not commits:
        returned.append(TDD_NO_COMMITS_MESSAGE)
    for item in commits:
        sha = _short(item.sha)
        match = SUBJECT_PATTERN.match(item.subject)
        if not match or match.group("scope") != scope or match.group("type") not in VALID_TYPES:
            returned.append(TDD_INVALID_SUBJECT_MESSAGE.format(sha=sha, scope=scope))
            continue
        commit_round = _commit_round(item.subject)
        if commit_round > round_k:
            returned.append(TDD_FUTURE_ROUND_MESSAGE.format(sha=sha, commit_round=commit_round, round_k=round_k))
            continue
        rounds_with_commits.add(commit_round)
        commit_type = match.group("type")
        if not tdd_required:
            if commit_type not in NON_CODE_TYPES:
                returned.append(TDD_CODE_NOT_ALLOWED_MESSAGE.format(sha=sha))
        elif _is_red_subject(match):
            reds.add(commit_round)
            returned.extend(_red_problems(item))
        elif commit_type in CODE_TYPES:
            greens.add(commit_round)
            if commit_round not in reds:
                returned.append(TDD_GREEN_WITHOUT_RED_MESSAGE.format(sha=sha))
    if commits and round_k not in rounds_with_commits:
        returned.append(TDD_NO_ROUND_COMMITS_MESSAGE.format(round_k=round_k))
    if tdd_required and commits:
        if FIRST_ROUND not in reds:
            returned.append(TDD_MISSING_PHASE_MESSAGE.format(phase=TDD_PHASE_RED))
        if FIRST_ROUND not in greens:
            returned.append(TDD_MISSING_PHASE_MESSAGE.format(phase=TDD_PHASE_GREEN))
    data = {"commits": len(commits), "round": round_k}
    return _decide(GATE_TDD, TDD_CHECKED, [], returned, [], data)


def _forbidden_reason(change: git_client.ChangedPath) -> Optional[str]:
    """Return why a changed path is forbidden, or ``None`` when it is allowed."""
    parts = [part.lower() for part in change.path.split(board.PATH_SEPARATOR)]
    if git_client.is_harness_path(change.path):
        return PATHS_HARNESS_MESSAGE.format(path=change.path)
    if GIT_COMPONENT in parts:
        return PATHS_GIT_MESSAGE.format(path=change.path)
    if protect_secrets.is_secret_path(change.path):
        return PATHS_SECRET_MESSAGE.format(path=change.path)
    if change.mode in LINK_MODES:
        return PATHS_LINK_MESSAGE.format(path=change.path)
    return None


def _plain_path(path: str) -> str:
    """Return ``path`` without a leading ``./``."""
    return path[len(CURRENT_DIR_PREFIX):] if path.startswith(CURRENT_DIR_PREFIX) else path


def _path_matches(path: str, entry: str) -> bool:
    """Return whether ``path`` is ``entry`` or inside the folder ``entry``, by whole components from the root.

    The entry may carry a leading ``./`` and a trailing ``/``; matching is case-sensitive, like git.
    """
    folder = _plain_path(entry).rstrip(board.PATH_SEPARATOR)
    return path == folder or path.startswith(folder + board.PATH_SEPARATOR)


def _unauthorized_protected(path: str, authorized: Sequence[str]) -> bool:
    """Return whether ``path`` is a protected path that no entry of ``authorized`` covers."""
    protected = any(_path_matches(path, entry) for entry in PROTECTED_PATHS)
    return protected and not any(_path_matches(path, entry) for entry in authorized)


def check_paths(
    changes: Sequence[git_client.ChangedPath],
    plan_files: Optional[Sequence[str]],
    allowed_protected: Optional[Sequence[str]] = None,
) -> GateResult:
    """Check the changed paths against the forbidden ones, the protected ones and, if given, the plan.

    Args:
        changes: Files changed in ``<base>..HEAD`` (a deleted file counts too).
        plan_files: ``stage.files`` paths of the plan, or ``None`` on the direct path.
        allowed_protected: Protected paths or folders the request authorizes (possibly empty), or ``None``
            to skip the protected rule (the publication check).

    Returns:
        ``fail`` for the harness folder, a ``.git`` component, a secret (``S-01``), a symlink or a
        submodule; ``return`` for a protected path (CI and test configuration) that the request does not
        authorize; ``friction`` for a change file outside the plan (tests and docs never); else ``pass``.
    """
    allowed = None if plan_files is None else {_plain_path(path) for path in plan_files}
    fail: List[str] = []
    returned: List[str] = []
    friction: List[str] = []
    for change in changes:
        reason = _forbidden_reason(change)
        if reason:
            fail.append(reason)
            continue
        if allowed_protected is not None and _unauthorized_protected(change.path, allowed_protected):
            returned.append(PATHS_PROTECTED_MESSAGE.format(path=change.path))
        if allowed is not None and board.classify_path(change.path) == board.KIND_CHANGE:
            if change.path not in allowed:
                friction.append(PATHS_OUTSIDE_PLAN_MESSAGE.format(path=change.path))
    return _decide(GATE_PATHS, PATHS_CHECKED, fail, returned, friction, {"files": len(changes)})


def check_size(diff_result: Dict[str, Any], mode: str) -> GateResult:
    """Check the ``exceeded`` list of ``diff-check``: only ``direct`` fails; ``stage`` has no size limit."""
    exceeded = list(diff_result["exceeded"])
    if not exceeded or mode != board.MODE_DIRECT:
        return _decide(GATE_SIZE, SIZE_CHECKED, [], [], [], dict(diff_result))
    reason = SIZE_EXCEEDED_MESSAGE.format(names=LIST_SEPARATOR.join(exceeded))
    return _decide(GATE_SIZE, SIZE_CHECKED, [reason], [], [], dict(diff_result))


@dataclass(frozen=True)
class VerdictCheck:
    """The verdict gate result and what to register: ``effective`` is ``None`` when nothing is."""

    gate: GateResult
    effective: Optional[verdicts.Verdict]


def _verdict_data(
    reviewer: str, declared: Optional[verdicts.Verdict], effective: Optional[verdicts.Verdict],
) -> Dict[str, Any]:
    """Return the figures of a verdict gate: never the text of the observations."""
    return {
        "reviewer": reviewer,
        "declared": declared.result if declared else None,
        "effective": effective.result if effective else None,
        "confidence": declared.confidence if declared else None,
        "blocking": len(declared.blocking) if declared else 0,
        "minor": len(declared.minor) if declared else 0,
    }


def check_verdict(reading: verdicts.VerdictReading, reviewer: str) -> VerdictCheck:
    """Check that what the reviewer wrote is consistent and decide what gets registered.

    Args:
        reading: The result of ``verdicts.parse_verdict`` on the reviewer's final text.
        reviewer: Name of the agent the coordinator launched.

    Returns:
        ``omitted`` (nothing registered) if the verdict is unreadable; ``return`` for an approval
        with blocking observations, registered as a rejection; ``friction`` for a rejection without
        blocking observations, a manual review with them, low confidence without doubts or a
        reviewer name that is missing or different; otherwise ``pass``.
    """
    verdict = reading.verdict
    if verdict is None:
        data = _verdict_data(reviewer, None, None)
        gate = _decide(GATE_VERDICT, VERDICT_CHECKED, [], [], [], data, list(reading.problems))
        return VerdictCheck(gate, None)
    returned: List[str] = []
    friction: List[str] = []
    effective = verdict
    has_blocking = bool(verdict.blocking)
    if verdict.result == board.VERDICT_APPROVED and has_blocking:
        returned.append(VERDICT_APPROVED_WITH_BLOCKING_MESSAGE)
        effective = replace(verdict, result=board.VERDICT_REJECTED)
    elif verdict.result == board.VERDICT_REJECTED and not has_blocking:
        friction.append(VERDICT_REJECTED_WITHOUT_BLOCKING_MESSAGE)
    elif verdict.result == board.VERDICT_MANUAL_REVIEW and has_blocking:
        friction.append(VERDICT_MANUAL_WITH_BLOCKING_MESSAGE)
    if verdict.confidence < board.MIN_APPROVAL_CONFIDENCE and not verdict.doubts:
        friction.append(VERDICT_NO_DOUBTS_MESSAGE)
    if verdict.reviewer is None:
        friction.append(VERDICT_REVIEWER_MISSING_MESSAGE)
    elif verdict.reviewer != reviewer:
        friction.append(VERDICT_REVIEWER_MISMATCH_MESSAGE.format(declared=verdict.reviewer, launched=reviewer))
    data = _verdict_data(reviewer, verdict, effective)
    return VerdictCheck(_decide(GATE_VERDICT, VERDICT_CHECKED, [], returned, friction, data), effective)


def record_gate(trace: Any, result: GateResult, stage: Optional[int], iteration: Optional[int]) -> None:
    """Write a gate result to the run trace (``RunTrace.gate``): ``friction`` still counts as passed."""
    trace.gate(
        name=result.name,
        passed=result.outcome in PASSING_OUTCOMES,
        checked=result.checked,
        reason=REASON_SEPARATOR.join(result.reasons) if result.reasons else None,
        data=result.data or None,
        stage=stage,
        iteration=iteration,
    )


def check_explorer(report: verdicts.ExplorerReport) -> GateResult:
    """Check the explorer's report: ``pass`` if it is readable, otherwise ``friction``, never ``fail``.

    Without findings the run goes on and the planner investigates by itself.
    """
    if report.text is not None:
        return _decide(GATE_EXPLORER, EXPLORER_CHECKED, [], [], [])
    reason = EXPLORER_UNREADABLE_MESSAGE.format(problems=REASON_SEPARATOR.join(report.problems))
    return _decide(GATE_EXPLORER, EXPLORER_CHECKED, [], [], [reason])


def _comparison(
    report: evidence.SuiteReport, base: Optional[evidence.SuiteReport]
) -> Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]]:
    """Return ``(new, previous)`` failures of a red ``report`` against ``base``, or ``None`` if they cannot be compared.

    Both suites must have been measured (green or red) with a readable list, and ``HEAD`` must list at
    least one failure; anything else cannot tell a new failure from an old one.
    """
    measured = (evidence.STATUS_GREEN, evidence.STATUS_RED)
    if report.status != evidence.STATUS_RED or not report.failures:
        return None
    if base is None or base.status not in measured or base.failures is None:
        return None
    known = set(base.failures)
    new = tuple(item for item in report.failures if item not in known)
    return new, tuple(item for item in report.failures if item in known)


def _one_line_ids(tests: Sequence[str]) -> str:
    """Return the test ids on one line each (an id comes from agent code), joined for a message."""
    return REASON_SEPARATOR.join(TEST_ID_SEPARATOR.join(item.split()) for item in tests)


def _suite_data(
    report: evidence.SuiteReport, comparison: Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]]
) -> Dict[str, Any]:
    """Return the figures of a suite report for the trace (never the output of pytest or the test ids)."""
    coverage, diff = report.coverage, report.diff_coverage
    return {
        "status": report.status,
        "lines_percent": None if coverage is None else coverage.lines_percent,
        "branches_percent": None if coverage is None else coverage.branches_percent,
        "diff_percent": None if diff is None else diff.percent,
        "changed_lines": None if diff is None else diff.changed_lines,
        "new_failures": None if comparison is None else len(comparison[0]),
        "previous_failures": None if comparison is None else len(comparison[1]),
    }


def check_suite(
    report: evidence.SuiteReport,
    min_diff_percent: float = evidence.MIN_DIFF_COVERAGE,
    base: Optional[evidence.SuiteReport] = None,
) -> GateResult:
    """Check the suite measured by Python: a new failure goes back to the implementer, the rest is friction at most.

    A red suite in ``HEAD`` is a fact (``T-12``), so the work goes back before the reviewers start, unless
    every failing test was already failing in the base: those are friction (not attributable to the stage).
    Without a comparable base the red suite goes back, as it always did. A suite that could not be
    measured, or a diff coverage below the minimum (``diff-cover`` only measures lines and an exclusion
    can be legitimate, ``T-09``), is friction: the ``test-reviewer`` decides with the numbers.

    Args:
        report: Result of ``evidence.measure_suite`` at ``HEAD`` (with the base, to get the diff).
        min_diff_percent: Minimum coverage of the diff; exactly the minimum passes.
        base: Result of ``evidence.measure_suite`` at the base commit, or ``None`` if there is none.

    Returns:
        The gate result, with the figures and the counts of new and previous failures in ``data``.
    """
    returned: List[str] = []
    friction: List[str] = []
    comparison = _comparison(report, base)
    if report.status == evidence.STATUS_RED:
        if comparison is None:
            returned.append(SUITE_RED_MESSAGE)
        elif comparison[0]:
            returned.append(SUITE_NEW_FAILURES_MESSAGE.format(tests=_one_line_ids(comparison[0])))
        else:
            friction.append(SUITE_PREVIOUS_FAILURES_MESSAGE.format(tests=_one_line_ids(comparison[1])))
    elif report.status == evidence.STATUS_NOT_MEASURED:
        friction.append(SUITE_NOT_MEASURED_MESSAGE.format(reason=report.reason))
    diff = report.diff_coverage
    if diff is not None and diff.percent < min_diff_percent:
        friction.append(SUITE_LOW_DIFF_MESSAGE.format(percent=diff.percent, minimum=min_diff_percent))
    return _decide(GATE_SUITE, SUITE_CHECKED, [], returned, friction, _suite_data(report, comparison))


def check_plan(
    errors: Sequence[str],
    blockers: Sequence[str],
    tdd: Optional[bool],
    critical: Optional[bool],
    files: Sequence[str],
) -> GateResult:
    """Check what ``planning.read_plan`` found: errors go back to the planner, blockers end the run.

    Args:
        errors: Reasons (Spanish) why the plan is invalid; empty if it is valid.
        blockers: ``blockers`` of a valid plan; they are text written by the planner.
        tdd: ``stage.tests.tdd`` of a valid plan, or ``None`` if there is no plan.
        critical: ``stage.tests.critical`` of a valid plan, or ``None``.
        files: ``stage.files`` paths of a valid plan.

    Returns:
        ``return`` with the errors as reasons; otherwise ``fail`` with one reason that joins every
        blocker; otherwise ``pass``. ``data`` only has counts and flags, never text of the plan.
    """
    returned = list(errors)
    failed = []
    if not returned and blockers:
        failed.append(PLAN_BLOCKED_MESSAGE.format(blockers=REASON_SEPARATOR.join(blockers)))
    data = {"errors": len(errors), "blockers": len(blockers), "tdd": tdd, "critical": critical, "files": len(files)}
    return _decide(GATE_PLAN, PLAN_CHECKED, failed, returned, [], data)
