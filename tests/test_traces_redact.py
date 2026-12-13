"""Unit tests for ``traces_redact``, the redaction applied before anything is stored.

The module must never let a secret, a file body or an oversized text reach the traces
database (rule ``S-01``), and it must never raise, whatever shape the hook payload has.
"""

import json
import time

import pytest

import traces_redact

PERFORMANCE_BUDGET_SECONDS = 0.5
HOSTILE_TEXT = "a-" * 50_000
REDACTED = "[REDACTADO]"
INPUT_LIMIT = 1000
RESULT_LIMIT = 2000
PROMPT_LIMIT = 300
BIG_TEXT = "x" * 5000
AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
GITHUB_TOKEN = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
GITHUB_FINE_GRAINED = "github_pat_" + "A1b2C3d4E5" * 3
ANTHROPIC_KEY = "sk-ant-api03-AbCdEf123456_ghIjKl-7890"
OPENAI_KEY = "sk-AbCdEf1234567890GhIjKl1234"
PRIVATE_KEY_BLOCK = (
    "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\nabcdEFGH\n"
    "-----END PRIVATE KEY-----"
)
TRUNCATED_KEY_BLOCK = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nzzzz"
CONNECTION_STRING = "postgresql://appuser:s3cretpw@db.example.com/shop"
JWT_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlRmFrZQ"
SLACK_TOKENS = ["xoxb-1234567890-abcdefghij", "xoxp-1234567890-abcdefghij", "xoxa-1234567890-abcdefghij"]
STRIPE_KEYS = ["sk_live_" + "aB3dE5gH7jK9mN1pQ3sT5vXy"[:24], "rk_live_" + "aB3dE5gH7jK9mN1pQ3sT5vXy"[:24]]
GOOGLE_KEY = "AIza" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6q7"[:35]
NPM_TOKEN = "npm_" + "aB3dE5gH7jK9mN1pQ3sT5vXyZ0aB3dE5gH7j"[:36]
GITLAB_TOKEN = "glpat-" + "aB3dE5gH7jK9mN1pQ3sT"
BASIC_COMMAND = "curl -H 'Authorization: Basic dXNlcjpwYXNz' https://api.example.com"
BENIGN_TEXTS = [
    "npm_modules",
    "npm install",
    "eyJ",
    "eyJabc.def",
    "skip_live_tests",
    "Authorization required",
    "Basic usage",
]
HOSTILE_JWT = "eyJ" + "a." * 50_000
HOSTILE_BASIC = "Authorization: Basic " * 5_000
BEARER_COMMAND = "curl -H 'Authorization: Bearer abc123def456' https://api.example.com/v1"


def test_redact_text_masks_bearer_token_and_keeps_the_rest():
    result = traces_redact.redact_text(BEARER_COMMAND, INPUT_LIMIT)

    assert "abc123def456" not in result
    assert result == (
        "curl -H 'Authorization: Bearer " + REDACTED + "' https://api.example.com/v1"
    )


def test_redact_text_masks_every_secret_kind():
    secrets = [
        AWS_KEY,
        GITHUB_TOKEN,
        GITHUB_FINE_GRAINED,
        ANTHROPIC_KEY,
        OPENAI_KEY,
        "s3cretpw",
        "hunter2",
        "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC",
    ]
    text = " | ".join(
        [AWS_KEY, GITHUB_TOKEN, GITHUB_FINE_GRAINED, ANTHROPIC_KEY, OPENAI_KEY]
        + ["password=hunter2", CONNECTION_STRING, PRIVATE_KEY_BLOCK]
    )

    result = traces_redact.redact_text(text, 10_000)

    for secret in secrets:
        assert secret not in result
    assert "BEGIN PRIVATE KEY" not in result
    assert result.count(REDACTED) >= 8


def test_redact_text_keeps_non_secret_text_around_secrets():
    text = "deploy with password=hunter2 now and key " + AWS_KEY + " done"

    result = traces_redact.redact_text(text, INPUT_LIMIT)

    assert result == "deploy with password=" + REDACTED + " now and key " + REDACTED + " done"


def test_redact_text_masks_connection_string_password_but_keeps_host():
    result = traces_redact.redact_text("url " + CONNECTION_STRING, INPUT_LIMIT)

    assert "s3cretpw" not in result
    assert "db.example.com/shop" in result


