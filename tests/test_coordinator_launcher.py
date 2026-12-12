"""Unit tests for ``coordinator/launcher.py``: fake runner, clock, control and trace."""

import dataclasses
import uuid
from pathlib import Path

import pytest

import claude_command
import launcher
import pricing
import request
import run_control
import run_log
import spending
from review_support import (
    PID,
    SESSION_ID,
    FakeClock,
    FakeControl,
    FakeRunner,
    FakeTrace,
    claude_output,
    process_outcome,
)

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "tests" / "fixtures" / "prices_valid.json"
PLUGIN_DIR = "/nonexistent/factory"
CWD = "/work/repo"
PROMPT = "--review this\nplease"
BUDGET = 5.0
AGENT_TIMEOUT = 600
TOTAL_TIMEOUT = 3600
NAME = "reviewer"
FULL_NAME = "fabrica:reviewer"
NEW_SESSION_ID = "123e4567-e89b-42d3-a456-426614174000"


class Setup:
    """Real meter and log around the fake runner, control and trace."""

    def __init__(
        self, outcome, budget=BUDGET, total=TOTAL_TIMEOUT, elapsed_s=0.0, before=None, error=None,
        stopped=False, new_session_id=None, plugin_dir=PLUGIN_DIR,
    ):
        self.clock = FakeClock()
        limits = request.Limits(budget_usd=budget, agent_timeout_s=AGENT_TIMEOUT, total_timeout_s=total)
        self.meter = spending.RunMeter(limits, pricing.load_price_table(str(PRICES)), clock=self.clock)
        self.control = FakeControl(stopped)
        self.trace = FakeTrace()
        self.log = run_log.RunLog()
        self.runner = FakeRunner(outcome, self.clock, elapsed_s, before, error)
        extra = {} if new_session_id is None else {"new_session_id": new_session_id}
        self.launcher = launcher.Launcher(
            self.meter, self.control, self.trace, self.log, plugin_dir, CWD,
            runner=self.runner, clock=self.clock, **extra,
        )


def ok_setup(**kwargs):
    return Setup(process_outcome(claude_output()), **kwargs)


def test_agent_id_prefixes_the_plugin_name():
    assert launcher.agent_id(NAME) == FULL_NAME


def test_launch_happy_path_runs_claude_with_the_allowance_and_registers_everything():
    setup = Setup(process_outcome(claude_output()), elapsed_s=12.5, new_session_id=lambda: NEW_SESSION_ID)
    setup.clock.now = 100.0

    result = setup.launcher.launch(NAME, PROMPT, stage=1, iteration=2)

    expected_args = claude_command.claude_args(
        FULL_NAME, PLUGIN_DIR, BUDGET, AGENT_TIMEOUT, None, None, NEW_SESSION_ID
    )
    call = setup.runner.calls[0]
    assert call["args"] == expected_args
    assert call["stdin"] == PROMPT
    assert call["cwd"] == CWD
    assert PROMPT not in call["args"]
    assert result.run.session_id == SESSION_ID
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.stop = "x"
    assert result.allowance == spending.Allowance(BUDGET, AGENT_TIMEOUT)
    assert result.stop is None
    assert result.failure is None
    assert setup.control.on_start_agents == [FULL_NAME]
    assert setup.control.started == [(FULL_NAME, PID)]
    assert setup.control.finished == 1
    assert setup.meter.charges[-1].cost_usd == 0.1
    assert setup.trace.agents == [
        {"run": result.run, "charge": setup.meter.charges[-1], "allowance": result.allowance,
         "duration_s": 12.5, "stage": 1, "iteration": 2}
    ]
    assert [(entry.actor, entry.text) for entry in setup.log.entries] == [(FULL_NAME, "terminó")]


def test_launch_without_stage_and_iteration_traces_none():
    setup = ok_setup()

    setup.launcher.launch(NAME, PROMPT)

    assert setup.trace.agents[0]["stage"] is None
    assert setup.trace.agents[0]["iteration"] is None


def test_launch_with_resume_ends_the_arguments_with_resume_and_the_session():
    setup = ok_setup()

    setup.launcher.launch(NAME, PROMPT, resume="abc")

    assert setup.runner.calls[0]["args"][-2:] == ["--resume", "abc"]


def test_launch_with_an_option_like_resume_fails_without_running_or_charging():
    setup = ok_setup()

    result = setup.launcher.launch(NAME, PROMPT, resume="-x")

    assert result.run is None
    assert result.stop is None
    assert "resume" in result.failure
    assert setup.runner.calls == []
    assert setup.meter.charges == ()
    assert setup.trace.agents == []
    assert setup.control.finished == 1
    assert [(entry.actor, entry.text) for entry in setup.log.entries] == [
        (FULL_NAME, "no se lanzó, argumento inválido: " + result.failure)
    ]


def test_launch_failure_text_is_clean_and_bounded(monkeypatch):
    hostile = "bad\x00 " * 400

    def reject(*args):
        raise ValueError(hostile)

    monkeypatch.setattr(claude_command, "claude_args", reject)
    setup = ok_setup()

    result = setup.launcher.launch(NAME, PROMPT)

    assert "\x00" not in result.failure
    assert result.failure == run_log.clean_text(hostile, 300)
    assert len(result.failure) < len(hostile)


