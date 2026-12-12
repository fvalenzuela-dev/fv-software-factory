"""Launch one ``claude -p --agent`` call and read what it cost.

The command comes from ``claude_command.claude_args`` and the output is read
with ``claude_command.parse_result``; nothing is rebuilt here. The coordinator
runs inside the container, so there is no ``docker exec``. The prompt travels
only through stdin. The raw output of the process is never copied into the
result: tracing decides what to keep and redacts it.
"""

from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

import claude_command
import process_runner
from claude_command import AgentResult, ModelUsage

ERROR_TIMEOUT = "timeout"
ERROR_UNREADABLE_OUTPUT = "unreadable_output"
ERROR_BINARY_MISSING = "binary_missing"


@dataclass(frozen=True)
class AgentRun:
    """Outcome of one agent launch.

    Attributes:
        agent: Agent name that was launched.
        result: Parsed Claude output, or ``None`` if there is none.
        pid: Process id (``0`` if the process never started).
        returncode: Exit code of the process.
        timed_out: Whether the process was stopped by the timeout.
        error: ``None`` when the output was read; otherwise one of
            ``ERROR_TIMEOUT``, ``ERROR_UNREADABLE_OUTPUT`` or
            ``ERROR_BINARY_MISSING``.
    """

    agent: str
    result: Optional[AgentResult]
    pid: int
    returncode: int
    timed_out: bool
    error: Optional[str]

    def _from_result(self, field: str) -> Any:
        """Return ``field`` of ``result``, or ``None`` if there is no result."""
        return None if self.result is None else getattr(self.result, field)

    @property
    def session_id(self) -> Optional[str]:
        """Session id of the call, usable with ``--resume``."""
        return self._from_result("session_id")

    @property
    def model(self) -> Optional[str]:
        """Main model of the call (highest cost), or ``None``."""
        return self._from_result("model")

    @property
    def context_window(self) -> Optional[int]:
        """Context window of the main model as Claude Code reported it, or ``None``."""
        return self._from_result("context_window")

    @property
    def total_cost_usd(self) -> Optional[float]:
        """Cost reported by Claude Code, or ``None``."""
        return self._from_result("total_cost_usd")

    @property
    def input_tokens(self) -> Optional[int]:
        """Input tokens, or ``None``."""
        return self._from_result("input_tokens")

    @property
    def output_tokens(self) -> Optional[int]:
        """Output tokens, or ``None``."""
        return self._from_result("output_tokens")

    @property
    def cache_read_tokens(self) -> Optional[int]:
        """Cache read tokens, or ``None``."""
        return self._from_result("cache_read_tokens")

    @property
    def cache_write_tokens(self) -> Optional[int]:
        """Cache creation tokens, or ``None``."""
        return self._from_result("cache_write_tokens")

    @property
    def model_usage(self) -> Tuple[ModelUsage, ...]:
        """Usage per model, empty if there is no result."""
        return self._from_result("model_usage") or ()


def _error_of(outcome: process_runner.ProcessOutcome) -> Optional[str]:
    """Return the error constant for failures of the process itself."""
    if outcome.timed_out:
        return ERROR_TIMEOUT
    if outcome.returncode == process_runner.COMMAND_NOT_FOUND_CODE:
        return ERROR_BINARY_MISSING
    return None


def _unreadable_error(outcome: process_runner.ProcessOutcome) -> str:
    """Return the error for an output that cannot be read.

    The ``timeout`` command that wraps ``claude`` exits with ``TIMEOUT_EXIT_CODE`` when it
    cuts the call, so that code means the agent ran out of time, not that its output is broken.
    """
    if outcome.returncode == claude_command.TIMEOUT_EXIT_CODE:
        return ERROR_TIMEOUT
    return ERROR_UNREADABLE_OUTPUT


def run_agent(
    *,
    agent: str,
    prompt: str,
    cwd: str,
    plugin_dir: str,
    budget_usd: float,
    timeout_s: float,
    json_schema: Optional[Dict[str, Any]] = None,
    resume: Optional[str] = None,
    session_id: Optional[str] = None,
    runner: process_runner.ProcessRunner = process_runner.run_process,
    on_start: Optional[Callable[[int], None]] = None,
) -> AgentRun:
    """Run ``claude -p --agent`` and return its parsed result.

    A non-zero exit with readable JSON (for example ``error_max_budget_usd``)
    is a valid result with ``is_error`` set, so its cost is still recorded.

    Args:
        agent: Agent name, for example ``fabrica:implementer``.
        prompt: Text sent through stdin.
        cwd: Directory where Claude runs.
        plugin_dir: Plugin folder passed to ``--plugin-dir``.
        budget_usd: Spending cap passed to ``--max-budget-usd``.
        timeout_s: Inner timeout of the call; the host waits ``host_timeout``.
        json_schema: Optional JSON schema for a structured output.
        resume: Optional session id to resume.
        session_id: Optional UUID for a new session (``--session-id``); excludes ``resume``.
        runner: Process runner, injected so tests can fake it.
        on_start: Called with the pid as soon as the process starts.

    Returns:
        The agent run, with ``error`` set if there is no readable result.

    Raises:
        ValueError: If ``claude_args`` rejects an argument (blank or
            option-like text, non-positive budget or timeout).
    """
    args = claude_command.claude_args(
        agent, plugin_dir, budget_usd, timeout_s, json_schema, resume, session_id
    )
    outcome = runner(
        args,
        cwd=cwd,
        stdin=prompt,
        timeout_s=claude_command.host_timeout(timeout_s),
        on_start=on_start,
    )
    error = _error_of(outcome)
    result: Optional[AgentResult] = None
    if error is None:
        try:
            result = claude_command.parse_result(outcome.stdout)
        except ValueError:
            error = _unreadable_error(outcome)
    return AgentRun(
        agent=agent,
        result=result,
        pid=outcome.pid,
        returncode=outcome.returncode,
        timed_out=outcome.timed_out,
        error=error,
    )
