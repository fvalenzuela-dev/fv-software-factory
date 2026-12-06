"""Unit tests for the process runner (real local ``python`` child processes)."""

import os
import signal
import sys
import time
from pathlib import Path
from typing import Callable, List

import pytest

import process_runner

PYTHON = sys.executable
SHORT_TIMEOUT_S = 0.5
SHORT_GRACE_S = 0.2
LONG_TIMEOUT_S = 30
WAIT_LIMIT_S = 10
POLL_S = 0.05
ENV_NAME = "COORDINATOR_TEST_MARKER"
ENV_VALUE = "inherited-value"


def run_python(code: str, **kwargs):
    """Run ``code`` with the current interpreter through ``run_process``."""
    options = {"cwd": ".", "timeout_s": LONG_TIMEOUT_S}
    options.update(kwargs)
    return process_runner.run_process([PYTHON, "-c", code], **options)


def wait_until(condition: Callable[[], bool]) -> bool:
    """Poll ``condition`` until it holds or the wait limit passes."""
    deadline = time.monotonic() + WAIT_LIMIT_S
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(POLL_S)
    return condition()


def process_is_gone(pid: int) -> bool:
    """Return whether ``pid`` no longer runs (a zombie counts as gone)."""
    stat_path = Path(f"/proc/{pid}/stat")
    if stat_path.exists():
        try:
            return stat_path.read_text().rsplit(")", 1)[1].split()[0] == "Z"
        except OSError:
            return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_run_process_captures_output_and_exit_code(tmp_path):
    code = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"

    outcome = run_python(code, cwd=str(tmp_path))

    assert outcome.returncode == 3
    assert outcome.stdout.strip() == "out"
    assert outcome.stderr.strip() == "err"
    assert outcome.timed_out is False
    assert outcome.pid > 0


def test_run_process_sends_stdin_and_keeps_it_out_of_the_arguments():
    prompt = "--secret prompt\nsecond line"
    code = "import sys; sys.stdout.write(sys.stdin.read())"

    outcome = run_python(code, stdin=prompt)

    assert outcome.stdout == prompt


def test_run_process_runs_in_the_given_directory(tmp_path):
    outcome = run_python("import os; print(os.getcwd())", cwd=str(tmp_path))

    assert os.path.realpath(outcome.stdout.strip()) == os.path.realpath(str(tmp_path))


def test_run_process_calls_on_start_once_before_the_process_ends(tmp_path):
    started = tmp_path / "started"
    seen: List[int] = []

    def on_start(pid: int) -> None:
        seen.append(pid)
        started.write_text("go")

    code = (
        "import os, time\n"
        f"p = {str(started)!r}\n"
        "end = time.time() + 20\n"
        "while not os.path.exists(p) and time.time() < end:\n"
        "    time.sleep(0.02)\n"
        "print('ok' if os.path.exists(p) else 'late')\n"
    )

    outcome = run_python(code, on_start=on_start)

    assert seen == [outcome.pid]
    assert outcome.stdout.strip() == "ok"


def test_run_process_explicit_env_is_the_only_environment():
    code = "import os; print(sorted(os.environ))"

    outcome = run_python(code, env={ENV_NAME: ENV_VALUE})

    assert ENV_NAME in outcome.stdout
    assert "PATH" not in outcome.stdout


def test_run_process_without_env_inherits_the_environment(monkeypatch):
    monkeypatch.setenv(ENV_NAME, ENV_VALUE)

    outcome = run_python(f"import os; print(os.environ.get({ENV_NAME!r}))")

    assert outcome.stdout.strip() == ENV_VALUE


def test_run_process_timeout_kills_the_whole_process_group():
    code = (
        "import subprocess, sys, time\n"
        "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(g.pid, flush=True)\n"
        "time.sleep(60)\n"
    )

    outcome = run_python(code, timeout_s=SHORT_TIMEOUT_S, kill_grace_s=SHORT_GRACE_S)

    grandchild_pid = int(outcome.stdout.split()[0])
    assert outcome.timed_out is True
    assert outcome.returncode != 0
    assert wait_until(lambda: process_is_gone(grandchild_pid))


