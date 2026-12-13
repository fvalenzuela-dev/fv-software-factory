"""Tests for ``coordinator/base_suite.py``: the suite of the base measured in a thread and its cancellation.

The unit tests use a ``measure_suite`` that blocks on an event and a fake runner; the integration test
runs a real ``sleep`` in a real temporary worktree and checks that ``cancel`` leaves nothing alive.
"""

import os
import signal
import subprocess
import threading
import time

import pytest

import base_suite
import evidence
import git_client
import process_runner
import run_control
import run_trace
import spending
from review_support import FakeTrace, green_suite

ROOT = "/repo"
BASE_SHA = "e7fed296efb88aeeaa3f3c6194033c7edf5da91b"
TIMEOUT_S = 120.0
STAGE = 1
JOIN_S = 5.0
FAKE_PID = 4242
SHORT_GRACE_S = 0.5
FAR_LIMIT_S = 60.0
NO_LIMIT_S = 0.0


class BlockingMeasure:
    """``measure_suite`` double that waits for ``release`` and then returns ``report`` or raises ``error``."""

    def __init__(self, report=None, error=None):
        self.release = threading.Event()
        self.entered = threading.Event()
        self.report = report if report is not None else green_suite()
        self.error = error
        self.calls = []
        self.runner = None

    def __call__(self, root, sha, base, timeout_s, runner=None):
        self.calls.append((root, sha, base, timeout_s))
        self.runner = runner
        self.entered.set()
        self.release.wait(JOIN_S)
        if self.error is not None:
            raise self.error
        return self.report


class RecordingRunner:
    """Process runner double: calls ``on_start`` with a pid and blocks until ``release``."""

    def __init__(self):
        self.release = threading.Event()
        self.started = threading.Event()
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((list(args), kwargs))
        kwargs["on_start"](FAKE_PID)
        self.started.set()
        self.release.wait(JOIN_S)
        return process_runner.ProcessOutcome(-signal.SIGTERM, "", "", FAKE_PID, False)


def make_suite(measure, trace=None, runner=None, grace_s=SHORT_GRACE_S):
    trace = trace if trace is not None else FakeTrace()
    kwargs = {} if runner is None else {"runner": runner}
    return base_suite.BackgroundSuite(
        ROOT, BASE_SHA, TIMEOUT_S, measure, trace, STAGE, cancel_grace_s=grace_s, **kwargs
    )


def never_stop():
    return False


def test_step_name_is_suite_base():
    assert base_suite.STEP_SUITE_BASE == "suite_base"


def test_start_returns_at_once_and_wait_gives_the_report_with_the_expected_arguments():
    measure = BlockingMeasure()
    suite = make_suite(measure)

    suite.start()
    assert measure.entered.wait(JOIN_S)
    measure.release.set()
    report = suite.wait(FAR_LIMIT_S, never_stop)

    assert report is measure.report
    assert measure.calls == [(ROOT, BASE_SHA, None, TIMEOUT_S)]
    suite.cancel()


def test_the_step_is_recorded_once_as_ok_with_the_clocks_of_the_thread(monkeypatch):
    wall = iter(["2026-01-01T00:00:00.000Z", "2026-01-01T00:01:07.000Z"])
    mono = iter([100.0, 167.0])
    events = []
    monkeypatch.setattr(
        run_trace.RunTrace, "_record", lambda self, kind, detail, stage, iteration, **kw: events.append((kind, detail))
    )
    trace = run_trace.RunTrace(ROOT, "job", now=lambda: next(wall), monotonic=lambda: next(mono))
    measure = BlockingMeasure()
    suite = base_suite.BackgroundSuite(ROOT, BASE_SHA, TIMEOUT_S, measure, trace, STAGE)

    suite.start()
    assert measure.entered.wait(JOIN_S)
    measure.release.set()
    suite.wait(FAR_LIMIT_S, never_stop)
    suite.cancel()

    assert len(events) == 1
    kind, detail = events[0]
    assert kind == run_trace.KIND_STEP
    assert detail["step"] == "suite_base"
    assert detail["result"] == "ok"
    assert detail["started_at"] == "2026-01-01T00:00:00.000Z"
    assert detail["duration_s"] == 67.0


def test_wait_returns_stop_time_without_waiting_for_the_measure():
    measure = BlockingMeasure()
    suite = make_suite(measure)
    suite.start()

    result = suite.wait(NO_LIMIT_S, never_stop)

    assert result == spending.STOP_TIME
    measure.release.set()
    suite.cancel()


