"""``coordinator/evidence.py`` against real git and real pytest in temporary repositories (no network).

Slow on purpose: each test launches pytest with coverage in a worktree. Outside the mutation runner.
"""

import subprocess
import textwrap

import pytest

import evidence
import git_client
import protect_secrets

TIMEOUT_S = 180.0
MODULE = "def add(a, b):\n    return a + b\n"
PASSING_TEST = "import m\n\n\ndef test_add():\n    assert m.add(1, 2) == 3\n"
FAILING_TEST = "import m\n\n\ndef test_add():\n    assert m.add(1, 2) == 4\n"


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def commit(root, subject, files):
    for name, content in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", subject)
    return git(root, "rev-parse", "HEAD")


def make_repo(tmp_path, test_text=PASSING_TEST):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "trunk")
    commit(root, "chore: base", {"pyproject.toml": "[project]\nname = 'demo'\n", "src/m.py": MODULE, "tests/test_m.py": test_text})
    return root


def test_measure_suite_green_in_a_real_repo_leaves_the_repo_untouched(tmp_path):
    root = make_repo(tmp_path)
    head = git(root, "rev-parse", "HEAD")
    before = git_client.snapshot(str(root))

    report = evidence.measure_suite(str(root), head, None, TIMEOUT_S)

    assert report.status == evidence.STATUS_GREEN
    assert report.coverage.lines_percent > 0
    assert report.diff_coverage is None
    assert git(root, "status", "--porcelain") == ""
    assert git(root, "worktree", "list", "--porcelain").count("worktree ") == 1
    after = git_client.snapshot(str(root))
    assert (after.refs, after.config_digest) == (before.refs, before.config_digest)


def test_measure_suite_red_when_a_test_fails_at_the_measured_sha(tmp_path):
    root = make_repo(tmp_path, FAILING_TEST)
    head = git(root, "rev-parse", "HEAD")

    report = evidence.measure_suite(str(root), head, None, TIMEOUT_S)

    assert report.status == evidence.STATUS_RED


def test_measure_suite_measures_the_given_sha_not_the_working_tree(tmp_path):
    root = make_repo(tmp_path)
    green_sha = git(root, "rev-parse", "HEAD")
    commit(root, "test: break", {"tests/test_m.py": FAILING_TEST})

    report = evidence.measure_suite(str(root), green_sha, None, TIMEOUT_S)

    assert report.status == evidence.STATUS_GREEN


