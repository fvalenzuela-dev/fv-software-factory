"""What Python measures about the code of a run, so the ``test-reviewer`` only has to judge.

The suite, its global coverage and the coverage of the diff are measurements, not judgments. This
module runs them in a temporary worktree of the repository (``git_client.temporary_worktree``, outside
the working tree) with the interpreter of the project, and hands the numbers over as a
``SuiteReport``. It only measures Python projects (the manifests of the Python row of the table
"Lenguaje del proyecto" of ``coding-standards``): in any other case, or when a tool is missing, the
report says ``not_measured`` and the ``test-reviewer`` measures as before.

The code under test was written by an agent, so the child processes never inherit the sensitive
variables of rule ``S-02``, no report is trusted blindly (size limit, readers that never raise) and
the output of pytest is never copied whole: only a short masked excerpt, for the reason.

The messages a person reads are in Spanish; identifiers and docstrings are in English.
"""

import fnmatch
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import board
import git_client
import process_runner
import protect_secrets
import traces_redact

PYTHON_MANIFESTS = ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile")
PYTHON_REQUIREMENTS_NAME = "requirements*.txt"
PYTHON_REQUIREMENTS_PATTERN = re.compile(r"requirements.*\.txt")
VENV_PYTHON = os.path.join(".venv", "bin", "python")

STATUS_GREEN = "green"
STATUS_RED = "red"
STATUS_NOT_MEASURED = "not_measured"
PYTEST_EXIT_OK = 0
PYTEST_EXIT_FAILED = 1
PYTEST_EXIT_NO_TESTS = 5

MIN_DIFF_COVERAGE = 80.0
MAX_REPORT_BYTES = 5_000_000
REASON_EXCERPT_LIMIT = 300
EXCERPT_WINDOW = REASON_EXCERPT_LIMIT * 4
PERCENT_FACTOR = 100
PERCENT_DECIMALS = 2
MAX_RATE = 1
MAX_PERCENT = 100

TOOLS_CHECK_CODE = "import pytest, pytest_cov, diff_cover"
COVERAGE_REPORT_NAME = "coverage.xml"
DIFF_REPORT_NAME = "diff.json"
DIFF_FORMAT_PREFIX = "json:"
CHILD_PATH_SEPARATOR = os.pathsep
SOURCE_DIR_NAME = "src"
COVERAGE_FILE_NAME = ".coverage"
VARIABLE_PYTHONPATH = "PYTHONPATH"
VARIABLE_COVERAGE_FILE = "COVERAGE_FILE"
VARIABLE_NO_BYTECODE = "PYTHONDONTWRITEBYTECODE"
NO_BYTECODE_VALUE = "1"
LINE_RATE_ATTRIBUTE = "line-rate"
BRANCH_RATE_ATTRIBUTE = "branch-rate"
WORD_SEPARATOR = " "
XML_FORBIDDEN_MARKERS = ("<!DOCTYPE", "<!ENTITY")

