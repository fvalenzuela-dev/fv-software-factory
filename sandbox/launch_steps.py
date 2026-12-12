"""The steps of the container preparation the launcher measures, and the file that carries them to ``run.py``.

This is the single definition of the format (``R-10``): the launcher (``launch.py``,
``experiments.py``) writes it and the coordinator (``run.py``) reads it. It is visibility, not a
control: measuring, writing and reading never raise, and anything invalid is dropped. A step carries
only a name from ``STEP_NAMES``, two UTC times, a duration and a result (never a path, a command or
a token: ``S-01``, ``S-02``).
"""

import json
import math
import os
import re
import stat
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, List, Optional, Sequence, Tuple

STEP_SNAPSHOT = "snapshot"
STEP_DOCKER_RUN = "docker_run"
STEP_FIREWALL = "firewall"
STEP_CLONE = "clone"
STEP_MKDIR = "mkdir"
STEP_VIEWER = "viewer"
STEP_NAMES = (STEP_SNAPSHOT, STEP_DOCKER_RUN, STEP_FIREWALL, STEP_CLONE, STEP_MKDIR, STEP_VIEWER)

RESULT_OK = "ok"
RESULT_FAILED = "failed"
RESULTS = (RESULT_OK, RESULT_FAILED)

SCHEMA_VERSION = 1
MAX_STEPS = 20
MAX_FILE_BYTES = 20_000
FILE_SUFFIX = ".launch-steps.json"
FILE_ENCODING = "utf-8"
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"
TIMESTAMP_SUFFIX = "Z"
TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
MICROSECOND_DIGITS = 3

KEY_VERSION = "schema_version"
KEY_STEPS = "steps"
KEY_STEP = "step"
KEY_STARTED = "started_at"
KEY_ENDED = "ended_at"
KEY_DURATION = "duration_s"
KEY_RESULT = "result"


@dataclass(frozen=True)
class LaunchStep:
    """One measured step of the preparation.

    Attributes:
        step: Name from ``STEP_NAMES``.
        started_at: Start, ISO 8601 UTC.
        ended_at: End, ISO 8601 UTC.
        duration_s: Seconds the step lasted, from a monotonic clock.
        result: ``ok`` or ``failed``.
    """

    step: str
    started_at: str
    ended_at: str
    duration_s: float
    result: str


def format_time(moment: datetime) -> str:
    """Return ``moment`` as ISO 8601 UTC with milliseconds (a naive time is read as local time)."""
    text = moment.astimezone(timezone.utc).strftime(TIMESTAMP_FORMAT)
    return text[:-MICROSECOND_DIGITS] + TIMESTAMP_SUFFIX


class StepCollector:
    """Collects the steps of the preparation; a failing clock loses the step and never raises.

    Args:
        now: Wall clock of the host (start and end times).
        clock: Monotonic clock in seconds (duration).
    """

    def __init__(
        self, now: Callable[[], datetime], clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._now = now
        self._clock = clock
        self.steps: List[LaunchStep] = []

    def begin(self) -> Optional[Tuple[datetime, float]]:
        """Return the start mark of a step, or ``None`` if the clocks fail."""
        try:
            return self._now(), self._clock()
        except Exception:  # noqa: BLE001 - visibility only: a broken clock must not stop the run
            return None

    def end(self, name: str, mark: Optional[Tuple[datetime, float]], ok: bool) -> None:
        """Record the step ``name`` that began at ``mark``.

        Args:
            name: Step name.
            mark: What ``begin`` returned.
            ok: Whether the step succeeded.
        """
        if mark is None:
            return
        try:
            started, started_clock = mark
            self.steps.append(
                LaunchStep(
                    name,
                    format_time(started),
                    format_time(self._now()),
                    self._clock() - started_clock,
                    RESULT_OK if ok else RESULT_FAILED,
                )
            )
        except Exception:  # noqa: BLE001 - visibility only
            return


def dumps(steps: Sequence[LaunchStep]) -> str:
    """Serialize ``steps`` as the JSON document ``run.py`` reads."""
    items = [
        {
            KEY_STEP: item.step,
            KEY_STARTED: item.started_at,
            KEY_ENDED: item.ended_at,
            KEY_DURATION: item.duration_s,
            KEY_RESULT: item.result,
        }
        for item in steps
    ]
    return json.dumps({KEY_VERSION: SCHEMA_VERSION, KEY_STEPS: items}, indent=2)


def _is_duration(value: Any) -> bool:
    """Return whether ``value`` is a finite non-negative number that is not a ``bool``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and value >= 0


def _is_time(value: Any) -> bool:
    """Return whether ``value`` is a UTC ISO 8601 time like ``dumps`` writes."""
    return isinstance(value, str) and TIMESTAMP_PATTERN.match(value) is not None


def _valid_step(item: Any) -> Optional[LaunchStep]:
    """Return the step ``item`` describes, or ``None`` if any field is invalid."""
    if not isinstance(item, dict):
        return None
    name, result = item.get(KEY_STEP), item.get(KEY_RESULT)
    started, ended, duration = item.get(KEY_STARTED), item.get(KEY_ENDED), item.get(KEY_DURATION)
    if not isinstance(name, str) or name not in STEP_NAMES or result not in RESULTS:
        return None
    if not (_is_time(started) and _is_time(ended) and _is_duration(duration)):
        return None
    return LaunchStep(name, started, ended, float(duration), result)


def parse_steps(text: str) -> List[LaunchStep]:
    """Parse the document of ``dumps`` keeping only the valid steps (never raises).

    Args:
        text: JSON text.

    Returns:
        The valid steps, at most ``MAX_STEPS``; invalid ones, a broken document or ``NaN`` give none.
    """
    try:
        document = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return []
    if not isinstance(document, dict) or document.get(KEY_VERSION) != SCHEMA_VERSION:
        return []
    items = document.get(KEY_STEPS)
    if not isinstance(items, list):
        return []
    valid = (_valid_step(item) for item in items[:MAX_STEPS])
    return [step for step in valid if step is not None]


def _reject_constant(name: str) -> Any:
    """Refuse ``NaN`` and ``Infinity``, which are not JSON."""
    raise ValueError(name)


def read_steps(path: str) -> List[LaunchStep]:
    """Read the steps file as untrusted input (never raises).

    The file must be a regular file, not a link, of at most ``MAX_FILE_BYTES``.

    Args:
        path: File written by the launcher.

    Returns:
        The valid steps, or an empty list if the file cannot be trusted or read.
    """
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
            return []
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            return []
        return parse_steps(data.decode(FILE_ENCODING))
    except (OSError, UnicodeDecodeError):
        return []
