"""Pure builder of the ``claude -p`` call and reader of its JSON output.

Nothing here runs Claude Code. The command is meant to be passed to
``docker exec`` as a list of strings (no shell). It always runs with
``bypassPermissions`` (the container is the isolation boundary), always has
a spending cap and an inner ``timeout`` (Claude Code has no ``--max-turns``),
and never uses ``--bare``, which would skip the harness hooks. The prompt is not part of
the command: the caller sends it through stdin (``docker exec -i``), so it
cannot be read as a subcommand or option and never shows up in ``ps``.
"""

import json
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from sandbox_config import (
    INVALID_BUDGET_MESSAGE,
    INVALID_TIMEOUT_MESSAGE,
    check_positive_number,
)

PLUGIN_NAME = "fabrica"
PLUGIN_AGENT_FORMAT = PLUGIN_NAME + ":{name}"
KILL_AFTER_S = 30
TIMEOUT_EXIT_CODE = 124
HOST_MARGIN_S = 30
PERMISSION_MODE = "bypassPermissions"
OUTPUT_FORMAT = "json"
BARE_FLAG = "--bare"
OPTION_PREFIX = "-"

EMPTY_VALUE_MESSAGE = "{field} must not be empty"
BARE_MESSAGE = "the --bare flag is not allowed in {field}: it skips the hooks"
OPTION_LIKE_MESSAGE = "{field} must not start with '-'"
NOT_JSON_MESSAGE = "Claude output is not a JSON object"
INVALID_SESSION_ID_MESSAGE = "session_id must be a UUID in its canonical lowercase form"
SESSION_ID_WITH_RESUME_MESSAGE = "session_id cannot be used together with resume"
MISSING_SESSION_MESSAGE = "Claude output has no session_id"
MODEL_USAGE_KEY = "modelUsage"
NO_COST_RANK = -1.0
MAX_CONTEXT_WINDOW = 10_000_000


@dataclass(frozen=True)
class ModelUsage:
    """Usage and cost of one model inside a ``claude -p`` call.

    Attributes:
        model: Model name, as it appears in ``modelUsage``.
        input_tokens: Input tokens, or ``None`` if not a number.
        output_tokens: Output tokens, or ``None`` if not a number.
        cache_read_tokens: Cache read tokens, or ``None`` if not a number.
        cache_write_tokens: Cache creation tokens, or ``None`` if not a number.
        cost_usd: Cost reported for this model, or ``None`` if not a number.
        context_window: Context window reported for this model, or ``None`` if it is not a
            positive integer up to ``MAX_CONTEXT_WINDOW``.
    """

    model: str
    input_tokens: Optional[float]
    output_tokens: Optional[float]
    cache_read_tokens: Optional[float]
    cache_write_tokens: Optional[float]
    cost_usd: Optional[float]
    context_window: Optional[int] = None


@dataclass(frozen=True)
class AgentResult:
    """Parsed result of one ``claude -p --output-format json`` call.

    Attributes:
        session_id: Session identifier, usable with ``--resume``.
        is_error: Whether Claude Code reported the run as an error.
        subtype: Result subtype (for example ``success`` or
            ``error_max_budget_usd``), or ``None`` if absent.
        result: Final text of the run, or ``None`` if absent.
        input_tokens: Input tokens, or ``None`` if not reported.
        output_tokens: Output tokens, or ``None`` if not reported.
        cache_read_tokens: Cache read tokens, or ``None`` if not reported.
        cache_write_tokens: Cache creation tokens, or ``None`` if not reported.
        total_cost_usd: Cost reported by Claude Code, or ``None``; never
            estimated here.
        structured_output: Output that matches ``--json-schema``, if any.
        output_keys: Top-level keys of the JSON the call printed, to diagnose a
            format that differs from what is expected.
        model_usage: Usage per model, sorted by model name; empty if the output
            has no readable ``modelUsage``.
    """

    session_id: str
    is_error: bool
    subtype: Optional[str]
    result: Optional[str]
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    cache_read_tokens: Optional[int]
    cache_write_tokens: Optional[int]
    total_cost_usd: Optional[float]
    structured_output: Optional[Any]
    output_keys: Tuple[str, ...] = ()
    model_usage: Tuple[ModelUsage, ...] = ()

    @property
    def _main_usage(self) -> Optional[ModelUsage]:
        """Return the usage of the main model: the one with the highest cost.

        Ties go to the first model in alphabetical order; ``None`` if there is
        no model usage. A model without a readable cost ranks last.
        """
        main: Optional[ModelUsage] = None
        for item in self.model_usage:
            if main is None or _cost_rank(item) > _cost_rank(main):
                main = item
        return main

    @property
    def model(self) -> Optional[str]:
        """Return the main model name (highest cost), or ``None``."""
        main = self._main_usage
        return main.model if main is not None else None

    @property
    def context_window(self) -> Optional[int]:
        """Return the context window of the main model, or ``None`` if not reported."""
        main = self._main_usage
        return main.context_window if main is not None else None


