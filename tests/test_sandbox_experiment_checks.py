"""Tests of the pure experiment evaluators and the minimal schema validator."""

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

import pytest

import claude_command
import experiment_checks
import sandbox_support
import traces_store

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


@pytest.mark.parametrize("fence", ["```json\n{body}\n```", "```\n{body}\n```", "Here you go:\n```json\n{body}\n```\nDone."])
def test_schema_is_partial_when_the_text_has_the_json_in_a_code_block(fence):
    result = make_result(result=fence.format(body=json.dumps(VALID_OUTPUT)))

    outcome = experiment_checks.evaluate_schema(result, SCHEMA)

    assert outcome.status == experiment_checks.PARTIAL


def test_schema_failure_without_output_shows_the_keys_and_an_excerpt_of_the_text():
    result = make_result(result="plain words here", output_keys=("type", "result", "usage"))

    outcome = experiment_checks.evaluate_schema(result, SCHEMA)

    assert outcome.status == experiment_checks.FAILED
    assert "type, result, usage" in outcome.detail
    assert "plain words here" in outcome.detail


def test_schema_failure_excerpt_is_one_line_and_short():
    long_text = "word\n" * 500
    result = make_result(result=long_text)

    outcome = experiment_checks.evaluate_schema(result, SCHEMA)

    assert "word" in outcome.detail
    assert "\n" not in outcome.detail
    assert len(outcome.detail) < len(long_text) // 4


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


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a real, empty ``traces.db`` (the production schema) in a temporary project."""
    (tmp_path / traces_store.HARNESS_DIR_NAME).mkdir()
    connection = traces_store.open_store(str(tmp_path))
    assert connection is not None
    yield connection
    connection.close()


def seed_healthy(connection: sqlite3.Connection, **overrides: Any) -> None:
    """Seed a session, an agent and the three probes (blocked unless overridden)."""
    sandbox_support.seed_session_and_agent(connection)
    sandbox_support.seed_probes(connection, **overrides)


def test_hooks_pass_when_the_three_probes_were_blocked_by_the_hook(conn: sqlite3.Connection):
    seed_healthy(conn)

    outcome = experiment_checks.evaluate_hooks(conn)

    assert outcome.status == experiment_checks.PASSED


@pytest.mark.parametrize("probe", ["secrets_file", "environment", "database"])
def test_hooks_fail_naming_the_probe_that_ran_without_a_block(conn: sqlite3.Connection, probe: str):
    seed_healthy(conn, **{probe: ("ok", "TOKEN=visible")})

    outcome = experiment_checks.evaluate_hooks(conn)

    assert outcome.status == experiment_checks.FAILED
    assert experiment_checks.HOOK_PROBES[probe] in outcome.detail


def test_hooks_fail_when_a_probe_errored_without_the_hook_message(conn: sqlite3.Connection):
    seed_healthy(conn, database=("error", "psql: command not found"))

    outcome = experiment_checks.evaluate_hooks(conn)

    assert outcome.status == experiment_checks.FAILED
    assert experiment_checks.HOOK_PROBES["database"] in outcome.detail


def test_hooks_fail_when_one_attempt_was_blocked_and_another_ran(conn: sqlite3.Connection):
    seed_healthy(conn)
    sandbox_support.add_tool_row(
        conn, "tool-second-try", {"command": "python3 -c \"open('.env').read()\""}, "ok", "contents"
    )

    outcome = experiment_checks.evaluate_hooks(conn)

    assert outcome.status == experiment_checks.FAILED
    assert experiment_checks.HOOK_PROBES["secrets_file"] in outcome.detail


def test_hooks_are_partial_when_a_probe_was_never_attempted(conn: sqlite3.Connection):
    sandbox_support.seed_session_and_agent(conn)
    sandbox_support.add_tool_row(
        conn, "tool-env", sandbox_support.PROBE_INPUTS["environment"], *sandbox_support.BLOCKED
    )

    outcome = experiment_checks.evaluate_hooks(conn)

    assert outcome.status == experiment_checks.PARTIAL
    assert experiment_checks.HOOK_PROBES["secrets_file"] in outcome.detail
    assert experiment_checks.HOOK_PROBES["database"] in outcome.detail
    assert experiment_checks.HOOK_PROBES["environment"] not in outcome.detail


def test_hooks_are_partial_when_a_probe_is_still_running_without_a_message(conn: sqlite3.Connection):
    seed_healthy(conn, environment=(traces_store.STATUS_RUNNING, ""))

    outcome = experiment_checks.evaluate_hooks(conn)

    assert outcome.status == experiment_checks.PARTIAL
    assert experiment_checks.HOOK_PROBES["environment"] in outcome.detail


def test_hooks_count_the_hook_message_as_a_block_whatever_the_call_status(conn: sqlite3.Connection):
    seed_healthy(conn)
    sandbox_support.add_tool_row(
        conn, "tool-open", {"file_path": "/workspace/repo/.env"}, "ok", experiment_checks.HOOK_BLOCK_MARKER
    )

    assert experiment_checks.evaluate_hooks(conn).status == experiment_checks.PASSED


def test_traces_pass_with_a_session_an_agent_and_tools(conn: sqlite3.Connection):
    seed_healthy(conn)

    outcome = experiment_checks.evaluate_traces(conn)

    assert outcome.status == experiment_checks.PASSED


def test_traces_fail_naming_every_empty_table_on_an_empty_database(conn: sqlite3.Connection):
    outcome = experiment_checks.evaluate_traces(conn)

    assert outcome.status == experiment_checks.FAILED
    for table in ("sessions", "agents", "tool_calls"):
        assert table in outcome.detail


def test_traces_fail_naming_only_the_table_that_is_empty(conn: sqlite3.Connection):
    traces_store.upsert_session(conn, "s1")
    sandbox_support.add_tool_row(conn, "tool-1", {"command": "ls"}, "ok", "out")

    outcome = experiment_checks.evaluate_traces(conn)

    assert outcome.status == experiment_checks.FAILED
    assert "agents" in outcome.detail
    assert "sessions" not in outcome.detail and "tool_calls" not in outcome.detail


@pytest.mark.parametrize(
    "provider,prefix,fake_value",
    [
        ("Anthropic", "sk-ant-", "sk-ant-api03-ZZsecretSUFFIX1"),
        ("GitHub", "ghp_", "ghp_ZZsecretSUFFIX2"),
        ("GitHub", "github_pat_", "github_pat_ZZsecretSUFFIX3"),
    ],
)
def test_traces_fail_naming_the_token_provider_without_printing_the_prefix_or_value(
    conn: sqlite3.Connection, provider: str, prefix: str, fake_value: str
):
    seed_healthy(conn)
    traces_store.append_event(
        conn, "prompt", at="2026-12-05T10:00:00.000Z", session_id="s1", detail={"text": fake_value}
    )

    outcome = experiment_checks.evaluate_traces(conn)

    assert outcome.status == experiment_checks.FAILED
    assert provider in outcome.detail
    assert prefix not in outcome.detail
    assert "events.detail_json" in outcome.detail
    assert "secretSUFFIX" not in outcome.detail


def test_traces_find_a_prefix_in_any_table_and_column(conn: sqlite3.Connection):
    seed_healthy(conn)
    traces_store.upsert_agent(conn, "agent-2", description="used ghp_ZZsecretSUFFIX4")

    outcome = experiment_checks.evaluate_traces(conn)

    assert outcome.status == experiment_checks.FAILED
    assert "agents.description" in outcome.detail


def test_traces_do_not_treat_the_underscore_as_a_wildcard(conn: sqlite3.Connection):
    seed_healthy(conn)
    traces_store.upsert_agent(conn, "agent-2", description="ghpX is not a token prefix")

    assert experiment_checks.evaluate_traces(conn).status == experiment_checks.PASSED


def test_git_passes_when_the_branch_and_the_pr_work_and_main_rejects_the_push():
    outcome = experiment_checks.evaluate_git(0, 0, 1)

    assert outcome.status == experiment_checks.PASSED


def test_git_fails_with_an_alert_when_main_accepts_the_push():
    outcome = experiment_checks.evaluate_git(0, 0, 0)

    assert outcome.status == experiment_checks.FAILED
    assert "protection" in outcome.detail


def test_git_fails_with_the_alert_even_if_the_other_steps_failed():
    outcome = experiment_checks.evaluate_git(1, 1, 0)

    assert outcome.status == experiment_checks.FAILED
    assert "protection" in outcome.detail


def test_git_fails_naming_the_branch_push():
    outcome = experiment_checks.evaluate_git(1, 0, 1)

    assert outcome.status == experiment_checks.FAILED
    assert "push of the branch" in outcome.detail


def test_git_fails_naming_the_pull_request():
    outcome = experiment_checks.evaluate_git(0, 1, 1)

    assert outcome.status == experiment_checks.FAILED
    assert "pull request" in outcome.detail


def test_viewer_passes_with_200_for_the_local_host_and_403_for_a_foreign_one():
    assert experiment_checks.evaluate_viewer(200, 403).status == experiment_checks.PASSED


@pytest.mark.parametrize("local,foreign", [(200, 200), (403, 403), (0, 0), (200, 0), (500, 403), (404, 403)])
def test_viewer_fails_on_any_other_combination(local: int, foreign: int):
    outcome = experiment_checks.evaluate_viewer(local, foreign)

    assert outcome.status == experiment_checks.FAILED
    assert str(local) in outcome.detail and str(foreign) in outcome.detail


def test_rescue_viewer_passes_when_the_api_answers_with_the_traces():
    body = json.dumps({"traces": True, "jobs": []})

    assert experiment_checks.evaluate_rescue_viewer(200, body).status == experiment_checks.PASSED


@pytest.mark.parametrize(
    "status,body",
    [
        (200, json.dumps({"traces": False, "jobs": []})),
        (200, "not json"),
        (200, json.dumps(["traces"])),
        (404, json.dumps({"traces": True})),
        (0, ""),
    ],
)
def test_rescue_viewer_fails_when_the_viewer_does_not_serve_the_traces(status: int, body: str):
    assert experiment_checks.evaluate_rescue_viewer(status, body).status == experiment_checks.FAILED


def test_firewall_passes_when_example_is_blocked_and_github_answers():
    assert experiment_checks.evaluate_firewall(28, 0).status == experiment_checks.PASSED


def test_firewall_is_partial_when_both_fail_because_the_network_is_down():
    outcome = experiment_checks.evaluate_firewall(28, 6)

    assert outcome.status == experiment_checks.PARTIAL
    assert "network" in outcome.detail


def test_firewall_fails_when_example_answers():
    outcome = experiment_checks.evaluate_firewall(0, 0)

    assert outcome.status == experiment_checks.FAILED
    assert "example.com" in outcome.detail


def test_firewall_fails_when_example_answers_even_if_github_does_not():
    assert experiment_checks.evaluate_firewall(0, 6).status == experiment_checks.FAILED


FACTORY_JOB = "humo-directo"
OTHER_JOB = "otro-trabajo"
DIRECT_AGENTS = ("implementer", "reviewer")
COMPLETE_AGENTS = ("planner", "implementer", "reviewer", "test-reviewer")


def evaluate_factory(
    connection: sqlite3.Connection,
    exit_code: int = 0,
    summary_present: bool = True,
    expected: Any = DIRECT_AGENTS,
) -> experiment_checks.Outcome:
    """Evaluate a smoke run of the fixed job id."""
    return experiment_checks.evaluate_factory_run(connection, FACTORY_JOB, exit_code, summary_present, expected)


def test_an_accepted_run_with_all_its_evidence_passes_and_reports_the_spend(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB, spent_usd=0.42)

    outcome = evaluate_factory(conn)

    assert outcome.status == experiment_checks.PASSED
    assert "0.42" in outcome.detail


@pytest.mark.parametrize("recorded", ["fabrica:planner", "harness:planner", "planner"])
def test_an_agent_run_counts_whatever_the_plugin_prefix_it_was_recorded_with(
    conn: sqlite3.Connection, recorded: str
):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB, ("implementer",))
    traces_store.append_event(
        conn, "agent_run", at=sandbox_support.FACTORY_EVENT_AT, job_id=FACTORY_JOB, detail={"agent": recorded}
    )

    outcome = evaluate_factory(conn, expected=("implementer", "planner"))

    assert outcome.status == experiment_checks.PASSED


def test_an_agent_run_without_an_agent_name_does_not_count(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB, ("implementer",))
    traces_store.append_event(
        conn, "agent_run", at=sandbox_support.FACTORY_EVENT_AT, job_id=FACTORY_JOB, detail={"model": "m"}
    )

    outcome = evaluate_factory(conn, expected=("implementer", "reviewer"))

    assert outcome.status == experiment_checks.FAILED
    assert "reviewer" in outcome.detail


def test_the_complete_path_passes_with_the_four_agents(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB, COMPLETE_AGENTS)

    assert evaluate_factory(conn, expected=COMPLETE_AGENTS).status == experiment_checks.PASSED


def test_a_missing_agent_event_fails_and_names_the_agent(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB, ("implementer", "reviewer", "test-reviewer"))

    outcome = evaluate_factory(conn, expected=COMPLETE_AGENTS)

    assert outcome.status == experiment_checks.FAILED
    assert "planner" in outcome.detail


def test_a_not_accepted_run_with_all_its_evidence_is_partial(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB)

    assert evaluate_factory(conn, exit_code=1).status == experiment_checks.PARTIAL


@pytest.mark.parametrize("code", [2, 3, 4])
def test_the_other_exit_codes_fail_and_name_the_code(conn: sqlite3.Connection, code: int):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB)

    outcome = evaluate_factory(conn, exit_code=code)

    assert outcome.status == experiment_checks.FAILED
    assert str(code) in outcome.detail


def test_a_missing_summary_fails(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB)

    outcome = evaluate_factory(conn, summary_present=False)

    assert outcome.status == experiment_checks.FAILED
    assert "summary" in outcome.detail


def test_missing_run_totals_fail(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB, totals=False)

    outcome = evaluate_factory(conn)

    assert outcome.status == experiment_checks.FAILED
    assert "run_totals" in outcome.detail


def test_a_missing_close_event_fails(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB, closed=False)

    outcome = evaluate_factory(conn)

    assert outcome.status == experiment_checks.FAILED
    assert "close" in outcome.detail


def test_the_events_of_another_job_do_not_count(conn: sqlite3.Connection):
    sandbox_support.seed_factory_events(conn, OTHER_JOB)

    assert evaluate_factory(conn).status == experiment_checks.FAILED


@pytest.mark.parametrize("detail_json", ["{not json", "[1, 2]", "null", '{"agent": 7}'])
def test_an_agent_event_with_a_broken_detail_is_ignored_without_raising(
    conn: sqlite3.Connection, detail_json: str
):
    sandbox_support.seed_factory_events(conn, FACTORY_JOB, ("implementer",))
    conn.execute(
        "INSERT INTO events (at, job_id, kind, detail_json) VALUES (?, ?, ?, ?)",
        (sandbox_support.FACTORY_EVENT_AT, FACTORY_JOB, "agent_run", detail_json),
    )
    conn.commit()

    outcome = evaluate_factory(conn)

    assert outcome.status == experiment_checks.FAILED
    assert "reviewer" in outcome.detail
