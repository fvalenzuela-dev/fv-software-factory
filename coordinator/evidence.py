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

import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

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
PYTEST_EXIT_INTERRUPTED = 2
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

NOT_PYTHON_REASON = "el proyecto no es Python (no tiene un manifiesto de Python en la raíz)"
TOOLS_MISSING_REASON = "faltan herramientas (pytest, pytest-cov o diff-cover) en el intérprete del proyecto"
NO_TESTS_REASON = "sin pruebas: pytest no recolectó ninguna"
TIMEOUT_REASON = "tiempo agotado"
PYTEST_ERROR_REASON = "pytest terminó con el código {code}: {excerpt}"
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
    """

    status: str
    reason: Optional[str]
    coverage: Optional[Coverage]
    diff_coverage: Optional[DiffCoverage]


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
    return outcome.returncode == 0 and not outcome.timed_out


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


def parse_coverage_xml(text: str) -> Optional[Coverage]:
    """Read the global line and branch coverage from a Cobertura ``coverage.xml``.

    Args:
        text: Content of the report.

    Returns:
        The coverage, or ``None`` if the text is too big, is not XML or the rates are missing or odd.
        It never raises.
    """
    if len(text) > MAX_REPORT_BYTES:
        return None
    try:
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError):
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
    if run.timed_out or run.returncode != 0:
        return None
    text = _read_report(diff_path)
    return None if text is None else parse_diff_cover_json(text)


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
    if not is_python_project(root):
        return _not_measured(NOT_PYTHON_REASON)
    python = python_interpreter(root)
    if not tools_available(python, runner, root, _without_secrets(os.environ), timeout_s):
        return _not_measured(TOOLS_MISSING_REASON)
    with git_client.temporary_worktree(root, sha) as worktree:
        temp_dir = os.path.dirname(worktree)
        env = child_environment(worktree, temp_dir)
        coverage_path = os.path.join(temp_dir, COVERAGE_REPORT_NAME)
        command = [
            python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--cov", "--cov-branch",
            f"--cov-report=xml:{coverage_path}",
        ]
        run = runner(command, cwd=worktree, timeout_s=timeout_s, env=env)
        status, reason = _status_of(run)
        if reason is not None:
            return _not_measured(reason)
        text = _read_report(coverage_path)
        coverage = None if text is None else parse_coverage_xml(text)
        diff = None
        if base is not None:
            diff = _measure_diff(python, runner, worktree, temp_dir, base, env, timeout_s)
        return SuiteReport(status, None, coverage, diff)


def coverage_reference(report: SuiteReport) -> Optional[float]:
    """Return the global line coverage of ``report`` (a percentage), or ``None`` if it was not measured."""
    return None if report.coverage is None else report.coverage.lines_percent

