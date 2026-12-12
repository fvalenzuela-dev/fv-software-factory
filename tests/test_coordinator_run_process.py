"""``coordinator/run.py`` as a real process (``python3 -I``): the path bootstrap and the failures before the branch.

No agent runs: every case ends before the first launch. Git is real and local, in a temporary repository.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "coordinator" / "run.py"
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
PYTHON = sys.executable
TIMEOUT_S = 60
USAGE_CODE = 2
BRANCH = "feature/campo-telefono"
OPTIONS = ("--repo", "--request", "--plugin-dir", "--budget-usd", "--agent-timeout", "--total-timeout", "--no-publish", "--launcher-steps")


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True, capture_output=True, text=True,
    ).stdout


def make_repo(root):
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    git(root, "add", "a.txt")
    git(root, "commit", "-q", "-m", "first")


def run_script(*args):
    return subprocess.run(
        [PYTHON, "-I", str(SCRIPT), *args], capture_output=True, text=True, timeout=TIMEOUT_S, cwd=str(ROOT),
    )


def branches(root):
    return git(root, "branch", "--list").split()


def test_help_lists_the_options_and_exits_with_zero():
    result = run_script("--help")

    assert result.returncode == 0
    for option in OPTIONS:
        assert option in result.stdout


def test_an_invalid_request_exits_with_two_and_creates_no_harness_folder_or_branch(tmp_path):
    repo = tmp_path / "repo"
    make_repo(repo)
    bad = tmp_path / "pedido.json"
    bad.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    before = branches(repo)

    result = run_script("--repo", str(repo), "--request", str(bad))

    assert result.returncode == USAGE_CODE
    assert "slug" in result.stderr
    assert not (repo / ".harness").exists()
    assert branches(repo) == before


def test_a_dirty_tree_exits_with_two_and_creates_no_branch(tmp_path):
    repo = tmp_path / "repo"
    make_repo(repo)
    (repo / "a.txt").write_text("cambiado\n", encoding="utf-8")
    before = branches(repo)

    result = run_script("--repo", str(repo), "--request", str(REQUEST_FIXTURE), "--no-publish")

    assert result.returncode == USAGE_CODE
    assert "No se pudo empezar la corrida" in result.stderr
    assert branches(repo) == before
    assert BRANCH not in branches(repo)
    assert not (repo / ".harness").exists()


def test_a_missing_repo_exits_with_two(tmp_path):
    result = run_script("--repo", str(tmp_path / "no-existe"), "--request", str(REQUEST_FIXTURE))

    assert result.returncode == USAGE_CODE
    assert "no existe" in result.stderr