def test_run_process_returns_even_if_an_escaped_descendant_keeps_the_pipes():
    escaped_sleep_s = 8
    code = (
        "import subprocess, sys, time\n"
        "g = subprocess.Popen(\n"
        f"    [sys.executable, '-c', 'import time; time.sleep({escaped_sleep_s})'],\n"
        "    start_new_session=True,\n"
        ")\n"
        "print(g.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    max_return_s = SHORT_TIMEOUT_S + SHORT_GRACE_S + 3
    started = time.monotonic()

    outcome = run_python(code, timeout_s=SHORT_TIMEOUT_S, kill_grace_s=SHORT_GRACE_S)

    elapsed = time.monotonic() - started
    escaped_pid = int(outcome.stdout.split()[0])
    try:
        assert outcome.timed_out is True
        assert elapsed < max_return_s
    finally:
        try:
            os.kill(escaped_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_run_process_stops_the_child_if_on_start_raises(error):
    seen: List[int] = []

    def on_start(pid: int) -> None:
        seen.append(pid)
        raise error

    try:
        with pytest.raises(error):
            run_python("import time; time.sleep(20)", on_start=on_start)
        assert wait_until(lambda: process_is_gone(seen[0]))
    finally:
        try:
            os.killpg(seen[0], signal.SIGKILL)
        except ProcessLookupError:
            pass


def test_run_process_escalates_to_sigkill_when_sigterm_is_ignored():
    code = (
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "time.sleep(60)\n"
    )

    outcome = run_python(code, timeout_s=1.5, kill_grace_s=SHORT_GRACE_S)

    assert outcome.timed_out is True
    assert outcome.returncode == -signal.SIGKILL


def test_run_process_does_not_raise_when_the_process_is_already_gone(monkeypatch):
    def vanished(pgid: int, sig: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(process_runner.os, "killpg", vanished)

    outcome = run_python("import time; time.sleep(1)", timeout_s=0.2, kill_grace_s=0.1)

    assert outcome.timed_out is True


def test_run_process_missing_binary_returns_not_found_code():
    outcome = process_runner.run_process(
        ["/nonexistent/binary-for-tests"], cwd=".", timeout_s=LONG_TIMEOUT_S
    )

    assert outcome.returncode == process_runner.COMMAND_NOT_FOUND_CODE == 127
    assert outcome.timed_out is False
    assert "binary-for-tests" in outcome.stderr


def test_run_process_rejects_missing_directory(tmp_path):
    with pytest.raises(ValueError, match="directory"):
        process_runner.run_process(
            [PYTHON, "-c", "pass"], cwd=str(tmp_path / "missing"), timeout_s=1
        )


@pytest.mark.parametrize("timeout_s", [0, -1])
def test_run_process_rejects_non_positive_timeout(timeout_s):
    with pytest.raises(ValueError, match="timeout"):
        process_runner.run_process([PYTHON, "-c", "pass"], cwd=".", timeout_s=timeout_s)


def test_run_process_rejects_empty_arguments():
    with pytest.raises(ValueError, match="arguments"):
        process_runner.run_process([], cwd=".", timeout_s=1)


def test_signal_group_sends_the_signal_to_the_given_group_through_the_given_function():
    calls = []

    process_runner.signal_group(4321, signal.SIGTERM, killpg=lambda pgid, sig: calls.append((pgid, sig)))

    assert calls == [(4321, signal.SIGTERM)]


def test_signal_group_ignores_a_group_that_is_already_gone():
    def gone(pgid, sig):
        raise ProcessLookupError(pgid)

    process_runner.signal_group(4321, signal.SIGKILL, killpg=gone)


def test_signal_group_lets_other_system_errors_through():
    def denied(pgid, sig):
        raise PermissionError(pgid)

    with pytest.raises(PermissionError):
        process_runner.signal_group(4321, signal.SIGKILL, killpg=denied)
