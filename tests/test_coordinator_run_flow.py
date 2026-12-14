"""Unit tests for ``coordinator/run_flow.py``: the order of the run, the closing that always happens and the exit codes.

The planning phase, the review cycle and ``close_run`` are replaced by doubles that record what they
received, so each test reads what ``run_flow`` decided; one test runs the real ``close_run``.
"""

import dataclasses
import json
import re
from pathlib import Path

import pytest

import base_suite
import board
import closing
import evidence
import git_client
import pricing
import planning
import process_runner
import request
import review_cycle
import review_round
import run_control
import run_flow
import run_log
import spending
import summary
from review_support import FakeBackgroundSuite, FakeBoard, FakeClock, FakeControl, FakeGit, FakeTrace, PublishRunner, board_error

ROOT = Path(__file__).resolve().parent.parent
REQUEST_FIXTURE = ROOT / "tests" / "fixtures" / "request_valid.json"
PRICES = ROOT / "tests" / "fixtures" / "prices_valid.json"
BRANCH = "feature/campo-telefono"
OWN_REF = "refs/heads/" + BRANCH
MAIN = "main"
BASE_SHA = "e7fed296efb88aeeaa3f3c6194033c7edf5da91b"
HEAD_SHA = "0123456789abcdef0123456789abcdef01234567"
TIP_SHA = "9999999999999999999999999999999999999999"
PLAN_PATH = "/repo/.harness/planes/campo-telefono-20261208.json"
DIGEST = "digest-before"
PLUGIN_DIR = "/factory"
CRITICAL_PLAN = planning.Plan(
    path=PLAN_PATH, stage_name="Validar el correo", files=("src/a.py", "src/b.py"), tdd=True, critical=True,
    verification=("python -m pytest",), blockers=(),
)
APPROVED_CYCLE = review_cycle.CycleOutcome(board.RESULT_APPROVED, None, (), 1, 0, HEAD_SHA, None)


@pytest.fixture(autouse=True)
def quiet_base_suite(monkeypatch):
    """Keep the complete path from starting a real measure thread; ``background`` replaces it when a test looks at it."""
    monkeypatch.setattr(base_suite, "BackgroundSuite", lambda *args: FakeBackgroundSuite())


def make_request(path="completo", correction=False):
    data = json.loads(REQUEST_FIXTURE.read_text(encoding="utf-8"))
    data["path"] = path
    if correction:
        data.update(slug="campo-telefono-c1", continue_branch=BRANCH)
    return request.parse_request(data)


def make_outcome(ending, problems=()):
    return closing.CloseOutcome(
        ending=ending, branch=BRANCH, summary_local=None, summary_tracked=None, summary_commit=None,
        pushed=False, pr_url=None, board_closed=True, spent_usd=0.0, budget_usd=5.0, problems=tuple(problems),
    )


class JournalBoard(FakeBoard):
    """Board double that writes ``job_start`` in the shared journal."""

    def __init__(self, root, journal):
        super().__init__(root)
        self.journal = journal

    def job_start(self, job_id, title, path, branch, plan=None, stages=()):
        self.journal.append("job_start")
        super().job_start(job_id, title, path, branch, plan, stages)


class JournalGit(FakeGit):
    """Git double with ``start_branch`` that writes ``snapshot`` and ``start_branch`` in the shared journal."""

    def __init__(self, current, journal):
        super().__init__(current)
        self.journal = journal
        self.start_error = None
        self.started = []

    def snapshot(self, root):
        self.journal.append("snapshot")
        return super().snapshot(root)

    def start_branch(self, root, branch):
        self.journal.append("start_branch")
        self.started.append((root, branch))
        if self.start_error is not None:
            raise self.start_error
        return git_client.BranchStart(branch, BASE_SHA)

    def continue_branch(self, root, branch):
        self.journal.append("continue_branch")
        self.started.append((root, branch))
        if self.start_error is not None:
            raise self.start_error
        return git_client.BranchStart(branch, TIP_SHA)


class JournalControl(FakeControl):
    """Control double with ``begin`` and ``end`` that write in the shared journal."""

    def __init__(self, journal):
        super().__init__()
        self.journal = journal
        self.begin_error = None
        self.ends = 0

    def begin(self):
        self.journal.append("begin")
        if self.begin_error is not None:
            raise self.begin_error

    def end(self):
        self.journal.append("end")
        self.ends += 1