def _cost_rank(usage: ModelUsage) -> float:
    """Return the cost used to rank models, with a floor for a missing cost."""
    return NO_COST_RANK if usage.cost_usd is None else usage.cost_usd


def _number_or_none(value: Any) -> Optional[float]:
    """Return ``value`` if it is a real number (not a ``bool``), else ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _window_or_none(value: Any) -> Optional[int]:
    """Return ``value`` if it is a positive integer (not a ``bool``) up to the cap, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 < value <= MAX_CONTEXT_WINDOW else None


def parse_model_usage(data: Dict[str, Any]) -> Tuple[ModelUsage, ...]:
    """Read the ``modelUsage`` block of a Claude output, never raising.

    The block comes from an external process, so anything unexpected is
    tolerated: a block that is not an object gives an empty tuple, an entry
    that is not an object is skipped and a counter that is not a number
    becomes ``None``.

    Args:
        data: Parsed JSON object printed by Claude Code.

    Returns:
        The usage per model, sorted by model name.
    """
    block = data.get(MODEL_USAGE_KEY)
    if not isinstance(block, dict):
        return ()
    usages = []
    for name, entry in block.items():
        if not isinstance(entry, dict):
            continue
        usages.append(
            ModelUsage(
                model=str(name),
                input_tokens=_number_or_none(entry.get("inputTokens")),
                output_tokens=_number_or_none(entry.get("outputTokens")),
                cache_read_tokens=_number_or_none(entry.get("cacheReadInputTokens")),
                cache_write_tokens=_number_or_none(
                    entry.get("cacheCreationInputTokens")
                ),
                cost_usd=_number_or_none(entry.get("costUSD")),
                context_window=_window_or_none(entry.get("contextWindow")),
            )
        )
    return tuple(sorted(usages, key=lambda usage: usage.model))


def _check_text(field: str, value: str) -> None:
    """Validate a text argument of the command.

    Args:
        field: Argument name used in the error message.
        value: Value to validate.

    Raises:
        ValueError: If the value is blank, is the ``--bare`` flag in any form,
            or starts with ``-`` (it would be read as an option).
    """
    if not value.strip():
        raise ValueError(EMPTY_VALUE_MESSAGE.format(field=field))
    if value.lower().startswith(BARE_FLAG):
        raise ValueError(BARE_MESSAGE.format(field=field))
    if value.startswith(OPTION_PREFIX):
        raise ValueError(OPTION_LIKE_MESSAGE.format(field=field))


def host_timeout(timeout_s: float) -> float:
    """Return the host-side timeout for a call limited to ``timeout_s`` inside.

    The host waits longer than the inner ``timeout`` plus its kill-after grace,
    so the inner limit is always the one that fires first.

    Args:
        timeout_s: Inner timeout of the Claude call, in seconds.

    Returns:
        Seconds the host should wait before giving up.

    Raises:
        ValueError: If ``timeout_s`` is not a finite number greater than 0.
    """
    check_positive_number(timeout_s, INVALID_TIMEOUT_MESSAGE)
    return timeout_s + KILL_AFTER_S + HOST_MARGIN_S