STATUS_MEASURED = "measured"
RUN_NO_TESTS = "no_tests"
OUTCOME_PASSED = "passed"
OUTCOME_FAILED = "failed"
OUTCOME_ERROR = "error"
OUTCOME_SKIPPED = "skipped"
FAILING_OUTCOMES = (OUTCOME_FAILED, OUTCOME_ERROR)
CHILD_OUTCOMES = (("failure", OUTCOME_FAILED), ("error", OUTCOME_ERROR), ("skipped", OUTCOME_SKIPPED))
CLASS_VALID = "valid"
CLASS_TO_CONFIRM = "to_confirm"
CLASS_INVALID = "invalid"
CLASS_PASSED = "passed"
VALID_EXCEPTIONS = ("AssertionError",)
INVALID_EXCEPTIONS = ("SyntaxError", "IndentationError", "TabError")
GREEN_RAN = "ran"
GREEN_COVERED_BY_HEAD = "covered_by_head"
GREEN_NONE = "no_green"
MESSAGE_LIMIT = 300
JUNIT_REPORT_NAME = "junit.xml"
JUNIT_ROOTS = ("testsuites", "testsuite")
JUNIT_TEST_CASE = "testcase"
JUNIT_MESSAGE_ATTRIBUTE = "message"
COLLECTION_FAILURE_MESSAGE = "collection failure"
TEST_ID_SEPARATOR = "::"
TEST_MODULE_PATTERNS = ("test_*.py", "*_test.py")
DOCUMENTATION_SUFFIX = ".md"
DOCUMENTATION_FOLDER = "docs"
EXCEPTION_LINE_PATTERN = re.compile(r"^E[ \t]+([A-Za-z_][\w.]*):", re.MULTILINE)
ERROR_LINE_PATTERN = re.compile(r"^E[ \t]+(.*\S)[ \t]*$", re.MULTILINE)
LOCATION_LINE_PATTERN = re.compile(r"^\S+:\d+: ([A-Za-z_][\w.]*)$")
MESSAGE_PREFIX_PATTERN = re.compile(r"^([A-Za-z_][\w.]*):")
FIXTURE_PATTERN = re.compile(r"fixture '[^']*' not found")

NOT_PYTHON_REASON = "el proyecto no es Python (no tiene un manifiesto de Python en la raíz)"
TOOLS_MISSING_REASON = "faltan herramientas (pytest, pytest-cov o diff-cover) en el intérprete del proyecto"
NO_TESTS_REASON = "sin pruebas: pytest no recolectó ninguna"
TIMEOUT_REASON = "tiempo agotado"
PYTEST_ERROR_REASON = "pytest terminó con el código {code}: {excerpt}"
JUNIT_UNREADABLE_REASON = "no se pudo leer el informe JUnit de pytest"
CONSTANT_NOT_ALLOWED_MESSAGE = "constant {name} is not valid JSON"


@dataclass(frozen=True)
class Coverage:
    """Global coverage of the suite, as percentages with two decimals."""

    lines_percent: float
    branches_percent: float


@dataclass(frozen=True)
class FileMisses:
    """The changed lines of one file that no test covers."""

    path: str
    lines: Tuple[int, ...]


@dataclass(frozen=True)
class DiffCoverage:
    """Coverage of the changed lines (``diff-cover``): percentage, changed lines and the misses per file."""

    percent: float
    changed_lines: int
    violations: Tuple[FileMisses, ...]


@dataclass(frozen=True)
class SuiteReport:
    """What was measured at one commit.

    Attributes:
        status: ``green``, ``red`` or ``not_measured``.
        reason: Why nothing was measured (Spanish, one short line); ``None`` when measured.
        coverage: Global coverage, or ``None`` if it could not be read.
        diff_coverage: Coverage of the diff, or ``None`` (no base, or ``diff-cover`` failed).
        failures: ``test_id`` of the tests that failed or errored (collection errors included); ``()`` if the
            suite is green and ``None`` if they could not be read (not measured, or an unreadable JUnit report).
    """

    status: str
    reason: Optional[str]
    coverage: Optional[Coverage]
    diff_coverage: Optional[DiffCoverage]
    failures: Optional[Tuple[str, ...]] = None


@dataclass(frozen=True)
class PhasePair:
    """A red commit, the first green commit that follows it and the files changed after that green.

    Attributes:
        red: The red commit (only tests).
        green: The first ``feat``/``fix`` commit of the same round after the red, or ``None``.
        later_files: Files of every commit after the green (empty without a green).
    """

    red: git_client.Commit
    green: Optional[git_client.Commit]
    later_files: Tuple[str, ...]