class Flow:
    """``run_flow`` with doubles for every border and for the three big pieces."""

    def __init__(self, tmp_path, path="completo", plan=CRITICAL_PLAN, planning_ending=None, cycle_outcome=APPROVED_CYCLE,
                 publish=True, correction=False):
        self.journal = []
        self.root = str(tmp_path / "repo")
        self.request = make_request(path, correction)
        self.setup = run_flow.FlowSetup(self.request, self.root, publish)
        self.planning_calls = []
        self.cycle_calls = []
        self.close_calls = []
        self.planning_result = planning.PlanningOutcome(plan, PLAN_PATH, planning_ending)
        if planning_ending is not None:
            self.planning_result = planning.PlanningOutcome(None, None, planning_ending)
        self.cycle_outcome = cycle_outcome
        self.cycle_error = None
        self.planning_error = None
        self.close_error = None
        self.close_problems = ()
        self.git = JournalGit(
            git_client.RepoSnapshot(HEAD_SHA, MAIN, {"refs/heads/main": HEAD_SHA}, "config-digest"), self.journal
        )
        self.board = JournalBoard(self.root, self.journal)
        self.control = JournalControl(self.journal)
        self.trace = FakeTrace()
        self.log = run_log.RunLog()
        limits = self.request.limits
        self.meter = spending.RunMeter(limits, pricing.load_price_table(str(PRICES)), clock=FakeClock())
        self.runner = PublishRunner()
        self.launcher = object()
        self.suite = lambda *args: None
        self.red_green = lambda *args: None
        self.tools = run_flow.FlowTools(
            board=self.board, trace=self.trace, meter=self.meter, control=self.control, log=self.log,
            launcher=self.launcher, git=self.git, runner=self.runner, measure_suite=self.suite,
            red_green_evidence=self.red_green, today=lambda: "20261208",
            planning=self.fake_planning, cycle=self.fake_cycle, close=self.fake_close,
        )

    def fake_planning(self, request_, base_sha, tools, today):
        self.journal.append("planning")
        self.planning_calls.append((request_, base_sha, tools, today))
        if self.planning_error is not None:
            raise self.planning_error
        return self.planning_result

    def fake_cycle(self, setup, tools):
        self.journal.append("cycle")
        self.cycle_calls.append((setup, tools))
        if self.cycle_error is not None:
            raise self.cycle_error
        return self.cycle_outcome

    def fake_close(self, setup, ending, tools):
        self.journal.append("close")
        self.close_calls.append((setup, ending, tools))
        if self.close_error is not None:
            raise self.close_error
        return make_outcome(ending, self.close_problems)

    def run(self):
        return run_flow.run_flow(self.setup, self.tools)

    def close_setup(self):
        return self.close_calls[0][0]

    def close_ending(self):
        return self.close_calls[0][1]


# ---------------------------------------------------------------- constants and defaults


def test_flow_dataclasses_are_frozen(tmp_path):
    flow = Flow(tmp_path)

    with pytest.raises(dataclasses.FrozenInstanceError):
        flow.setup.publish = False
    with pytest.raises(dataclasses.FrozenInstanceError):
        flow.tools.board = None


def test_flow_tools_default_to_the_real_pieces():
    tools = run_flow.FlowTools(None, None, None, None, None, None)

    assert tools.measure_suite is evidence.measure_suite
    assert tools.red_green_evidence is evidence.red_green_evidence
    assert tools.git is git_client
    assert tools.runner is process_runner.run_process
    assert tools.planning is planning.run_planning
    assert tools.cycle is review_cycle.run_review_cycle
    assert tools.close is closing.close_run


def test_default_today_is_eight_digits():
    assert re.fullmatch(r"\d{8}", run_flow.default_today())


def test_reason_constants_are_the_ones_of_summary():
    assert run_flow.REASON_SETUP_FAILED == summary.REASON_SETUP_FAILED == "setup_failed"
    assert run_flow.REASON_FLOW_ERROR == summary.REASON_FLOW_ERROR == "flow_error"
    assert run_flow.INTERRUPTED == summary.INTERRUPTED == "interrumpida"


def test_exit_codes_are_the_documented_ones():
    assert (run_flow.EXIT_OK, run_flow.EXIT_NOT_ACCEPTED, run_flow.EXIT_USAGE, run_flow.EXIT_STOPPED,
            run_flow.EXIT_PROBLEMS) == (0, 1, 2, 3, 4)


# ---------------------------------------------------------------- complete path


