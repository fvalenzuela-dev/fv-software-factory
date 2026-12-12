"""Unit tests for the ``claude -p`` command builder and its JSON output reader."""

import json
import math
from typing import Any, Dict, List

import pytest

import claude_command
import traces_context

AGENT = "harness:implementer"
PLUGIN_DIR = "/factory"
BUDGET_USD = 0.5
TIMEOUT_S = 600

FULL_OUTPUT: Dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "Done",
    "session_id": "sess-123",
    "total_cost_usd": 0.0421,
    "usage": {
        "input_tokens": 120,
        "output_tokens": 45,
        "cache_read_input_tokens": 3000,
        "cache_creation_input_tokens": 700,
    },
    "structured_output": {"verdict": "ok"},
}


def build(**overrides: Any) -> List[str]:
    """Build the command with the minimal valid arguments plus ``overrides``."""
    params: Dict[str, Any] = {
        "agent": AGENT,
        "plugin_dir": PLUGIN_DIR,
        "budget_usd": BUDGET_USD,
        "timeout_s": TIMEOUT_S,
    }
    params.update(overrides)
    return claude_command.claude_args(**params)


def value_after(args: List[str], flag: str) -> str:
    """Return the value that directly follows ``flag`` in ``args``."""
    return args[args.index(flag) + 1]


def output_without(*keys: str) -> str:
    """Serialize ``FULL_OUTPUT`` minus the given top-level keys."""
    return json.dumps({k: v for k, v in FULL_OUTPUT.items() if k not in keys})


def test_minimal_command_has_required_flags():
    args = build()

    assert "-p" in args
    assert value_after(args, "--agent") == AGENT
    assert value_after(args, "--plugin-dir") == PLUGIN_DIR
    assert value_after(args, "--permission-mode") == "bypassPermissions"
    assert value_after(args, "--output-format") == "json"
    assert value_after(args, "--max-budget-usd") == "0.5"


def test_command_is_wrapped_by_timeout_with_kill_after():
    args = build()

    assert args[0] == "timeout"
    assert args[1] == f"--kill-after={claude_command.KILL_AFTER_S}"
    assert args[2] == str(TIMEOUT_S)
    assert args[3] == "claude"


def test_print_flag_is_followed_by_an_option_so_the_prompt_comes_from_stdin():
    args = build()

    assert args[args.index("-p") + 1] == "--agent"


def test_claude_args_does_not_accept_a_prompt_argument():
    with pytest.raises(TypeError, match="prompt"):
        build(prompt="Implement stage 1")


def test_command_is_a_list_of_strings():
    assert all(isinstance(item, str) for item in build(resume="abc"))


def test_json_schema_is_added_serialized():
    schema = {"type": "object", "properties": {"verdict": {"type": "string"}}}

    args = build(json_schema=schema)

    assert value_after(args, "--json-schema") == json.dumps(schema)


def test_empty_json_schema_is_still_added():
    args = build(json_schema={})

    assert value_after(args, "--json-schema") == "{}"


def test_without_json_schema_the_flag_is_absent():
    assert "--json-schema" not in build()


def test_resume_is_added():
    args = build(resume="abc")

    assert value_after(args, "--resume") == "abc"


def test_without_resume_the_flag_is_absent():
    assert "--resume" not in build()


@pytest.mark.parametrize("resume", ["", "-x", "--bare"])
def test_invalid_resume_raises(resume):
    with pytest.raises(ValueError, match="resume"):
        build(resume=resume)


@pytest.mark.parametrize(
    "budget", [0, -1, -0.01, math.inf, -math.inf, math.nan, True, False]
)
def test_non_positive_budget_raises(budget):
    with pytest.raises(ValueError, match="budget"):
        build(budget_usd=budget)


@pytest.mark.parametrize("timeout", [0, -5, math.inf, math.nan, True])
def test_non_positive_timeout_raises(timeout):
    with pytest.raises(ValueError, match="timeout"):
        build(timeout_s=timeout)


@pytest.mark.parametrize("field", ["agent", "plugin_dir", "resume"])
@pytest.mark.parametrize("value", ["--bare", "--bare=1", "--BARE"])
def test_bare_flag_is_rejected_in_every_text_argument(field, value):
    with pytest.raises(ValueError, match="bare"):
        build(**{field: value})


@pytest.mark.parametrize("field", ["agent", "plugin_dir"])
def test_values_that_look_like_options_are_rejected(field):
    with pytest.raises(ValueError, match=field):
        build(**{field: "--dangerously-skip-permissions"})


def test_command_never_contains_bare():
    args = build(json_schema={"type": "object"}, resume="abc")

    assert "--bare" not in args


def test_empty_agent_raises():
    with pytest.raises(ValueError, match="agent"):
        build(agent="")


def test_host_timeout_exceeds_inner_timeout_plus_kill_after():
    assert claude_command.host_timeout(600) > 600 + claude_command.KILL_AFTER_S


