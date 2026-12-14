"""Tests for the ``plan-path`` command of ``board.py``.

Every test runs ``board.main`` against a temporary project folder and checks
the printed path, the exit code and the side effects on ``.harness/``.
"""

import subprocess

import pytest

import board

from board_support import board_path, run

SUCCESS_EXIT_CODE = 0
INVALID_USAGE_EXIT_CODE = 2
DATE = "20261129"
OLD_DATE = "20261120"
MIDDLE_DATE = "20261125"
EXCLUDE_ENTRY = ".harness/"


def git_init(root):
    subprocess.run(["git", "init", "-q", str(root)], check=True)


def plan_path(root, branch, date=DATE):
    return run(root, "plan-path", "--branch", branch, "--date", date)


def planes_dir(root):
    return root / ".harness" / "planes"


def exclude_lines(root):
    return (root / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(
    "branch, expected_name",
    [
        ("feature/planes-locales", "planes-locales-20261129.json"),
        ("fix/error-x", "error-x-20261129.json"),
        ("feature/LLT-101-campo-telefono", "LLT-101-campo-telefono-20261129.json"),
        ("otra-rama", "otra-rama-20261129.json"),
    ],
)
def test_prints_plan_path_without_creating_the_file(tmp_path, capsys, branch, expected_name):
    exit_code = plan_path(tmp_path, branch)

    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.strip() == str(planes_dir(tmp_path) / expected_name)
    assert planes_dir(tmp_path).is_dir()
    assert list(planes_dir(tmp_path).iterdir()) == []


def test_returns_existing_plan_to_keep_its_creation_date(tmp_path, capsys):
    planes_dir(tmp_path).mkdir(parents=True)
    existing = planes_dir(tmp_path) / "planes-locales-20261120.json"
    existing.write_text("plan", encoding="utf-8")

    exit_code = plan_path(tmp_path, "feature/planes-locales")

    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.strip() == str(existing)


def test_returns_the_most_recent_existing_plan(tmp_path, capsys):
    planes_dir(tmp_path).mkdir(parents=True)
    for date in (OLD_DATE, MIDDLE_DATE):
        (planes_dir(tmp_path) / f"planes-locales-{date}.json").write_text("plan", encoding="utf-8")

    plan_path(tmp_path, "feature/planes-locales")

    assert capsys.readouterr().out.strip() == str(planes_dir(tmp_path) / "planes-locales-20261125.json")


def test_does_not_take_a_plan_whose_id_only_starts_with_the_requested_id(tmp_path, capsys):
    planes_dir(tmp_path).mkdir(parents=True)
    (planes_dir(tmp_path) / "planes-locales-extra-20261120.json").write_text("plan", encoding="utf-8")

    plan_path(tmp_path, "feature/planes-locales")

    assert capsys.readouterr().out.strip() == str(planes_dir(tmp_path) / "planes-locales-20261129.json")


def test_ignores_a_markdown_plan_of_the_same_branch(tmp_path, capsys):
    planes_dir(tmp_path).mkdir(parents=True)
    (planes_dir(tmp_path) / "planes-locales-20261120.md").write_text("plan", encoding="utf-8")

    plan_path(tmp_path, "feature/planes-locales")

    assert capsys.readouterr().out.strip() == str(planes_dir(tmp_path) / "planes-locales-20261129.json")


@pytest.mark.parametrize(
    "branch",
    ["main", "master", "develop", "qa", "feature/main", "fix/develop", "feature/", "chore/x", ""],
)
def test_rejects_protected_or_invalid_branches(tmp_path, capsys, branch):
    exit_code = plan_path(tmp_path, branch)

    captured = capsys.readouterr()
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert captured.out == ""
    assert "rama" in captured.err
    assert not (tmp_path / ".harness").exists()


@pytest.mark.parametrize("date", ["2026-11-29", "20261340", "", "2026112", "202611299", "2026112a"])
def test_rejects_invalid_dates(tmp_path, capsys, date):
    exit_code = plan_path(tmp_path, "feature/x", date)

    captured = capsys.readouterr()
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert captured.out == ""
    assert "fecha" in captured.err
    assert not (tmp_path / ".harness").exists()


def test_adds_harness_to_git_exclude_once_and_never_touches_gitignore(tmp_path):
    git_init(tmp_path)

    plan_path(tmp_path, "feature/x")
    plan_path(tmp_path, "feature/x")

    assert exclude_lines(tmp_path).count(EXCLUDE_ENTRY) == 1
    assert not (tmp_path / ".gitignore").exists()


def test_planned_file_is_ignored_by_git(tmp_path, capsys):
    git_init(tmp_path)
    plan_path(tmp_path, "feature/x")
    printed = capsys.readouterr().out.strip()

    completed = subprocess.run(["git", "-C", str(tmp_path), "check-ignore", "-q", printed])

    assert completed.returncode == SUCCESS_EXIT_CODE


def test_works_without_board_json_and_leaves_it_missing(tmp_path):
    exit_code = plan_path(tmp_path, "feature/x")

    assert exit_code == SUCCESS_EXIT_CODE
    assert not board_path(tmp_path).exists()


def test_leaves_existing_board_json_untouched(tmp_path):
    board_path(tmp_path).parent.mkdir(parents=True)
    board_path(tmp_path).write_bytes(b'{"keep": "me"}\n')

    exit_code = plan_path(tmp_path, "feature/x")

    assert exit_code == SUCCESS_EXIT_CODE
    assert board_path(tmp_path).read_bytes() == b'{"keep": "me"}\n'


def test_fails_when_planes_is_a_file(tmp_path, capsys):
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness" / "planes").write_text("not a folder", encoding="utf-8")

    exit_code = plan_path(tmp_path, "feature/x")

    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert "No se pudo escribir" in capsys.readouterr().err


def test_works_outside_a_git_repository(tmp_path):
    exit_code = plan_path(tmp_path, "feature/x")

    assert exit_code == SUCCESS_EXIT_CODE
    assert not (tmp_path / ".git").exists()
    assert not (tmp_path / ".gitignore").exists()


def plan_path_with_id(root, branch, job_id, date=DATE):
    return run(root, "plan-path", "--branch", branch, "--id", job_id, "--date", date)


def test_id_option_replaces_the_id_derived_from_the_branch(tmp_path, capsys):
    exit_code = plan_path_with_id(tmp_path, "feature/x", "x-c1")

    assert exit_code == SUCCESS_EXIT_CODE
    assert capsys.readouterr().out.strip() == str(planes_dir(tmp_path) / "x-c1-20261129.json")


def test_id_option_returns_the_existing_plan_of_that_id_and_not_the_one_of_the_branch(tmp_path, capsys):
    planes_dir(tmp_path).mkdir(parents=True)
    (planes_dir(tmp_path) / "x-20261120.json").write_text("plan", encoding="utf-8")
    existing = planes_dir(tmp_path) / "x-c1-20261121.json"
    existing.write_text("plan", encoding="utf-8")

    plan_path_with_id(tmp_path, "feature/x", "x-c1")

    assert capsys.readouterr().out.strip() == str(existing)


@pytest.mark.parametrize("job_id", ["../x", "a/b", "", ".", "..", "x y"])
def test_id_option_rejects_an_invalid_id(tmp_path, capsys, job_id):
    exit_code = plan_path_with_id(tmp_path, "feature/x", job_id)

    captured = capsys.readouterr()
    assert exit_code == INVALID_USAGE_EXIT_CODE
    assert captured.out == ""
    assert board.INVALID_JOB_ID_MESSAGE in captured.err
    assert not (tmp_path / ".harness").exists()