def test_redact_text_masks_unterminated_private_key_block():
    result = traces_redact.redact_text("a " + TRUNCATED_KEY_BLOCK, INPUT_LIMIT)

    assert "MIIEowIBAAKCAQEA" not in result
    assert "zzzz" not in result
    assert result.startswith("a ")


def test_redact_text_is_case_insensitive_for_keywords():
    result = traces_redact.redact_text("PASSWORD: topsecret1 and bearer tok123", INPUT_LIMIT)

    assert "topsecret1" not in result
    assert "tok123" not in result


def test_redact_text_leaves_plain_text_untouched():
    text = "run the tests for the sk learning module with password rules"

    assert traces_redact.redact_text(text, INPUT_LIMIT) == text


def test_redact_text_truncates_with_marker():
    text = "a" * 1500

    result = traces_redact.redact_text(text, INPUT_LIMIT)

    assert result == "a" * 1000 + "…[recortado 500]"


def test_redact_text_exact_limit_has_no_marker():
    text = "a" * 1000

    assert traces_redact.redact_text(text, INPUT_LIMIT) == text


def test_redact_text_one_over_limit_is_marked():
    result = traces_redact.redact_text("a" * 1001, INPUT_LIMIT)

    assert result == "a" * 1000 + "…[recortado 1]"


def test_redact_text_empty_returns_empty():
    assert traces_redact.redact_text("", INPUT_LIMIT) == ""


def test_redact_text_masks_secret_before_truncating():
    text = "a" * 990 + " password=" + "p" * 50

    result = traces_redact.redact_text(text, INPUT_LIMIT)

    assert "pppp" not in result


def test_redact_text_does_not_leave_secret_prefix_at_the_cut():
    text = "a" * 995 + AWS_KEY

    result = traces_redact.redact_text(text, INPUT_LIMIT)

    assert "AKIA" not in result


def test_redact_text_non_string_values_are_converted_safely():
    assert traces_redact.redact_text(None, INPUT_LIMIT) == ""
    assert traces_redact.redact_text(42, INPUT_LIMIT) == "42"


def test_redact_text_prompt_limit_applies():
    result = traces_redact.redact_text("p" * 400, PROMPT_LIMIT)

    assert result == "p" * 300 + "…[recortado 100]"


def test_redact_tool_input_bash_masks_bearer():
    result = traces_redact.redact_tool_input("Bash", {"command": BEARER_COMMAND})

    assert "abc123def456" not in result["command"]
    assert "curl -H" in result["command"]


def test_redact_tool_input_write_keeps_path_and_size_only():
    result = traces_redact.redact_tool_input(
        "Write", {"file_path": "/repo/a.py", "content": BIG_TEXT}
    )

    assert result == {"file_path": "/repo/a.py", "content_chars": 5000}


def test_redact_tool_input_edit_never_stores_strings():
    result = traces_redact.redact_tool_input(
        "Edit",
        {"file_path": "/repo/a.py", "old_string": "old secret", "new_string": BIG_TEXT},
    )

    assert result == {"file_path": "/repo/a.py", "content_chars": 5000}
    assert "old secret" not in str(result)


def test_redact_tool_input_notebook_edit_keeps_path_and_size_only():
    result = traces_redact.redact_tool_input(
        "NotebookEdit", {"notebook_path": "/repo/n.ipynb", "new_source": BIG_TEXT}
    )

    assert result == {"file_path": "/repo/n.ipynb", "content_chars": 5000}


def test_redact_tool_input_write_without_content_reports_zero_chars():
    result = traces_redact.redact_tool_input("Write", {"file_path": "/repo/a.py"})

    assert result == {"file_path": "/repo/a.py", "content_chars": 0}


def test_redact_tool_input_write_with_non_dict_input_is_safe():
    assert traces_redact.redact_tool_input("Write", "oops") == {}


def test_redact_tool_input_truncates_each_field_to_limit():
    result = traces_redact.redact_tool_input("Bash", {"command": "c" * 1500, "other": "o" * 1000})

    assert result["command"] == "c" * 1000 + "…[recortado 500]"
    assert result["other"] == "o" * 1000


