"""Unit tests for ``run_agent`` with a fake process runner (no ``claude`` runs)."""

import json
from typing import Any, Dict, List

import pytest

import agent_runner
import claude_command
import process_runner

AGENT = "harness:implementer"
PLUGIN_DIR = "/factory"
CWD = "/work/repo"
PROMPT = "--do the thing\nplease"
BUDGET_USD = 0.5
TIMEOUT_S = 600
MODEL = "claude-opus-test"
PID = 4321

GOOD_OUTPUT: Dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "Done",
    "session_id": "sess-9",
    "total_cost_usd": 0.07,
    "usage": {
        "input_tokens": 11,
        "output_tokens": 22,
        "cache_read_input_tokens": 33,
        "cache_creation_input_tokens": 44,
    },
    "modelUsage": {
        MODEL: {"inputTokens": 11, "outputTokens": 22, "costUSD": 0.07},
    },
}


class FakeRunner:
    """Process runner double that records its calls and returns a fixed outcome."""

    def __init__(self, outcome: process_runner.ProcessOutcome) -> None:
        self.outcome = outcome
        self.calls: List[Dict[str, Any]] = []

    def __call__(self, args, **kwargs) -> process_runner.ProcessOutcome:
        self.calls.append({"args": list(args), **kwargs})
        return self.outcome


def outcome(
    stdout: str = "",
    returncode: int = 0,
    timed_out: bool = False,
    stderr: str = "",
) -> process_runner.ProcessOutcome:
    return process_runner.ProcessOutcome(
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        pid=PID,
        timed_out=timed_out,
    )


def launch(runner: FakeRunner, **overrides: Any) -> agent_runner.AgentRun:
    options: Dict[str, Any] = dict(
        agent=AGENT,
        prompt=PROMPT,
        cwd=CWD,
        plugin_dir=PLUGIN_DIR,
        budget_usd=BUDGET_USD,
        timeout_s=TIMEOUT_S,
        runner=runner,
    )
    options.update(overrides)
    return agent_runner.run_agent(**options)


def test_run_agent_happy_path_returns_session_tokens_cost_and_model():
    runner = FakeRunner(outcome(json.dumps(GOOD_OUTPUT)))

    run = launch(runner)

    assert run.error is None
    assert run.agent == AGENT
    assert run.pid == PID
    assert run.returncode == 0
    assert run.timed_out is False
    assert run.session_id == "sess-9"
    assert run.total_cost_usd == 0.07
    assert run.input_tokens == 11
    assert run.output_tokens == 22
    assert run.cache_read_tokens == 33
    assert run.cache_write_tokens == 44
    assert run.model == MODEL
    assert [item.model for item in run.model_usage] == [MODEL]


def test_run_agent_reuses_claude_args_and_passes_prompt_cwd_and_timeout():
    runner = FakeRunner(outcome(json.dumps(GOOD_OUTPUT)))

    launch(runner)

    call = runner.calls[0]
    assert call["args"] == claude_command.claude_args(
        AGENT, PLUGIN_DIR, BUDGET_USD, TIMEOUT_S, None, None
    )
    assert call["stdin"] == PROMPT
    assert call["cwd"] == CWD
    assert call["timeout_s"] == claude_command.host_timeout(TIMEOUT_S)


def test_run_agent_resume_and_json_schema_reach_the_command():
    schema = {"type": "object"}
    runner = FakeRunner(outcome(json.dumps(GOOD_OUTPUT)))

    launch(runner, resume="abc", json_schema=schema)

    args = runner.calls[0]["args"]
    assert args[-2:] == ["--resume", "abc"]
    assert "--json-schema" in args


def test_run_agent_never_puts_the_prompt_in_the_arguments():
    runner = FakeRunner(outcome(json.dumps(GOOD_OUTPUT)))

    launch(runner)

    assert all(PROMPT not in argument for argument in runner.calls[0]["args"])
    assert PROMPT not in runner.calls[0]["args"]


