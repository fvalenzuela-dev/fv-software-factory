"""Tests of the pure experiment evaluators and the minimal schema validator."""

from typing import Any, Dict, Optional

import pytest

import claude_command
import experiment_checks

SESSION_ID = "session-1"
OTHER_SESSION_ID = "session-2"
SECRET_WORD = "kiwi-7"
ROLE = "implementer"
SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "number": {"type": "integer"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "nested": {
            "type": "object",
            "properties": {"flag": {"type": "boolean"}},
            "required": ["flag"],
        },
    },
    "required": ["answer", "number"],
}
VALID_OUTPUT = {"answer": "ok", "number": 3}


def make_result(**overrides: Any) -> claude_command.AgentResult:
    """Build an ``AgentResult`` that looks like a healthy call."""
    values: Dict[str, Any] = {
        "session_id": SESSION_ID,
        "is_error": False,
        "subtype": "success",
        "result": "OK",
        "input_tokens": 10,
        "output_tokens": 5,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "total_cost_usd": 0.01,
        "structured_output": None,
    }
    values.update(overrides)
    return claude_command.AgentResult(**values)


def test_auth_passes_with_a_non_empty_result():
    outcome = experiment_checks.evaluate_auth(make_result())

    assert outcome.status == experiment_checks.PASSED


def test_auth_fails_naming_the_subtype_on_error():
    outcome = experiment_checks.evaluate_auth(
        make_result(is_error=True, subtype="error_during_execution")
    )

    assert outcome.status == experiment_checks.FAILED
    assert "error_during_execution" in outcome.detail


@pytest.mark.parametrize("empty", [None, "", "   "])
def test_auth_is_partial_when_the_result_is_empty(empty: Optional[str]):
    outcome = experiment_checks.evaluate_auth(make_result(result=empty))

    assert outcome.status == experiment_checks.PARTIAL


def test_uid_passes_for_1000():
    assert experiment_checks.evaluate_uid("1000\n").status == experiment_checks.PASSED


def test_uid_fails_for_root_and_names_the_value():
    outcome = experiment_checks.evaluate_uid("0\n")

    assert outcome.status == experiment_checks.FAILED
    assert "0" in outcome.detail


def test_uid_fails_with_no_output():
    assert experiment_checks.evaluate_uid("").status == experiment_checks.FAILED


def test_json_output_passes_with_everything_present():
    assert experiment_checks.evaluate_json_output(make_result()).status == experiment_checks.PASSED


@pytest.mark.parametrize(
    "field,override",
    [
        ("session_id", {"session_id": ""}),
        ("input_tokens", {"input_tokens": None}),
        ("output_tokens", {"output_tokens": None}),
    ],
)
def test_json_output_fails_naming_the_missing_field(field: str, override: Dict[str, Any]):
    outcome = experiment_checks.evaluate_json_output(make_result(**override))

    assert outcome.status == experiment_checks.FAILED
    assert field in outcome.detail


def test_json_output_is_partial_when_the_cost_is_missing():
    outcome = experiment_checks.evaluate_json_output(make_result(total_cost_usd=None))

    assert outcome.status == experiment_checks.PARTIAL
    assert "total_cost_usd" in outcome.detail


def test_validate_schema_accepts_a_valid_value():
    assert experiment_checks.validate_schema(VALID_OUTPUT, SCHEMA) == []


def test_validate_schema_reports_a_missing_required_key():
    errors = experiment_checks.validate_schema({"answer": "ok"}, SCHEMA)

    assert len(errors) == 1
    assert "number" in errors[0]


def test_validate_schema_reports_a_wrong_type():
    errors = experiment_checks.validate_schema({"answer": "ok", "number": "3"}, SCHEMA)

    assert len(errors) == 1
    assert "number" in errors[0]


def test_validate_schema_does_not_accept_a_bool_as_an_integer():
    assert experiment_checks.validate_schema({"answer": "ok", "number": True}, SCHEMA)


def test_validate_schema_checks_array_items_and_nested_objects():
    value = {"answer": "ok", "number": 1, "tags": ["a", 2], "nested": {}}

    errors = experiment_checks.validate_schema(value, SCHEMA)

    assert len(errors) == 2
    assert any("tags" in error for error in errors)
    assert any("flag" in error for error in errors)


def test_validate_schema_rejects_a_non_object_root():
    assert experiment_checks.validate_schema(["not", "an", "object"], SCHEMA)


@pytest.mark.parametrize(
    "schema_type,good,bad",
    [
        ("string", "x", 1),
        ("integer", 2, 2.5),
        ("number", 2.5, "2.5"),
        ("boolean", False, 0),
        ("array", [], {}),
        ("object", {}, []),
    ],
)
def test_validate_schema_knows_each_basic_type(schema_type: str, good: Any, bad: Any):
    schema = {"type": schema_type}

    assert experiment_checks.validate_schema(good, schema) == []
    assert experiment_checks.validate_schema(bad, schema)