def test_wait_returns_stop_external_in_less_than_a_slice():
    measure = BlockingMeasure()
    suite = make_suite(measure)
    suite.start()
    started = time.monotonic()

    result = suite.wait(FAR_LIMIT_S, lambda: True)

    assert result == run_control.STOP_EXTERNAL
    assert time.monotonic() - started < base_suite.WAIT_SLICE_S * 5
    measure.release.set()
    suite.cancel()


def test_wait_raises_the_error_of_the_thread():
    error = git_client.GitError("boom")
    measure = BlockingMeasure(error=error)
    suite = make_suite(measure)
    suite.start()
    measure.release.set()

    with pytest.raises(git_client.GitError) as raised:
        suite.wait(FAR_LIMIT_S, never_stop)

    assert raised.value is error
    suite.cancel()


def test_cancel_sends_term_and_then_kill_to_the_registered_group(monkeypatch):
    signals = []
    runner = RecordingRunner()

    def record(pgid, sig):
        signals.append((pgid, sig))
        if sig == signal.SIGKILL:
            runner.release.set()

    monkeypatch.setattr(process_runner, "signal_group", record)

    def measure(root, sha, base, timeout_s, runner):
        return_value = runner(["pytest"], cwd=root, timeout_s=timeout_s)
        return evidence.SuiteReport(evidence.STATUS_NOT_MEASURED, str(return_value.returncode), None, None)

    suite = make_suite(measure, runner=runner)
    suite.start()
    assert runner.started.wait(JOIN_S)

    suite.cancel()

    assert signals == [(FAKE_PID, signal.SIGTERM), (FAKE_PID, signal.SIGKILL)]


def test_the_runner_of_a_cancelled_suite_does_not_call_the_real_runner_and_times_out():
    real = RecordingRunner()
    holder = {}
    entered = threading.Event()
    proceed = threading.Event()

    def measure(root, sha, base, timeout_s, runner):
        entered.set()
        proceed.wait(JOIN_S)
        holder["outcome"] = runner(["pytest"], cwd=root, timeout_s=timeout_s)
        return green_suite()

    suite = make_suite(measure, runner=real)
    suite.start()
    assert entered.wait(JOIN_S)
    threading.Timer(0.1, proceed.set).start()

    suite.cancel()

    assert real.calls == []
    assert holder["outcome"].timed_out is True


def test_cancel_twice_or_after_the_measure_finished_sends_no_signals(monkeypatch):
    signals = []
    monkeypatch.setattr(process_runner, "signal_group", lambda pgid, sig: signals.append((pgid, sig)))
    measure = BlockingMeasure()
    suite = make_suite(measure)
    suite.start()
    measure.release.set()
    suite.wait(FAR_LIMIT_S, never_stop)

    suite.cancel()
    suite.cancel()

    assert signals == []


def test_a_cancelled_measure_leaves_the_step_as_failed():
    trace = FakeTrace()
    entered = threading.Event()
    proceed = threading.Event()

    def measure(root, sha, base, timeout_s, runner):
        entered.set()
        proceed.wait(JOIN_S)
        outcome = runner(["pytest"], cwd=root, timeout_s=timeout_s)
        if outcome.timed_out:
            raise RuntimeError("cancelled")
        return green_suite()

    suite = make_suite(measure, trace=trace, runner=RecordingRunner())
    suite.start()
    assert entered.wait(JOIN_S)
    threading.Timer(0.1, proceed.set).start()

    suite.cancel()

    assert [(step["name"], step["result"]) for step in trace.steps] == [("suite_base", "failed")]


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    return True


def test_cancel_kills_the_real_process_group_and_removes_the_worktree(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "trunk")
    (root / "a.txt").write_text("a", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    sha = git(root, "rev-parse", "HEAD")
    seen = {}
    started = threading.Event()

    def measure(root_, sha_, base, timeout_s, runner):
        with git_client.temporary_worktree(root_, sha_) as worktree:
            seen["worktree"] = worktree
            seen["temp_dir"] = os.path.dirname(worktree)
            started.set()
            runner(["sleep", "60"], cwd=worktree, timeout_s=timeout_s)
        return green_suite()

    pids = []
    pid_seen = threading.Event()
    original = process_runner.run_process

    def spying(args, **kwargs):
        previous = kwargs["on_start"]

        def register(pid):
            previous(pid)
            pids.append(pid)
            pid_seen.set()

        kwargs["on_start"] = register
        return original(args, **kwargs)

    suite = base_suite.BackgroundSuite(
        str(root), sha, 120.0, measure, FakeTrace(), STAGE, runner=spying, cancel_grace_s=2.0
    )
    suite.start()
    assert started.wait(JOIN_S)
    assert pid_seen.wait(JOIN_S)

    suite.cancel()

    assert pids
    assert not group_alive(pids[0])
    assert not os.path.exists(seen["temp_dir"])