def test_redact_tool_input_walks_nested_structures():
    tool_input = {
        "items": [{"token": "x", "note": "password=hunter2"}, ["Bearer abcdef123", 7, None]],
        "meta": {"deep": {"key": AWS_KEY}},
        "count": 3,
        "flag": True,
        "nothing": None,
    }

    result = traces_redact.redact_tool_input("Task", tool_input)

    assert "hunter2" not in str(result)
    assert "abcdef123" not in str(result)
    assert AWS_KEY not in str(result)
    assert result["count"] == 3
    assert result["flag"] is True
    assert result["nothing"] is None
    assert result["items"][1][1] == 7
    assert result["items"][1][2] is None


def test_redact_tool_input_unknown_tool_goes_through_generic_redaction():
    result = traces_redact.redact_tool_input("mcp__x__y", {"query": "password=hunter2"})

    assert result == {"query": "password=" + REDACTED}


def test_redact_tool_input_read_keeps_the_path():
    result = traces_redact.redact_tool_input("Read", {"file_path": "/repo/README.md"})

    assert result == {"file_path": "/repo/README.md"}


def test_redact_tool_input_none_returns_empty_dict():
    assert traces_redact.redact_tool_input("Bash", None) == {}
    assert traces_redact.redact_tool_input(None, None) == {}


def test_redact_tool_input_unexpected_types_do_not_raise():
    for weird in ("text", 5, 3.5, ["a"], ("a",), {1, 2}, object()):
        assert isinstance(traces_redact.redact_tool_input("Bash", weird), dict)
    assert isinstance(traces_redact.redact_tool_input(object(), {"a": 1}), dict)


def test_redact_tool_input_non_string_keys_do_not_raise():
    result = traces_redact.redact_tool_input("Bash", {1: "a", None: "b", (1, 2): "c"})

    assert result == {"1": "a", "None": "b", "(1, 2)": "c"}


def test_redact_tool_input_very_deep_nesting_is_cut_safely():
    nested: dict = {}
    cursor = nested
    for _ in range(5000):
        cursor["k"] = {}
        cursor = cursor["k"]
    cursor["k"] = "password=hunter2"

    result = traces_redact.redact_tool_input("Bash", nested)

    assert isinstance(result, dict)
    assert "hunter2" not in str(result)
    assert traces_redact.TRUNCATED_DEPTH_VALUE in str(result)


def test_redact_tool_input_self_referencing_structure_does_not_raise():
    loop: dict = {}
    loop["self"] = loop

    result = traces_redact.redact_tool_input("Bash", loop)

    assert isinstance(result, dict)


def test_redact_tool_input_nesting_within_limit_is_kept():
    result = traces_redact.redact_tool_input("Bash", {"a": {"b": {"c": "value"}}})

    assert result == {"a": {"b": {"c": "value"}}}


def test_redact_tool_result_read_returns_only_line_count_for_text():
    result = traces_redact.redact_tool_result("Read", "line one\nline two\nline three\n")

    assert result == "lines: 3"


def test_redact_tool_result_read_dict_with_file_content():
    response = {"type": "text", "file": {"filePath": "/a", "content": "a\nb\nc\nd"}}

    result = traces_redact.redact_tool_result("Read", response)

    assert result == "lines: 4"


def test_redact_tool_result_read_never_contains_file_body():
    body = "API_KEY=sk-AbCdEf1234567890GhIjKl1234\nother"

    result = traces_redact.redact_tool_result("Read", {"content": body})

    assert result == "lines: 2"


def test_redact_tool_result_read_unknown_shape_reports_zero_lines():
    assert traces_redact.redact_tool_result("Read", None) == "lines: 0"
    assert traces_redact.redact_tool_result("Read", {"other": 1}) == "lines: 0"
    assert traces_redact.redact_tool_result("Read", "") == "lines: 0"


def test_redact_tool_result_write_and_edit_report_size_only():
    response = {"filePath": "/a", "content": BIG_TEXT}

    for tool in ("Write", "Edit", "NotebookEdit"):
        assert traces_redact.redact_tool_result(tool, response) == "chars: 5000"


def test_redact_tool_result_write_string_response_reports_size_only():
    assert traces_redact.redact_tool_result("Write", "created ok") == "chars: 10"


def test_redact_tool_result_bash_masks_and_truncates_to_result_limit():
    response = "password=hunter2 " + "r" * 3000

    result = traces_redact.redact_tool_result("Bash", response)

    assert "hunter2" not in result
    assert result.startswith("password=" + REDACTED)
    assert "…[recortado " in result
    assert len(result) < RESULT_LIMIT + 40


