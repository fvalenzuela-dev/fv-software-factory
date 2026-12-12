"""Unit tests for ``coordinator/run.py``: the command line, the order of the pieces and the exit codes.

The factories of every piece are replaced by doubles, so no ``claude``, Docker, ``board.py`` or git runs.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import board
import closing
import git_client
import pricing
import launch_steps
import run
import run_flow
import summary

ROOT = Path(__file__).resolve().parent.parent
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
JOB_ID = "campo-telefono"
BRANCH = "feature/campo-telefono"
HEAD_SHA = "0123456789abcdef0123456789abcdef01234567"


def make_outcome(result=board.RESULT_APPROVED, problems=()):
    ending = summary.RunEnding(result, None, (), 1, 0, HEAD_SHA, ())
    return closing.CloseOutcome(
        ending=ending, branch=BRANCH, summary_local=None, summary_tracked="docs/tareas/x.md", summary_commit=None,
        pushed=False, pr_url=None, board_closed=True, spent_usd=0.5, budget_usd=5.0, problems=tuple(problems),
    )


class Spies:
    """Factories that record what they received and build marker objects."""

    def __init__(self, outcome=None, flow_error=None, prices_error=None):
        self.outcome = outcome or make_outcome()
        self.flow_error = flow_error
        self.prices_error = prices_error
        self.calls = {}
        self.setup = None
        self.tools = None

    def make(self, name):
        def factory(*args, **kwargs):
            self.calls[name] = (args, kwargs)
            return SimpleNamespace(name=name)
        return factory

    def price_table(self):
        if self.prices_error is not None:
            raise self.prices_error
        return SimpleNamespace(name="table")

    def flow(self, setup, tools):
        self.setup = setup
        self.tools = tools
        if self.flow_error is not None:
            raise self.flow_error
        return self.outcome

    def factories(self):
        return run.Factories(
            board=self.make("board"), trace=self.make("trace"), meter=self.make("meter"),
            control=self.make("control"), launcher=self.make("launcher"), price_table=self.price_table,
            flow=self.flow,
        )


@pytest.fixture()
def repo(tmp_path):
    folder = tmp_path / "repo"
    folder.mkdir()
    return folder


@pytest.fixture()
def request_file(tmp_path):
    return str(REQUEST_FIXTURE)


def invoke(spies, repo, request_file, *extra):
    return run.main(["--repo", str(repo), "--request", request_file, *extra], spies.factories())


# ---------------------------------------------------------------- command line


def test_parse_args_has_the_options_of_the_cli_with_no_defaults_for_the_limits():
    args = run.parse_args(["--repo", "r", "--request", "p.json"])

    assert (args.repo, args.request) == ("r", "p.json")
    assert args.plugin_dir is None
    assert args.budget_usd is None
    assert args.agent_timeout is None
    assert args.total_timeout is None
    assert args.no_publish is False
    assert args.launcher_steps is None


def test_parse_args_reads_every_option():
    args = run.parse_args([
        "--repo", "r", "--request", "p.json", "--plugin-dir", "/factory", "--budget-usd", "1.5",
        "--agent-timeout", "60", "--total-timeout", "600", "--no-publish",
    ])

    assert args.plugin_dir == "/factory"
    assert args.budget_usd == 1.5
    assert args.agent_timeout == 60.0
    assert args.total_timeout == 600.0
    assert args.no_publish is True


@pytest.mark.parametrize("missing", [["--request", "p.json"], ["--repo", "r"]])
def test_parse_args_requires_repo_and_request(missing):
    with pytest.raises(SystemExit) as caught:
        run.parse_args(missing)

    assert caught.value.code == run.EXIT_USAGE


def test_the_script_adds_the_folders_it_needs_to_the_path():
    import sys

    for folder in ("coordinator", "board", "sandbox", os.path.join("hooks", "scripts")):
        assert str(ROOT / folder) in sys.path


# ---------------------------------------------------------------- usage errors


def test_a_missing_repo_is_a_usage_error(tmp_path, request_file, capsys):
    spies = Spies()

    code = run.main(["--repo", str(tmp_path / "no-existe"), "--request", request_file], spies.factories())

    assert code == run.EXIT_USAGE == 2
    assert run.INVALID_REPO_MESSAGE.format(repo=str(tmp_path / "no-existe")) in capsys.readouterr().err
    assert spies.setup is None


def test_an_invalid_request_is_a_usage_error_with_every_reason_and_creates_nothing(repo, tmp_path, capsys):
    bad = tmp_path / "pedido.json"
    bad.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    spies = Spies()

    code = invoke(spies, repo, str(bad))

    assert code == 2
    err = capsys.readouterr().err
    assert err.count(run.REQUEST_ERROR_MESSAGE.format(reason="")) >= 2
    assert "slug" in err
    assert os.listdir(repo) == []
    assert spies.calls == {}


def test_a_limit_from_the_cli_that_is_not_valid_is_a_usage_error(repo, request_file, capsys):
    spies = Spies()

    code = invoke(spies, repo, request_file, "--budget-usd", "0")

    assert code == 2
    assert "budget_usd" in capsys.readouterr().err
    assert spies.setup is None


def test_an_unreadable_price_table_is_a_usage_error(repo, request_file, capsys):
    spies = Spies(prices_error=pricing.PriceTableError(["tabla rota"]))

    code = invoke(spies, repo, request_file)

    assert code == 2
    assert run.PRICES_ERROR_MESSAGE.format(detail="") in capsys.readouterr().err
    assert spies.setup is None


def test_a_git_error_before_the_branch_is_a_usage_error_with_the_message(repo, request_file, capsys):
    spies = Spies(flow_error=git_client.GitError("el árbol no está limpio"))

    code = invoke(spies, repo, request_file)

    assert code == 2
    assert run.START_FAILED_MESSAGE.format(detail="el árbol no está limpio") in capsys.readouterr().err


# ---------------------------------------------------------------- the run


def test_an_accepted_run_prints_the_report_and_exits_with_zero(repo, request_file, capsys):
    spies = Spies(make_outcome())

    code = invoke(spies, repo, request_file)

    assert code == 0
    out = capsys.readouterr().out.splitlines()
    assert out == spies.outcome.report()


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (make_outcome(summary.RESULT_NOT_ACCEPTED), 1),
        (make_outcome(board.RESULT_STOPPED), 3),
        (make_outcome(board.RESULT_APPROVED, ("no se publicó",)), 4),
    ],
)
def test_the_exit_code_is_the_one_of_run_flow(repo, request_file, outcome, expected):
    assert invoke(Spies(outcome), repo, request_file) == expected == run_flow.exit_code(outcome)


def test_the_pieces_are_made_with_the_repo_and_the_job_id(repo, request_file):
    spies = Spies()

    invoke(spies, repo, request_file)

    root = os.path.abspath(str(repo))
    assert spies.calls["board"][0] == (root,)
    assert spies.calls["trace"][0] == (root, JOB_ID)
    assert spies.calls["control"][0] == (root, JOB_ID)
    meter_args = spies.calls["meter"][0]
    assert meter_args[0] == spies.setup.request.limits
    assert meter_args[1].name == "table"


def test_the_flow_setup_and_tools_have_what_the_factories_made(repo, request_file):
    spies = Spies()

    invoke(spies, repo, request_file)

    assert spies.setup == run_flow.FlowSetup(spies.setup.request, os.path.abspath(str(repo)), True)
    assert spies.setup.request.id == JOB_ID
    tools = spies.tools
    assert [tools.board.name, tools.trace.name, tools.meter.name, tools.control.name, tools.launcher.name] == [
        "board", "trace", "meter", "control", "launcher",
    ]
    assert tools.log is spies.calls["launcher"][0][3]


def test_the_launcher_gets_the_meter_the_control_the_trace_the_log_the_plugin_and_the_repo(repo, request_file):
    spies = Spies()

    invoke(spies, repo, request_file)

    args = spies.calls["launcher"][0]
    assert [args[0].name, args[1].name, args[2].name] == ["meter", "control", "trace"]
    assert args[4] == str(ROOT)
    assert args[5] == os.path.abspath(str(repo))


def test_no_publish_turns_publication_off(repo, request_file):
    spies = Spies()

    invoke(spies, repo, request_file, "--no-publish")

    assert spies.setup.publish is False


def test_the_caps_of_the_cli_reach_the_meter(repo, request_file):
    spies = Spies()

    invoke(spies, repo, request_file, "--budget-usd", "1", "--agent-timeout", "60", "--total-timeout", "600")

    limits = spies.calls["meter"][0][0]
    assert (limits.budget_usd, limits.agent_timeout_s, limits.total_timeout_s) == (1, 60, 600)


def test_the_plugin_dir_defaults_to_the_parent_of_the_coordinator_folder(repo, request_file):
    spies = Spies()

    invoke(spies, repo, request_file)

    assert spies.calls["launcher"][0][4] == run.ROOT_DIR == str(ROOT)


def test_a_given_plugin_dir_is_used(repo, request_file, tmp_path):
    spies = Spies()

    invoke(spies, repo, request_file, "--plugin-dir", str(tmp_path))

    assert spies.calls["launcher"][0][4] == str(tmp_path)


@pytest.mark.parametrize("interruption", [KeyboardInterrupt(), SystemExit(0)])
def test_an_interruption_exits_with_three_and_says_so(repo, request_file, capsys, interruption):
    spies = Spies(flow_error=interruption)

    code = invoke(spies, repo, request_file)

    assert code == run_flow.EXIT_STOPPED == 3
    assert run.INTERRUPTED_MESSAGE in capsys.readouterr().err


def test_run_exit_codes_match_the_flow():
    assert run.EXIT_USAGE == run_flow.EXIT_USAGE


# ---------------------------------------------------------------- steps measured by the launcher


class TraceSpy:
    """A trace double that records the steps of the launcher and the order against the flow."""

    def __init__(self, events):
        self.events = events
        self.steps = []

    def launcher_step(self, name, started_at, ended_at, duration_s, result):
        self.events.append("step")
        self.steps.append((name, started_at, ended_at, duration_s, result))


def spy_run(spies, repo, request_file, *extra):
    events = []
    spy = TraceSpy(events)
    original_flow = spies.flow

    def flow(setup, tools):
        events.append("flow")
        return original_flow(setup, tools)

    spies.flow = flow
    factories = spies.factories()
    factories = run.Factories(
        board=factories.board, trace=lambda *args, **kwargs: spy, meter=factories.meter,
        control=factories.control, launcher=factories.launcher, price_table=factories.price_table,
        flow=factories.flow,
    )
    code = run.main(["--repo", str(repo), "--request", request_file, *extra], factories)
    return code, spy, events


def write_steps(path, *items):
    path.write_text(json.dumps({"schema_version": 1, "steps": list(items)}), encoding="utf-8")
    return str(path)


def step_item(name="clone", duration=2.0, **changes):
    item = {
        "step": name, "started_at": "2026-12-12T10:00:00.000Z", "ended_at": "2026-12-12T10:00:02.000Z",
        "duration_s": duration, "result": "ok",
    }
    item.update(changes)
    return item


def test_parse_args_reads_the_launcher_steps_option():
    args = run.parse_args(["--repo", "r", "--request", "p.json", "--launcher-steps", "/w/steps.json"])

    assert args.launcher_steps == "/w/steps.json"


def test_a_valid_steps_file_records_every_step_before_the_flow_and_keeps_the_exit_code(repo, request_file, tmp_path):
    names = launch_steps.STEP_NAMES
    path = write_steps(tmp_path / "steps.json", *[step_item(name) for name in names])

    code, spy, events = spy_run(Spies(), repo, request_file, "--launcher-steps", path)

    assert code == 0
    assert [step[0] for step in spy.steps] == list(names)
    assert spy.steps[0] == ("snapshot", "2026-12-12T10:00:00.000Z", "2026-12-12T10:00:02.000Z", 2.0, "ok")
    assert events == ["step"] * len(names) + ["flow"]


def test_without_the_option_no_step_is_recorded(repo, request_file):
    code, spy, events = spy_run(Spies(), repo, request_file)

    assert code == 0 and spy.steps == [] and events == ["flow"]


def test_an_invalid_step_is_dropped_and_the_valid_one_is_recorded(repo, request_file, tmp_path):
    path = write_steps(
        tmp_path / "steps.json", step_item("/home/me/path"), step_item("clone", duration=-1), step_item("mkdir")
    )

    code, spy, _ = spy_run(Spies(), repo, request_file, "--launcher-steps", path)

    assert code == 0
    assert [step[0] for step in spy.steps] == ["mkdir"]


def test_a_missing_steps_file_records_nothing_and_the_run_continues(repo, request_file, tmp_path):
    code, spy, events = spy_run(Spies(), repo, request_file, "--launcher-steps", str(tmp_path / "missing.json"))

    assert code == 0 and spy.steps == [] and events == ["flow"]


def test_a_symbolic_link_as_steps_file_records_nothing(repo, request_file, tmp_path):
    real = write_steps(tmp_path / "real.json", step_item())
    link = tmp_path / "link.json"
    os.symlink(real, link)

    code, spy, _ = spy_run(Spies(), repo, request_file, "--launcher-steps", str(link))

    assert code == 0 and spy.steps == []


def test_a_steps_file_over_the_limit_records_nothing(repo, request_file, tmp_path):
    path = tmp_path / "big.json"
    path.write_text(json.dumps({"schema_version": 1, "steps": [step_item()]}) + " " * launch_steps.MAX_FILE_BYTES)

    code, spy, _ = spy_run(Spies(), repo, request_file, "--launcher-steps", str(path))

    assert code == 0 and spy.steps == []


@pytest.mark.parametrize("text", ["{ broken", '{"schema_version": 1, "steps": [{"duration_s": NaN}]}'])
def test_a_broken_steps_file_records_nothing(repo, request_file, tmp_path, text):
    path = tmp_path / "steps.json"
    path.write_text(text, encoding="utf-8")

    code, spy, _ = spy_run(Spies(), repo, request_file, "--launcher-steps", str(path))

    assert code == 0 and spy.steps == []


def test_the_exit_code_with_steps_is_the_one_of_the_flow(repo, request_file, tmp_path):
    path = write_steps(tmp_path / "steps.json", step_item())
    spies = Spies(outcome=make_outcome(result=summary.RESULT_NOT_ACCEPTED))

    code, _, _ = spy_run(spies, repo, request_file, "--launcher-steps", path)

    assert code == run_flow.EXIT_NOT_ACCEPTED


def test_a_trace_that_raises_while_recording_a_step_does_not_stop_the_run(repo, request_file, tmp_path):
    path = write_steps(tmp_path / "steps.json", step_item())
    spies = Spies()

    class Broken:
        def launcher_step(self, *args):
            raise RuntimeError("database gone")

    factories = spies.factories()
    factories = run.Factories(
        board=factories.board, trace=lambda *args, **kwargs: Broken(), meter=factories.meter,
        control=factories.control, launcher=factories.launcher, price_table=factories.price_table,
        flow=factories.flow,
    )

    code = run.main(["--repo", str(repo), "--request", request_file, "--launcher-steps", path], factories)

    assert code == 0