def test_launch_with_a_stop_mark_does_not_run():
    setup = ok_setup(stopped=True)

    result = setup.launcher.launch(NAME, PROMPT)

    assert result == launcher.Launch(run=None, allowance=None, stop=run_control.STOP_EXTERNAL, failure=None)
    assert setup.runner.calls == []
    assert setup.control.finished == 0
    assert [(entry.actor, entry.text) for entry in setup.log.entries] == [
        (FULL_NAME, "no se lanzó: cortada desde fuera")
    ]


def test_launch_with_a_stop_mark_raised_during_the_agent_returns_the_run_and_the_stop():
    setup = ok_setup()
    setup.runner.before = lambda: setattr(setup.control, "stopped", True)

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.run.session_id == SESSION_ID
    assert result.stop == run_control.STOP_EXTERNAL
    assert len(setup.trace.agents) == 1


def test_launch_with_no_budget_left_does_not_run():
    setup = ok_setup(budget=0.009)

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.run is None
    assert result.allowance is None
    assert result.stop == spending.STOP_BUDGET
    assert setup.runner.calls == []
    assert [(entry.actor, entry.text) for entry in setup.log.entries] == [
        (FULL_NAME, "no se lanzó: tope de gasto")
    ]


def test_launch_with_no_time_left_does_not_run():
    setup = ok_setup(total=10)
    setup.clock.now = 10.0

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.stop == spending.STOP_TIME
    assert result.run is None
    assert setup.runner.calls == []


def test_launch_over_the_budget_returns_the_run_and_the_budget_stop():
    setup = Setup(process_outcome(claude_output(cost=BUDGET + 1)))

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.run is not None
    assert result.stop == spending.STOP_BUDGET
    assert len(setup.trace.agents) == 1


def test_launch_spending_exactly_the_budget_is_not_a_stop():
    setup = Setup(process_outcome(claude_output(cost=BUDGET)))

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.run is not None
    assert result.stop is None


def test_launch_budget_stop_wins_over_the_stop_mark():
    setup = Setup(process_outcome(claude_output(cost=BUDGET + 1)))
    setup.runner.before = lambda: setattr(setup.control, "stopped", True)

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.stop == spending.STOP_BUDGET


def test_launch_calls_agent_finished_even_if_the_runner_raises():
    setup = Setup(process_outcome(), error=RuntimeError("boom"))

    with pytest.raises(RuntimeError):
        setup.launcher.launch(NAME, PROMPT)

    assert setup.control.finished == 1
    assert setup.meter.charges == ()
    assert setup.trace.agents == []


def test_launch_with_a_process_timeout_charges_the_allowance_and_logs_the_error():
    setup = Setup(process_outcome(stdout="", returncode=124, timed_out=True), elapsed_s=700)

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.run.error == "timeout"
    assert setup.meter.charges[-1].source == spending.SOURCE_ASSUMED
    assert setup.meter.charges[-1].cost_usd == BUDGET
    assert [(entry.actor, entry.text) for entry in setup.log.entries] == [(FULL_NAME, "falló (timeout)")]


class UsageReader:
    """Double of ``read_session_usage`` that records its calls."""

    def __init__(self, usage=None):
        self.usage = usage
        self.calls = []

    def __call__(self, root, resume, started_at):
        self.calls.append((root, resume, started_at))
        return self.usage


def with_reader(outcome, reader):
    setup = Setup(outcome, elapsed_s=700)
    setup.launcher = launcher.Launcher(
        setup.meter, setup.control, setup.trace, setup.log, PLUGIN_DIR, CWD,
        runner=setup.runner, clock=setup.clock, wall_clock=lambda: "2026-12-12T10:00:00.000Z", read_usage=reader,
    )
    return setup


def test_a_run_without_result_charges_the_usage_of_its_session():
    import session_usage

    usage = session_usage.SessionUsage(0, 1_000_000, 0, 0, None)
    reader = UsageReader(usage)
    setup = with_reader(process_outcome(stdout="", returncode=124), reader)

    setup.launcher.launch(NAME, PROMPT, resume="sess-0")

    assert reader.calls == [(CWD, "sess-0", "2026-12-12T10:00:00.000Z")]
    assert setup.meter.charges[-1].source == spending.SOURCE_SESSION
    assert setup.meter.charges[-1].cost_usd == pytest.approx(30)


def test_a_run_without_result_and_without_session_usage_still_charges_the_allowance():
    reader = UsageReader(None)
    setup = with_reader(process_outcome(stdout="", returncode=124, timed_out=True), reader)

    setup.launcher.launch(NAME, PROMPT)

    assert len(reader.calls) == 1
    assert setup.meter.charges[-1].source == spending.SOURCE_ASSUMED


def test_a_run_with_a_result_does_not_read_the_session():
    reader = UsageReader()
    setup = with_reader(process_outcome(claude_output()), reader)

    setup.launcher.launch(NAME, PROMPT)

    assert reader.calls == []


