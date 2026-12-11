"""Tests of the launcher with real processes: a clean interpreter and git bundles in temporary repos."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import launch

LAUNCH_SCRIPT = Path(__file__).resolve().parent.parent / "sandbox" / "launch.py"
BRANCH = "feature/x"
TIMEOUT_S = 60


def git(path: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def make_repo(path: Path, content: str) -> None:
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    (path / "file.txt").write_text(content, encoding="utf-8")
    git(path, "add", "file.txt")
    git(path, "commit", "-q", "-m", "first")


@pytest.fixture
def source_and_target(tmp_path: Path):
    source = tmp_path / "source"
    target = tmp_path / "target"
    make_repo(source, "one\n")
    git(source, "switch", "-q", "-c", BRANCH)
    (source / "file.txt").write_text("two\n", encoding="utf-8")
    git(source, "commit", "-q", "-am", "work")
    make_repo(target, "other\n")
    return source, target


def test_launch_starts_in_a_clean_interpreter():
    completed = subprocess.run(
        [sys.executable, "-I", str(LAUNCH_SCRIPT), "--help"],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )

    assert completed.returncode == 0
    assert "--request" in completed.stdout


def test_a_bundle_of_the_branch_comes_home_without_touching_the_current_branch(tmp_path, source_and_target):
    source, target = source_and_target
    bundle = tmp_path / "rama.bundle"
    git(source, "bundle", "create", str(bundle), f"refs/heads/{BRANCH}")
    head_before = git(target, "rev-parse", "HEAD")

    launch.import_bundle(str(target), bundle, BRANCH)

    assert git(target, "rev-parse", f"refs/heads/{BRANCH}") == git(source, "rev-parse", f"refs/heads/{BRANCH}")
    assert git(target, "branch", "--show-current") == "main"
    assert git(target, "rev-parse", "HEAD") == head_before
    assert git(target, "status", "--porcelain") == ""
    assert (target / "file.txt").read_text(encoding="utf-8") == "other\n"


def test_a_corrupt_bundle_fails_verification_and_creates_no_branch(tmp_path, source_and_target):
    source, target = source_and_target
    bundle = tmp_path / "rama.bundle"
    git(source, "bundle", "create", str(bundle), f"refs/heads/{BRANCH}")
    data = bundle.read_bytes()
    bundle.write_bytes(data[: len(data) // 2])

    with pytest.raises(launch.LaunchError):
        launch.import_bundle(str(target), bundle, BRANCH)

    assert git(target, "branch", "--list", BRANCH) == ""


def test_a_bundle_that_is_a_symbolic_link_is_refused(tmp_path, source_and_target):
    source, target = source_and_target
    real = tmp_path / "real.bundle"
    git(source, "bundle", "create", str(real), f"refs/heads/{BRANCH}")
    link = tmp_path / "rama.bundle"
    link.symlink_to(real)

    with pytest.raises(launch.LaunchError):
        launch.import_bundle(str(target), link, BRANCH)

    assert git(target, "branch", "--list", BRANCH) == ""


def test_the_rescue_subcommand_starts_in_a_clean_interpreter_and_lists_its_run_id():
    completed = subprocess.run(
        [sys.executable, "-I", str(LAUNCH_SCRIPT), "rescatar", "--help"],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )

    assert completed.returncode == 0
    assert "run_id" in completed.stdout


CHILD_SCRIPT = (
    "import json, os, sys; "
    "data = {'sid': os.getsid(0), 'pid': os.getpid(), 'stdin': sys.stdin.read(), "
    "'arg': sys.argv[2], 'probe': os.environ.get('SPAWN_PROBE')}; "
    "open(sys.argv[1], 'w').write(json.dumps(data)); print('hello-from-child')"
)
SPAWN_WAIT_S = 30
POLL_S = 0.05
SPACED_ARGUMENT = "a b; echo no-shell"
PROBE_VALUE = "inherited-value"
MINIMAL_ENVIRONMENT_KEYS = ("PATH",)


def wait_until(condition) -> bool:
    """Poll ``condition`` until it holds or the cap is reached (no fixed sleeps)."""
    deadline = time.monotonic() + SPAWN_WAIT_S
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(POLL_S)
    return False


def test_a_detached_process_runs_in_a_new_session_without_a_shell_or_stdin_and_writes_to_the_log(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SPAWN_PROBE", PROBE_VALUE)
    marker = tmp_path / "marker.txt"
    log_path = tmp_path / "child.log"

    with log_path.open("xb") as log:
        pid = launch.spawn_detached([sys.executable, "-c", CHILD_SCRIPT, str(marker), SPACED_ARGUMENT], log)
    arrived = wait_until(lambda: "hello-from-child" in log_path.read_text(encoding="utf-8"))
    os.waitpid(pid, 0)

    assert arrived
    seen = json.loads(marker.read_text(encoding="utf-8"))
    assert seen["sid"] != os.getsid(0)
    assert seen["pid"] == pid
    assert seen["stdin"] == ""
    assert seen["arg"] == SPACED_ARGUMENT
    assert seen["probe"] == PROBE_VALUE


def test_check_in_a_clean_interpreter_without_the_token_exits_2_without_docker(tmp_path):
    environment = {key: os.environ[key] for key in MINIMAL_ENVIRONMENT_KEYS if key in os.environ}
    request = tmp_path / "pedido.json"
    request.write_text("{}", encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, "-I", str(LAUNCH_SCRIPT), "--check", "--request", str(request), "--repo", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        env=environment,
        check=False,
    )

    assert completed.returncode == 2
    assert "CLAUDE_CODE_OAUTH_TOKEN" in completed.stderr


def test_status_in_a_clean_interpreter_exits_2_for_a_run_that_does_not_exist(tmp_path):
    completed = subprocess.run(
        [sys.executable, "-I", str(LAUNCH_SCRIPT), "estado", "algo-20261211-101500", "--repo", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )

    assert completed.returncode == 2
    assert "algo-20261211-101500" in completed.stderr


def test_the_subcommand_help_starts_in_a_clean_interpreter():
    completed = subprocess.run(
        [sys.executable, "-I", str(LAUNCH_SCRIPT), "estado", "--help"],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )

    assert completed.returncode == 0
    assert "run_id" in completed.stdout