@dataclass(frozen=True)
class TestOutcome:
    """The result of one test read from a JUnit report.

    Attributes:
        test_id: ``classname::name``, or only the name when the classname is empty (a collection error).
        outcome: ``passed``, ``failed``, ``error`` or ``skipped``.
        exception: Type of the exception (``AssertionError``), or ``None`` if it could not be read.
        message: Short masked message (at most ``MESSAGE_LIMIT`` characters); empty if the test passed.
    """

    test_id: str
    outcome: str
    exception: Optional[str]
    message: str


@dataclass(frozen=True)
class TestRun:
    """What happened when some test files ran at one commit.

    Attributes:
        status: ``measured``, ``no_tests`` (nothing to run, pytest was not launched or found nothing) or
            ``not_measured``.
        reason: Why it was not measured (Spanish); ``None`` otherwise.
        outcomes: One result per test.
    """

    status: str
    reason: Optional[str]
    outcomes: Tuple[TestOutcome, ...]


@dataclass(frozen=True)
class PhaseEvidence:
    """The evidence of one red commit and of its green.

    Attributes:
        red_sha: Full sha of the red commit.
        green_sha: Full sha of the green commit, or ``None``.
        files: The test modules of the red commit that were run.
        red_run: The run at the red commit.
        green_mode: ``ran`` (the same files ran at the green), ``covered_by_head`` (only documentation
            changed after the green, so the suite at ``HEAD`` covers it) or ``no_green``.
        green_run: The run at the green commit when ``green_mode`` is ``ran``, else ``None``.
    """

    red_sha: str
    green_sha: Optional[str]
    files: Tuple[str, ...]
    red_run: TestRun
    green_mode: str
    green_run: Optional[TestRun]


@dataclass(frozen=True)
class RedGreenReport:
    """The red/green evidence of a round: ``measured`` or ``not_measured`` (with the reason) and the phases."""

    status: str
    reason: Optional[str]
    phases: Tuple[PhaseEvidence, ...]


def is_python_project(root: str) -> bool:
    """Return True when ``root`` has a Python manifest (a regular file) in its top folder."""
    for name in PYTHON_MANIFESTS:
        if os.path.isfile(os.path.join(root, name)):
            return True
    try:
        names = os.listdir(root)
    except OSError:
        return False
    return any(
        PYTHON_REQUIREMENTS_PATTERN.fullmatch(name) and os.path.isfile(os.path.join(root, name)) for name in names
    )


def python_interpreter(root: str) -> str:
    """Return ``<root>/.venv/bin/python`` if it is an executable file, otherwise ``sys.executable``."""
    candidate = os.path.join(root, VENV_PYTHON)
    if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
        return candidate
    return sys.executable


def _without_secrets(base: Mapping[str, str]) -> Dict[str, str]:
    """Return a copy of ``base`` without the sensitive variables of ``S-02`` (never read by name)."""
    return {name: value for name, value in base.items() if name not in protect_secrets.SENSITIVE_VARIABLE_NAMES}


