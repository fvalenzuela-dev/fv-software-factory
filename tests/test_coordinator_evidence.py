"""Unit tests for ``coordinator/evidence.py`` with a fake process runner (no git, no pytest, no network)."""

import contextlib
import json
import os
import re
import stat
import sys
from pathlib import Path

import pytest

import evidence
import git_client
import process_runner
import protect_secrets

FIXTURES = Path(__file__).parent / "fixtures" / "evidence"
COVERAGE_XML = (FIXTURES / "coverage_sample.xml").read_text(encoding="utf-8")
DIFF_JSON = (FIXTURES / "diff.json").read_text(encoding="utf-8")
BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
TIMEOUT_S = 30.0
FAKE_TOKEN = "ghp_" + "A1b2C3d4E5f6" * 3
HUGE_OUTPUT_LENGTH = 1_000_000
XML_TARGET_PATTERN = re.compile(r"^--cov-report=xml:(?P<path>.+)$")
JSON_TARGET_PATTERN = re.compile(r"^json:(?P<path>.+)$")
JUNIT_TARGET_PATTERN = re.compile(r"^--junitxml=(?P<path>.+)$")
FAILURES_JUNIT = (
    '<testsuites><testsuite>'
    '<testcase classname="tests.t" name="test_a"><failure message="boom">E   AssertionError: x</failure></testcase>'
    '<testcase classname="tests.t" name="test_b"><error message="err">E   ValueError: y</error></testcase>'
    '<testcase classname="tests.t" name="test_ok"/>'
    '<testcase classname="tests.t" name="test_skip"><skipped message="s"/></testcase>'
    '</testsuite></testsuites>'
)
COLLECTION_JUNIT = (
    '<testsuites><testsuite>'
    '<testcase classname="" name="tests.test_mod"><error message="collection failure">E   ImportError: x</error>'
    '</testcase></testsuite></testsuites>'
)


def outcome(returncode=0, stdout="", stderr="", timed_out=False):
    return process_runner.ProcessOutcome(returncode, stdout, stderr, 1, timed_out)


class FakeRunner:
    """Answers the three kinds of command of ``measure_suite`` and writes the reports it is told to write."""

    def __init__(self, tools=0, suite=0, diff=0, timed_out=False, stdout="", coverage_text=COVERAGE_XML,
                 diff_text=DIFF_JSON, junit_text=None):
        self.tools = tools
        self.suite = suite
        self.diff = diff
        self.timed_out = timed_out
        self.stdout = stdout
        self.coverage_text = coverage_text
        self.diff_text = diff_text
        self.junit_text = junit_text
        self.calls = []

    def __call__(self, args, *, cwd, timeout_s, stdin=None, env=None, on_start=None, kill_grace_s=0):
        self.calls.append({"args": list(args), "cwd": cwd, "env": env, "timeout_s": timeout_s})
        if "-c" in args:
            return outcome(self.tools)
        if "pytest" in args:
            self._write(args, XML_TARGET_PATTERN, self.coverage_text)
            if self.junit_text is not None:
                self._write(args, JUNIT_TARGET_PATTERN, self.junit_text)
            return outcome(self.suite, stdout=self.stdout, timed_out=self.timed_out)
        self._write(args, JSON_TARGET_PATTERN, self.diff_text)
        return outcome(self.diff)

    @staticmethod
    def _write(args, pattern, text):
        for argument in args:
            match = pattern.match(argument)
            if match:
                Path(match.group("path")).write_text(text, encoding="utf-8")

    def kinds(self):
        return ["tools" if "-c" in c["args"] else "suite" if "pytest" in c["args"] else "diff" for c in self.calls]


