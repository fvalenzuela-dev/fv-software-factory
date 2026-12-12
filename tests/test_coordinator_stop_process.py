"""``coordinator/stop.py`` as a real process (``python3 -I``) against real local ``python`` children.

Every process that receives a signal here was launched by the test itself; each test cleans up in
a ``finally``. The "coordinator" is the pytest process, which ``stop.py`` must never signal.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time

import board_client
import process_runner
import run_control
import stop

STOP_SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "coordinator", "stop.py")
PYTHON = sys.executable
JOB = "demo-job"
OK_CODE = 0
NO_RUN_CODE = 3
WAIT_LIMIT_S = 20
POLL_S = 0.05
STOP_TIMEOUT_S = 60
OLD_START = "old-start"
PROC_DIR = "/proc"
ZOMBIE_STATE = "Z"
TOKEN = "0123456789abcdef0123456789abcdef"
SPAWN_CODE = (
    "import subprocess, sys, time;"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']);"
    "open(sys.argv[1], 'w').write(str(child.pid));"
    "time.sleep(120)"
)


def git(root, *args):
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True, capture_output=True, text=True,
    )


def make_repo(root):
    git(root, "init", "-q")
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    git(root, "add", "a.txt")
    git(root, "commit", "-q", "-m", "first")


def wait_until(condition):
    deadline = time.monotonic() + WAIT_LIMIT_S
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(POLL_S)
    return condition()


def process_state(pid):
    """Return the state letter of ``pid`` (``/proc`` on Linux, ``ps`` elsewhere), or ``""`` if gone."""
    if os.path.isdir(PROC_DIR):
        try:
            with open(os.path.join(PROC_DIR, str(pid), "stat"), encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            return ""
        fields = text[text.rfind(")") + 1:].split()
        return fields[0] if fields else ""
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return state.stdout.strip()


def process_is_gone(pid):
    """Return whether ``pid`` no longer runs (a zombie counts as gone)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    state = process_state(pid)
    return state.startswith(ZOMBIE_STATE) or state == ""


def run_stop(root, *extra):
    return subprocess.run(
        [PYTHON, "-I", STOP_SCRIPT, "--repo", str(root), "--id", JOB, *extra],
        capture_output=True, text=True, timeout=STOP_TIMEOUT_S,
    )


def pids_file(root):
    return os.path.join(str(root), ".harness", "trabajos", JOB, "pids.json")


def write_pids(root, coordinator, agent):
    data = {
        "schema_version": 1, "job_id": JOB, "run_token": TOKEN,
        "coordinator": coordinator, "agent": agent,
    }
    os.makedirs(os.path.dirname(pids_file(root)), exist_ok=True)
    with open(pids_file(root), "w", encoding="utf-8") as handle:
        json.dump(data, handle)


def own_identity():
    return {"pid": os.getpid(), "start": run_control.read_start_token(os.getpid())}


def reaped_pid():
    child = subprocess.Popen([PYTHON, "-c", "pass"])
    child.wait()
    return child.pid


def test_stop_kills_the_agent_and_its_grandchild_and_leaves_the_coordinator_alone(tmp_path):
    make_repo(tmp_path)
    control = run_control.RunControl(str(tmp_path), JOB)
    control.begin()
    grandchild_file = tmp_path / "grandchild.pid"
    outcomes = []
    runner = threading.Thread(
        target=lambda: outcomes.append(process_runner.run_process(
            [PYTHON, "-c", SPAWN_CODE, str(grandchild_file)], cwd=str(tmp_path),
            timeout_s=STOP_TIMEOUT_S * 2, on_start=control.on_start("implementer"),
        ))
    )
    grandchild = None
    runner.start()
    try:
        assert wait_until(lambda: grandchild_file.exists() and grandchild_file.read_text() != "")
        grandchild = int(grandchild_file.read_text())

        result = run_stop(tmp_path)

        assert result.returncode == OK_CODE, result.stderr
        runner.join(timeout=WAIT_LIMIT_S)
        assert not runner.is_alive()
        assert outcomes[0].returncode < 0
        assert outcomes[0].timed_out is False
        assert wait_until(lambda: process_is_gone(grandchild))
        assert control.stop_requested() is True
        assert process_is_gone(os.getpid()) is False
    finally:
        if runner.is_alive() and control_agent_pid(tmp_path):
            os.killpg(control_agent_pid(tmp_path), signal.SIGKILL)
            runner.join(timeout=WAIT_LIMIT_S)
        if grandchild is not None and not process_is_gone(grandchild):
            os.kill(grandchild, signal.SIGKILL)
        control.end()


def control_agent_pid(root):
    try:
        with open(pids_file(root), "r", encoding="utf-8") as handle:
            agent = json.load(handle)["agent"]
    except (OSError, ValueError):
        return None
    return None if agent is None else agent["pid"]


def test_stop_leaves_a_foreign_process_without_its_own_session_alive(tmp_path):
    make_repo(tmp_path)
    foreign = subprocess.Popen([PYTHON, "-c", "import time; time.sleep(120)"])
    try:
        agent = {
            "name": "implementer", "pid": foreign.pid,
            "start": run_control.read_start_token(foreign.pid), "started_at": "2026-12-06T00:00:00Z",
        }
        write_pids(tmp_path, own_identity(), agent)

        result = run_stop(tmp_path)

        assert result.returncode == OK_CODE, result.stderr
        assert stop.NO_SIGNAL_MESSAGE in result.stdout
        assert foreign.poll() is None
    finally:
        foreign.kill()
        foreign.wait()


def test_stop_sends_no_signal_for_a_reaped_pid_with_an_old_start(tmp_path):
    make_repo(tmp_path)
    agent = {"name": "implementer", "pid": reaped_pid(), "start": OLD_START, "started_at": "x"}
    write_pids(tmp_path, own_identity(), agent)

    result = run_stop(tmp_path)

    assert result.returncode == OK_CODE, result.stderr
    assert stop.NO_SIGNAL_MESSAGE in result.stdout


def test_stop_closes_the_job_of_a_dead_coordinator(tmp_path):
    make_repo(tmp_path)
    board_client.BoardClient(str(tmp_path)).job_start(JOB, "Demo", "directo", "feature/demo")
    write_pids(tmp_path, {"pid": reaped_pid(), "start": OLD_START}, None)

    result = run_stop(tmp_path)

    assert result.returncode == OK_CODE, result.stderr
    with open(tmp_path / ".harness" / "board.json", "r", encoding="utf-8") as handle:
        assert json.load(handle)["jobs"][0]["result"] == "stopped"


def test_stop_without_a_run_exits_with_3_and_creates_nothing(tmp_path):
    result = run_stop(tmp_path)

    assert result.returncode == NO_RUN_CODE
    assert os.listdir(str(tmp_path)) == []


def test_stop_help_works_with_isolated_python(tmp_path):
    result = subprocess.run(
        [PYTHON, "-I", STOP_SCRIPT, "--help"], capture_output=True, text=True, timeout=STOP_TIMEOUT_S,
    )

    assert result.returncode == OK_CODE
    assert "--repo" in result.stdout