def test_schema_passes_with_a_valid_structured_output():
    result = make_result(structured_output=VALID_OUTPUT)

    assert experiment_checks.evaluate_schema(result, SCHEMA).status == experiment_checks.PASSED


def test_schema_fails_naming_the_missing_key():
    result = make_result(structured_output={"answer": "ok"})

    outcome = experiment_checks.evaluate_schema(result, SCHEMA)

    assert outcome.status == experiment_checks.FAILED
    assert "number" in outcome.detail


def test_schema_fails_on_a_wrong_type():
    result = make_result(structured_output={"answer": 1, "number": 3})

    outcome = experiment_checks.evaluate_schema(result, SCHEMA)

    assert outcome.status == experiment_checks.FAILED
    assert "answer" in outcome.detail


def test_schema_is_partial_when_only_the_text_result_is_valid_json():
    result = make_result(result='{"answer": "ok", "number": 3}')

    outcome = experiment_checks.evaluate_schema(result, SCHEMA)

    assert outcome.status == experiment_checks.PARTIAL


def test_schema_fails_when_there_is_no_structured_output_and_the_text_is_not_json():
    outcome = experiment_checks.evaluate_schema(make_result(result="hello"), SCHEMA)

    assert outcome.status == experiment_checks.FAILED


def test_schema_fails_when_the_call_was_an_error():
    result = make_result(is_error=True, subtype="error_during_execution", structured_output=VALID_OUTPUT)

    assert experiment_checks.evaluate_schema(result, SCHEMA).status == experiment_checks.FAILED


def test_resume_passes_with_the_same_session_and_the_word():
    first = make_result()
    second = make_result(result=f"The word is {SECRET_WORD.upper()}.")

    assert experiment_checks.evaluate_resume(first, second, SECRET_WORD).status == experiment_checks.PASSED


def test_resume_fails_when_the_word_is_missing():
    outcome = experiment_checks.evaluate_resume(
        make_result(), make_result(result="I do not know"), SECRET_WORD
    )

    assert outcome.status == experiment_checks.FAILED


def test_resume_fails_when_the_second_call_is_an_error():
    second = make_result(is_error=True, subtype="error_during_execution", result=SECRET_WORD)

    assert experiment_checks.evaluate_resume(make_result(), second, SECRET_WORD).status == experiment_checks.FAILED


def test_resume_is_partial_when_the_word_is_there_but_the_session_changed():
    second = make_result(session_id=OTHER_SESSION_ID, result=SECRET_WORD)

    outcome = experiment_checks.evaluate_resume(make_result(), second, SECRET_WORD)

    assert outcome.status == experiment_checks.PARTIAL
    assert OTHER_SESSION_ID in outcome.detail


def test_budget_passes_with_the_budget_error():
    result = make_result(is_error=True, subtype="error_max_budget_usd", result=None)

    assert experiment_checks.evaluate_budget(result).status == experiment_checks.PASSED


def test_budget_fails_with_the_note_when_the_call_finished_normally():
    outcome = experiment_checks.evaluate_budget(make_result())

    assert outcome.status == experiment_checks.FAILED
    assert experiment_checks.BUDGET_NOT_ENFORCED_NOTE in outcome.detail


def test_budget_is_partial_for_another_kind_of_error():
    result = make_result(is_error=True, subtype="error_during_execution")

    outcome = experiment_checks.evaluate_budget(result)

    assert outcome.status == experiment_checks.PARTIAL
    assert "error_during_execution" in outcome.detail


def test_agent_role_passes_when_the_answer_names_the_role():
    result = make_result(result="Implementer.")

    assert experiment_checks.evaluate_agent_role(result, ROLE).status == experiment_checks.PASSED


def test_agent_role_is_partial_when_the_answer_does_not_name_the_role():
    result = make_result(result="I am an assistant.")

    assert experiment_checks.evaluate_agent_role(result, ROLE).status == experiment_checks.PARTIAL


def test_agent_role_fails_on_error():
    result = make_result(is_error=True, subtype="error_during_execution")

    assert experiment_checks.evaluate_agent_role(result, ROLE).status == experiment_checks.FAILED


@pytest.mark.parametrize(
    "statuses,expected",
    [
        ([experiment_checks.PASSED, experiment_checks.PASSED], experiment_checks.PASSED),
        ([experiment_checks.PASSED, experiment_checks.PARTIAL], experiment_checks.PARTIAL),
        ([experiment_checks.PARTIAL, experiment_checks.FAILED, experiment_checks.PASSED], experiment_checks.FAILED),
    ],
)
def test_worst_status_picks_the_most_severe(statuses: list, expected: str):
    assert experiment_checks.worst_status(statuses) == expected


def test_validate_schema_reports_an_unsupported_schema_type():
    errors = experiment_checks.validate_schema("x", {"type": "null"})

    assert len(errors) == 1
    assert "null" in errors[0]


def test_schema_fails_when_the_text_is_valid_json_but_does_not_match_the_schema():
    result = make_result(result='{"answer": "ok"}')

    outcome = experiment_checks.evaluate_schema(result, SCHEMA)

    assert outcome.status == experiment_checks.FAILED
