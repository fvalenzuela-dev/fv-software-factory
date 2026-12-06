"""Who is running and how to cut a hung run from the outside.

The coordinator writes ``.harness/trabajos/<id>/pids.json`` (its own pid and the pid of the agent
in progress, each with a start fingerprint) through ``RunControl``. A person cuts the run with
``coordinator/stop.py``, which writes the mark ``stop.json`` (tied to the ``run_token`` of the run)
and signals only the process group of the registered agent, and only if that process is
verifiably the same one (``is_same_process``): a reused or foreign pid is never signaled.

The start fingerprint is the process start time, which ``exec`` does not change: field 22 of
``/proc/<pid>/stat`` on Linux (the container has no ``ps``) or ``ps -o lstart=`` where there is no
``/proc`` (macOS, development). Environment variables are never read (``S-02``). The messages a
person reads are in Spanish; internal errors stay in English. Process groups and signals are POSIX
features.
"""

import json
import os
import re
import secrets
import signal
import stat
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

import board
import process_runner
import schema_check

PIDS_FILE_NAME = "pids.json"
STOP_FILE_NAME = "stop.json"
PIDS_TEMP_PREFIX = "pids-"
STOP_TEMP_PREFIX = "stop-"
SCHEMA_VERSION = 1
MIN_PID = 2
MAX_PID = 4_194_304
MAX_PIDS_BYTES = 64 * 1024
TOKEN_BYTES = 16
TOKEN_PATTERN = re.compile("[0-9a-f]{%d}" % (TOKEN_BYTES * 2))
STOP_EXTERNAL = "cortada desde fuera"
GATE_EXTERNAL_STOP = "external_stop"

PROC_DIR = "/proc"
PROC_STAT_FILE = "stat"
STAT_NAME_END = ")"
STAT_START_FIELD_INDEX = 19
PS_COMMAND = "ps"
PS_ARGS = ("-o", "lstart=", "-p")
PS_CWD = "/"
PS_TIMEOUT_S = 5
POLL_S = 0.05
ENCODING = "utf-8"
ENCODING_ERRORS = "replace"

NOT_REGULAR_ERROR = "{path} is not a regular file"
LEAVES_ERROR = "{path} leaves the jobs folder"
TOO_BIG_ERROR = "{path} is larger than {limit} bytes"
UNREADABLE_ERROR = "{path} cannot be read: {reason}"
INVALID_JSON_ERROR = "not valid JSON: {reason}"
NOT_OBJECT_ERROR = "{where} must be a JSON object"
BAD_VERSION_ERROR = "schema_version must be {version}"
BAD_JOB_ERROR = "job_id does not match the requested job"
BAD_TOKEN_ERROR = "run_token must be {length} lowercase hexadecimal characters"
BAD_PID_ERROR = "{where}.pid must be an integer between {low} and {high}"
BAD_START_ERROR = "{where}.start must be text or null"
BAD_TEXT_ERROR = "{where}.{key} must be non-empty text"
WRITE_ERROR = "the run registry cannot be written: {reason}"
NOT_STARTED_ERROR = "the run was not started with begin()"

Wait = Callable[[Callable[[], bool], float], bool]


class RunControlError(Exception):
    """The registry or the stop mark cannot be read, written or trusted."""


def read_start_token(
    pid: int,
    *,
    proc_dir: str = PROC_DIR,
    runner: process_runner.ProcessRunner = process_runner.run_process,
) -> Optional[str]:
    """Return the start fingerprint of ``pid``, or ``None`` if it cannot be read.

    Never raises: a missing process, an odd ``stat`` or a failing ``ps`` give ``None``.

    Args:
        pid: Process id.
        proc_dir: Folder of the process table; where it does not exist ``ps`` is used.
        runner: Process runner used for ``ps``.

    Returns:
        The start field of ``/proc/<pid>/stat`` or the output of ``ps -o lstart=``.
    """
    if os.path.isdir(proc_dir):
        return _read_proc_start(proc_dir, pid)
    return _read_ps_start(pid, runner)


