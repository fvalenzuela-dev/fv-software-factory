"""``BoardClient`` against the real ``board.py`` as a process, in a temporary git repository."""

import json
import os
import subprocess

import pytest

import board_client

DATE = "20261206"
JOB = "demo"
USAGE_ERROR_CODE = 2


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True, capture_output=True, text=True,
    )
    return result.stdout.strip()


@pytest.fixture()
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("a\n", encoding="utf-8")
    git(tmp_path, "add", "a.txt")
    git(tmp_path, "commit", "-q", "-m", "first")
    return tmp_path


@pytest.fixture()
def client(repo):
    return board_client.BoardClient(str(repo))


def board_json(root):
    return json.loads((root / ".harness" / "board.json").read_text(encoding="utf-8"))


def test_plan_path_returns_an_absolute_path_inside_the_planes_folder(repo, client):
    path = client.plan_path("feature/x", DATE)

    assert os.path.isabs(path)
    assert os.path.realpath(os.path.dirname(path)) == os.path.realpath(str(repo / ".harness" / "planes"))


def test_job_start_and_stage_set_write_the_board(repo, client):
    client.job_start(JOB, "Demo", "completo", "feature/demo", stages=["1|First"])
    client.stage_set(JOB, 1, "implementing")

    job = board_json(repo)["jobs"][0]
    assert job["id"] == JOB
    assert job["stages"][0]["status"] == "implementing"


def test_job_start_keeps_a_title_that_looks_like_an_option_literally(repo, client):
    client.job_start(JOB, "--root /etc", "directo", "feature/demo")

    assert board_json(repo)["jobs"][0]["title"] == "--root /etc"


def test_combine_without_a_round_is_a_board_error_with_the_spanish_message(repo, client):
    client.job_start(JOB, "Demo", "directo", "feature/demo")

    with pytest.raises(board_client.BoardCallError) as caught:
        client.combine(JOB)

    assert caught.value.returncode == USAGE_ERROR_CODE
    assert caught.value.detail.strip() != ""


def test_diff_check_returns_files_lines_and_exceeded(repo, client):
    base = git(repo, "rev-parse", "HEAD")
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    git(repo, "add", "b.txt")
    git(repo, "commit", "-q", "-m", "second")

    result = client.diff_check(base, "stage")

    assert result["files"] == 1
    assert result["lines"] == 1
    assert result["exceeded"] == []


def test_next_k_of_a_job_without_correction_commits_is_one(repo, client):
    client.job_start(JOB, "Demo", "directo", "feature/demo")

    assert client.next_k(JOB)["k"] == 1