def test_complete_run_follows_the_order_of_the_startup_and_ends_with_close_and_end(tmp_path):
    flow = Flow(tmp_path)

    outcome = flow.run()

    assert flow.journal == [
        "snapshot", "start_branch", "job_start", "begin", "planning", "cycle", "close", "end",
    ]
    assert outcome.ending.result == board.RESULT_APPROVED
    assert flow.git.started == [(flow.root, BRANCH)]


def test_the_job_is_created_with_the_data_of_the_request(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    req = flow.request
    assert flow.board.named("job_start") == [
        {"job_id": req.id, "title": req.title, "path": "completo", "branch": BRANCH, "plan": None, "stages": []}
    ]


def test_planning_receives_the_base_the_round_tools_and_the_date(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    request_, base_sha, tools, today = flow.planning_calls[0]
    assert request_ is flow.request
    assert base_sha == BASE_SHA
    assert today == "20261208"
    assert tools == review_round.RoundTools(flow.board, flow.trace, flow.log, flow.launcher, flow.git, flow.root)


def test_the_review_setup_comes_from_the_plan(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    review = flow.cycle_calls[0][0].review
    assert review == review_round.ReviewSetup(flow.request, PLAN_PATH, BASE_SHA, BRANCH, True, True, None)


def test_a_plan_without_tdd_and_not_critical_gives_no_test_reviewer(tmp_path):
    plan = dataclasses.replace(CRITICAL_PLAN, tdd=False, critical=False)
    flow = Flow(tmp_path, plan=plan)

    flow.run()

    setup = flow.cycle_calls[0][0]
    assert (setup.review.critical, setup.review.with_test_reviewer, setup.tdd) == (False, False, False)


def test_the_cycle_setup_has_the_plan_files_and_the_measure_timeout_of_an_agent(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    setup = flow.cycle_calls[0][0]
    assert setup.tdd is True
    assert setup.plan_files == ("src/a.py", "src/b.py")
    assert setup.measure_timeout_s == flow.request.limits.agent_timeout_s


def test_the_cycle_tools_are_the_round_tools_and_the_measures(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    tools = flow.cycle_calls[0][1]
    assert tools.round == review_round.RoundTools(flow.board, flow.trace, flow.log, flow.launcher, flow.git, flow.root)
    assert tools.measure_suite is flow.suite
    assert tools.red_green_evidence is flow.red_green


def test_the_close_setup_has_the_photo_before_the_branch_and_the_plan_verification(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    assert flow.close_setup() == closing.CloseSetup(
        flow.request, BASE_SHA, MAIN, "config-digest", ("python -m pytest",), True,
    )


def test_publish_off_goes_to_the_close_setup(tmp_path):
    flow = Flow(tmp_path, publish=False)

    flow.run()

    assert flow.close_setup().publish is False


def test_the_close_tools_are_the_ones_of_the_run(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    assert flow.close_calls[0][2] == closing.CloseTools(
        flow.board, flow.trace, flow.meter, flow.root, flow.runner, flow.git
    )


def test_the_ending_is_the_one_of_the_cycle(tmp_path):
    cycle = review_cycle.CycleOutcome(review_cycle.RESULT_NOT_ACCEPTED, "three_rejections", ("x",), 2, 2, HEAD_SHA, None)
    flow = Flow(tmp_path, cycle_outcome=cycle)

    flow.run()

    assert flow.close_ending() == summary.ending_from_cycle(cycle)


# ---------------------------------------------------------------- direct path


def test_direct_run_does_not_launch_the_explorer_or_the_planner(tmp_path):
    flow = Flow(tmp_path, path="directo")

    flow.run()

    assert flow.journal == ["snapshot", "start_branch", "job_start", "begin", "cycle", "close", "end"]
    assert flow.planning_calls == []


def test_direct_run_has_no_plan_no_test_reviewer_and_no_tdd(tmp_path):
    flow = Flow(tmp_path, path="directo")

    flow.run()

    setup = flow.cycle_calls[0][0]
    assert setup.review == review_round.ReviewSetup(flow.request, None, BASE_SHA, BRANCH, False, False, None)
    assert setup.tdd is None
    assert setup.plan_files is None
    assert setup.measure_timeout_s == flow.request.limits.agent_timeout_s
    assert flow.close_setup().verification == flow.request.acceptance


# ---------------------------------------------------------------- startup failures (D122)


def test_a_failing_snapshot_is_raised_and_nothing_is_created(tmp_path):
    flow = Flow(tmp_path)
    flow.git.fail_snapshot_at = 0

    with pytest.raises(git_client.GitError):
        flow.run()

    assert flow.journal == ["snapshot"]
    assert flow.board.calls == []
    assert flow.close_calls == []
    assert flow.control.ends == 0


def test_a_failing_start_branch_is_raised_without_job_close_or_end(tmp_path):
    flow = Flow(tmp_path)
    flow.git.start_error = git_client.GitError("rama existente")

    with pytest.raises(git_client.GitError, match="rama existente"):
        flow.run()

    assert flow.journal == ["snapshot", "start_branch"]
    assert flow.board.calls == []
    assert flow.close_calls == []
    assert flow.control.ends == 0


def test_a_failing_job_start_closes_with_board_failed_and_ends(tmp_path):
    flow = Flow(tmp_path)
    flow.board.errors["job_start"] = board_error("job-start")

    outcome = flow.run()

    assert flow.journal == ["snapshot", "start_branch", "job_start", "close", "end"]
    ending = flow.close_ending()
    assert ending.result == summary.RESULT_NOT_ACCEPTED
    assert ending.reason == summary.REASON_BOARD_FAILED
    assert ending.head_sha == BASE_SHA
    assert ending.review_rounds == 0
    assert len(flow.trace.board_errors) == 1
    assert flow.close_setup().verification == flow.request.acceptance
    assert outcome.ending is ending


def test_a_failing_begin_closes_with_setup_failed_and_launches_nothing(tmp_path):
    flow = Flow(tmp_path)
    flow.control.begin_error = run_control.RunControlError("no se pudo escribir pids.json")

    flow.run()

    assert flow.journal == ["snapshot", "start_branch", "job_start", "begin", "close", "end"]
    ending = flow.close_ending()
    assert ending.result == summary.RESULT_NOT_ACCEPTED
    assert ending.reason == summary.REASON_SETUP_FAILED
    assert "no se pudo escribir pids.json" in " ".join(ending.detail)


# ---------------------------------------------------------------- early end of planning


def test_an_early_planning_ending_goes_to_close_with_the_acceptance_as_verification(tmp_path):
    early = summary.early_ending(summary.RESULT_NOT_ACCEPTED, summary.REASON_PLAN_BLOCKED, ("falta X",), BASE_SHA)
    flow = Flow(tmp_path, planning_ending=early)

    flow.run()

    assert flow.journal == [
        "snapshot", "start_branch", "job_start", "begin", "planning", "close", "end",
    ]
    assert flow.close_ending() is early
    assert flow.close_setup().verification == flow.request.acceptance
    assert flow.cycle_calls == []


# ---------------------------------------------------------------- unexpected errors and interruptions (D127)


def test_an_unexpected_error_in_the_cycle_closes_as_flow_error_in_one_line(tmp_path):
    flow = Flow(tmp_path)
    flow.cycle_error = RuntimeError("boom\ncon salto password=hunter2")

    outcome = flow.run()

    ending = flow.close_ending()
    assert ending.result == summary.RESULT_NOT_ACCEPTED
    assert ending.reason == summary.REASON_FLOW_ERROR
    assert ending.head_sha == BASE_SHA
    assert len(ending.detail) == 1
    assert ending.detail[0].startswith("RuntimeError: boom con salto")
    assert "\n" not in ending.detail[0]
    assert "hunter2" not in ending.detail[0]
    assert flow.journal[-2:] == ["close", "end"]
    assert outcome.ending is ending


def test_an_unexpected_error_in_planning_closes_as_flow_error_with_the_acceptance(tmp_path):
    flow = Flow(tmp_path)
    flow.planning_error = ValueError("mal")

    flow.run()

    assert flow.close_ending().reason == summary.REASON_FLOW_ERROR
    assert flow.close_setup().verification == flow.request.acceptance
    assert flow.control.ends == 1


@pytest.mark.parametrize("interruption", [KeyboardInterrupt(), SystemExit(3)])
def test_an_interruption_closes_as_stopped_and_is_raised_again_after_close(tmp_path, interruption):
    flow = Flow(tmp_path)
    flow.cycle_error = interruption

    with pytest.raises(type(interruption)):
        flow.run()

    ending = flow.close_ending()
    assert ending.result == board.RESULT_STOPPED
    assert ending.reason == summary.INTERRUPTED
    assert ending.head_sha == BASE_SHA
    assert flow.journal[-2:] == ["close", "end"]
    assert flow.control.ends == 1


def test_an_interruption_with_the_real_close_does_not_push(tmp_path):
    flow = Flow(tmp_path)
    flow.cycle_error = KeyboardInterrupt()
    flow.tools = dataclasses.replace(flow.tools, close=closing.close_run)

    with pytest.raises(KeyboardInterrupt):
        flow.run()

    assert flow.runner.calls == []
    assert flow.board.named("close") == [{"job_id": flow.request.id, "result": board.RESULT_STOPPED}]
    assert flow.control.ends == 1


def test_end_is_called_once_and_after_close_even_if_close_reports_problems(tmp_path):
    flow = Flow(tmp_path)
    flow.close_problems = ("no se pudo publicar",)

    flow.run()

    assert flow.journal.count("end") == 1
    assert flow.journal.index("end") > flow.journal.index("close")


def test_end_is_called_if_close_is_interrupted(tmp_path):
    flow = Flow(tmp_path)
    flow.close_error = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        flow.run()

    assert flow.journal[-2:] == ["close", "end"]
    assert flow.control.ends == 1


# ---------------------------------------------------------------- exit_code (D123)


def ending_of(result, reason=None):
    return summary.RunEnding(result, reason, (), 0, 0, HEAD_SHA, ())


@pytest.mark.parametrize(
    ("result", "reason", "problems", "expected"),
    [
        (board.RESULT_APPROVED, None, (), 0),
        (board.RESULT_APPROVED, None, ("no se publicó",), 4),
        (summary.RESULT_NOT_ACCEPTED, "three_rejections", (), 1),
        (summary.RESULT_NOT_ACCEPTED, spending.STOP_BUDGET, ("problema",), 1),
        (board.RESULT_STOPPED, run_control.STOP_EXTERNAL, (), 3),
        (board.RESULT_STOPPED, summary.INTERRUPTED, ("problema",), 3),
        ("otro", None, (), 1),
    ],
)
def test_exit_code(result, reason, problems, expected):
    assert run_flow.exit_code(make_outcome(ending_of(result, reason), problems)) == expected


# ---------------------------------------------------------------- literal contract and details


def test_the_messages_a_person_reads_are_in_spanish():
    assert run_flow.JOB_START_FAILED_MESSAGE == "No se pudo crear el trabajo con board.py."
    assert run_flow.SETUP_FAILED_MESSAGE == "No se pudo preparar el control de la corrida: {detail}"
    assert run_flow.FLOW_ERROR_MESSAGE == "{kind}: {detail}"


def test_the_date_of_the_plan_name_has_the_form_year_month_day():
    assert run_flow.DATE_FORMAT == "%Y%m%d"
    assert run_flow.FlowTools(None, None, None, None, None, None).today is run_flow.default_today


def test_a_long_error_is_cut_to_the_limit_in_the_detail(tmp_path):
    flow = Flow(tmp_path)
    flow.cycle_error = RuntimeError("x" * 1000)

    flow.run()

    detail = flow.close_ending().detail[0]
    assert "x" * 300 in detail
    assert "x" * 301 not in detail


def test_a_long_begin_error_is_cut_to_the_limit_in_the_detail(tmp_path):
    flow = Flow(tmp_path)
    flow.control.begin_error = run_control.RunControlError("y" * 1000)

    flow.run()

    detail = flow.close_ending().detail[0]
    assert detail.startswith("No se pudo preparar el control de la corrida: ")
    assert "y" * 300 in detail
    assert "y" * 301 not in detail


def test_a_failing_job_start_says_what_failed(tmp_path):
    flow = Flow(tmp_path)
    flow.board.errors["job_start"] = board_error("job-start")

    flow.run()

    assert flow.close_ending().detail == (run_flow.JOB_START_FAILED_MESSAGE,)


def test_the_conducted_result_is_frozen():
    conducted = run_flow._Conducted(ending_of(summary.RESULT_NOT_ACCEPTED), ())

    with pytest.raises(dataclasses.FrozenInstanceError):
        conducted.verification = ("x",)


def test_create_branch_is_recorded_as_an_ok_step(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    assert [(step["name"], step["result"]) for step in flow.trace.steps] == [("create_branch", "ok")]


def test_a_failing_start_branch_records_no_step(tmp_path):
    flow = Flow(tmp_path)
    flow.git.start_error = git_client.GitError("rama existente")

    with pytest.raises(git_client.GitError):
        flow.run()

    assert flow.trace.steps == []


# ---------------------------------------------------------------- suite of the base in the background


@pytest.fixture
def background(monkeypatch):
    """Replace ``base_suite.BackgroundSuite`` with a double and record how it was built."""
    holder = {"args": [], "fake": None}

    def build(*args):
        holder["args"].append(args)
        return holder["fake"]

    monkeypatch.setattr(base_suite, "BackgroundSuite", build)
    return holder


def background_flow(tmp_path, background, **kwargs):
    flow = Flow(tmp_path, **kwargs)
    background["fake"] = FakeBackgroundSuite(journal=flow.journal)
    return flow


def test_the_base_suite_starts_after_begin_and_before_planning(tmp_path, background):
    flow = background_flow(tmp_path, background)

    flow.run()

    assert flow.journal == [
        "snapshot", "start_branch", "job_start", "begin", "base_suite_start", "planning", "cycle",
        "base_suite_cancel", "close", "end",
    ]


def test_the_base_suite_is_built_with_the_run_data_and_given_to_the_cycle(tmp_path, background):
    flow = background_flow(tmp_path, background)

    flow.run()

    root, sha, timeout_s, measure, trace, stage = background["args"][0]
    assert (root, sha, timeout_s) == (flow.root, BASE_SHA, flow.request.limits.agent_timeout_s)
    assert (measure, trace, stage) == (flow.suite, flow.trace, 1)
    cycle_tools = flow.cycle_calls[0][1]
    assert cycle_tools.base_suite is background["fake"]
    assert cycle_tools.stop_requested == flow.control.stop_requested
    assert cycle_tools.wait_limit() == flow.request.limits.total_timeout_s - flow.meter.elapsed_s


def test_the_base_suite_is_cancelled_when_planning_ends_the_run(tmp_path, background):
    ending = summary.early_ending(summary.RESULT_NOT_ACCEPTED, "plan_invalid", ("mal",), BASE_SHA)
    flow = background_flow(tmp_path, background, planning_ending=ending)

    flow.run()

    assert flow.journal.index("base_suite_cancel") < flow.journal.index("close")
    assert "cycle" not in flow.journal


def test_the_base_suite_is_cancelled_when_planning_raises(tmp_path, background):
    flow = background_flow(tmp_path, background)
    flow.planning_error = RuntimeError("boom")

    flow.run()

    assert flow.close_ending().reason == summary.REASON_FLOW_ERROR
    assert flow.journal.index("base_suite_cancel") < flow.journal.index("close")


@pytest.mark.parametrize("interruption", [KeyboardInterrupt(), SystemExit(3)])
def test_the_base_suite_is_cancelled_on_an_interruption(tmp_path, background, interruption):
    flow = background_flow(tmp_path, background)
    flow.planning_error = interruption

    with pytest.raises(type(interruption)):
        flow.run()

    assert flow.journal.index("base_suite_cancel") < flow.journal.index("close")


def test_the_direct_path_creates_no_base_suite(tmp_path, background):
    flow = background_flow(tmp_path, background, path="directo")

    flow.run()

    assert background["args"] == []
    assert "base_suite_start" not in flow.journal
    assert flow.cycle_calls[0][1].base_suite is None


# ---------------------------------------------------------------- correction run


def test_a_correction_run_continues_the_branch_instead_of_creating_one(tmp_path):
    flow = Flow(tmp_path, correction=True)

    flow.run()

    assert flow.journal == [
        "snapshot", "continue_branch", "job_start", "begin", "planning", "cycle", "close", "end",
    ]
    assert flow.git.started == [(flow.root, BRANCH)]


def test_a_correction_run_uses_the_tip_of_the_branch_as_the_base_sha(tmp_path):
    flow = Flow(tmp_path, correction=True)

    flow.run()

    assert flow.planning_calls[0][1] == TIP_SHA
    assert flow.close_setup().base_sha == TIP_SHA


def test_a_correction_run_that_cannot_continue_is_raised_without_job_close_or_end(tmp_path):
    flow = Flow(tmp_path, correction=True)
    flow.git.start_error = git_client.GitError("rama inexistente")

    with pytest.raises(git_client.GitError, match="rama inexistente"):
        flow.run()

    assert flow.journal == ["snapshot", "continue_branch"]
    assert flow.board.calls == []
    assert flow.control.ends == 0


def test_a_run_without_continue_branch_still_creates_the_branch(tmp_path):
    flow = Flow(tmp_path)

    flow.run()

    assert "continue_branch" not in flow.journal
    assert flow.planning_calls[0][1] == BASE_SHA