def test_host_timeout_adds_exactly_kill_after_and_margin():
    expected = 600 + claude_command.KILL_AFTER_S + claude_command.HOST_MARGIN_S

    assert claude_command.host_timeout(600) == expected
    assert claude_command.HOST_MARGIN_S > 0


def test_host_timeout_grows_with_the_inner_timeout():
    assert claude_command.host_timeout(900) > claude_command.host_timeout(600)


@pytest.mark.parametrize("timeout", [0, -1, math.inf, math.nan, True])
def test_host_timeout_rejects_non_positive_values(timeout):
    with pytest.raises(ValueError, match="timeout"):
        claude_command.host_timeout(timeout)


def test_parse_result_reads_session_tokens_and_cost():
    result = claude_command.parse_result(json.dumps(FULL_OUTPUT))

    assert result.session_id == "sess-123"
    assert result.input_tokens == 120
    assert result.output_tokens == 45
    assert result.cache_read_tokens == 3000
    assert result.cache_write_tokens == 700
    assert result.total_cost_usd == 0.0421


def test_parse_result_reads_text_and_structured_output():
    result = claude_command.parse_result(json.dumps(FULL_OUTPUT))

    assert result.result == "Done"
    assert result.is_error is False
    assert result.subtype == "success"
    assert result.structured_output == {"verdict": "ok"}


def test_parse_result_keeps_the_top_level_keys_of_the_output():
    result = claude_command.parse_result(output_without("structured_output"))

    assert result.output_keys == tuple(k for k in FULL_OUTPUT if k != "structured_output")


def test_parse_result_accepts_surrounding_whitespace():
    result = claude_command.parse_result("\n" + json.dumps(FULL_OUTPUT) + "\n")

    assert result.session_id == "sess-123"


def test_parse_result_without_is_error_defaults_to_false():
    result = claude_command.parse_result(output_without("is_error"))

    assert result.is_error is False


def test_parse_result_without_cost_keeps_none():
    result = claude_command.parse_result(output_without("total_cost_usd"))

    assert result.total_cost_usd is None


def test_parse_result_without_usage_keeps_token_counters_none():
    result = claude_command.parse_result(output_without("usage"))

    assert result.input_tokens is None
    assert result.output_tokens is None
    assert result.cache_read_tokens is None
    assert result.cache_write_tokens is None


def test_parse_result_without_structured_output_is_none():
    result = claude_command.parse_result(output_without("structured_output"))

    assert result.structured_output is None


def test_parse_result_keeps_error_flag_and_subtype():
    raw = json.dumps(
        {**FULL_OUTPUT, "is_error": True, "subtype": "error_max_budget_usd"}
    )

    result = claude_command.parse_result(raw)

    assert result.is_error is True
    assert result.subtype == "error_max_budget_usd"


@pytest.mark.parametrize("raw", ["not json", "", "[1, 2]", '"text"'])
def test_parse_result_rejects_non_object_output(raw):
    with pytest.raises(ValueError, match="JSON"):
        claude_command.parse_result(raw)


def test_parse_result_rejects_json_without_session_id():
    with pytest.raises(ValueError, match="session_id"):
        claude_command.parse_result(output_without("session_id"))


MODEL_A = "claude-opus-test"
MODEL_B = "claude-haiku-test"


def model_entry(**overrides: Any) -> Dict[str, Any]:
    """Return a ``modelUsage`` entry with every counter, optionally overridden."""
    entry: Dict[str, Any] = {
        "inputTokens": 10,
        "outputTokens": 20,
        "cacheReadInputTokens": 30,
        "cacheCreationInputTokens": 40,
        "costUSD": 0.5,
    }
    entry.update(overrides)
    return entry


def output_with_model_usage(model_usage: Any) -> str:
    return json.dumps({**FULL_OUTPUT, "modelUsage": model_usage})


def test_parse_result_reads_model_usage_of_one_model():
    result = claude_command.parse_result(
        output_with_model_usage({MODEL_A: model_entry()})
    )

    assert result.model_usage == (
        claude_command.ModelUsage(
            model=MODEL_A,
            input_tokens=10,
            output_tokens=20,
            cache_read_tokens=30,
            cache_write_tokens=40,
            cost_usd=0.5,
        ),
    )
    assert result.model == MODEL_A


def test_parse_result_main_model_is_the_most_expensive_and_usage_sorted_by_name():
    usage = {
        MODEL_A: model_entry(costUSD=0.40),
        MODEL_B: model_entry(costUSD=0.01),
    }

    result = claude_command.parse_result(output_with_model_usage(usage))

    assert result.model == MODEL_A
    assert [item.model for item in result.model_usage] == [MODEL_B, MODEL_A]


def test_parse_result_cost_tie_picks_first_model_alphabetically():
    usage = {
        MODEL_A: model_entry(costUSD=0.2),
        MODEL_B: model_entry(costUSD=0.2),
    }

    result = claude_command.parse_result(output_with_model_usage(usage))

    assert result.model == MODEL_B


def test_parse_result_without_model_usage_has_empty_tuple_and_no_model():
    result = claude_command.parse_result(output_without("modelUsage"))

    assert result.model_usage == ()
    assert result.model is None
    assert result.session_id == "sess-123"