def test_a_binary_that_is_missing_does_not_read_the_session():
    reader = UsageReader()
    setup = with_reader(process_outcome(stdout="", returncode=127), reader)

    setup.launcher.launch(NAME, PROMPT)

    assert reader.calls == []
    assert setup.meter.charges[-1].source == spending.SOURCE_NOT_STARTED


def test_the_default_readers_are_the_real_ones():
    import session_usage
    import traces_store

    setup = ok_setup()
    assert setup.launcher._read_usage is session_usage.read_session_usage
    assert setup.launcher._wall_clock is traces_store.utc_now_iso


def test_the_launcher_has_no_prefix_format_of_its_own():
    assert not hasattr(launcher, "PLUGIN_AGENT_FORMAT")


def test_agent_id_delegates_to_the_single_prefix_of_the_plugin():
    assert launcher.agent_id(NAME) == claude_command.plugin_agent(NAME)



def test_new_session_records_agent_start_before_the_runner_and_passes_session_id():
    seen = []
    setup = Setup(
        process_outcome(claude_output()), new_session_id=lambda: NEW_SESSION_ID,
        before=lambda: seen.append(list(setup.trace.starts)),
    )

    setup.launcher.launch(NAME, PROMPT, stage=1, iteration=2)

    expected = {"agent": FULL_NAME, "session_id": NEW_SESSION_ID, "stage": 1, "iteration": 2}
    assert seen == [[expected]]
    args = setup.runner.calls[0]["args"]
    assert args[args.index("--session-id") + 1] == NEW_SESSION_ID
    assert "--resume" not in args


def test_resume_records_agent_start_with_the_resumed_id_and_no_session_id():
    setup = Setup(process_outcome(claude_output()), new_session_id=lambda: NEW_SESSION_ID)

    setup.launcher.launch(NAME, PROMPT, resume=SESSION_ID, stage=1, iteration=3)

    assert setup.trace.starts == [
        {"agent": FULL_NAME, "session_id": SESSION_ID, "stage": 1, "iteration": 3}
    ]
    args = setup.runner.calls[0]["args"]
    assert "--session-id" not in args
    assert args[args.index("--resume") + 1] == SESSION_ID


def write_agent(plugin_dir: Path, name: str, text: str) -> None:
    folder = plugin_dir / "agents"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.md").write_text(text, encoding="utf-8")


def test_launch_records_the_model_declared_in_the_frontmatter_of_the_agent(tmp_path):
    write_agent(tmp_path, NAME, "---\nname: reviewer\ndescription: x\nmodel: sonnet\n---\n\nBody model: opus\n")
    setup = ok_setup(plugin_dir=str(tmp_path), new_session_id=lambda: NEW_SESSION_ID)

    setup.launcher.launch(NAME, PROMPT, stage=1, iteration=1)

    assert setup.trace.starts == [
        {"agent": FULL_NAME, "session_id": NEW_SESSION_ID, "stage": 1, "iteration": 1, "model": "sonnet"}
    ]


def test_launch_without_a_definition_file_records_no_model_and_still_launches(tmp_path):
    setup = ok_setup(plugin_dir=str(tmp_path))

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.run is not None
    assert "model" not in setup.trace.starts[0]


@pytest.mark.parametrize(
    "text",
    ["---\nname: reviewer\n---\nBody\n", "no frontmatter\nmodel: sonnet\n", "---\nmodel:\n---\n", "---\nmodel: sonnet\n"],
    ids=["no-model", "no-frontmatter", "empty-model", "unclosed-frontmatter"],
)
def test_launch_records_no_model_when_the_frontmatter_has_none(tmp_path, text):
    write_agent(tmp_path, NAME, text)
    setup = ok_setup(plugin_dir=str(tmp_path))

    result = setup.launcher.launch(NAME, PROMPT)

    assert result.run is not None
    assert "model" not in setup.trace.starts[0]


def test_agent_model_reads_only_the_model_line_of_the_frontmatter(tmp_path):
    write_agent(tmp_path, NAME, "---\nname: reviewer\nmodel: opus\ntools: Read\n---\nmodel: haiku\n")

    assert launcher.agent_model(str(tmp_path), NAME) == "opus"
    assert launcher.agent_model(str(tmp_path), "missing") is None


def test_default_session_id_is_a_fresh_uuid_each_launch():
    setup = ok_setup()

    setup.launcher.launch(NAME, PROMPT)
    setup.launcher.launch(NAME, PROMPT)

    first, second = (start["session_id"] for start in setup.trace.starts)
    assert first != second
    assert str(uuid.UUID(first)) == first


def test_stopped_launch_leaves_no_agent_start():
    setup = ok_setup(stopped=True)

    setup.launcher.launch(NAME, PROMPT)

    assert setup.trace.starts == []
    assert setup.runner.calls == []


def test_launch_without_allowance_leaves_no_agent_start():
    setup = ok_setup(budget=0.001)

    setup.launcher.launch(NAME, PROMPT)

    assert setup.trace.starts == []
