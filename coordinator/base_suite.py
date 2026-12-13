"""Measure the suite at the base commit in a thread while the ``explorer`` and the ``planner`` run.

``BackgroundSuite`` runs ``evidence.measure_suite`` for the base in a daemon thread, inside the trace
step ``suite_base``, so the time of the measure and the time of the agents overlap. The review cycle
waits for the report before it launches the first ``implementer`` (``wait``). Whatever ends the run
earlier calls ``cancel``: the process group of the measure is stopped (``SIGTERM``, then ``SIGKILL``)
and no new process is launched, so no ``pytest`` and no temporary worktree outlive the run.

Process groups and signals are POSIX features, like ``process_runner``.
"""

import signal
import threading
import time
from typing import Any, Callable, Optional, Union

import evidence
import process_runner
import run_control
import spending

STEP_SUITE_BASE = "suite_base"
WAIT_SLICE_S = 0.2
DEFAULT_CANCEL_GRACE_S = 5.0
JOIN_MARGIN_S = 2.0
CANCELLED_RETURN_CODE = -signal.SIGTERM
CANCELLED_DETAIL = "cancelled before the measure ended"

WaitResult = Union[evidence.SuiteReport, str]


class BackgroundSuite:
    """The suite at ``base_sha`` measured in a thread, with a cancellation that leaves nothing alive.

    Args:
        root: Repository root.
        base_sha: Commit to measure.
        timeout_s: Seconds each command of the measure may take.
        measure_suite: ``evidence.measure_suite`` or a double.
        trace: Writer of the run events (``step`` is used).
        stage: Stage number of the step.
        runner: Starts the processes; ``process_runner.run_process`` unless a test injects another.
        cancel_grace_s: Seconds between ``SIGTERM`` and ``SIGKILL`` in ``cancel``.
    """

    def __init__(
        self,
        root: str,
        base_sha: str,
        timeout_s: float,
        measure_suite: Callable[..., evidence.SuiteReport],
        trace: Any,
        stage: Optional[int],
        runner: process_runner.ProcessRunner = process_runner.run_process,
        cancel_grace_s: float = DEFAULT_CANCEL_GRACE_S,
    ) -> None:
        self._root = root
        self._base_sha = base_sha
        self._timeout_s = timeout_s
        self._measure_suite = measure_suite
        self._trace = trace
        self._stage = stage
        self._runner = runner
        self._cancel_grace_s = cancel_grace_s
        self._lock = threading.Lock()
        self._cancelled = threading.Event()
        self._done = threading.Event()
        self._pgid: Optional[int] = None
        self._thread: Optional[threading.Thread] = None
        self._report: Optional[evidence.SuiteReport] = None
        self._error: Optional[Exception] = None

    def start(self) -> None:
        """Start the measure in a daemon thread and return at once."""
        self._thread = threading.Thread(target=self._work, name=STEP_SUITE_BASE, daemon=True)
        self._thread.start()

    def wait(self, limit_s: float, should_stop: Callable[[], bool]) -> WaitResult:
        """Wait for the measure in short slices.

        Args:
            limit_s: Seconds the caller may still wait.
            should_stop: Returns true when someone asked from outside to stop the run.

        Returns:
            The report, or a stop reason (``spending.STOP_TIME`` or ``run_control.STOP_EXTERNAL``) if
            the limit ran out or the stop was asked before the measure ended.

        Raises:
            Exception: The one the measure raised in the thread (for example ``git_client.GitError``).
        """
        deadline = time.monotonic() + limit_s
        while not self._done.is_set():
            remaining_s = deadline - time.monotonic()
            if remaining_s <= 0:
                return spending.STOP_TIME
            if should_stop():
                return run_control.STOP_EXTERNAL
            self._done.wait(min(WAIT_SLICE_S, remaining_s))
        if self._error is not None:
            raise self._error
        assert self._report is not None
        return self._report

    def cancel(self) -> None:
        """Stop the measure: no new process starts and the live group gets ``SIGTERM`` and then ``SIGKILL``.

        It is idempotent and it waits for the thread, so the ``finally`` of ``measure_suite`` removes
        its temporary worktree before this returns (within the grace period and a margin).
        """
        with self._lock:
            if self._cancelled.is_set():
                return
            self._cancelled.set()
            pgid = self._pgid
        if pgid is not None:
            process_runner.signal_group(pgid, signal.SIGTERM)
        thread = self._thread
        if thread is None:
            return
        thread.join(self._cancel_grace_s)
        with self._lock:
            pgid = self._pgid
        if pgid is not None:
            process_runner.signal_group(pgid, signal.SIGKILL)
        thread.join(JOIN_MARGIN_S)

    def _work(self) -> None:
        """Body of the thread: measure inside the step and keep the report or the error."""
        try:
            with self._trace.step(STEP_SUITE_BASE, self._stage) as handle:
                self._report = self._measure_suite(
                    self._root, self._base_sha, None, self._timeout_s, runner=self._run_cancelable
                )
                if self._cancelled.is_set():
                    handle.fail(CANCELLED_DETAIL)
        except Exception as error:
            self._error = error
        finally:
            self._done.set()

    def _run_cancelable(self, args: Any, **kwargs: Any) -> process_runner.ProcessOutcome:
        """Run one process of the measure, registering its group so ``cancel`` can stop it."""
        if self._cancelled.is_set():
            return process_runner.ProcessOutcome(CANCELLED_RETURN_CODE, "", "", 0, True)
        previous = kwargs.pop("on_start", None)

        def register(pid: int) -> None:
            with self._lock:
                self._pgid = pid
                cancelled = self._cancelled.is_set()
            if cancelled:
                process_runner.signal_group(pid, signal.SIGKILL)
            if previous is not None:
                previous(pid)

        try:
            return self._runner(args, on_start=register, **kwargs)
        finally:
            with self._lock:
                self._pgid = None