def test_redact_tool_result_exact_limit_has_no_marker():
    result = traces_redact.redact_tool_result("Bash", "r" * RESULT_LIMIT)

    assert result == "r" * RESULT_LIMIT


def test_redact_tool_result_dict_is_serialized_and_redacted():
    result = traces_redact.redact_tool_result(
        "mcp__x__y", {"stdout": "Bearer abcdef123456", "code": 0}
    )

    assert "abcdef123456" not in result
    assert "code" in result


def test_redact_tool_result_none_and_empty_return_empty_string():
    assert traces_redact.redact_tool_result("Bash", None) == ""
    assert traces_redact.redact_tool_result("Bash", "") == ""
    assert traces_redact.redact_tool_result(None, None) == ""


def test_redact_tool_result_unserializable_value_does_not_raise():
    result = traces_redact.redact_tool_result("Bash", {"x": object()})

    assert isinstance(result, str)


def test_redact_tool_result_other_types_are_stringified():
    assert traces_redact.redact_tool_result("Bash", 42) == "42"
    assert traces_redact.redact_tool_result("Bash", ["a", 1]) == '["a", 1]'


class UnprintableValue:
    """Object whose text conversion always fails."""

    def __str__(self) -> str:
        raise RuntimeError("cannot print")


def test_redact_text_masks_variable_with_prefix():
    result = traces_redact.redact_text("export DB_PASSWORD=hunter2 && run", INPUT_LIMIT)

    assert result == "export DB_PASSWORD=" + REDACTED + " && run"


def test_redact_text_masks_variable_with_keyword_inside_name():
    result = traces_redact.redact_text("GITHUB_TOKEN=abcdef123456", INPUT_LIMIT)

    assert result == "GITHUB_TOKEN=" + REDACTED


def test_redact_text_masks_variable_with_keyword_in_the_middle_and_slash_value():
    text = "export AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"

    result = traces_redact.redact_text(text, INPUT_LIMIT)

    assert "wJalrXUtnFEMI" not in result
    assert result == "export AWS_SECRET_ACCESS_KEY=" + REDACTED


def test_redact_text_masks_json_password_without_spaces():
    result = traces_redact.redact_text('{"password":"hunter2"}', INPUT_LIMIT)

    assert result == '{"password":"' + REDACTED + '"}'


def test_redact_text_masks_json_value_after_colon_and_space():
    result = traces_redact.redact_text('{"api_key": "zzz999", "name": "bob"}', INPUT_LIMIT)

    assert "zzz999" not in result
    assert '"name": "bob"' in result


def test_redact_text_masks_single_quoted_assignment():
    result = traces_redact.redact_text("pwd = 'hunter2'", INPUT_LIMIT)

    assert "hunter2" not in result


def test_redact_text_connection_string_keeps_user_and_host_exactly():
    result = traces_redact.redact_text("postgresql://user:pw123@host/db", INPUT_LIMIT)

    assert result == "postgresql://user:" + REDACTED + "@host/db"


def test_redact_text_pre_cut_keeps_total_removed_count():
    result = traces_redact.redact_text("a" * 10_000, INPUT_LIMIT)

    assert result == "a" * 1000 + "…[recortado 9000]"


def test_redact_text_hostile_input_finishes_quickly():
    started = time.perf_counter()

    result = traces_redact.redact_text(HOSTILE_TEXT, INPUT_LIMIT)

    assert time.perf_counter() - started < PERFORMANCE_BUDGET_SECONDS
    assert result.endswith("…[recortado 99000]")


def test_redact_tool_input_hostile_input_finishes_quickly():
    started = time.perf_counter()

    traces_redact.redact_tool_input("Bash", {"command": HOSTILE_TEXT})

    assert time.perf_counter() - started < PERFORMANCE_BUDGET_SECONDS


def test_redact_text_unprintable_value_returns_empty_string():
    assert traces_redact.redact_text(UnprintableValue(), INPUT_LIMIT) == ""


def test_redact_tool_input_masks_values_of_secret_named_keys():
    tool_input = {
        "password": "hunter2",
        "Api_Key": "zzz999",
        "DB_TOKEN": 12345,
        "name": "bob",
        "count": 3,
    }

    result = traces_redact.redact_tool_input("mcp__x__y", tool_input)

    assert result == {
        "password": REDACTED,
        "Api_Key": REDACTED,
        "DB_TOKEN": REDACTED,
        "name": "bob",
        "count": 3,
    }


