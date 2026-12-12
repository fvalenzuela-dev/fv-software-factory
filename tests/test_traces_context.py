"""Unit tests for ``traces_context``: context window of a model and the percentage in use."""

import pytest
import traces_context


@pytest.mark.parametrize(
    "models, expected",
    [
        (("claude-opus-4-1-20250805",), 200000),
        (("claude-sonnet-4-5[1m]",), 1000000),
        (("modelo-raro",), None),
        ((None,), None),
        ((), None),
        ((None, "claude-haiku-4-5"), 200000),
        (("claude-sonnet-4-5", "claude-sonnet-4-5[1m]"), 1000000),
    ],
)
def test_context_window(models, expected):
    assert traces_context.context_window(*models) == expected


@pytest.mark.parametrize(
    "tokens, window, expected",
    [
        (50000, 200000, 25.0),
        (250000, 200000, 125.0),
        (12345, 200000, 6.2),
        (0, 200000, 0.0),
        (None, 200000, None),
        (1000, None, None),
        (1000, 0, None),
    ],
)
def test_context_percent(tokens, window, expected):
    assert traces_context.context_percent(tokens, window) == expected
