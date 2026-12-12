"""Context window of a model and the share of it that an agent occupies.

The table lives here and not in ``coordinator/pricing.py`` because ``board/`` cannot import
``coordinator/`` (independence by design, ``R-10``). An unknown model has no window: the
occupation is still reported, only the percentage is missing.
"""

from typing import Optional

DEFAULT_CONTEXT_WINDOW = 200_000
LONG_CONTEXT_WINDOW = 1_000_000
LONG_CONTEXT_MARK = "[1m]"
KNOWN_FAMILIES = ("opus", "sonnet", "haiku")
CLAUDE_PREFIX = "claude"
PERCENT_DECIMALS = 1


def _is_known(model: Optional[str]) -> bool:
    """Return whether ``model`` is a Claude model of a known family."""
    if not isinstance(model, str):
        return False
    name = model.lower()
    return name.startswith(CLAUDE_PREFIX) and any(family in name for family in KNOWN_FAMILIES)


def context_window(*models: Optional[str]) -> Optional[int]:
    """Return the context window of the first recognised model name.

    Args:
        *models: Candidate model names, in order of preference; ``None`` entries are skipped.

    Returns:
        ``LONG_CONTEXT_WINDOW`` if any recognised candidate carries the ``[1m]`` mark,
        ``DEFAULT_CONTEXT_WINDOW`` if some candidate is recognised, else ``None``.
    """
    known = [model for model in models if _is_known(model)]
    if not known:
        return None
    if any(LONG_CONTEXT_MARK in model.lower() for model in known):
        return LONG_CONTEXT_WINDOW
    return DEFAULT_CONTEXT_WINDOW


def context_percent(tokens: Optional[int], window: Optional[int]) -> Optional[float]:
    """Return ``tokens / window * 100`` with one decimal and no cap, or ``None`` if not computable."""
    if tokens is None or window is None or window <= 0:
        return None
    return round(tokens / window * 100, PERCENT_DECIMALS)