def test_redact_tool_input_secret_named_key_with_empty_value_keeps_empty_markers():
    result = traces_redact.redact_tool_input("Task", {"password": None, "token": True})

    assert result == {"password": None, "token": True}


def test_redact_tool_input_secret_named_key_with_container_is_walked():
    result = traces_redact.redact_tool_input(
        "Task", {"secrets": {"plain": "visible", "password": "hunter2"}}
    )

    assert result == {"secrets": {"plain": "visible", "password": REDACTED}}


def test_redact_tool_input_multi_edit_keeps_path_and_size_only():
    tool_input = {
        "file_path": "/repo/a.py",
        "edits": [
            {"old_string": "old one", "new_string": "n" * 100},
            {"old_string": "old two", "new_string": "m" * 200},
        ],
    }

    result = traces_redact.redact_tool_input("MultiEdit", tool_input)

    assert result == {"file_path": "/repo/a.py", "content_chars": 300}


def test_redact_tool_input_multi_edit_with_bad_edits_is_safe():
    result = traces_redact.redact_tool_input(
        "MultiEdit", {"file_path": "/a", "edits": ["x", {"new_string": 5}, None]}
    )

    assert result == {"file_path": "/a", "content_chars": 0}


def test_redact_tool_result_multi_edit_reports_size_only():
    assert traces_redact.redact_tool_result("MultiEdit", {"content": BIG_TEXT}) == "chars: 5000"


def test_redact_text_repeated_keyword_finishes_quickly():
    started = time.perf_counter()

    traces_redact.redact_text("token" * 2000, INPUT_LIMIT)

    assert time.perf_counter() - started < PERFORMANCE_BUDGET_SECONDS


def test_redact_tool_input_many_keyword_texts_finish_quickly():
    tool_input = {"field" + str(index): "token" * 2000 for index in range(50)}
    started = time.perf_counter()

    traces_redact.redact_tool_input("mcp__x__y", tool_input)

    assert time.perf_counter() - started < PERFORMANCE_BUDGET_SECONDS


def test_redact_tool_input_large_nested_list_finishes_quickly():
    started = time.perf_counter()

    traces_redact.redact_tool_input("Bash", {"k": ["token" * 1000] * 100})

    assert time.perf_counter() - started < PERFORMANCE_BUDGET_SECONDS


def test_redact_tool_input_huge_key_finishes_quickly_and_is_trimmed():
    started = time.perf_counter()

    result = traces_redact.redact_tool_input("Bash", {"token" * 20000 + "-": "value"})

    assert time.perf_counter() - started < PERFORMANCE_BUDGET_SECONDS
    assert [len(key) for key in result] == [INPUT_LIMIT]
    assert list(result.values()) == [REDACTED]


def test_redact_tool_input_masks_hyphenated_secret_keys():
    result = traces_redact.redact_tool_input(
        "Bash", {"x-api-key": "z", "client-secret": "w", "plain": "v"}
    )

    assert result == {"x-api-key": REDACTED, "client-secret": REDACTED, "plain": "v"}


def test_redact_text_masks_hyphenated_header_names():
    result = traces_redact.redact_text("curl -H 'x-api-key: zzz999' --token=abc123", INPUT_LIMIT)

    assert "zzz999" not in result
    assert "abc123" not in result


def test_redact_tool_input_total_budget_cuts_the_rest_of_a_large_input():
    tool_input = {"f" + str(index).zfill(2): "a" * 1000 for index in range(50)}

    result = traces_redact.redact_tool_input("mcp__x__y", tool_input)

    assert result["f00"] == "a" * 1000
    assert result["f49"] == traces_redact.BUDGET_EXCEEDED_VALUE
    kept = [value for value in result.values() if value == "a" * 1000]
    assert 10 <= len(kept) < 50


def test_redact_tool_input_masks_secrets_inside_dictionary_keys():
    result = traces_redact.redact_tool_input("Bash", {"Authorization: Bearer abc999": 1})

    assert result == {"Authorization: Bearer " + REDACTED: 1}


def test_redact_detail_turns_non_finite_floats_into_none():
    detail = {"a": float("nan"), "b": float("inf"), "c": float("-inf")}

    assert traces_redact.redact_detail(detail) == {"a": None, "b": None, "c": None}