@pytest.fixture
def python_root(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    return root


@pytest.fixture
def fake_worktree(monkeypatch, tmp_path):
    created = []

    @contextlib.contextmanager
    def worktree(root, sha):
        temp_dir = tmp_path / f"wt{len(created)}"
        path = temp_dir / "wt"
        path.mkdir(parents=True)
        created.append((root, sha, str(path)))
        yield str(path)

    monkeypatch.setattr(git_client, "temporary_worktree", worktree)
    return created


# ---------------------------------------------------------------- is_python_project


@pytest.mark.parametrize("name", ["pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "requirements-dev.txt", "requirements.txt"])
def test_is_python_project_with_a_python_manifest(tmp_path, name):
    (tmp_path / name).write_text("", encoding="utf-8")

    assert evidence.is_python_project(str(tmp_path)) is True


def test_is_python_project_false_for_another_language(tmp_path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")

    assert evidence.is_python_project(str(tmp_path)) is False


def test_is_python_project_false_for_an_empty_folder(tmp_path):
    assert evidence.is_python_project(str(tmp_path)) is False


def test_is_python_project_false_when_a_manifest_name_is_a_folder(tmp_path):
    (tmp_path / "requirements").mkdir()
    (tmp_path / "pyproject.toml").mkdir()

    assert evidence.is_python_project(str(tmp_path)) is False


def test_is_python_project_false_for_a_missing_folder(tmp_path):
    assert evidence.is_python_project(str(tmp_path / "missing")) is False


# ---------------------------------------------------------------- python_interpreter


def make_venv_python(root, executable=True):
    path = root / evidence.VENV_PYTHON
    path.parent.mkdir(parents=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR if executable else stat.S_IRUSR | stat.S_IWUSR)
    return path


def test_python_interpreter_prefers_the_project_venv(tmp_path):
    venv_python = make_venv_python(tmp_path)

    assert evidence.python_interpreter(str(tmp_path)) == str(venv_python)


def test_python_interpreter_falls_back_without_a_venv(tmp_path):
    assert evidence.python_interpreter(str(tmp_path)) == sys.executable


def test_python_interpreter_falls_back_when_the_venv_python_is_not_executable(tmp_path):
    make_venv_python(tmp_path, executable=False)

    assert evidence.python_interpreter(str(tmp_path)) == sys.executable


# ---------------------------------------------------------------- child_environment


def test_child_environment_drops_the_sensitive_names_and_keeps_the_rest(tmp_path):
    base = {name: "x" for name in protect_secrets.SENSITIVE_VARIABLE_NAMES}
    base["HOME"] = "/home/factory"

    env = evidence.child_environment(str(tmp_path / "wt"), str(tmp_path), base)

    assert [name for name in protect_secrets.SENSITIVE_VARIABLE_NAMES if name in env] == []
    assert env["HOME"] == "/home/factory"


def test_child_environment_puts_the_worktree_first_in_pythonpath(tmp_path):
    worktree = str(tmp_path / "wt")

    env = evidence.child_environment(worktree, str(tmp_path), {"PYTHONPATH": "/previous"})

    assert env["PYTHONPATH"] == os.pathsep.join([os.path.join(worktree, "src"), worktree, "/previous"])


def test_child_environment_has_no_trailing_separator_without_a_previous_pythonpath(tmp_path):
    worktree = str(tmp_path / "wt")

    env = evidence.child_environment(worktree, str(tmp_path), {})

    assert env["PYTHONPATH"] == os.pathsep.join([os.path.join(worktree, "src"), worktree])


def test_child_environment_keeps_the_coverage_file_and_bytecode_out_of_the_repo(tmp_path):
    env = evidence.child_environment(str(tmp_path / "wt"), str(tmp_path), {})

    assert env["COVERAGE_FILE"].startswith(str(tmp_path) + os.sep)
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"


def test_child_environment_does_not_change_the_base(tmp_path):
    base = {"GH_TOKEN": "x"}

    evidence.child_environment(str(tmp_path / "wt"), str(tmp_path), base)

    assert base == {"GH_TOKEN": "x"}


# ---------------------------------------------------------------- parse_coverage_xml


def test_parse_coverage_xml_reads_lines_and_branches_as_percentages():
    assert evidence.parse_coverage_xml(COVERAGE_XML) == evidence.Coverage(lines_percent=96.78, branches_percent=95.12)


@pytest.mark.parametrize("text", [
    "<coverage",
    "",
    '<coverage branch-rate="0.5"/>',
    '<coverage line-rate="0.5"/>',
    '<coverage line-rate="abc" branch-rate="0.5"/>',
    '<coverage line-rate="1.5" branch-rate="0.5"/>',
    '<coverage line-rate="nan" branch-rate="0.5"/>',
    '<coverage line-rate="-0.1" branch-rate="0.5"/>',
    '<coverage line-rate="inf" branch-rate="0.5"/>',
])
def test_parse_coverage_xml_returns_none_for_broken_or_odd_data(text):
    assert evidence.parse_coverage_xml(text) is None


def test_parse_coverage_xml_returns_none_when_the_report_is_too_big(monkeypatch):
    monkeypatch.setattr(evidence, "MAX_REPORT_BYTES", len(COVERAGE_XML) - 1)

    assert evidence.parse_coverage_xml(COVERAGE_XML) is None


def test_parse_coverage_xml_accepts_exactly_the_limit(monkeypatch):
    monkeypatch.setattr(evidence, "MAX_REPORT_BYTES", len(COVERAGE_XML.encode("utf-8")))

    assert evidence.parse_coverage_xml(COVERAGE_XML) is not None


def test_parse_coverage_xml_accepts_the_edges_zero_and_one():
    text = '<coverage line-rate="0" branch-rate="1"/>'

    assert evidence.parse_coverage_xml(text) == evidence.Coverage(lines_percent=0.0, branches_percent=100.0)


# ---------------------------------------------------------------- parse_diff_cover_json


def test_parse_diff_cover_json_reads_percent_changed_lines_and_misses():
    result = evidence.parse_diff_cover_json(DIFF_JSON)

    assert result == evidence.DiffCoverage(
        percent=85.0, changed_lines=8, violations=(evidence.FileMisses(path="src/m.py", lines=(4, 9)),),
    )


def test_parse_diff_cover_json_without_changed_lines_is_fully_covered():
    text = json.dumps({"src_stats": {}, "total_percent_covered": 0, "num_changed_lines": 0})

    assert evidence.parse_diff_cover_json(text) == evidence.DiffCoverage(percent=100.0, changed_lines=0, violations=())


@pytest.mark.parametrize("text", [
    "{",
    "[]",
    '{"num_changed_lines": 3}',
    '{"total_percent_covered": 50}',
    '{"total_percent_covered": true, "num_changed_lines": 3, "src_stats": {}}',
    '{"total_percent_covered": 50, "num_changed_lines": true, "src_stats": {}}',
    '{"total_percent_covered": -1, "num_changed_lines": 3, "src_stats": {}}',
    '{"total_percent_covered": 101, "num_changed_lines": 3, "src_stats": {}}',
    '{"total_percent_covered": NaN, "num_changed_lines": 3, "src_stats": {}}',
    '{"total_percent_covered": 50, "num_changed_lines": -3, "src_stats": {}}',
    '{"total_percent_covered": 50, "num_changed_lines": 3, "src_stats": []}',
    '{"total_percent_covered": 50, "num_changed_lines": 3, "src_stats": {"a.py": {"violation_lines": ["x"]}}}',
    '{"total_percent_covered": 50, "num_changed_lines": 3, "src_stats": {"a.py": {"violation_lines": [true]}}}',
    '{"total_percent_covered": 50, "num_changed_lines": 3, "src_stats": {"a.py": []}}',
])
def test_parse_diff_cover_json_returns_none_for_broken_or_odd_data(text):
    assert evidence.parse_diff_cover_json(text) is None


def test_parse_diff_cover_json_returns_none_when_the_report_is_too_big(monkeypatch):
    monkeypatch.setattr(evidence, "MAX_REPORT_BYTES", len(DIFF_JSON) - 1)

    assert evidence.parse_diff_cover_json(DIFF_JSON) is None


# ---------------------------------------------------------------- tools_available


def test_tools_available_runs_one_import_check_with_the_given_interpreter(tmp_path):
    runner = FakeRunner(tools=0)

    available = evidence.tools_available("/py", runner, str(tmp_path), {"K": "v"}, TIMEOUT_S)

    assert available is True
    assert runner.calls[0]["args"][0] == "/py"
    assert runner.calls[0]["env"] == {"K": "v"}
    assert runner.calls[0]["cwd"] == str(tmp_path)


def test_tools_available_is_false_when_the_check_fails(tmp_path):
    assert evidence.tools_available("/py", FakeRunner(tools=1), str(tmp_path), {}, TIMEOUT_S) is False


def test_tools_available_is_false_when_the_check_times_out(tmp_path):
    runner = FakeRunner(tools=0)
    original = runner.__call__

    def timing_out(*args, **kwargs):
        original(*args, **kwargs)
        return outcome(0, timed_out=True)

    assert evidence.tools_available("/py", timing_out, str(tmp_path), {}, TIMEOUT_S) is False


# ---------------------------------------------------------------- measure_suite


def measure(root, runner, base=BASE_SHA, timeout_s=TIMEOUT_S):
    return evidence.measure_suite(str(root), HEAD_SHA, base, timeout_s, runner)


def test_measure_suite_without_a_python_project_is_not_measured_and_runs_nothing(tmp_path, fake_worktree):
    runner = FakeRunner()

    report = measure(tmp_path, runner)

    assert report.status == evidence.STATUS_NOT_MEASURED
    assert report.reason == evidence.NOT_PYTHON_REASON
    assert runner.calls == []
    assert fake_worktree == []


def test_measure_suite_without_tools_is_not_measured_and_does_not_run_the_suite(python_root, fake_worktree):
    runner = FakeRunner(tools=1)

    report = measure(python_root, runner)

    assert report.status == evidence.STATUS_NOT_MEASURED
    assert report.reason == evidence.TOOLS_MISSING_REASON
    assert runner.kinds() == ["tools"]
    assert fake_worktree == []


def test_measure_suite_green_reads_global_and_diff_coverage(python_root, fake_worktree):
    runner = FakeRunner()

    report = measure(python_root, runner)

    assert report.status == evidence.STATUS_GREEN
    assert report.reason is None
    assert report.coverage == evidence.Coverage(96.78, 95.12)
    assert report.diff_coverage.percent == 85.0
    assert runner.kinds() == ["tools", "suite", "diff"]


def test_measure_suite_measures_the_requested_sha_in_a_worktree(python_root, fake_worktree):
    measure(python_root, FakeRunner())

    assert fake_worktree == [(str(python_root), HEAD_SHA, fake_worktree[0][2])]


def test_measure_suite_command_has_coverage_and_runs_in_the_worktree_without_secrets(
    python_root, fake_worktree, monkeypatch,
):
    for name in protect_secrets.SENSITIVE_VARIABLE_NAMES:
        monkeypatch.setenv(name, "placeholder")
    runner = FakeRunner()

    measure(python_root, runner)

    suite = runner.calls[1]
    worktree = fake_worktree[0][2]
    assert suite["args"][1:3] == ["-m", "pytest"]
    assert {"--cov", "--cov-branch", "-q"} <= set(suite["args"])
    assert suite["args"][suite["args"].index("-p") + 1] == "no:cacheprovider"
    assert suite["cwd"] == worktree
    assert suite["timeout_s"] == TIMEOUT_S
    assert [name for name in protect_secrets.SENSITIVE_VARIABLE_NAMES if name in suite["env"]] == []
    assert suite["env"]["COVERAGE_FILE"].startswith(os.path.dirname(worktree))


def test_measure_suite_tools_check_also_runs_without_secrets(python_root, fake_worktree, monkeypatch):
    for name in protect_secrets.SENSITIVE_VARIABLE_NAMES:
        monkeypatch.setenv(name, "placeholder")
    runner = FakeRunner()

    measure(python_root, runner)

    assert [name for name in protect_secrets.SENSITIVE_VARIABLE_NAMES if name in runner.calls[0]["env"]] == []


def test_measure_suite_diff_command_compares_against_the_base_in_the_worktree(python_root, fake_worktree):
    runner = FakeRunner()

    measure(python_root, runner)

    diff = runner.calls[2]
    assert "diff_cover.diff_cover_tool" in diff["args"]
    assert f"--compare-branch={BASE_SHA}" in diff["args"]
    assert diff["cwd"] == fake_worktree[0][2]
    assert diff["timeout_s"] == TIMEOUT_S


def test_measure_suite_red_when_pytest_fails(python_root, fake_worktree):
    report = measure(python_root, FakeRunner(suite=evidence.PYTEST_EXIT_FAILED))

    assert report.status == evidence.STATUS_RED
    assert report.coverage == evidence.Coverage(96.78, 95.12)


def test_measure_suite_command_writes_a_junit_report_in_the_temporary_folder(python_root, fake_worktree):
    runner = FakeRunner()

    measure(python_root, runner)

    suite = runner.calls[1]["args"]
    junit = [argument for argument in suite if argument.startswith("--junitxml=")]
    assert junit == [f"--junitxml={os.path.join(os.path.dirname(fake_worktree[0][2]), evidence.JUNIT_REPORT_NAME)}"]


def test_measure_suite_red_lists_the_failing_tests_in_order(python_root, fake_worktree):
    runner = FakeRunner(suite=evidence.PYTEST_EXIT_FAILED, junit_text=FAILURES_JUNIT)

    report = measure(python_root, runner)

    assert report.status == evidence.STATUS_RED
    assert report.failures == ("tests.t::test_a", "tests.t::test_b")


def test_measure_suite_green_has_no_failures(python_root, fake_worktree):
    report = measure(python_root, FakeRunner(junit_text=JUNIT_GREEN))

    assert report.status == evidence.STATUS_GREEN
    assert report.failures == ()


@pytest.mark.parametrize("junit_text", [None, "<!DOCTYPE x><testsuites/>", "not xml"])
def test_measure_suite_red_without_a_readable_junit_has_no_failure_list(python_root, fake_worktree, junit_text):
    report = measure(python_root, FakeRunner(suite=evidence.PYTEST_EXIT_FAILED, junit_text=junit_text))

    assert report.status == evidence.STATUS_RED
    assert report.failures is None


def test_measure_suite_counts_a_collection_error_by_its_name(python_root, fake_worktree):
    runner = FakeRunner(suite=evidence.PYTEST_EXIT_FAILED, junit_text=COLLECTION_JUNIT)

    report = measure(python_root, runner)

    assert report.failures == ("tests.test_mod",)


def test_measure_suite_not_measured_has_no_failure_list(python_root, fake_worktree):
    report = measure(python_root, FakeRunner(suite=evidence.PYTEST_EXIT_NO_TESTS))

    assert report.failures is None


def test_failed_tests_keeps_only_failed_and_error_outcomes():
    outcomes = evidence.parse_junit(FAILURES_JUNIT)

    assert evidence.failed_tests(outcomes) == ("tests.t::test_a", "tests.t::test_b")


def test_measure_suite_without_tests_is_not_measured(python_root, fake_worktree):
    report = measure(python_root, FakeRunner(suite=evidence.PYTEST_EXIT_NO_TESTS))

    assert report.status == evidence.STATUS_NOT_MEASURED
    assert report.reason == evidence.NO_TESTS_REASON


@pytest.mark.parametrize("code", [2, 3, 4, 127, -9])
def test_measure_suite_other_pytest_codes_are_not_measured_and_name_the_code(python_root, fake_worktree, code):
    report = measure(python_root, FakeRunner(suite=code))

    assert report.status == evidence.STATUS_NOT_MEASURED
    assert report.reason.startswith(evidence.PYTEST_ERROR_REASON.format(code=code, excerpt="").rstrip())


def test_measure_suite_timeout_is_not_measured_and_skips_the_diff(python_root, fake_worktree):
    runner = FakeRunner(timed_out=True)

    report = measure(python_root, runner)

    assert report.status == evidence.STATUS_NOT_MEASURED
    assert report.reason == evidence.TIMEOUT_REASON
    assert "diff" not in runner.kinds()


def test_measure_suite_without_base_does_not_run_diff_cover(python_root, fake_worktree):
    runner = FakeRunner()

    report = measure(python_root, runner, base=None)

    assert report.status == evidence.STATUS_GREEN
    assert report.diff_coverage is None
    assert runner.kinds() == ["tools", "suite"]


def test_measure_suite_red_still_measures_the_diff(python_root, fake_worktree):
    runner = FakeRunner(suite=evidence.PYTEST_EXIT_FAILED)

    report = measure(python_root, runner)

    assert report.diff_coverage is not None
    assert runner.kinds() == ["tools", "suite", "diff"]


def test_measure_suite_a_failing_diff_cover_leaves_the_diff_unmeasured(python_root, fake_worktree):
    report = measure(python_root, FakeRunner(diff=1))

    assert report.status == evidence.STATUS_GREEN
    assert report.diff_coverage is None


def test_measure_suite_an_unreadable_coverage_report_leaves_the_coverage_unmeasured(python_root, fake_worktree):
    report = measure(python_root, FakeRunner(coverage_text="<coverage"))

    assert report.status == evidence.STATUS_GREEN
    assert report.coverage is None


def test_measure_suite_without_a_coverage_report_leaves_the_coverage_unmeasured(python_root, fake_worktree):
    class NoReport(FakeRunner):
        def _write(self, args, pattern, text):
            return None

    report = measure(python_root, NoReport())

    assert report.coverage is None
    assert report.diff_coverage is None


def test_measure_suite_a_report_over_the_limit_is_ignored(python_root, fake_worktree, monkeypatch):
    monkeypatch.setattr(evidence, "MAX_REPORT_BYTES", 10)

    report = measure(python_root, FakeRunner())

    assert report.coverage is None
    assert report.diff_coverage is None


def test_measure_suite_reason_is_trimmed_and_masked(python_root, fake_worktree):
    stdout = "x" * HUGE_OUTPUT_LENGTH + f" {FAKE_TOKEN}"

    report = measure(python_root, FakeRunner(suite=2, stdout=stdout))

    assert len(report.reason) < evidence.REASON_EXCERPT_LIMIT * 2
    assert FAKE_TOKEN not in report.reason


def test_measure_suite_reason_keeps_the_end_of_the_output(python_root, fake_worktree):
    stdout = "start\n" + "x" * 5_000 + "\nFINAL ERROR"

    report = measure(python_root, FakeRunner(suite=2, stdout=stdout))

    assert "FINAL ERROR" in report.reason
    assert "start" not in report.reason


def test_measure_suite_passes_the_timeout_to_every_command(python_root, fake_worktree):
    runner = FakeRunner()

    measure(python_root, runner, timeout_s=12.5)

    assert {call["timeout_s"] for call in runner.calls} == {12.5}


def test_measure_suite_uses_the_project_interpreter(python_root, fake_worktree):
    venv_python = make_venv_python(python_root)
    runner = FakeRunner()

    measure(python_root, runner)

    assert {call["args"][0] for call in runner.calls} == {str(venv_python)}


# ---------------------------------------------------------------- coverage_reference


def test_coverage_reference_is_the_line_percentage():
    report = evidence.SuiteReport(evidence.STATUS_GREEN, None, evidence.Coverage(96.78, 95.12), None)

    assert evidence.coverage_reference(report) == 96.78


def test_coverage_reference_of_a_red_suite_is_still_the_line_percentage():
    report = evidence.SuiteReport(evidence.STATUS_RED, None, evidence.Coverage(50.0, 40.0), None)

    assert evidence.coverage_reference(report) == 50.0


def test_coverage_reference_is_none_when_not_measured():
    report = evidence.SuiteReport(evidence.STATUS_NOT_MEASURED, "motivo", None, None)

    assert evidence.coverage_reference(report) is None


def test_coverage_reference_is_none_without_coverage_data():
    report = evidence.SuiteReport(evidence.STATUS_GREEN, None, None, None)

    assert evidence.coverage_reference(report) is None


# ---------------------------------------------------------------- literal values and edges (mutation gaps)


@pytest.mark.parametrize("instance", [
    evidence.Coverage(1.0, 1.0),
    evidence.FileMisses("a.py", (1,)),
    evidence.DiffCoverage(1.0, 1, ()),
    evidence.SuiteReport("green", None, None, None),
])
def test_report_values_are_immutable(instance):
    field = next(iter(instance.__dataclass_fields__))

    with pytest.raises(Exception) as error:
        setattr(instance, field, None)

    assert type(error.value).__name__ == "FrozenInstanceError"


def test_interpreter_path_inside_the_project_is_dot_venv_bin_python(tmp_path):
    path = tmp_path / ".venv" / "bin" / "python"
    path.parent.mkdir(parents=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)

    assert evidence.python_interpreter(str(tmp_path)) == str(path)


def test_tools_check_isolates_the_interpreter_and_imports_the_three_tools(tmp_path):
    runner = FakeRunner()

    evidence.tools_available("/py", runner, str(tmp_path), {}, TIMEOUT_S)

    args = runner.calls[0]["args"]
    assert args[1] == "-I"
    assert all(name in args[-1] for name in ("pytest", "pytest_cov", "diff_cover"))


def test_the_status_names_are_the_documented_ones():
    assert (evidence.STATUS_GREEN, evidence.STATUS_RED, evidence.STATUS_NOT_MEASURED) == ("green", "red", "not_measured")


@pytest.mark.parametrize("code, status", [(0, "green"), (1, "red"), (5, "not_measured"), (2, "not_measured")])
def test_measure_suite_maps_the_literal_pytest_exit_codes(python_root, fake_worktree, code, status):
    assert measure(python_root, FakeRunner(suite=code)).status == status


def test_measure_suite_reasons_are_readable_spanish(python_root, tmp_path, fake_worktree):
    assert "sin pruebas" in measure(python_root, FakeRunner(suite=5)).reason
    assert "tiempo agotado" in measure(python_root, FakeRunner(timed_out=True)).reason
    assert "faltan herramientas" in measure(python_root, FakeRunner(tools=1)).reason
    assert "no es Python" in measure(tmp_path, FakeRunner()).reason


def test_measure_suite_reason_joins_stdout_and_stderr(python_root, fake_worktree):
    class Noisy(FakeRunner):
        def __call__(self, args, **kwargs):
            result = super().__call__(args, **kwargs)
            if "pytest" in args:
                return outcome(2, stdout="from-stdout", stderr="from-stderr")
            return result

    report = measure(python_root, Noisy())

    assert "from-stdout from-stderr" in report.reason


def test_measure_suite_reason_keeps_the_last_words_of_a_long_output(python_root, fake_worktree):
    stdout = " ".join(f"word{index}" for index in range(400))

    report = measure(python_root, FakeRunner(suite=2, stdout=stdout))

    excerpt = report.reason.split(": ", 1)[1]
    assert excerpt.endswith("word399")
    assert len(excerpt) <= evidence.REASON_EXCERPT_LIMIT
    assert excerpt.startswith("word") and not excerpt.startswith("ord")


def test_measure_suite_reason_of_a_single_huge_word_is_cut_to_the_limit(python_root, fake_worktree):
    report = measure(python_root, FakeRunner(suite=2, stdout="y" * 5_000))

    excerpt = report.reason.split(": ", 1)[1]
    assert set(excerpt) == {"y"}
    assert len(excerpt) == evidence.REASON_EXCERPT_LIMIT


def test_measure_suite_diff_command_is_diff_cover_with_a_json_format(python_root, fake_worktree):
    runner = FakeRunner()

    measure(python_root, runner)

    args = runner.calls[2]["args"]
    assert args[1:3] == ["-m", "diff_cover.diff_cover_tool"]
    assert args[args.index("--format") + 1].startswith("json:")


def test_coverage_percentages_keep_two_decimals():
    text = '<coverage line-rate="0.123456" branch-rate="0.987654"/>'

    assert evidence.parse_coverage_xml(text) == evidence.Coverage(12.35, 98.77)


@pytest.mark.parametrize("percent", [0, 100, 0.5, 99.5])
def test_parse_diff_cover_json_accepts_the_edges_of_the_percentage(percent):
    text = json.dumps({"total_percent_covered": percent, "num_changed_lines": 2, "src_stats": {}})

    assert evidence.parse_diff_cover_json(text).percent == float(percent)


def test_parse_diff_cover_json_accepts_exactly_the_limit(monkeypatch):
    monkeypatch.setattr(evidence, "MAX_REPORT_BYTES", len(DIFF_JSON))

    assert evidence.parse_diff_cover_json(DIFF_JSON) is not None


def test_a_report_file_of_exactly_the_limit_is_read(tmp_path, monkeypatch):
    path = tmp_path / "report.xml"
    path.write_text(COVERAGE_XML, encoding="utf-8")
    monkeypatch.setattr(evidence, "MAX_REPORT_BYTES", path.stat().st_size)

    assert evidence._read_report(str(path)) == COVERAGE_XML


def test_the_default_report_limit_is_five_megabytes():
    assert evidence.MAX_REPORT_BYTES == 5_000_000


# ---------------------------------------------------------------- red/green evidence: readers

JUNIT_RED = (FIXTURES / "junit_red.xml").read_text(encoding="utf-8")
JUNIT_COLLECTION = (FIXTURES / "junit_collection.xml").read_text(encoding="utf-8")
JUNIT_GREEN = (FIXTURES / "junit_green.xml").read_text(encoding="utf-8")
LONG_MESSAGE_LENGTH = 10_000


def read_outcomes(text):
    outcomes = evidence.parse_junit(text)
    assert outcomes is not None
    return {item.test_id: item for item in outcomes}


def single_case(body, attributes='classname="tests.t" name="test_x"'):
    return f'<testsuites><testsuite><testcase {attributes}>{body}</testcase></testsuite></testsuites>'


def test_parse_junit_reads_a_passing_test():
    outcomes = read_outcomes(JUNIT_GREEN)

    assert outcomes["tests.test_g::test_one"] == evidence.TestOutcome("tests.test_g::test_one", "passed", None, "")
    assert len(outcomes) == 2


def test_parse_junit_reads_an_assertion_error_from_the_location_line():
    item = read_outcomes(JUNIT_RED)["tests.test_a::test_assert"]

    assert (item.outcome, item.exception, item.message) == ("failed", "AssertionError", "assert 1 == 2")


def test_parse_junit_reads_an_attribute_error_with_the_symbol_in_the_message():
    item = read_outcomes(JUNIT_RED)["tests.test_a::test_attr"]

    assert (item.outcome, item.exception) == ("failed", "AttributeError")
    assert item.message == "AttributeError: module 'm' has no attribute 'f'"


def test_parse_junit_reads_collection_errors_with_an_empty_classname():
    outcomes = read_outcomes(JUNIT_COLLECTION)

    missing = outcomes["tests.test_mod"]
    syntax = outcomes["tests.test_syn"]
    assert (missing.outcome, missing.exception) == ("error", "ModuleNotFoundError")
    assert missing.message == "ModuleNotFoundError: No module named 'nomodule'"
    assert (syntax.outcome, syntax.exception) == ("error", "SyntaxError")
    assert syntax.message == "SyntaxError: invalid syntax"


def test_parse_junit_reads_a_missing_fixture_as_an_error_that_names_the_fixture():
    item = read_outcomes(JUNIT_RED)["tests.test_a::test_fixture"]

    assert item.outcome == "error"
    assert item.message == "fixture 'xyz' not found"


def test_parse_junit_reads_skipped_tests():
    item = read_outcomes(JUNIT_RED)["tests.test_a::test_skipped"]

    assert (item.outcome, item.exception) == ("skipped", None)


def test_parse_junit_reads_nested_testsuites():
    text = (
        '<testsuites><testsuite name="a"><testcase classname="c" name="one"/></testsuite>'
        '<testsuite name="b"><testsuite name="inner"><testcase classname="c" name="two"/></testsuite></testsuite></testsuites>'
    )

    assert sorted(read_outcomes(text)) == ["c::one", "c::two"]


def test_parse_junit_accepts_a_testsuite_as_the_root():
    text = '<testsuite name="a"><testcase classname="c" name="one"/></testsuite>'

    assert list(read_outcomes(text)) == ["c::one"]


def test_parse_junit_an_empty_report_has_no_outcomes():
    assert evidence.parse_junit("<testsuites><testsuite/></testsuites>") == ()


@pytest.mark.parametrize("text", ["<testsuites><testsuite>", "", "not xml", "<html><testcase name='x'/></html>"])
def test_parse_junit_returns_none_for_broken_or_odd_data(text):
    assert evidence.parse_junit(text) is None


def test_parse_junit_returns_none_when_the_report_is_too_big(monkeypatch):
    monkeypatch.setattr(evidence, "MAX_REPORT_BYTES", len(JUNIT_GREEN) - 1)

    assert evidence.parse_junit(JUNIT_GREEN) is None


def test_parse_junit_accepts_exactly_the_limit(monkeypatch):
    monkeypatch.setattr(evidence, "MAX_REPORT_BYTES", len(JUNIT_GREEN))

    assert evidence.parse_junit(JUNIT_GREEN) is not None


def test_parse_junit_trims_a_long_message_to_the_limit():
    text = single_case(f'<failure message="{"x" * LONG_MESSAGE_LENGTH}">tests/t.py:1: AssertionError</failure>')

    item = read_outcomes(text)["tests.t::test_x"]

    assert item.message.startswith("x" * evidence.MESSAGE_LIMIT)
    assert item.message.endswith(f"…[recortado {LONG_MESSAGE_LENGTH - evidence.MESSAGE_LIMIT}]")
    assert evidence.MESSAGE_LIMIT == 300


def test_parse_junit_masks_a_secret_in_the_message():
    text = single_case(f'<failure message="AssertionError: {FAKE_TOKEN}">tests/t.py:1: AssertionError</failure>')

    item = read_outcomes(text)["tests.t::test_x"]

    assert FAKE_TOKEN not in item.message


def test_parse_junit_takes_the_last_exception_line_of_the_text():
    body = "E   KeyError: 'a'\nE   During handling\nE   ValueError: bad\n\ntests/t.py:3: ValueError"
    text = single_case(f'<failure message="boom">{body}</failure>')

    assert read_outcomes(text)["tests.t::test_x"].exception == "ValueError"


def test_parse_junit_falls_back_to_the_location_line_then_to_the_message():
    by_location = single_case('<failure message="boom">x\ntests/t.py:7: ZeroDivisionError</failure>')
    by_message = single_case('<failure message="NameError: name q">no useful line</failure>')
    nothing = single_case('<failure message="boom">no useful line</failure>')

    assert read_outcomes(by_location)["tests.t::test_x"].exception == "ZeroDivisionError"
    assert read_outcomes(by_message)["tests.t::test_x"].exception == "NameError"
    assert read_outcomes(nothing)["tests.t::test_x"].exception is None


def test_parse_junit_a_test_id_without_classname_is_the_name():
    text = single_case('<error message="collection failure">E   SyntaxError: x</error>', 'classname="" name="tests.m"')

    assert list(read_outcomes(text)) == ["tests.m"]


def test_parse_junit_a_collection_failure_without_exception_line_keeps_its_message():
    text = single_case('<error message="collection failure">nothing</error>', 'classname="" name="tests.m"')

    assert read_outcomes(text)["tests.m"].message == "collection failure"


def test_parse_junit_a_failure_without_message_has_an_empty_message():
    text = single_case("<failure>tests/t.py:1: AssertionError</failure>")

    item = read_outcomes(text)["tests.t::test_x"]

    assert (item.exception, item.message) == ("AssertionError", "")


# ---------------------------------------------------------------- classify_red


def red_outcome(outcome="failed", exception=None, message=""):
    return evidence.TestOutcome("t::x", outcome, exception, message)


def test_classify_red_assertion_error_is_valid():
    assert evidence.classify_red(red_outcome(exception="AssertionError")) == "valid"


@pytest.mark.parametrize(
    "exception",
    ["ImportError", "ModuleNotFoundError", "AttributeError", "NameError", "TypeError", "KeyError", "ZeroDivisionError", None],
)
def test_classify_red_other_errors_are_to_confirm(exception):
    assert evidence.classify_red(red_outcome(outcome="error", exception=exception)) == "to_confirm"


@pytest.mark.parametrize("exception", ["SyntaxError", "IndentationError", "TabError"])
def test_classify_red_syntax_errors_are_invalid(exception):
    assert evidence.classify_red(red_outcome(outcome="error", exception=exception)) == "invalid"


def test_classify_red_a_missing_fixture_is_invalid():
    item = red_outcome(outcome="error", message="fixture 'xyz' not found")

    assert evidence.classify_red(item) == "invalid"


def test_classify_red_skipped_is_invalid_and_passed_is_passed():
    assert evidence.classify_red(red_outcome(outcome="skipped")) == "invalid"
    assert evidence.classify_red(red_outcome(outcome="passed")) == "passed"


def test_classify_red_a_passed_test_is_passed_even_with_an_odd_exception():
    assert evidence.classify_red(red_outcome(outcome="passed", exception="SyntaxError")) == "passed"


# ---------------------------------------------------------------- red_test_files and documentation


def commit_with(files):
    return git_client.Commit("c" * 40, "test(x): 🔴 y", tuple(files))


def test_red_test_files_keeps_only_pytest_modules():
    files = ["tests/test_x.py", "tests/conftest.py", "tests/fixtures/a.json", "pytest.ini", "src/m.py"]

    assert evidence.red_test_files(commit_with(files)) == ("tests/test_x.py",)


def test_red_test_files_accepts_the_suffix_form_and_nothing():
    assert evidence.red_test_files(commit_with(["pkg/x_test.py"])) == ("pkg/x_test.py",)
    assert evidence.red_test_files(commit_with([])) == ()


def test_red_test_files_ignores_a_module_name_outside_the_test_rules():
    assert evidence.red_test_files(commit_with(["tests/helper.py", "tests/data.json"])) == ()


@pytest.mark.parametrize("path", ["README.md", "agents/x.md", "docs/a.txt", "docs/deep/b.png"])
def test_is_documentation_path_true(path):
    assert evidence.is_documentation_path(path) is True


@pytest.mark.parametrize("path", ["pyproject.toml", "src/docs.py", "mydocs/a.txt", "src/docs/a.txt", "a.mdx"])
def test_is_documentation_path_false(path):
    assert evidence.is_documentation_path(path) is False


# ---------------------------------------------------------------- run_tests


class JunitRunner:
    """Answers every pytest command writing the given JUnit text where ``--junitxml`` points."""

    def __init__(self, returncode=1, junit=JUNIT_RED, timed_out=False, stdout="", write=True, tools=0):
        self.returncode = returncode
        self.junit = junit
        self.timed_out = timed_out
        self.stdout = stdout
        self.write = write
        self.tools = tools
        self.calls = []

    def __call__(self, args, *, cwd, timeout_s, stdin=None, env=None, on_start=None, kill_grace_s=0):
        self.calls.append({"args": list(args), "cwd": cwd, "env": env, "timeout_s": timeout_s})
        if "-c" in args:
            return outcome(self.tools)
        for argument in args:
            if argument.startswith("--junitxml=") and self.write:
                Path(argument.split("=", 1)[1]).write_text(self.junit, encoding="utf-8")
        return outcome(self.returncode, stdout=self.stdout, timed_out=self.timed_out)

    def pytest_calls(self):
        return [call for call in self.calls if "-c" not in call["args"]]


@pytest.fixture
def worktree_files(monkeypatch, tmp_path):
    """Fake worktree that contains the given files; yields the list of ``(sha, path)`` it created."""
    state = {"files": [], "created": []}

    @contextlib.contextmanager
    def worktree(root, sha):
        path = tmp_path / f"w{len(state['created'])}" / "wt"
        path.mkdir(parents=True)
        for name in state["files"]:
            target = path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("", encoding="utf-8")
        for name, target in state.get("links", {}).items():
            link = path / name
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
        state["created"].append((sha, str(path)))
        yield str(path)

    monkeypatch.setattr(git_client, "temporary_worktree", worktree)
    return state


def run(root, runner, files=("tests/test_a.py",)):
    return evidence.run_tests(str(root), HEAD_SHA, tuple(files), TIMEOUT_S, runner)


def test_run_tests_builds_the_isolated_command(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py", "tests/test_b.py"]
    runner = JunitRunner()

    run(python_root, runner, ["tests/test_a.py", "tests/test_b.py"])

    call = runner.pytest_calls()[0]
    args = call["args"]
    sha, worktree = worktree_files["created"][0]
    assert sha == HEAD_SHA
    assert args[1:3] == ["-m", "pytest"]
    assert "-p" in args and "no:cacheprovider" in args
    assert "-q" in args
    assert "--continue-on-collection-errors" in args
    junit = [argument for argument in args if argument.startswith("--junitxml=")][0].split("=", 1)[1]
    assert not junit.startswith(worktree + os.sep)
    assert os.path.dirname(junit) == os.path.dirname(worktree)
    assert args[args.index("--") + 1:] == ["tests/test_a.py", "tests/test_b.py"]
    assert call["cwd"] == worktree
    assert call["timeout_s"] == TIMEOUT_S
    assert not set(call["env"]) & set(protect_secrets.SENSITIVE_VARIABLE_NAMES)
    assert worktree in call["env"]["PYTHONPATH"]


def test_run_tests_uses_the_project_interpreter(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]
    runner = JunitRunner()

    run(python_root, runner)

    assert runner.pytest_calls()[0]["args"][0] == evidence.python_interpreter(str(python_root))


def test_run_tests_leaves_out_a_file_that_does_not_exist_in_the_worktree(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]
    runner = JunitRunner()

    run(python_root, runner, ["tests/test_a.py", "tests/test_gone.py"])

    args = runner.pytest_calls()[0]["args"]
    assert args[args.index("--") + 1:] == ["tests/test_a.py"]


def test_run_tests_leaves_out_a_directory_with_a_test_name(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_dir/x.txt", "tests/test_a.py"]
    runner = JunitRunner()

    run(python_root, runner, ["tests/test_dir", "tests/test_a.py"])

    args = runner.pytest_calls()[0]["args"]
    assert args[args.index("--") + 1:] == ["tests/test_a.py"]


def test_run_tests_without_existing_files_is_no_tests_and_never_launches_pytest(python_root, worktree_files):
    runner = JunitRunner()

    result = run(python_root, runner, ["tests/test_gone.py"])

    assert result == evidence.TestRun("no_tests", None, ())
    assert runner.calls == []


def test_run_tests_without_files_is_no_tests_without_a_worktree(python_root, worktree_files):
    runner = JunitRunner()

    result = run(python_root, runner, [])

    assert result.status == "no_tests"
    assert worktree_files["created"] == []


@pytest.mark.parametrize("returncode", [0, 1])
def test_run_tests_exit_zero_or_one_with_a_readable_report_is_measured(python_root, worktree_files, returncode):
    worktree_files["files"] = ["tests/test_a.py"]
    runner = JunitRunner(returncode=returncode, junit=JUNIT_GREEN)

    result = run(python_root, runner)

    assert result.status == "measured"
    assert result.reason is None
    assert [item.test_id for item in result.outcomes] == ["tests.test_g::test_one", "tests.test_g::test_two"]


def test_run_tests_exit_five_is_no_tests(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]

    result = run(python_root, JunitRunner(returncode=5, write=False))

    assert result == evidence.TestRun("no_tests", None, ())


def test_run_tests_another_exit_code_is_not_measured_with_an_excerpt(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]

    result = run(python_root, JunitRunner(returncode=4, stdout="usage error " + FAKE_TOKEN, write=False))

    assert result.status == "not_measured"
    assert result.reason.startswith("pytest terminó con el código 4: usage error")
    assert FAKE_TOKEN not in result.reason
    assert result.outcomes == ()


def test_run_tests_a_timeout_is_not_measured(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]

    result = run(python_root, JunitRunner(returncode=-9, timed_out=True, write=False))

    assert result == evidence.TestRun("not_measured", evidence.TIMEOUT_REASON, ())


@pytest.mark.parametrize("junit,write", [("<testsuites>", True), ("", False)])
def test_run_tests_a_missing_or_broken_report_is_not_measured(python_root, worktree_files, junit, write):
    worktree_files["files"] = ["tests/test_a.py"]

    result = run(python_root, JunitRunner(junit=junit, write=write))

    assert result.status == "not_measured"
    assert result.reason == evidence.JUNIT_UNREADABLE_REASON


# ---------------------------------------------------------------- red_green_evidence


def commit_of(sha_char, files=()):
    return git_client.Commit(sha_char * 40, "x", tuple(files))


def pair(green_mode="with_green", later=(), red_files=("tests/test_a.py",)):
    green_commit = None if green_mode == "no_green" else commit_of("2", ["src/a.py"])
    return evidence.PhasePair(commit_of("1", red_files), green_commit, tuple(later))


def evidence_for(root, runner, pairs):
    return evidence.red_green_evidence(str(root), pairs, TIMEOUT_S, runner)


def test_red_green_evidence_without_pairs_is_measured_and_runs_nothing(python_root, worktree_files):
    runner = JunitRunner()

    report = evidence_for(python_root, runner, [])

    assert report == evidence.RedGreenReport("measured", None, ())
    assert runner.calls == []


def test_red_green_evidence_not_python_is_not_measured_and_runs_nothing(tmp_path, worktree_files):
    runner = JunitRunner()

    report = evidence_for(tmp_path, runner, [pair()])

    assert (report.status, report.reason, report.phases) == ("not_measured", evidence.NOT_PYTHON_REASON, ())
    assert runner.calls == []
    assert worktree_files["created"] == []


def test_red_green_evidence_without_tools_does_not_run_pytest(python_root, worktree_files):
    runner = JunitRunner(tools=1)

    report = evidence_for(python_root, runner, [pair()])

    assert (report.status, report.reason) == ("not_measured", evidence.TOOLS_MISSING_REASON)
    assert runner.pytest_calls() == []


def test_red_green_evidence_green_followed_only_by_documentation_is_covered_by_head(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]
    runner = JunitRunner()

    report = evidence_for(python_root, runner, [pair(later=["README.md", "docs/x.md"])])

    phase = report.phases[0]
    assert report.status == "measured"
    assert (phase.red_sha, phase.green_sha) == ("1" * 40, "2" * 40)
    assert phase.files == ("tests/test_a.py",)
    assert phase.green_mode == "covered_by_head"
    assert phase.green_run is None
    assert phase.red_run.status == "measured"
    assert len(runner.pytest_calls()) == 1


def test_red_green_evidence_green_without_later_files_is_covered_by_head(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]
    runner = JunitRunner()

    report = evidence_for(python_root, runner, [pair()])

    assert report.phases[0].green_mode == "covered_by_head"
    assert len(runner.pytest_calls()) == 1


def test_red_green_evidence_a_code_change_after_the_green_runs_the_green(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]
    runner = JunitRunner()

    report = evidence_for(python_root, runner, [pair(later=["README.md", "pyproject.toml"])])

    phase = report.phases[0]
    assert phase.green_mode == "ran"
    assert phase.green_run.status == "measured"
    assert [sha for sha, _ in worktree_files["created"]] == ["1" * 40, "2" * 40]
    first, second = runner.pytest_calls()
    assert first["args"][first["args"].index("--") + 1:] == second["args"][second["args"].index("--") + 1:]


def test_red_green_evidence_without_green_is_no_green(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]
    runner = JunitRunner()

    report = evidence_for(python_root, runner, [pair("no_green")])

    phase = report.phases[0]
    assert (phase.green_mode, phase.green_sha, phase.green_run) == ("no_green", None, None)
    assert len(runner.pytest_calls()) == 1


def test_red_green_evidence_a_red_with_no_test_modules_never_launches_pytest(python_root, worktree_files):
    runner = JunitRunner()

    report = evidence_for(python_root, runner, [pair(red_files=["tests/conftest.py"])])

    phase = report.phases[0]
    assert phase.files == ()
    assert phase.red_run.status == "no_tests"
    assert runner.pytest_calls() == []


def test_red_green_evidence_reports_one_phase_per_pair(python_root, worktree_files):
    worktree_files["files"] = ["tests/test_a.py"]

    report = evidence_for(python_root, JunitRunner(), [pair(), pair("no_green")])

    assert [phase.green_mode for phase in report.phases] == ["covered_by_head", "no_green"]


# ---------------------------------------------------------------- revisión 1: entities, test_id, symlinks

ENTITY_BOMB = (
    '<?xml version="1.0"?><!DOCTYPE bomb [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
    '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]>'
)


def test_parse_junit_rejects_a_document_with_entity_declarations():
    text = ENTITY_BOMB + '<testsuites><testsuite><testcase classname="&c;" name="x"/></testsuite></testsuites>'

    assert evidence.parse_junit(text) is None


def test_parse_junit_rejects_a_doctype_without_entities():
    text = '<!DOCTYPE testsuites><testsuites><testsuite/></testsuites>'

    assert evidence.parse_junit(text) is None


def test_parse_junit_rejects_a_bare_entity_declaration():
    text = '<!ENTITY a "b"><testsuites><testsuite/></testsuites>'

    assert evidence.parse_junit(text) is None


def test_parse_coverage_xml_rejects_a_document_with_entity_declarations():
    text = ENTITY_BOMB + '<coverage line-rate="&c;" branch-rate="0.5"/>'

    assert evidence.parse_coverage_xml(text) is None


def test_parse_coverage_xml_rejects_a_doctype_even_with_valid_rates():
    text = '<!DOCTYPE coverage><coverage line-rate="0.5" branch-rate="0.5"/>'

    assert evidence.parse_coverage_xml(text) is None


def test_parse_junit_masks_a_secret_in_the_test_id():
    text = single_case("", f'classname="tests.t" name="test_{FAKE_TOKEN}"')

    item = evidence.parse_junit(text)[0]

    assert FAKE_TOKEN not in item.test_id


def test_parse_junit_trims_a_very_long_test_id():
    text = single_case("", f'classname="tests.t" name="{"n" * LONG_MESSAGE_LENGTH}"')

    item = evidence.parse_junit(text)[0]

    assert len(item.test_id) < LONG_MESSAGE_LENGTH


def test_run_tests_leaves_out_a_symbolic_link(python_root, worktree_files, tmp_path):
    outside = tmp_path / "outside_test.py"
    outside.write_text("", encoding="utf-8")
    worktree_files["files"] = ["tests/test_a.py"]
    worktree_files["links"] = {"tests/test_link.py": outside}
    runner = JunitRunner()

    result = run(python_root, runner, ["tests/test_a.py", "tests/test_link.py"])

    args = runner.pytest_calls()[0]["args"]
    assert args[args.index("--") + 1:] == ["tests/test_a.py"]
    assert result.status == "measured"


def test_parse_junit_does_not_find_a_fixture_name_split_between_attribute_and_text():
    text = single_case('<error message="setup: fixture \'ab">cd\' not found</error>')

    item = evidence.parse_junit(text)[0]

    assert item.message == "setup: fixture 'ab"