def _read_proc_start(proc_dir: str, pid: int) -> Optional[str]:
    """Return field 22 of ``<proc_dir>/<pid>/stat``, counted after the last ``)``."""
    try:
        with open(
            os.path.join(proc_dir, str(pid), PROC_STAT_FILE),
            "r", encoding=ENCODING, errors=ENCODING_ERRORS,
        ) as handle:
            text = handle.read()
    except OSError:
        return None
    fields = text[text.rfind(STAT_NAME_END) + 1 :].split() if STAT_NAME_END in text else []
    return fields[STAT_START_FIELD_INDEX] if len(fields) > STAT_START_FIELD_INDEX else None


def _read_ps_start(pid: int, runner: process_runner.ProcessRunner) -> Optional[str]:
    """Return the start time that ``ps`` prints for ``pid``, or ``None``."""
    try:
        outcome = runner(
            [PS_COMMAND, *PS_ARGS, str(pid)], cwd=PS_CWD, timeout_s=PS_TIMEOUT_S
        )
    except (ValueError, OSError):
        return None
    if outcome.returncode != 0:
        return None
    return outcome.stdout.strip() or None


@dataclass(frozen=True)
class ProcessProbe:
    """The operating system primitives, injectable so tests never touch a real process.

    Attributes:
        getpgid: Process group of a pid.
        getsid: Session of a pid.
        killpg: Sends a signal to a process group.
        start_token: Start fingerprint of a pid (``None`` if unknown).
        getpid: Pid of this process.
        getppid: Pid of the parent of this process.
        getpgrp: Process group of this process.
    """

    getpgid: Callable[[int], int] = os.getpgid
    getsid: Callable[[int], int] = os.getsid
    killpg: Callable[[int, int], None] = os.killpg
    start_token: Callable[[int], Optional[str]] = read_start_token
    getpid: Callable[[], int] = os.getpid
    getppid: Callable[[], int] = os.getppid
    getpgrp: Callable[[], int] = os.getpgrp


@dataclass(frozen=True)
class ProcessId:
    """A registered process: pid and start fingerprint (``None`` if it could not be read)."""

    pid: int
    start: Optional[str]


@dataclass(frozen=True)
class AgentId:
    """The agent in progress: name, pid, start fingerprint and start time (ISO)."""

    name: str
    pid: int
    start: Optional[str]
    started_at: str


@dataclass(frozen=True)
class PidsRecord:
    """Content of ``pids.json``: the run token, the coordinator and the agent (or ``None``)."""

    job_id: str
    run_token: str
    coordinator: ProcessId
    agent: Optional[AgentId]


def job_dir(root: str, job_id: str) -> str:
    """Return the folder of the job, checked to stay inside ``.harness/trabajos/``.

    Args:
        root: Project root.
        job_id: Job identifier, validated with ``board.check_job_id``.

    Returns:
        The resolved path ``<root>/.harness/trabajos/<job_id>``; nothing is created.

    Raises:
        RunControlError: If the id is unsafe or the folder is a link that leaves the jobs folder.
    """
    try:
        board.check_job_id(job_id)
    except board.BoardError as error:
        raise RunControlError(str(error)) from error
    base = os.path.realpath(os.path.join(root, board.HARNESS_DIR_NAME, board.JOBS_DIR_NAME))
    path = os.path.realpath(os.path.join(base, job_id))
    if path != os.path.join(base, job_id):
        raise RunControlError(LEAVES_ERROR.format(path=path))
    return path


def _valid_pid(pid: Any) -> bool:
    """Return whether ``pid`` is an ``int`` (not a ``bool``) between ``MIN_PID`` and ``MAX_PID``."""
    return isinstance(pid, int) and not isinstance(pid, bool) and MIN_PID <= pid <= MAX_PID