def test_measure_suite_with_a_base_reports_the_new_uncovered_line(tmp_path):
    root = make_repo(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    head = commit(root, "feat: new function", {"src/m.py": MODULE + "\n\ndef sub(a, b):\n    return a - b\n"})

    report = evidence.measure_suite(str(root), head, base, TIMEOUT_S)

    assert report.status == evidence.STATUS_GREEN
    assert report.diff_coverage.percent < 100.0
    assert [item.path for item in report.diff_coverage.violations] == ["src/m.py"]
    assert report.diff_coverage.violations[0].lines


def test_measure_suite_with_a_base_and_a_covered_change_has_full_diff_coverage(tmp_path):
    root = make_repo(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    head = commit(
        root,
        "feat: covered",
        {
            "src/m.py": MODULE + "\n\ndef sub(a, b):\n    return a - b\n",
            "tests/test_sub.py": "import m\n\n\ndef test_sub():\n    assert m.sub(3, 1) == 2\n",
        },
    )

    report = evidence.measure_suite(str(root), head, base, TIMEOUT_S)

    assert report.diff_coverage.percent == 100.0
    assert report.diff_coverage.violations == ()


def test_measure_suite_tests_do_not_see_the_sensitive_variables(tmp_path, monkeypatch):
    for name in protect_secrets.SENSITIVE_VARIABLE_NAMES:
        monkeypatch.setenv(name, "placeholder")
    probe = textwrap.dedent(
        f"""
        import os

        NAMES = {list(protect_secrets.SENSITIVE_VARIABLE_NAMES)!r}


        def test_the_sensitive_names_are_not_in_the_environment():
            assert [name for name in NAMES if name in os.environ] == []
        """
    )
    root = make_repo(tmp_path)
    head = commit(root, "test: probe", {"tests/test_env.py": probe})

    report = evidence.measure_suite(str(root), head, None, TIMEOUT_S)

    assert report.status == evidence.STATUS_GREEN


def test_measure_suite_in_a_repo_without_a_python_manifest_is_not_measured(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "trunk")
    head = commit(root, "chore: base", {"package.json": "{}"})

    report = evidence.measure_suite(str(root), head, None, TIMEOUT_S)

    assert report.status == evidence.STATUS_NOT_MEASURED
    assert report.reason == evidence.NOT_PYTHON_REASON


def test_measure_suite_with_an_invalid_sha_raises_a_git_error(tmp_path):
    root = make_repo(tmp_path)

    with pytest.raises(git_client.GitError):
        evidence.measure_suite(str(root), "zzzz", None, TIMEOUT_S)


def test_measure_suite_times_out_and_is_not_measured(tmp_path):
    slow = "import time\n\n\ndef test_slow():\n    time.sleep(30)\n"
    root = make_repo(tmp_path)
    head = commit(root, "test: slow", {"tests/test_slow.py": slow})

    report = evidence.measure_suite(str(root), head, None, 3.0)

    assert report.status == evidence.STATUS_NOT_MEASURED
    assert report.reason == evidence.TIMEOUT_REASON
    assert git(root, "worktree", "list", "--porcelain").count("worktree ") == 1


# ---------------------------------------------------------------- red/green evidence in real repos

SCOPE = "(demo)"
RED_ATTRIBUTE_TEST = "import m\n\n\ndef test_sub():\n    assert m.sub(3, 1) == 2\n"
SUB_MODULE = MODULE + "\n\ndef sub(a, b):\n    return a - b\n"


def red_commit(root, files, subject="test(demo): 🔴 pruebas"):
    return commit(root, subject, files)


def pairs_of(root, base, round_k=0):
    import gates

    return gates.phase_pairs(git_client.commits(str(root), base), SCOPE, round_k)


def measure_pairs(root, base):
    return evidence.red_green_evidence(str(root), pairs_of(root, base), TIMEOUT_S)


def only_outcome(run_result):
    assert run_result.status == "measured", run_result
    assert len(run_result.outcomes) == 1
    return run_result.outcomes[0]


def assert_repo_clean(root):
    assert git(root, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert git(root, "status", "--porcelain") == ""


def test_red_green_real_missing_function_is_to_confirm_and_the_green_is_covered_by_head(tmp_path):
    root = make_repo(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    red_commit(root, {"tests/test_sub.py": RED_ATTRIBUTE_TEST})
    commit(root, "feat(demo): 🟢 sub", {"src/m.py": SUB_MODULE})

    report = measure_pairs(root, base)

    phase = report.phases[0]
    item = only_outcome(phase.red_run)
    assert (item.outcome, item.exception) == ("failed", "AttributeError")
    assert "sub" in item.message
    assert evidence.classify_red(item) == "to_confirm"
    assert phase.green_mode == "covered_by_head"
    assert_repo_clean(root)


def test_red_green_real_failing_assertion_is_valid(tmp_path):
    root = make_repo(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    red_commit(root, {"tests/test_add2.py": FAILING_TEST})
    commit(root, "fix(demo): 🟢 add", {"src/m.py": MODULE.replace("a + b", "a + b + 1")})

    report = measure_pairs(root, base)

    assert evidence.classify_red(only_outcome(report.phases[0].red_run)) == "valid"
    assert_repo_clean(root)


def test_red_green_real_syntax_error_is_an_invalid_collection_error(tmp_path):
    root = make_repo(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    red_commit(root, {"tests/test_broken.py": "def broken(:\n    pass\n"})

    report = measure_pairs(root, base)

    item = only_outcome(report.phases[0].red_run)
    assert (item.outcome, item.exception) == ("error", "SyntaxError")
    assert evidence.classify_red(item) == "invalid"
    assert report.phases[0].green_mode == "no_green"
    assert_repo_clean(root)


def test_red_green_real_new_module_import_error_is_to_confirm(tmp_path):
    root = make_repo(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    red_commit(root, {"tests/test_new.py": "import newmod\n\n\ndef test_new():\n    assert newmod.f() == 1\n"})
    commit(root, "feat(demo): 🟢 newmod", {"src/newmod.py": "def f():\n    return 1\n"})

    report = measure_pairs(root, base)

    item = only_outcome(report.phases[0].red_run)
    assert (item.outcome, item.exception) == ("error", "ModuleNotFoundError")
    assert evidence.classify_red(item) == "to_confirm"


def test_red_green_real_code_change_after_the_green_runs_the_green(tmp_path):
    root = make_repo(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    red_commit(root, {"tests/test_sub.py": RED_ATTRIBUTE_TEST})
    commit(root, "feat(demo): 🟢 sub", {"src/m.py": SUB_MODULE})
    commit(root, "refactor(demo): 🔵 limpieza", {"src/m.py": SUB_MODULE + "\n# tidy\n"})

    report = measure_pairs(root, base)

    phase = report.phases[0]
    assert phase.green_mode == "ran"
    green_item = only_outcome(phase.green_run)
    assert green_item.outcome == "passed"
    assert_repo_clean(root)


def test_red_green_real_deleted_test_file_is_omitted_in_a_later_green(tmp_path):
    root = make_repo(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    red_commit(root, {"tests/test_sub.py": RED_ATTRIBUTE_TEST})
    commit(root, "feat(demo): 🟢 sub", {"src/m.py": SUB_MODULE})
    git(root, "rm", "-q", "tests/test_sub.py")
    git(root, "commit", "-q", "-m", "refactor(demo): 🔵 quita la prueba")
    pairs = pairs_of(root, base)
    assert any(path == "tests/test_sub.py" for path in pairs[0].later_files)

    report = evidence.red_green_evidence(str(root), pairs, TIMEOUT_S)

    phase = report.phases[0]
    assert only_outcome(phase.red_run).exception == "AttributeError"
    assert phase.green_mode == "ran"
    assert phase.green_run.status == "no_tests"
    assert_repo_clean(root)