def child_environment(worktree: str, temp_dir: str, base: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Return the environment of the measuring processes.

    Args:
        worktree: Temporary worktree; it goes first in ``PYTHONPATH`` so the code under test comes from it.
        temp_dir: Temporary folder that holds the coverage data file, outside the repository.
        base: Settings to start from; the process environment if ``None``.

    Returns:
        A copy without the sensitive variables of ``S-02`` (``protect_secrets``), with ``PYTHONPATH``,
        ``COVERAGE_FILE`` and no bytecode files.
    """
    env = _without_secrets(os.environ if base is None else base)
    parts = [os.path.join(worktree, SOURCE_DIR_NAME), worktree]
    previous = env.get(VARIABLE_PYTHONPATH)
    if previous:
        parts.append(previous)
    env[VARIABLE_PYTHONPATH] = CHILD_PATH_SEPARATOR.join(parts)
    env[VARIABLE_COVERAGE_FILE] = os.path.join(temp_dir, COVERAGE_FILE_NAME)
    env[VARIABLE_NO_BYTECODE] = NO_BYTECODE_VALUE
    return env


def tools_available(
    python: str, runner: process_runner.ProcessRunner, cwd: str, env: Mapping[str, str], timeout_s: float,
) -> bool:
    """Return True when ``python`` can import pytest, pytest-cov and diff-cover (isolated mode)."""
    outcome = runner([python, "-I", "-c", TOOLS_CHECK_CODE], cwd=cwd, timeout_s=timeout_s, env=env)
    return outcome.returncode == PYTEST_EXIT_OK and not outcome.timed_out


def _is_finite_number(value: Any) -> bool:
    """Return True for an ``int`` or ``float`` that is finite (``bool`` is not a number here)."""
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _rate_to_percent(value: Optional[str]) -> Optional[float]:
    """Convert a coverage rate attribute (0 to 1) to a percentage, or ``None`` if it is not a valid rate."""
    try:
        rate = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(rate) or rate < 0 or rate > MAX_RATE:
        return None
    return round(rate * PERCENT_FACTOR, PERCENT_DECIMALS)


def _parse_xml(text: str) -> Optional[ElementTree.Element]:
    """Parse a report written by a process that runs the code of an agent, or return ``None``.

    The text is refused when it is bigger than ``MAX_REPORT_BYTES`` or declares a ``DOCTYPE`` or an entity
    (the parser would expand nested entities into gigabytes); it is also refused when it is not XML.
    """
    if len(text) > MAX_REPORT_BYTES or any(marker in text for marker in XML_FORBIDDEN_MARKERS):
        return None
    try:
        return ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError):
        return None


def parse_coverage_xml(text: str) -> Optional[Coverage]:
    """Read the global line and branch coverage from a Cobertura ``coverage.xml``.

    Args:
        text: Content of the report.

    Returns:
        The coverage, or ``None`` if the text is too big, is not XML or the rates are missing or odd.
        It never raises.
    """
    root = _parse_xml(text)
    if root is None:
        return None
    lines = _rate_to_percent(root.get(LINE_RATE_ATTRIBUTE))
    branches = _rate_to_percent(root.get(BRANCH_RATE_ATTRIBUTE))
    if lines is None or branches is None:
        return None
    return Coverage(lines_percent=lines, branches_percent=branches)


def _reject_constant(name: str) -> Any:
    """Refuse ``NaN`` and ``Infinity`` while parsing JSON (they are not JSON)."""
    raise ValueError(CONSTANT_NOT_ALLOWED_MESSAGE.format(name=name))


def _is_count(value: Any) -> bool:
    """Return True for an integer of at least 0 that is not a ``bool``."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _file_misses(stats: Any) -> Optional[List[FileMisses]]:
    """Return the files with uncovered lines from ``src_stats``, or ``None`` if the shape is odd."""
    if not isinstance(stats, dict):
        return None
    misses = []
    for path, entry in stats.items():
        if not isinstance(entry, dict):
            return None
        lines = entry.get("violation_lines", [])
        if not isinstance(lines, list) or not all(_is_count(line) for line in lines):
            return None
        if lines:
            misses.append(FileMisses(path=path, lines=tuple(lines)))
    return misses


def parse_diff_cover_json(text: str) -> Optional[DiffCoverage]:
    """Read the coverage of the diff from the JSON report of ``diff-cover``.

    Args:
        text: Content of the report.

    Returns:
        The coverage; a diff without changed lines is 100 % with no misses. ``None`` if the text is too
        big, is not JSON or has odd values (``bool``, negative, ``NaN``). It never raises.
    """
    if len(text) > MAX_REPORT_BYTES:
        return None
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or not _is_count(data.get("num_changed_lines")):
        return None
    changed = data["num_changed_lines"]
    if changed == 0:
        return DiffCoverage(percent=float(MAX_PERCENT), changed_lines=0, violations=())
    percent = data.get("total_percent_covered")
    misses = _file_misses(data.get("src_stats"))
    if not _is_finite_number(percent) or not 0 <= percent <= MAX_PERCENT or misses is None:
        return None
    return DiffCoverage(percent=float(percent), changed_lines=changed, violations=tuple(misses))


def _read_report(path: str) -> Optional[str]:
    """Return the text of a report the child process wrote, or ``None`` if it is missing, big or unreadable."""
    try:
        if os.path.getsize(path) > MAX_REPORT_BYTES:
            return None
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, ValueError):
        return None


