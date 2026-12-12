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


@pytest.mark.parametrize(
    "model, expected",
    [
        ("claude-opus-5-5", 1000000),
        ("claude-sonnet-5-5", 1000000),
        ("claude-haiku-4-5", 200000),
        ("claude-sonnet-4-5", 200000),
        ("claude-sonnet-4-5[1m]", 1000000),
        ("gpt-4", None),
    ],
)
def test_context_window_of_the_real_models(model, expected):
    assert traces_context.context_window(model) == expected


@pytest.mark.parametrize(
    "value, expected",
    [(500000, 500000), (True, None), (-1, None), (0, None), (1.5, None), ("200000", None), (None, None)],
)
def test_valid_window_accepts_only_positive_integers(value, expected):
    assert traces_context.valid_window(value) == expected


def test_valid_window_rejects_an_integer_above_the_cap():
    assert traces_context.valid_window(traces_context.MAX_CONTEXT_WINDOW + 1) is None
    assert traces_context.valid_window(traces_context.MAX_CONTEXT_WINDOW) == traces_context.MAX_CONTEXT_WINDOW


def test_resolve_window_prefers_the_reported_window():
    assert traces_context.resolve_window(500000, "claude-haiku-4-5") == 500000


@pytest.mark.parametrize("reported", [True, -1, 0, 1.5, "200000", None, 10**12])
def test_resolve_window_ignores_an_invalid_reported_window(reported):
    assert traces_context.resolve_window(reported, "claude-haiku-4-5") == 200000


def test_resolve_window_without_reported_window_or_known_model_is_none():
    assert traces_context.resolve_window(None, "modelo-raro") is None
