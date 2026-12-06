"""Tests for the ``next-k`` command of ``board.py``.

Every test builds a real git repository in ``tmp_path`` (git is local and
deterministic, so it is not mocked) and runs ``board.main`` against it.
"""

import json
import stat
import subprocess

import pytest

import board
from board_support import run

SUCCESS_EXIT_CODE = 0
INVALID_USAGE_EXIT_CODE = 2
JOB_ID = "demo"
USAGE_ERROR_MARKER = "Uso incorrecto"


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    commit(tmp_path, "chore: base", {"base.txt": "base"})
    return tmp_path


def commit(root, subject, files=None):
    """Create a commit with ``subject``; ``files`` maps names to contents."""
    for name, content in (files or {"f.txt": subject}).items():
        (root / name).write_text(content, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", subject)
    return git(root, "rev-parse", "HEAD")


def query(repo, capsys, *args):
    """Run a command and return ``(exit_code, parsed_stdout, stderr)``."""
    capsys.readouterr()
    code = run(repo, *args)
    captured = capsys.readouterr()
    out = json.loads(captured.out) if captured.out.strip() else None
    return code, out, captured.err


def test_next_k_is_one_when_stage_has_no_revision_commits(repo, capsys):
    commit(repo, "feat(demo-E2): 🟢 first")

    code, out, _ = query(repo, capsys, "next-k", "--id", JOB_ID, "--stage", "2")

    assert code == SUCCESS_EXIT_CODE
    assert out == {"id": JOB_ID, "stage": 2, "k": 1, "previous": []}


def test_next_k_adds_one_to_highest_revision_of_stage(repo, capsys):
    commit(repo, "fix(demo-E2): revisión 1: first")
    commit(repo, "test(demo-E2): revisión 2: second")

    code, out, _ = query(repo, capsys, "next-k", "--id", JOB_ID, "--stage", "2")

    assert code == SUCCESS_EXIT_CODE
    assert out["k"] == 3
    assert out["previous"] == [1, 2]


def test_next_k_ignores_stages_whose_number_starts_with_the_same_digits(repo, capsys):
    commit(repo, "fix(demo-E12): revisión 5: other stage")

    _, out, _ = query(repo, capsys, "next-k", "--id", JOB_ID, "--stage", "1")

    assert out["k"] == 1
    assert out["previous"] == []


def test_next_k_without_stage_counts_direct_scope(repo, capsys):
    commit(repo, "fix(demo): revisión 1: direct")
    commit(repo, "fix(demo-E1): revisión 7: not direct")

    _, out, _ = query(repo, capsys, "next-k", "--id", JOB_ID)

    assert out == {"id": JOB_ID, "stage": None, "k": 2, "previous": [1]}


def test_next_k_for_stage_one_also_counts_escalated_direct_commits(repo, capsys):
    commit(repo, "feat(demo): revisión 1: escalated")
    commit(repo, "fix(demo-E1): revisión 2: stage")

    _, out, _ = query(repo, capsys, "next-k", "--id", JOB_ID, "--stage", "1")

    assert out["k"] == 3


def test_next_k_does_not_count_direct_scope_for_other_stages(repo, capsys):
    commit(repo, "feat(demo): revisión 4: escalated")

    _, out, _ = query(repo, capsys, "next-k", "--id", JOB_ID, "--stage", "2")

    assert out["k"] == 1


def test_next_k_matches_regex_characters_in_id_literally(repo, capsys):
    commit(repo, "fix(a.b-E1): revisión 1: literal")
    commit(repo, "fix(axb-E1): revisión 9: lookalike")

    _, out, _ = query(repo, capsys, "next-k", "--id", "a.b", "--stage", "1")

    assert out["k"] == 2


def test_next_k_ignores_scope_mentioned_only_in_message_body(repo, capsys):
    commit(repo, "chore: unrelated\n\nsee fix(demo-E1): revisión 6: quoted")

    _, out, _ = query(repo, capsys, "next-k", "--id", JOB_ID, "--stage", "1")

    assert out["k"] == 1


def test_overlap_check_is_an_unknown_subcommand(repo, capsys):
    base = git(repo, "rev-parse", "HEAD")

    code, out, err = query(
        repo, capsys, "overlap-check", "--id", JOB_ID, "--base", base, "--last", base, "--stage", "1"
    )

    assert code == INVALID_USAGE_EXIT_CODE
    assert out is None
    assert err.strip()


def test_next_k_outside_a_git_repository_fails(tmp_path, capsys):
    code, out, err = query(tmp_path, capsys, "next-k", "--id", JOB_ID, "--stage", "1")

    assert code == INVALID_USAGE_EXIT_CODE
    assert out is None
    assert err.strip()
    assert USAGE_ERROR_MARKER not in err


@pytest.mark.parametrize("bad_id", ["has space", "a/b"])
def test_invalid_job_id_is_rejected(repo, capsys, bad_id):
    code, _, err = query(repo, capsys, "next-k", "--id", bad_id)

    assert code == INVALID_USAGE_EXIT_CODE
    assert err.strip()
    assert USAGE_ERROR_MARKER not in err


def test_next_k_does_not_create_harness_folder_or_traces(repo, capsys):
    commit(repo, "feat(demo-E1): 🟢 stage one")

    code, _, _ = query(repo, capsys, "next-k", "--id", JOB_ID, "--stage", "1")

    assert code == SUCCESS_EXIT_CODE
    assert not (repo / ".harness").exists()


def make_executable(path, body):
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_run_git_never_runs_the_fsmonitor_of_the_repo_config(repo):
    marker = repo / "fsmonitor-ran"
    script = repo / "fsmonitor.sh"
    make_executable(script, f"#!/bin/sh\ntouch '{marker}'\nprintf '\\0'\n")
    git(repo, "config", "core.fsmonitor", str(script))
    (repo / "base.txt").write_text("changed", encoding="utf-8")

    output = board.run_git(str(repo), ["status", "--porcelain"])

    assert "base.txt" in output
    assert not marker.exists()


def test_run_git_never_runs_the_hooks_of_the_repo(repo):
    marker = repo / "hook-ran"
    make_executable(repo / ".git" / "hooks" / "post-checkout", f"#!/bin/sh\ntouch '{marker}'\n")

    board.run_git(str(repo), ["switch", "-c", "other"])

    assert not marker.exists()