def _excerpt(text: str) -> str:
    """Return the end of ``text`` on one line, masked and trimmed (never the whole output)."""
    tail = text[-EXCERPT_WINDOW:]
    words = tail.split()
    if len(text) > EXCERPT_WINDOW and len(words) > 1:
        words = words[1:]
    joined = WORD_SEPARATOR.join(words)
    if len(joined) > REASON_EXCERPT_LIMIT:
        joined = joined[-REASON_EXCERPT_LIMIT:].partition(WORD_SEPARATOR)[2] or joined[-REASON_EXCERPT_LIMIT:]
    return traces_redact.redact_text(joined, REASON_EXCERPT_LIMIT)


def _not_measured(reason: str) -> SuiteReport:
    """Return a report that says nothing was measured and why."""
    return SuiteReport(STATUS_NOT_MEASURED, reason, None, None)


def _status_of(run: process_runner.ProcessOutcome) -> Tuple[str, Optional[str]]:
    """Map the end of pytest to ``(status, reason)``: 0 green, 1 red, 5 no tests, timeout or any other not measured."""
    if run.timed_out:
        return STATUS_NOT_MEASURED, TIMEOUT_REASON
    if run.returncode == PYTEST_EXIT_OK:
        return STATUS_GREEN, None
    if run.returncode == PYTEST_EXIT_FAILED:
        return STATUS_RED, None
    if run.returncode == PYTEST_EXIT_NO_TESTS:
        return STATUS_NOT_MEASURED, NO_TESTS_REASON
    excerpt = _excerpt(run.stdout + "\n" + run.stderr)
    return STATUS_NOT_MEASURED, PYTEST_ERROR_REASON.format(code=run.returncode, excerpt=excerpt)


def _measure_diff(
    python: str,
    runner: process_runner.ProcessRunner,
    worktree: str,
    temp_dir: str,
    base: str,
    env: Mapping[str, str],
    timeout_s: float,
) -> Optional[DiffCoverage]:
    """Run ``diff-cover`` against ``base`` and read its JSON report; ``None`` if anything fails."""
    coverage_path = os.path.join(temp_dir, COVERAGE_REPORT_NAME)
    diff_path = os.path.join(temp_dir, DIFF_REPORT_NAME)
    command = [
        python, "-m", "diff_cover.diff_cover_tool", coverage_path,
        f"--compare-branch={base}", "--format", f"{DIFF_FORMAT_PREFIX}{diff_path}",
    ]
    run = runner(command, cwd=worktree, timeout_s=timeout_s, env=env)
    if run.timed_out or run.returncode != PYTEST_EXIT_OK:
        return None
    text = _read_report(diff_path)
    return None if text is None else parse_diff_cover_json(text)


def _prepare(root: str, runner: process_runner.ProcessRunner, timeout_s: float) -> Tuple[str, Optional[str]]:
    """Check that ``root`` can be measured and return ``(python, reason)``.

    The reason is the Spanish message when it is not a Python project or a tool is missing, else ``None``.
    """
    if not is_python_project(root):
        return "", NOT_PYTHON_REASON
    python = python_interpreter(root)
    if not tools_available(python, runner, root, _without_secrets(os.environ), timeout_s):
        return python, TOOLS_MISSING_REASON
    return python, None


