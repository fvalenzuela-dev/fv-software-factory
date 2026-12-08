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