def test_run_agent_error_result_with_nonzero_exit_keeps_its_cost():
    data = {**GOOD_OUTPUT, "is_error": True, "subtype": "error_max_budget_usd"}
    runner = FakeRunner(outcome(json.dumps(data), returncode=1))

    run = launch(runner)

    assert run.error is None
    assert run.returncode == 1
    assert run.result is not None
    assert run.result.is_error is True
    assert run.total_cost_usd == 0.07


@pytest.mark.parametrize(
    "stdout",
    ["Leaked secret text, not JSON", json.dumps({"no": "session"})],
)
def test_run_agent_unreadable_output_sets_error_without_copying_output(stdout):
    runner = FakeRunner(outcome(stdout, returncode=2, stderr="stderr leak"))

    run = launch(runner)

    assert run.result is None
    assert run.error == agent_runner.ERROR_UNREADABLE_OUTPUT
    assert run.returncode == 2
    assert "Leaked" not in run.error
    assert "stderr leak" not in run.error
    assert run.session_id is None
    assert run.model is None


def test_run_agent_timeout_sets_error_even_with_partial_output():
    runner = FakeRunner(
        outcome(json.dumps(GOOD_OUTPUT), returncode=-15, timed_out=True)
    )

    run = launch(runner)

    assert run.error == agent_runner.ERROR_TIMEOUT
    assert run.timed_out is True
    assert run.result is None


def test_the_inner_timeout_exit_code_is_the_one_of_timeout_command():
    assert claude_command.TIMEOUT_EXIT_CODE == 124


def test_run_agent_inner_timeout_code_with_unreadable_output_is_a_timeout():
    runner = FakeRunner(outcome("", returncode=124))

    run = launch(runner)

    assert run.error == agent_runner.ERROR_TIMEOUT
    assert run.timed_out is False
    assert run.result is None


def test_run_agent_inner_timeout_code_with_readable_json_keeps_the_result():
    runner = FakeRunner(outcome(json.dumps(GOOD_OUTPUT), returncode=124))

    run = launch(runner)

    assert run.error is None
    assert run.session_id == "sess-9"


def test_run_agent_missing_binary_sets_error():
    runner = FakeRunner(
        outcome("", returncode=process_runner.COMMAND_NOT_FOUND_CODE)
    )

    run = launch(runner)

    assert run.error == agent_runner.ERROR_BINARY_MISSING
    assert run.result is None


def test_run_agent_passes_on_start_unchanged_to_the_runner():
    def on_start(pid: int) -> None:
        pass

    runner = FakeRunner(outcome(json.dumps(GOOD_OUTPUT)))

    launch(runner, on_start=on_start)

    assert runner.calls[0]["on_start"] is on_start


@pytest.mark.parametrize(
    "overrides", [{"budget_usd": 0}, {"agent": ""}, {"timeout_s": 0}]
)
def test_run_agent_rejects_invalid_arguments_without_running(overrides):
    runner = FakeRunner(outcome(json.dumps(GOOD_OUTPUT)))

    with pytest.raises(ValueError):
        launch(runner, **overrides)

    assert runner.calls == []


def test_run_agent_default_runner_is_run_process():
    signature_default = agent_runner.run_agent.__kwdefaults__["runner"]

    assert signature_default is process_runner.run_process


def test_run_agent_session_id_reaches_the_command():
    session_id = "123e4567-e89b-42d3-a456-426614174000"
    runner = FakeRunner(outcome(json.dumps(GOOD_OUTPUT)))

    launch(runner, session_id=session_id)

    args = runner.calls[0]["args"]
    assert args[args.index("--session-id") + 1] == session_id
    assert "--resume" not in args


def test_run_agent_exposes_the_context_window_of_the_main_model():
    output = {**GOOD_OUTPUT, "modelUsage": {MODEL: {"costUSD": 0.07, "contextWindow": 1000000}}}

    run = launch(FakeRunner(outcome(json.dumps(output))))

    assert run.context_window == 1000000


def test_run_agent_without_result_has_no_context_window():
    run = launch(FakeRunner(outcome("not json")))

    assert run.context_window is None