def measure_suite(
    root: str,
    sha: str,
    base: Optional[str],
    timeout_s: float,
    runner: process_runner.ProcessRunner = process_runner.run_process,
) -> SuiteReport:
    """Run the whole suite with coverage at ``sha`` in a temporary worktree and report what happened.

    Args:
        root: Repository root (never written: everything happens in the worktree).
        sha: Commit to measure.
        base: Commit to compare the diff against, or ``None`` to skip ``diff-cover`` (reference measurement).
        timeout_s: Seconds each command may take.
        runner: Starts the processes; ``process_runner.run_process`` unless a test injects another.

    Returns:
        The report. Not a Python project, a missing tool, no tests, a pytest error or a timeout give
        ``not_measured`` with the reason; a failing suite gives ``red``.

    Raises:
        git_client.GitError: If the worktree cannot be created (an invalid or unknown ``sha``).
    """
    python, unavailable = _prepare(root, runner, timeout_s)
    if unavailable is not None:
        return _not_measured(unavailable)
    with git_client.temporary_worktree(root, sha) as worktree:
        temp_dir = os.path.dirname(worktree)
        env = child_environment(worktree, temp_dir)
        coverage_path = os.path.join(temp_dir, COVERAGE_REPORT_NAME)
        junit_path = os.path.join(temp_dir, JUNIT_REPORT_NAME)
        command = [
            python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--cov", "--cov-branch",
            f"--cov-report=xml:{coverage_path}", f"--junitxml={junit_path}",
        ]
        run = runner(command, cwd=worktree, timeout_s=timeout_s, env=env)
        status, reason = _status_of(run)
        if reason is not None:
            return _not_measured(reason)
        failures = () if status == STATUS_GREEN else _read_failures(junit_path)
        text = _read_report(coverage_path)
        coverage = None if text is None else parse_coverage_xml(text)
        diff = None
        if base is not None:
            diff = _measure_diff(python, runner, worktree, temp_dir, base, env, timeout_s)
        return SuiteReport(status, None, coverage, diff, failures)


def failed_tests(outcomes: Sequence[TestOutcome]) -> Tuple[str, ...]:
    """Return the ``test_id`` of the tests that failed or errored, in report order."""
    return tuple(item.test_id for item in outcomes if item.outcome in FAILING_OUTCOMES)


def _read_failures(junit_path: str) -> Optional[Tuple[str, ...]]:
    """Read the failing tests of a JUnit report; ``None`` if it is missing, big or unreadable."""
    text = _read_report(junit_path)
    outcomes = None if text is None else parse_junit(text)
    return None if outcomes is None else failed_tests(outcomes)


def coverage_reference(report: SuiteReport) -> Optional[float]:
    """Return the global line coverage of ``report`` (a percentage), or ``None`` if it was not measured."""
    return None if report.coverage is None else report.coverage.lines_percent


def _case_outcome(case: ElementTree.Element) -> Tuple[str, Optional[ElementTree.Element]]:
    """Return the outcome of a ``testcase`` element and the child element that tells it."""
    for tag, outcome in CHILD_OUTCOMES:
        child = case.find(tag)
        if child is not None:
            return outcome, child
    return OUTCOME_PASSED, None


def _exception_of(attribute: str, text: str) -> Optional[str]:
    """Return the exception type: last ``E   <Type>:`` line, else the location line, else the message prefix."""
    found = EXCEPTION_LINE_PATTERN.findall(text)
    if found:
        return found[-1]
    lines = text.strip().splitlines()
    location = LOCATION_LINE_PATTERN.match(lines[-1].strip()) if lines else None
    if location:
        return location.group(1)
    prefix = MESSAGE_PREFIX_PATTERN.match(attribute)
    return prefix.group(1) if prefix else None


def _message_of(attribute: str, text: str) -> str:
    """Return the message: the missing fixture, the last ``E`` line of a collection failure or the attribute."""
    fixture = FIXTURE_PATTERN.search(attribute) or FIXTURE_PATTERN.search(text)
    if fixture:
        return fixture.group(0)
    if attribute == COLLECTION_FAILURE_MESSAGE:
        lines = ERROR_LINE_PATTERN.findall(text)
        if lines:
            return lines[-1]
    return attribute