def test_redact_detail_keeps_finite_numbers_booleans_and_none():
    detail = {"cost_usd": 0.42, "n": 3, "ok": True, "x": None}

    assert traces_redact.redact_detail(detail) == detail


def test_redact_detail_masks_a_secret_in_a_nested_text():
    detail = {"outer": {"items": ["see ghp_" + "a" * 36]}}

    assert traces_redact.redact_detail(detail) == {"outer": {"items": ["see " + REDACTED]}}


def test_redact_detail_masks_secret_named_keys_but_not_the_usage_counters():
    result = traces_redact.redact_detail({"api_key": "abc", "usage": {"input": 5}})

    assert result == {"api_key": REDACTED, "usage": {"input": 5}}


def test_redact_detail_trims_a_huge_text():
    result = traces_redact.redact_detail({"text": "a" * 50_000})

    assert result["text"] == "a" * INPUT_LIMIT + "…[recortado 49000]"


def test_redact_detail_shares_one_budget_across_all_values():
    result = traces_redact.redact_detail({"f" + str(i).zfill(3): "a" * 1000 for i in range(100)})

    assert result["f000"] == "a" * 1000
    assert result["f099"] == traces_redact.BUDGET_EXCEEDED_VALUE


def test_redact_detail_cuts_deep_nesting_without_raising():
    value = "end"
    for _ in range(20):
        value = {"k": value}

    result = traces_redact.redact_detail(value)

    for _ in range(traces_redact.MAX_DEPTH // 2):
        result = result["k"]
    assert traces_redact.TRUNCATED_DEPTH_VALUE in str(result)


class BrokenStr:
    def __str__(self):
        raise RuntimeError("boom")


def test_redact_detail_of_a_non_dictionary_is_empty():
    for value in (None, ["a"], "text", BrokenStr(), 3):
        assert traces_redact.redact_detail(value) == {}


def test_redact_tool_input_turns_non_finite_floats_into_none():
    assert traces_redact.redact_tool_input("Bash", {"x": float("nan")}) == {"x": None}


def test_redact_detail_keeps_a_leaf_at_exactly_the_maximum_depth():
    value = "end"
    for _ in range(traces_redact.MAX_DEPTH):
        value = {"k": value}

    result = traces_redact.redact_detail(value)

    for _ in range(traces_redact.MAX_DEPTH):
        result = result["k"]
    assert result == "end"


def test_redact_text_masks_a_jwt_and_keeps_the_surrounding_text():
    text = "token is " + JWT_TOKEN + " in the log"

    result = traces_redact.redact_text(text, INPUT_LIMIT)

    assert result == "token is " + REDACTED + " in the log"


@pytest.mark.parametrize(
    "secret",
    SLACK_TOKENS + STRIPE_KEYS + [GOOGLE_KEY, NPM_TOKEN, GITLAB_TOKEN],
)
def test_redact_text_masks_each_new_token_format(secret):
    result = traces_redact.redact_text("value " + secret + " end", INPUT_LIMIT)

    assert secret not in result
    assert result == "value " + REDACTED + " end"


def test_redact_text_masks_basic_credential_and_keeps_prefix():
    result = traces_redact.redact_text(BASIC_COMMAND, INPUT_LIMIT)

    assert "dXNlcjpwYXNz" not in result
    assert result == "curl -H 'Authorization: Basic " + REDACTED + "' https://api.example.com"


def test_redact_text_masks_basic_credential_in_lowercase():
    result = traces_redact.redact_text("authorization: basic dXNlcjpwYXNz", INPUT_LIMIT)

    assert "dXNlcjpwYXNz" not in result


@pytest.mark.parametrize("text", BENIGN_TEXTS)
def test_redact_text_leaves_benign_text_unchanged(text):
    assert traces_redact.redact_text(text, INPUT_LIMIT) == text


@pytest.mark.parametrize("hostile", [HOSTILE_JWT, HOSTILE_BASIC])
def test_redact_text_stays_within_budget_on_hostile_new_patterns(hostile):
    started = time.perf_counter()

    traces_redact.redact_text(hostile, INPUT_LIMIT)

    assert time.perf_counter() - started < PERFORMANCE_BUDGET_SECONDS


def test_redact_tool_input_masks_a_slack_token_in_a_bash_command():
    result = traces_redact.redact_tool_input("Bash", {"command": "echo " + SLACK_TOKENS[0]})

    assert SLACK_TOKENS[0] not in json.dumps(result)
