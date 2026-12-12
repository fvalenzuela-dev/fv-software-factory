"""Context window of a model and the share of it that an agent occupies.

The table lives here and not in ``coordinator/pricing.py`` because ``board/`` cannot import
``coordinator/`` (independence by design, ``R-10``). An unknown model has no window: the
occupation is still reported, only the percentage is missing.
"""

from typing import Optional

DEFAULT_CONTEXT_WINDOW = 200_000
LONG_CONTEXT_WINDOW = 1_000_000
LONG_CONTEXT_MARK = "[1m]"
LONG_CONTEXT_PREFIXES = ("claude-opus-5", "claude-sonnet-5")
MAX_CONTEXT_WINDOW = 10_000_000
KNOWN_FAMILIES = ("opus", "sonnet", "haiku")
CLAUDE_PREFIX = "claude"
PERCENT_DECIMALS = 1


def _is_known(model: Optional[str]) -> bool:
    """Return whether ``model`` is a Claude model of a known family."""
    if not isinstance(model, str):
        return False
    name = model.lower()
    return name.startswith(CLAUDE_PREFIX) and any(family in name for family in KNOWN_FAMILIES)


def _is_long(model: str) -> bool:
    """Return whether a recognised model has the long window (``[1m]`` mark or a 1M-window family)."""
    name = model.lower()
    return LONG_CONTEXT_MARK in name or name.startswith(LONG_CONTEXT_PREFIXES)


def context_window(*models: Optional[str]) -> Optional[int]:
    """Return the context window of the first recognised model name.

    Args:
        *models: Candidate model names, in order of preference; ``None`` entries are skipped.

    Returns:
        ``LONG_CONTEXT_WINDOW`` if any recognised candidate carries the ``[1m]`` mark or
        starts with a prefix of ``LONG_CONTEXT_PREFIXES``,
        ``DEFAULT_CONTEXT_WINDOW`` if some candidate is recognised, else ``None``.
    """
    known = [model for model in models if _is_known(model)]
    if not known:
        return None
    if any(_is_long(model) for model in known):
        return LONG_CONTEXT_WINDOW
    return DEFAULT_CONTEXT_WINDOW


def valid_window(value: object) -> Optional[int]:
    """Return ``value`` if it is a positive integer (not a ``bool``) up to the cap, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 < value <= MAX_CONTEXT_WINDOW else None


def resolve_window(reported: object, *models: Optional[str]) -> Optional[int]:
    """Return the window reported by the agent if valid, else the one of the table for ``models``."""
    window = valid_window(reported)
    return window if window is not None else context_window(*models)


def context_percent(tokens: Optional[int], window: Optional[int]) -> Optional[float]:
    """Return ``tokens / window * 100`` with one decimal and no cap, or ``None`` if not computable."""
    if tokens is None or window is None or window <= 0:
        return None
    return round(tokens / window * 100, PERCENT_DECIMALS)