def _read_case(case: ElementTree.Element) -> TestOutcome:
    """Read one ``testcase`` element into a ``TestOutcome``."""
    name = case.get("name", "")
    classname = case.get("classname", "")
    full_id = f"{classname}{TEST_ID_SEPARATOR}{name}" if classname else name
    test_id = traces_redact.redact_text(full_id, MESSAGE_LIMIT)
    outcome, child = _case_outcome(case)
    if child is None:
        return TestOutcome(test_id, outcome, None, "")
    attribute = child.get(JUNIT_MESSAGE_ATTRIBUTE, "")
    text = child.text or ""
    exception = None if outcome == OUTCOME_SKIPPED else _exception_of(attribute, text)
    message = traces_redact.redact_text(_message_of(attribute, text), MESSAGE_LIMIT)
    return TestOutcome(test_id, outcome, exception, message)


def parse_junit(text: str) -> Optional[Tuple[TestOutcome, ...]]:
    """Read the tests of a pytest JUnit report.

    Args:
        text: Content of the report (written by a process that runs the code of an agent).

    Returns:
        One ``TestOutcome`` per ``testcase`` at any depth, or ``None`` if the text is too big, is not XML or
        its root is not ``testsuites``/``testsuite``. It never raises.
    """
    root = _parse_xml(text)
    if root is None or root.tag not in JUNIT_ROOTS:
        return None
    return tuple(_read_case(case) for case in root.iter(JUNIT_TEST_CASE))


def classify_red(outcome: TestOutcome) -> str:
    """Classify a test of a red commit by how it failed (a mechanical first pass; the reviewer judges the rest).

    Args:
        outcome: The test result at the red commit.

    Returns:
        ``passed`` if it passed; ``invalid`` if it was skipped, needs a missing fixture or has a syntax error;
        ``valid`` for an ``AssertionError``; ``to_confirm`` otherwise (the reviewer checks that the error
        names exactly the new symbol).
    """
    if outcome.outcome == OUTCOME_PASSED:
        return CLASS_PASSED
    if outcome.outcome == OUTCOME_SKIPPED or FIXTURE_PATTERN.search(outcome.message):
        return CLASS_INVALID
    if outcome.exception in INVALID_EXCEPTIONS:
        return CLASS_INVALID
    if outcome.exception in VALID_EXCEPTIONS:
        return CLASS_VALID
    return CLASS_TO_CONFIRM


def red_test_files(commit: git_client.Commit) -> Tuple[str, ...]:
    """Return the files of ``commit`` that pytest runs by themselves: test files named ``test_*.py`` or ``*_test.py``."""
    return tuple(
        path
        for path in commit.files
        if board.classify_path(path) == board.KIND_TEST
        and any(fnmatch.fnmatchcase(path.rsplit(board.PATH_SEPARATOR, 1)[-1], pattern) for pattern in TEST_MODULE_PATTERNS)
    )


def is_documentation_path(path: str) -> bool:
    """Return True for a ``.md`` file or a file whose first folder is ``docs`` (changes the suite at ``HEAD`` covers)."""
    return path.endswith(DOCUMENTATION_SUFFIX) or path.split(board.PATH_SEPARATOR)[0] == DOCUMENTATION_FOLDER


def _is_regular_file(path: str) -> bool:
    """Return True for a regular file that is not a symbolic link (a link could point outside the worktree)."""
    return os.path.isfile(path) and not os.path.islink(path)