def _read_limited(path: str) -> str:
    """Read a regular, non-link file of at most ``MAX_PIDS_BYTES`` as text.

    The file is opened without blocking so a FIFO planted in its place is rejected instead of
    hanging the caller.

    Raises:
        RunControlError: If it is a link, not a regular file, too big or unreadable.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise RunControlError(NOT_REGULAR_ERROR.format(path=path))
            data = handle.read(MAX_PIDS_BYTES + 1)
    except OSError as error:
        raise RunControlError(UNREADABLE_ERROR.format(path=path, reason=error)) from error
    if len(data) > MAX_PIDS_BYTES:
        raise RunControlError(TOO_BIG_ERROR.format(path=path, limit=MAX_PIDS_BYTES))
    try:
        return data.decode(ENCODING)
    except UnicodeDecodeError as error:
        raise RunControlError(UNREADABLE_ERROR.format(path=path, reason=error)) from error


def _parse_json(text: str) -> Any:
    """Parse strict JSON (``NaN`` and ``Infinity`` are refused).

    Raises:
        RunControlError: If ``text`` is not valid JSON.
    """
    try:
        return json.loads(text, parse_constant=schema_check.reject_constant)
    except (ValueError, RecursionError) as error:
        raise RunControlError(INVALID_JSON_ERROR.format(reason=error)) from error


def _parse_process(data: Any, where: str) -> Tuple[int, Optional[str]]:
    """Return the validated ``(pid, start)`` of the object ``data``.

    Raises:
        RunControlError: If ``data`` is not an object or has an invalid pid or start.
    """
    if not isinstance(data, dict):
        raise RunControlError(NOT_OBJECT_ERROR.format(where=where))
    pid = data.get("pid")
    if not _valid_pid(pid):
        raise RunControlError(
            BAD_PID_ERROR.format(where=where, low=MIN_PID, high=MAX_PID)
        )
    start = data.get("start")
    if start is not None and not isinstance(start, str):
        raise RunControlError(BAD_START_ERROR.format(where=where))
    return pid, start


def _text_field(data: Dict[str, Any], key: str, where: str) -> str:
    """Return ``data[key]`` if it is non-empty text.

    Raises:
        RunControlError: Otherwise.
    """
    value = data.get(key)
    if not isinstance(value, str) or value == "":
        raise RunControlError(BAD_TEXT_ERROR.format(where=where, key=key))
    return value


def parse_pids(text: str, job_id: str) -> PidsRecord:
    """Validate the content of ``pids.json``.

    Args:
        text: File content.
        job_id: Job the file must belong to.

    Returns:
        The record.

    Raises:
        RunControlError: For any other shape, including an invalid ``agent``.
    """
    data = _parse_json(text)
    if not isinstance(data, dict):
        raise RunControlError(NOT_OBJECT_ERROR.format(where=PIDS_FILE_NAME))
    version = data.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise RunControlError(BAD_VERSION_ERROR.format(version=SCHEMA_VERSION))
    if data.get("job_id") != job_id:
        raise RunControlError(BAD_JOB_ERROR)
    token = data.get("run_token")
    if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token):
        raise RunControlError(BAD_TOKEN_ERROR.format(length=TOKEN_BYTES * 2))
    coordinator = ProcessId(*_parse_process(data.get("coordinator"), "coordinator"))
    agent = None
    raw_agent = data.get("agent")
    if raw_agent is not None:
        pid, start = _parse_process(raw_agent, "agent")
        agent = AgentId(
            _text_field(raw_agent, "name", "agent"), pid, start,
            _text_field(raw_agent, "started_at", "agent"),
        )
    return PidsRecord(job_id, token, coordinator, agent)


def read_pids(root: str, job_id: str) -> Optional[PidsRecord]:
    """Read ``pids.json`` of the job.

    Args:
        root: Project root.
        job_id: Job identifier.

    Returns:
        The record, or ``None`` if the file does not exist.

    Raises:
        RunControlError: If the id is unsafe or the file is a link, too big or unreadable.
    """
    path = os.path.join(job_dir(root, job_id), PIDS_FILE_NAME)
    if not os.path.lexists(path):
        return None
    return parse_pids(_read_limited(path), job_id)


def _matches_start(probe: ProcessProbe, pid: int, token: Optional[str]) -> bool:
    """Return whether ``pid`` runs now with the start fingerprint ``token`` (never raises).

    The caller guarantees that ``token`` is not empty.
    """
    try:
        return probe.start_token(pid) == token
    except (ProcessLookupError, PermissionError):
        return False


def is_same_process(
    probe: ProcessProbe,
    pid: Any,
    token: Optional[str],
    *,
    require_leader: bool,
    exclude: Sequence[int] = (),
) -> bool:
    """Return whether it is safe to signal ``pid`` as the process registered with ``token``.

    All of these must hold: ``pid`` is a valid pid, it is not this process, its parent, its
    group or any pid in ``exclude``, it leads its own session and group when ``require_leader``
    is set, and its current start fingerprint equals the registered, non-empty ``token``.
    Never raises.

    Args:
        probe: Operating system primitives.
        pid: Registered pid.
        token: Registered start fingerprint.
        require_leader: Whether the process must lead its session and group.
        exclude: Pids that must never be signaled (for example the coordinator).

    Returns:
        ``True`` only if every condition holds.
    """
    if not _valid_pid(pid) or not token:
        return False
    if pid in (probe.getpid(), probe.getppid(), probe.getpgrp(), *exclude):
        return False
    try:
        if require_leader and not (probe.getsid(pid) == pid and probe.getpgid(pid) == pid):
            return False
    except (ProcessLookupError, PermissionError):
        return False
    return _matches_start(probe, pid, token)


def _exists(probe: ProcessProbe, pid: int) -> bool:
    """Return whether ``pid`` exists, telling "gone" apart from "cannot be read".

    Only ``ProcessLookupError`` means the process does not exist; a denied lookup means it does.
    """
    try:
        probe.getpgid(pid)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def process_alive(probe: ProcessProbe, pid: Any, token: Optional[str]) -> bool:
    """Return whether ``pid`` still runs as the process registered with ``token``.

    A process that exists but whose start fingerprint cannot be read counts as alive (never
    close a job on a doubt). Never raises.
    """
    if not _valid_pid(pid) or not _exists(probe, pid):
        return False
    current = probe.start_token(pid)
    return current is None or bool(token) and current == token


def wait_until(condition: Callable[[], bool], timeout_s: float) -> bool:
    """Poll ``condition`` until it holds or ``timeout_s`` passes; return its last value."""
    deadline = time.monotonic() + timeout_s
    while not condition():
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_S)
    return True


def _group_alive(probe: ProcessProbe, pgid: int) -> bool:
    """Return whether any process of the group ``pgid`` exists."""
    try:
        probe.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _send(probe: ProcessProbe, pgid: int, sig: int) -> None:
    """Signal the group ``pgid``; a group that is gone or denied is ignored."""
    try:
        process_runner.signal_group(pgid, sig, killpg=probe.killpg)
    except PermissionError:
        pass


def stop_agent_group(
    probe: ProcessProbe, record: PidsRecord, grace_s: float, wait: Wait = wait_until
) -> bool:
    """Stop the process group of the registered agent: ``SIGTERM``, grace, ``SIGKILL``.

    The identity is checked before every signal. If the leader is gone but the group is not, the
    group is killed anyway: the kernel does not reuse a number that is still a group id, so the
    survivors are grandchildren of the run. The coordinator is never signaled.

    Args:
        probe: Operating system primitives.
        record: Registry of the run.
        grace_s: Seconds between ``SIGTERM`` and ``SIGKILL``.
        wait: ``wait(condition, timeout_s)``; polls by condition by default.

    Returns:
        Whether a signal was sent (the agent was verified).
    """
    agent = record.agent
    if agent is None:
        return False
    exclude = (record.coordinator.pid,)

    def verified() -> bool:
        return is_same_process(probe, agent.pid, agent.start, require_leader=True, exclude=exclude)

    if not verified():
        return False
    _send(probe, agent.pid, signal.SIGTERM)
    wait(lambda: not _group_alive(probe, agent.pid), grace_s)
    leader_gone = not _exists(probe, agent.pid)
    if _group_alive(probe, agent.pid) and (leader_gone or verified()):
        _send(probe, agent.pid, signal.SIGKILL)
    return True


def request_stop(root: str, job_id: str, record: PidsRecord, now: str) -> None:
    """Write ``stop.json`` atomically with the run token of ``record``.

    Args:
        root: Project root.
        job_id: Job identifier.
        record: Registry of the run to cut.
        now: Request time (ISO).

    Raises:
        RunControlError: If the id is unsafe or the mark cannot be written.
    """
    content = {
        "schema_version": SCHEMA_VERSION,
        "job_id": job_id,
        "run_token": record.run_token,
        "requested_at": now,
        "reason": STOP_EXTERNAL,
    }
    _write(root, os.path.join(job_dir(root, job_id), STOP_FILE_NAME), content, STOP_TEMP_PREFIX)


def _write(root: str, path: str, content: Dict[str, Any], temp_prefix: str) -> None:
    """Write ``content`` as JSON with ``board.write_file_atomically``.

    Raises:
        RunControlError: If the file cannot be written.
    """
    try:
        board.write_file_atomically(
            root, path, (json.dumps(content) + "\n").encode(ENCODING), temp_prefix
        )
    except board.BoardError as error:
        raise RunControlError(WRITE_ERROR.format(reason=error)) from error


class RunControl:
    """What the coordinator keeps in ``pids.json`` and the mark it watches.

    Args:
        root: Project root.
        job_id: Job of the run.
        probe: Operating system primitives (the real ones by default).
        clock: Returns the current time as ISO text.

    Attributes:
        registration_failed: Whether registering an agent failed (the run goes on).
    """

    def __init__(
        self,
        root: str,
        job_id: str,
        probe: Optional[ProcessProbe] = None,
        clock: Callable[[], str] = board.now_iso,
    ) -> None:
        self._root = root
        self._job_id = job_id
        self._probe = probe or ProcessProbe()
        self._clock = clock
        self._lock = threading.Lock()
        self._dir: Optional[str] = None
        self._token: Optional[str] = None
        self._coordinator: Optional[ProcessId] = None
        self._agent: Optional[AgentId] = None
        self.registration_failed = False

    def _flush(self) -> None:
        """Write ``pids.json`` from the current state.

        Raises:
            RunControlError: If the run was not started or the file cannot be written.
        """
        if self._dir is None or self._token is None or self._coordinator is None:
            raise RunControlError(NOT_STARTED_ERROR)
        agent = self._agent
        content = {
            "schema_version": SCHEMA_VERSION,
            "job_id": self._job_id,
            "run_token": self._token,
            "coordinator": {"pid": self._coordinator.pid, "start": self._coordinator.start},
            "agent": None if agent is None else {
                "name": agent.name, "pid": agent.pid, "start": agent.start,
                "started_at": agent.started_at,
            },
        }
        _write(self._root, os.path.join(self._dir, PIDS_FILE_NAME), content, PIDS_TEMP_PREFIX)

    def begin(self) -> None:
        """Start the run: new token, own pid and fingerprint, ``agent: null``.

        Raises:
            RunControlError: If the registry cannot be written (the run must not start).
        """
        with self._lock:
            self._dir = job_dir(self._root, self._job_id)
            self._token = secrets.token_hex(TOKEN_BYTES)
            pid = self._probe.getpid()
            self._coordinator = ProcessId(pid, self._probe.start_token(pid))
            self._agent = None
            self._flush()

    def on_start(self, agent: str) -> Callable[[int], None]:
        """Return the ``on_start`` hook for ``run_process``; it never raises.

        Args:
            agent: Name of the agent about to run.

        Returns:
            A function that registers the agent pid and its fingerprint; a failure sets
            ``registration_failed`` instead of raising, so the agent is never lost.
        """

        def register(pid: int) -> None:
            with self._lock:
                self._agent = AgentId(agent, pid, self._probe.start_token(pid), self._clock())
                try:
                    self._flush()
                except RunControlError:
                    self.registration_failed = True

        return register

    def agent_finished(self) -> None:
        """Record that no agent is running; a write failure is ignored."""
        with self._lock:
            self._agent = None
            try:
                self._flush()
            except RunControlError:
                pass

    def stop_requested(self) -> bool:
        """Return whether ``stop.json`` exists with the run token of this run; never raises."""
        if self._dir is None or self._token is None:
            return False
        path = os.path.join(self._dir, STOP_FILE_NAME)
        if not os.path.lexists(path):
            return False
        try:
            data = _parse_json(_read_limited(path))
        except RunControlError:
            return False
        return isinstance(data, dict) and data.get("run_token") == self._token

    def end(self) -> None:
        """Delete ``pids.json`` (call it after ``close``); never raises."""
        if self._dir is None:
            return
        try:
            os.remove(os.path.join(self._dir, PIDS_FILE_NAME))
        except OSError:
            pass