@pytest.mark.parametrize("value", [[1], "text", None, 5])
def test_parse_result_model_usage_that_is_not_an_object_is_empty(value):
    result = claude_command.parse_result(output_with_model_usage(value))

    assert result.model_usage == ()
    assert result.model is None


def test_parse_result_empty_model_usage_object_has_no_model():
    result = claude_command.parse_result(output_with_model_usage({}))

    assert result.model_usage == ()
    assert result.model is None


def test_parse_result_ignores_model_entries_that_are_not_objects():
    usage = {MODEL_A: model_entry(), MODEL_B: "broken"}

    result = claude_command.parse_result(output_with_model_usage(usage))

    assert [item.model for item in result.model_usage] == [MODEL_A]


@pytest.mark.parametrize("bad", ["12", True, None])
def test_parse_result_bad_counter_becomes_none_and_others_are_kept(bad):
    usage = {MODEL_A: model_entry(inputTokens=bad, costUSD=bad)}

    item = claude_command.parse_result(output_with_model_usage(usage)).model_usage[0]

    assert item.input_tokens is None
    assert item.cost_usd is None
    assert item.output_tokens == 20
    assert item.cache_read_tokens == 30
    assert item.cache_write_tokens == 40


def test_parse_result_missing_counter_becomes_none():
    entry = model_entry()
    del entry["cacheReadInputTokens"]

    item = claude_command.parse_result(
        output_with_model_usage({MODEL_A: entry})
    ).model_usage[0]

    assert item.cache_read_tokens is None
    assert item.input_tokens == 10


def test_parse_result_model_without_cost_never_wins_over_one_with_cost():
    usage = {
        MODEL_A: model_entry(costUSD=None),
        MODEL_B: model_entry(costUSD=0.01),
    }

    result = claude_command.parse_result(output_with_model_usage(usage))

    assert result.model == MODEL_B


def test_claude_args_rejects_a_huge_integer_budget_with_value_error():
    with pytest.raises(ValueError, match="budget"):
        claude_command.claude_args("harness:implementer", "/factory", 10**400, 600, None, None)


def test_the_plugin_name_is_fabrica():
    assert claude_command.PLUGIN_NAME == "fabrica"


@pytest.mark.parametrize("role", ["reviewer", "test-reviewer"])
def test_plugin_agent_prefixes_the_role_with_the_plugin_name(role: str):
    assert claude_command.plugin_agent(role) == f"fabrica:{role}"


VALID_SESSION_ID = "123e4567-e89b-42d3-a456-426614174000"


def test_session_id_is_added_and_resume_is_not():
    args = build(session_id=VALID_SESSION_ID)

    assert value_after(args, "--session-id") == VALID_SESSION_ID
    assert "--resume" not in args


def test_without_session_id_the_flag_is_absent():
    assert "--session-id" not in build()


@pytest.mark.parametrize("session_id", ["abc", "-x", "", VALID_SESSION_ID.upper()])
def test_invalid_session_id_raises(session_id):
    with pytest.raises(ValueError, match="session_id"):
        build(session_id=session_id)


def test_session_id_together_with_resume_raises():
    with pytest.raises(ValueError, match="session_id"):
        build(session_id=VALID_SESSION_ID, resume="abc")


def test_parse_result_reads_the_context_window_of_each_model():
    result = claude_command.parse_result(
        output_with_model_usage({MODEL_A: model_entry(contextWindow=1000000, costUSD=0.9)})
    )

    assert result.model_usage[0].context_window == 1000000
    assert result.context_window == 1000000


@pytest.mark.parametrize("value", ["1000000", True, -5, 0, 10**12, 1.5, None])
def test_parse_result_ignores_an_invalid_context_window(value):
    result = claude_command.parse_result(
        output_with_model_usage({MODEL_A: model_entry(contextWindow=value)})
    )

    assert result.model_usage[0].context_window is None
    assert result.context_window is None


def test_parse_result_without_context_window_has_none():
    result = claude_command.parse_result(output_with_model_usage({MODEL_A: model_entry()}))

    assert result.context_window is None


def test_parse_result_context_window_is_the_one_of_the_most_expensive_model():
    usage = {
        MODEL_A: model_entry(costUSD=0.4, contextWindow=1000000),
        MODEL_B: model_entry(costUSD=0.01, contextWindow=200000),
    }

    result = claude_command.parse_result(output_with_model_usage(usage))

    assert result.context_window == 1000000


def test_parse_result_without_model_usage_has_no_context_window():
    assert claude_command.parse_result(output_without("modelUsage")).context_window is None


def test_parse_result_accepts_the_context_window_cap_and_rejects_one_above():
    cap = traces_context.MAX_CONTEXT_WINDOW

    at_cap = claude_command.parse_result(output_with_model_usage({MODEL_A: model_entry(contextWindow=cap)}))
    above = claude_command.parse_result(output_with_model_usage({MODEL_A: model_entry(contextWindow=cap + 1)}))

    assert at_cap.context_window == cap
    assert above.context_window is None
