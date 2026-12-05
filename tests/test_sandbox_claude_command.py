"""Unit tests for the ``claude -p`` command builder and its JSON output reader."""

import json
import math
from typing import Any, Dict, List

import pytest

import claude_command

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