def run_tests(
    root: str,
    sha: str,
    files: Sequence[str],
    timeout_s: float,
    runner: process_runner.ProcessRunner = process_runner.run_process,
) -> TestRun:
    """Run some test files at ``sha`` in a temporary worktree and read their JUnit report.

    Args:
        root: Repository root (never written: everything happens in the worktree).
        sha: Commit to run at.
        files: Test files to run; those that do not exist at ``sha`` (a deleted file) are left out.
        timeout_s: Seconds the command may take.
        runner: Starts the process; ``process_runner.run_process`` unless a test injects another.

    Returns:
        ``no_tests`` if no file is left or pytest found nothing (pytest is not launched without files);
        ``not_measured`` with the reason on a timeout, another exit code or an unreadable report; else
        ``measured`` with one outcome per test (a failing test is still ``measured``).

    Raises:
        git_client.GitError: If the worktree cannot be created (an invalid or unknown ``sha``).
    """
    if not files:
        return TestRun(RUN_NO_TESTS, None, ())
    python = python_interpreter(root)
    with git_client.temporary_worktree(root, sha) as worktree:
        existing = [path for path in files if _is_regular_file(os.path.join(worktree, path))]
        if not existing:
            return TestRun(RUN_NO_TESTS, None, ())
        temp_dir = os.path.dirname(worktree)
        env = child_environment(worktree, temp_dir)
        junit_path = os.path.join(temp_dir, JUNIT_REPORT_NAME)
        command = [
            python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--continue-on-collection-errors",
            f"--junitxml={junit_path}", "--", *existing,
        ]
        run = runner(command, cwd=worktree, timeout_s=timeout_s, env=env)
        if not run.timed_out and run.returncode == PYTEST_EXIT_NO_TESTS:
            return TestRun(RUN_NO_TESTS, None, ())
        _, reason = _status_of(run)
        if reason is not None:
            return TestRun(STATUS_NOT_MEASURED, reason, ())
        text = _read_report(junit_path)
        outcomes = None if text is None else parse_junit(text)
        if outcomes is None:
            return TestRun(STATUS_NOT_MEASURED, JUNIT_UNREADABLE_REASON, ())
        return TestRun(STATUS_MEASURED, None, outcomes)


def red_green_evidence(
    root: str,
    pairs: Sequence[PhasePair],
    timeout_s: float,
    runner: process_runner.ProcessRunner = process_runner.run_process,
) -> RedGreenReport:
    """Run the test files of each red commit at the red and, if code changed after it, at the green.

    The green runs only when a file that is not documentation changed after it; otherwise the suite at
    ``HEAD`` already covers it (``covered_by_head``). Nothing is a gate here: the ``test-reviewer`` judges.

    Args:
        root: Repository root (never written).
        pairs: The red/green pairs of the round (``gates.phase_pairs``).
        timeout_s: Seconds each command may take.
        runner: Starts the processes; ``process_runner.run_process`` unless a test injects another.

    Returns:
        ``measured`` with one phase per pair (none without pairs), or ``not_measured`` with the reason (not a
        Python project, or a missing tool) without running anything.

    Raises:
        git_client.GitError: If a worktree cannot be created (an unknown sha).
    """
    if not pairs:
        return RedGreenReport(STATUS_MEASURED, None, ())
    _, unavailable = _prepare(root, runner, timeout_s)
    if unavailable is not None:
        return RedGreenReport(STATUS_NOT_MEASURED, unavailable, ())
    phases = []
    for pair in pairs:
        files = red_test_files(pair.red)
        red_run = run_tests(root, pair.red.sha, files, timeout_s, runner)
        green_run = None
        if pair.green is None:
            mode = GREEN_NONE
        elif any(not is_documentation_path(path) for path in pair.later_files):
            mode = GREEN_RAN
            green_run = run_tests(root, pair.green.sha, files, timeout_s, runner)
        else:
            mode = GREEN_COVERED_BY_HEAD
        green_sha = None if pair.green is None else pair.green.sha
        phases.append(PhaseEvidence(pair.red.sha, green_sha, files, red_run, mode, green_run))
    return RedGreenReport(STATUS_MEASURED, None, tuple(phases))