def _check_session_id(session_id: str, resume: Optional[str]) -> None:
    """Validate ``session_id``: a canonical UUID and not together with ``resume``.

    Raises:
        ValueError: If it is not a canonical UUID or ``resume`` is also given.
    """
    if resume is not None:
        raise ValueError(SESSION_ID_WITH_RESUME_MESSAGE)
    try:
        canonical = str(uuid.UUID(session_id))
    except ValueError:
        raise ValueError(INVALID_SESSION_ID_MESSAGE) from None
    if canonical != session_id:
        raise ValueError(INVALID_SESSION_ID_MESSAGE)


def plugin_agent(name: str) -> str:
    """Return the name that ``--agent`` takes for an agent of the plugin.

    This is the only place that builds the plugin prefix of an agent name.

    Args:
        name: Agent name without the plugin prefix, for example ``reviewer``.

    Returns:
        The name with the plugin prefix, for example ``fabrica:reviewer``.
    """
    return PLUGIN_AGENT_FORMAT.format(name=name)


def claude_args(
    agent: str,
    plugin_dir: str,
    budget_usd: float,
    timeout_s: float,
    json_schema: Optional[Dict[str, Any]] = None,
    resume: Optional[str] = None,
    session_id: Optional[str] = None,
) -> List[str]:
    """Build the ``timeout ... claude -p`` command to run inside the container.

    The prompt is not an argument: send it through stdin.

    Args:
        agent: Agent name, for example ``fabrica:implementer``.
        plugin_dir: Folder of the plugin inside the container.
        budget_usd: Spending cap passed to ``--max-budget-usd``.
        timeout_s: Inner timeout enforced by ``timeout``.
        json_schema: Optional JSON schema for a structured output.
        resume: Optional session id to resume.
        session_id: Optional UUID for a new session (``--session-id``), so the caller
            knows the session before the agent ends; excludes ``resume``.

    Returns:
        The argument list, starting with ``timeout``.

    Raises:
        ValueError: If a text argument is blank, starts with ``-`` or contains
            ``--bare``, if the budget or the timeout is not a finite
            number greater than 0, or if ``session_id`` is not a canonical UUID
            or comes together with ``resume``.
    """
    _check_text("agent", agent)
    _check_text("plugin_dir", plugin_dir)
    if resume is not None:
        _check_text("resume", resume)
    if session_id is not None:
        _check_session_id(session_id, resume)
    check_positive_number(budget_usd, INVALID_BUDGET_MESSAGE)
    check_positive_number(timeout_s, INVALID_TIMEOUT_MESSAGE)
    args = [
        "timeout",
        f"--kill-after={KILL_AFTER_S}",
        str(timeout_s),
        "claude",
        "-p",
        "--agent",
        agent,
        "--plugin-dir",
        plugin_dir,
        "--permission-mode",
        PERMISSION_MODE,
        "--output-format",
        OUTPUT_FORMAT,
        "--max-budget-usd",
        str(budget_usd),
    ]
    if json_schema is not None:
        args += ["--json-schema", json.dumps(json_schema)]
    if resume is not None:
        args += ["--resume", resume]
    if session_id is not None:
        args += ["--session-id", session_id]
    return args


def parse_result(stdout: str) -> AgentResult:
    """Read the JSON that ``claude -p --output-format json`` prints.

    Args:
        stdout: Standard output of the Claude call.

    Returns:
        The parsed result. Missing counters and cost stay ``None``; the
        per-model usage is read tolerantly (see ``parse_model_usage``).

    Raises:
        ValueError: If the text is not a JSON object or has no ``session_id``.
    """
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise ValueError(NOT_JSON_MESSAGE) from error
    if not isinstance(data, dict):
        raise ValueError(NOT_JSON_MESSAGE)
    session_id = data.get("session_id")
    if not session_id:
        raise ValueError(MISSING_SESSION_MESSAGE)
    usage = data.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    return AgentResult(
        session_id=session_id,
        is_error=bool(data.get("is_error", False)),
        subtype=data.get("subtype"),
        result=data.get("result"),
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
        cache_read_tokens=usage.get("cache_read_input_tokens"),
        cache_write_tokens=usage.get("cache_creation_input_tokens"),
        total_cost_usd=data.get("total_cost_usd"),
        structured_output=data.get("structured_output"),
        output_keys=tuple(data),
        model_usage=parse_model_usage(data),
    )
