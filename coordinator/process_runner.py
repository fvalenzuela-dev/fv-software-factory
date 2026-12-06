"""Run a child process the coordinator fully controls.

The child leads its own process group (``start_new_session``), so when the
timeout expires the whole group is stopped, grandchildren included: first
``SIGTERM``, then ``SIGKILL`` after a grace period. The child inherits the
coordinator's settings when no explicit mapping is given; no variable is ever
read by name here.

Process groups and signals are POSIX features: this module targets the Linux
container (and macOS for development), not Windows.
"""

import os
import signal
import subprocess
from dataclasses import dataclass
from typing import Callable, Mapping, Optional, Sequence, Tuple, Union

COMMAND_NOT_FOUND_CODE = 127
DEFAULT_KILL_GRACE_S = 5.0
ENCODING_ERRORS = "replace"

EMPTY_ARGS_MESSAGE = "arguments must not be empty"
INVALID_TIMEOUT_MESSAGE = "timeout_s must be a number greater than 0"
INVALID_CWD_MESSAGE = "cwd is not an existing directory: {cwd}"
COMMAND_NOT_FOUND_MESSAGE = "command could not be started: {reason}"


@dataclass(frozen=True)
class ProcessOutcome:
    """Result of one process run.

    Attributes:
        returncode: Exit code; negative if a signal ended the process, or
            ``COMMAND_NOT_FOUND_CODE`` if it could not be started.
        stdout: Standard output as text (partial if the run timed out).
        stderr: Standard error as text (partial if the run timed out).
        pid: Process id, or ``0`` if the process never started.
        timed_out: Whether the timeout expired and the group was stopped.
    """

    returncode: int
    stdout: str
    stderr: str
    pid: int
    timed_out: bool


ProcessRunner = Callable[..., ProcessOutcome]


def signal_group(
    pgid: int, sig: int, killpg: Callable[[int, int], None] = os.killpg
) -> None:
    """Send ``sig`` to a process group, ignoring a group that is already gone.

    Args:
        pgid: Process group id.
        sig: Signal number.
        killpg: Function that sends the signal; ``os.killpg`` unless a caller injects another.
    """
    try:
        killpg(pgid, sig)
    except ProcessLookupError:
        pass


def _stop_group(process: "subprocess.Popen[str]", kill_grace_s: float) -> None:
    """Stop the process group of ``process``: ``SIGTERM``, grace, ``SIGKILL``."""
    signal_group(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=kill_grace_s)
    except subprocess.TimeoutExpired:
        pass
    signal_group(process.pid, signal.SIGKILL)


def _collect_after_kill(
    process: "subprocess.Popen[str]", wait_s: float
) -> Tuple[str, str]:
    """Collect the output of a stopped process without waiting forever.

    A descendant that left the process group may keep the pipes open, so
    ``communicate`` is bounded; if it expires, the pipes are closed and the
    partial output (empty if none) is returned.

    Args:
        process: The process whose group was just stopped.
        wait_s: Seconds to wait for the pipes to close.

    Returns:
        The standard output and standard error captured.
    """
    try:
        return process.communicate(timeout=wait_s)
    except subprocess.TimeoutExpired as expired:
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()
        process.wait()
        return _as_text(expired.stdout), _as_text(expired.stderr)


def _as_text(data: Union[str, bytes, None]) -> str:
    """Return partial output as text (it may be bytes or ``None``)."""
    if isinstance(data, bytes):
        return data.decode(errors=ENCODING_ERRORS)
    return data or ""


def run_process(
    args: Sequence[str],
    *,
    cwd: str,
    stdin: Optional[str] = None,
    timeout_s: float,
    env: Optional[Mapping[str, str]] = None,
    on_start: Optional[Callable[[int], None]] = None,
    kill_grace_s: float = DEFAULT_KILL_GRACE_S,
) -> ProcessOutcome:
    """Run a command without a shell and stop its whole group on timeout.

    Args:
        args: Command and arguments.
        cwd: Existing directory where the process runs.
        stdin: Text sent to the standard input, or ``None``.
        timeout_s: Seconds to wait before stopping the process group.
        env: Exact settings of the child, or ``None`` to inherit them.
        on_start: Called once with the pid as soon as the process starts.
        kill_grace_s: Seconds between ``SIGTERM`` and ``SIGKILL``.

    Returns:
        The outcome. A missing binary gives ``COMMAND_NOT_FOUND_CODE`` and a
        message in ``stderr``; a timeout gives ``timed_out=True``.

    Raises:
        ValueError: If ``args`` is empty, ``timeout_s`` is not greater than 0
            or ``cwd`` is not an existing directory. Nothing is launched.
    """
    if not args:
        raise ValueError(EMPTY_ARGS_MESSAGE)
    if timeout_s <= 0:
        raise ValueError(INVALID_TIMEOUT_MESSAGE)
    if not os.path.isdir(cwd):
        raise ValueError(INVALID_CWD_MESSAGE.format(cwd=cwd))
    try:
        process = subprocess.Popen(
            list(args),
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors=ENCODING_ERRORS,
            env=None if env is None else dict(env),
            start_new_session=True,
        )
    except OSError as error:
        return ProcessOutcome(
            returncode=COMMAND_NOT_FOUND_CODE,
            stdout="",
            stderr=COMMAND_NOT_FOUND_MESSAGE.format(reason=error),
            pid=0,
            timed_out=False,
        )
    timed_out = False
    try:
        if on_start is not None:
            on_start(process.pid)
        stdout, stderr = process.communicate(input=stdin, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _stop_group(process, kill_grace_s)
        stdout, stderr = _collect_after_kill(process, kill_grace_s)
    except BaseException:
        _stop_group(process, kill_grace_s)
        process.wait()
        raise
    return ProcessOutcome(
        returncode=process.returncode,
        stdout=stdout or "",
        stderr=stderr or "",
        pid=process.pid,
        timed_out=timed_out,
    )
