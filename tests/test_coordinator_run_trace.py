"""Tests for ``coordinator/run_trace.py`` with a real SQLite ``traces.db`` in ``tmp_path``."""

import json
import math
import os
import sqlite3
import time

import pytest

import agent_runner
import board
import board_client
import claude_command
import pricing
import request
import run_trace
import schema_check
import spending
import traces_query
import traces_stats
import traces_store
from claude_command import AgentResult

FIXTURE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "prices_valid.json")
JOB = "demo-job"
AGENT = "harness:implementer"
SESSION = "sess-1"
ALLOWANCE = spending.Allowance(budget_usd=1.5, timeout_s=300)
PROMPT_SECRET_MARKER = "PROMPT-NEVER-STORED"
BAD_TOKENS = ["12", True, -1, float("nan"), 10**400]
MAX_WAIT_S = 5
COSTS_KEY = "costs"


def make_run(
    *, tokens=(11, 22, 33, 44), cost=0.25, result="Done", session=SESSION, has_result=True,
    structured=None, error=None, returncode=0, timed_out=False, model=None, is_error=False,
    subtype="success",
):
    agent_result = None
    if has_result:
        agent_result = AgentResult(
            session_id=session, is_error=is_error, subtype=subtype, result=result,
            input_tokens=tokens[0], output_tokens=tokens[1], cache_read_tokens=tokens[2],
            cache_write_tokens=tokens[3], total_cost_usd=cost, structured_output=structured,
            model_usage=(),
        )
    return agent_runner.AgentRun(
        agent=AGENT, result=agent_result, pid=7, returncode=returncode, timed_out=timed_out,
        error=error,
    )


def charge_of(run, allowance=ALLOWANCE):
    table = pricing.load_price_table(FIXTURE_PATH)
    return spending.agent_cost(run, table, allowance.budget_usd)


@pytest.fixture()
def root(tmp_path):
    (tmp_path / ".harness").mkdir()
    return tmp_path


@pytest.fixture()
def trace(root):
    return run_trace.RunTrace(str(root), JOB)


def events(root, job=JOB):
    conn = traces_store.open_store(str(root))
    try:
        return traces_query.fetch_job_events(conn, job)
    finally:
        conn.close()


def only_event(root, kind):
    found = [event for event in events(root) if event["kind"] == kind]
    assert len(found) == 1
    return found[0]


def test_phase_records_one_event_with_job_stage_and_orchestrator_actor(root, trace):
    trace.phase("plan", stage=1)

    event = only_event(root, "phase")
    assert event["job_id"] == JOB
    assert event["stage"] == 1
    assert event["iteration"] is None
    assert event["actor"] == "orchestrator"
    assert event["detail"] == {"phase": "plan"}


def test_phase_keeps_a_valid_iteration(root, trace):
    trace.phase("review", stage=1, iteration=2)

    assert only_event(root, "phase")["iteration"] == 2


def test_gate_records_name_result_what_was_checked_and_reason(root, trace):
    trace.gate("tdd", passed=False, checked="git log base..HEAD", reason="no red commit", stage=1)

    event = only_event(root, "gate")
    assert event["detail"] == {
        "gate": "tdd", "passed": False, "checked": "git log base..HEAD", "reason": "no red commit",
    }


def test_gate_without_reason_or_data_omits_them(root, trace):
    trace.gate("size", passed=True, checked="diff-check")

    assert only_event(root, "gate")["detail"] == {"gate": "size", "passed": True, "checked": "diff-check"}


def test_gate_keeps_the_extra_data(root, trace):
    trace.gate("size", passed=True, checked="diff-check", data={"lines": 10})

    assert only_event(root, "gate")["detail"]["data"] == {"lines": 10}


def test_gate_with_a_huge_data_is_saved_and_trimmed(root, trace):
    trace.gate("size", passed=True, checked="x", data={"blob": "x" * 100_000})

    blob = only_event(root, "gate")["detail"]["data"]["blob"]
    assert blob.startswith("x" * 1000) and "recortado" in blob and len(blob) < 1100


def test_agent_records_session_columns_usage_cost_and_allowance(root, trace):
    run = make_run()

    trace.agent(run, charge_of(run), ALLOWANCE, duration_s=12.5, stage=1, iteration=1)

    event = only_event(root, "agent_run")
    assert event["session_id"] == SESSION
    assert event["agent_id"] == traces_store.main_agent_id(SESSION)
    assert event["actor"] == "orchestrator"
    assert (event["stage"], event["iteration"]) == (1, 1)
    detail = event["detail"]
    assert detail["usage"] == {"input": 11, "output": 22, "cache_read": 33, "cache_write": 44}
    assert detail["agent"] == AGENT
    assert detail["session_id"] == SESSION
    assert detail["cost_usd"] == 0.25
    assert detail["cost_micro_usd"] == 250000
    assert detail["cost_source"] == spending.SOURCE_REPORTED
    assert detail["allowance_budget_usd"] == 1.5
    assert detail["allowance_timeout_s"] == 300
    assert detail["duration_s"] == 12.5
    assert detail["result_chars"] == 4
    assert detail["result_excerpt"] == "Done"
    assert detail["returncode"] == 0
    assert detail["timed_out"] is False
    assert detail["is_error"] is False
    assert detail["subtype"] == "success"
    assert detail["error"] is None
    assert detail["model"] is None


def test_agent_without_duration_stores_none(root, trace):
    run = make_run()

    trace.agent(run, charge_of(run), ALLOWANCE)

    assert only_event(root, "agent_run")["detail"]["duration_s"] is None


@pytest.mark.parametrize("bad", BAD_TOKENS)
def test_invalid_tokens_are_stored_as_null_and_the_event_is_saved(root, trace, bad):
    run = make_run(tokens=(bad, 2, 3, 4))

    trace.agent(run, charge_of(run), ALLOWANCE)

    assert only_event(root, "agent_run")["detail"]["usage"] == {
        "input": None, "output": 2, "cache_read": 3, "cache_write": 4,
    }


def test_agent_without_result_has_no_session_and_empty_usage(root, trace):
    run = make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT, timed_out=True, returncode=-9)

    trace.agent(run, charge_of(run), ALLOWANCE)

    event = only_event(root, "agent_run")
    assert event["session_id"] is None and event["agent_id"] is None
    detail = event["detail"]
    assert detail["usage"] == {"input": None, "output": None, "cache_read": None, "cache_write": None}
    assert detail["result_chars"] == 0
    assert detail["result_excerpt"] == ""
    assert detail["timed_out"] is True
    assert detail["error"] == agent_runner.ERROR_TIMEOUT
    assert detail["returncode"] == -9


def test_agent_result_is_masked_and_trimmed_and_its_length_kept(root, trace):
    secret = "sk-" + "a" * 30
    run = make_run(result=secret + " " + "b" * (5000 - len(secret) - 1))

    trace.agent(run, charge_of(run), ALLOWANCE)

    detail = only_event(root, "agent_run")["detail"]
    assert detail["result_chars"] == 5000
    assert secret not in detail["result_excerpt"]
    assert detail["result_excerpt"] == "[REDACTADO] " + "b" * 288 + "…[recortado 4678]"


def test_structured_output_and_prompt_never_reach_the_database(root, trace):
    run = make_run(structured={"verdict": PROMPT_SECRET_MARKER})

    trace.agent(run, charge_of(run), ALLOWANCE)

    conn = sqlite3.connect(str(root / ".harness" / "traces.db"))
    dump = "\n".join(conn.iterdump())
    conn.close()
    assert PROMPT_SECRET_MARKER not in dump
    assert "structured" not in dump


@pytest.mark.parametrize("stage", [True, 0, -1, "1", 1.0, None])
def test_invalid_stage_or_iteration_is_stored_as_null(root, trace, stage):
    trace.phase("plan", stage=stage, iteration=stage)

    event = only_event(root, "phase")
    assert event["stage"] is None and event["iteration"] is None


def test_totals_after_two_agents_sums_money_time_and_valid_tokens(root, trace):
    limits = request.Limits(budget_usd=10.0, agent_timeout_s=600, total_timeout_s=3600)
    clock = iter([0.0, 30.0, 30.0, 30.0, 30.0, 30.0]).__next__
    meter = spending.RunMeter(limits, pricing.load_price_table(FIXTURE_PATH), clock=clock)
    first = make_run(tokens=(1, 2, 3, 4), cost=0.5)
    second = make_run(tokens=("bad", 20, 30, 40), cost=1.0)
    for run in (first, second):
        meter.charge(run, ALLOWANCE)
        trace.agent(run, meter.charges[-1], ALLOWANCE)

    trace.totals(meter)

    detail = only_event(root, "run_totals")["detail"]
    assert detail["spent_usd"] == 1.5
    assert detail["remaining_usd"] == 8.5
    assert detail["elapsed_s"] == 30.0
    assert detail["agents"] == 2
    assert detail["charges"] == [
        {"agent": AGENT, "cost_usd": 0.5, "source": spending.SOURCE_REPORTED},
        {"agent": AGENT, "cost_usd": 1.0, "source": spending.SOURCE_REPORTED},
    ]
    assert detail["usage"] == {"input": 1, "output": 22, "cache_read": 33, "cache_write": 44}


def test_totals_with_an_infinite_amount_stays_valid_json(root, trace):
    class Meter:
        spent_usd = math.inf
        remaining_usd = math.nan
        elapsed_s = 1.0
        charges = ()

    trace.totals(Meter())

    detail = only_event(root, "run_totals")["detail"]
    assert detail["spent_usd"] is None and detail["remaining_usd"] is None


def test_board_error_records_subcommand_code_and_detail(root, trace):
    error = board_client.BoardCallError("combine", 2, False, "No existe el trabajo")

    trace.board_error(error)

    event = only_event(root, "board_error")
    assert event["detail"] == {
        "subcommand": "combine", "returncode": 2, "timed_out": False, "detail": "No existe el trabajo",
    }


def test_without_harness_nothing_is_created_and_nothing_raises(tmp_path):
    trace = run_trace.RunTrace(str(tmp_path), JOB)

    trace.phase("plan")

    assert list(tmp_path.iterdir()) == []


def test_with_harness_but_no_database_the_database_is_created(tmp_path):
    (tmp_path / ".harness").mkdir()

    run_trace.RunTrace(str(tmp_path), JOB).phase("plan")

    assert (tmp_path / ".harness" / "traces.db").exists()
    assert len(events(tmp_path)) == 1


def test_a_corrupt_database_is_left_as_it_was_and_nothing_raises(root, trace):
    path = root / ".harness" / "traces.db"
    path.write_bytes(b"garbage" * 100)
    before = path.read_bytes()

    trace.phase("plan")
    trace.agent(make_run(), charge_of(make_run()), ALLOWANCE)

    assert path.read_bytes() == before


def test_a_busy_database_loses_the_event_without_raising_or_waiting_long(root, trace):
    trace.phase("first")
    blocker = sqlite3.connect(str(root / ".harness" / "traces.db"), isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    started = time.monotonic()

    trace.phase("second")

    elapsed = time.monotonic() - started
    blocker.execute("ROLLBACK")
    blocker.close()
    assert elapsed < MAX_WAIT_S
    assert [event["detail"]["phase"] for event in events(root)] == ["first"]


def test_every_saved_detail_is_strict_json(root, trace):
    trace.gate("g", passed=True, checked="x", data={"a": math.nan, "b": math.inf})
    run = make_run(tokens=(math.nan, 1, 2, 3))
    trace.agent(run, charge_of(run), ALLOWANCE)

    conn = sqlite3.connect(str(root / ".harness" / "traces.db"))
    rows = conn.execute("SELECT detail_json FROM events").fetchall()
    conn.close()
    assert rows
    for (text,) in rows:
        json.loads(text, parse_constant=schema_check.reject_constant)


def test_coordinator_events_only_add_the_code_lane_and_do_not_change_the_stats(root):
    conn = traces_store.open_store(str(root))
    traces_store.append_event(
        conn, "job_start", at="2026-01-01T00:00:00Z", job_id=JOB, actor="orchestrator", detail={}
    )
    now = "2026-01-01T01:00:00Z"
    timeline_before = traces_query.job_timeline(conn, JOB, now)
    stats_before = traces_stats.job_stats(conn, JOB, now)
    conn.close()

    trace = run_trace.RunTrace(str(root), JOB)
    run = make_run()
    trace.phase("plan", stage=1)
    trace.gate("g", passed=True, checked="x", stage=1)
    trace.agent(run, charge_of(run), ALLOWANCE, stage=1)
    trace.board_error(board_client.BoardCallError("close", 2, False, "x"))

    conn = traces_store.open_store(str(root))
    try:
        timeline_after = traces_query.job_timeline(conn, JOB, now)
        assert [lane for lane in timeline_after if lane["lane_kind"] != "code"] == timeline_before
        assert [lane["agent_id"] for lane in timeline_after if lane["lane_kind"] == "code"] == ["code:" + JOB]
        stats_after = traces_stats.job_stats(conn, JOB, now)
        assert stats_after.pop(COSTS_KEY)["agents"] != stats_before.pop(COSTS_KEY)["agents"]
        assert stats_after == stats_before
    finally:
        conn.close()


def test_event_kinds_reuse_the_constants_of_board():
    assert run_trace.KIND_AGENT_RUN is board.TRACE_KIND_AGENT_RUN
    assert run_trace.KIND_RUN_TOTALS is board.TRACE_KIND_RUN_TOTALS


def test_phase_and_gate_kinds_are_the_shared_board_constants():
    assert run_trace.KIND_PHASE == board.TRACE_KIND_PHASE
    assert run_trace.KIND_GATE == board.TRACE_KIND_GATE
    assert (board.TRACE_KIND_PHASE, board.TRACE_KIND_GATE) == ("phase", "gate")


class FakeClocks:
    """Wall and monotonic clocks that advance only when the test says so."""

    def __init__(self):
        self.seconds = 0.0

    def wall(self):
        return "2026-12-12T10:00:%06.3fZ" % self.seconds

    def monotonic(self):
        return self.seconds


def stepper(root, clocks):
    return run_trace.RunTrace(str(root), JOB, now=clocks.wall, monotonic=clocks.monotonic)


def test_step_records_name_times_duration_and_ok_result(root):
    clocks = FakeClocks()
    trace = stepper(root, clocks)

    with trace.step("combine", stage=1, iteration=2):
        clocks.seconds += 2.5

    event = only_event(root, "step")
    assert event["actor"] == "orchestrator"
    assert event["stage"] == 1
    assert event["iteration"] == 2
    assert event["detail"] == {
        "step": "combine",
        "started_at": "2026-12-12T10:00:00.000Z",
        "ended_at": "2026-12-12T10:00:02.500Z",
        "duration_s": 2.5,
        "result": "ok",
    }


def test_step_that_raises_is_recorded_as_failed_and_the_error_propagates(root):
    clocks = FakeClocks()
    trace = stepper(root, clocks)

    with pytest.raises(ValueError):
        with trace.step("push"):
            raise ValueError("boom")

    detail = only_event(root, "step")["detail"]
    assert detail["result"] == "failed"
    assert "ValueError" in detail["detail"]


def test_step_fail_marks_failed_with_a_detail_that_is_redacted(root):
    trace = stepper(root, FakeClocks())

    with trace.step("pull_request") as step:
        step.fail("password=secreto123")

    detail = only_event(root, "step")["detail"]
    assert detail["result"] == "failed"
    assert "secreto123" not in json.dumps(detail)


def test_step_note_adds_a_detail_and_keeps_ok(root):
    trace = stepper(root, FakeClocks())

    with trace.step("tdd") as step:
        step.note("pass")

    detail = only_event(root, "step")["detail"]
    assert detail["result"] == "ok"
    assert detail["detail"] == "pass"


def test_step_detail_is_trimmed(root):
    trace = stepper(root, FakeClocks())

    with trace.step("size") as step:
        step.fail("x" * 5000)

    assert len(only_event(root, "step")["detail"]["detail"]) <= run_trace.STEP_DETAIL_LIMIT + 50


def test_step_detail_keeps_a_single_trim_marker(root):
    trace = stepper(root, FakeClocks())

    with trace.step("size") as step:
        step.fail("x" * 5000)

    stored = only_event(root, "step")["detail"]["detail"]
    assert stored == "x" * run_trace.STEP_DETAIL_LIMIT + "…[recortado 4700]"


def test_step_without_harness_folder_runs_the_block(tmp_path):
    trace = run_trace.RunTrace(str(tmp_path), JOB)
    ran = []

    with trace.step("combine"):
        ran.append(True)

    assert ran == [True]


def test_step_with_a_corrupt_database_runs_the_block(root):
    (root / ".harness" / "traces.db").write_bytes(b"not a database" * 100)
    trace = run_trace.RunTrace(str(root), JOB)
    ran = []

    with trace.step("combine"):
        ran.append(True)

    assert ran == [True]


def test_step_kind_constant_lives_in_board():
    assert board.TRACE_KIND_STEP == "step"
    assert run_trace.KIND_STEP == board.TRACE_KIND_STEP
    assert (board.STEP_RESULT_OK, board.STEP_RESULT_FAILED) == ("ok", "failed")


def test_step_without_error_recording_leaves_no_event_when_the_block_raises(root):
    trace = stepper(root, FakeClocks())

    with pytest.raises(ValueError):
        with trace.step("create_branch", record_errors=False):
            raise ValueError("boom")

    assert [event for event in events(root) if event["kind"] == "step"] == []


def test_step_with_a_clock_that_raises_when_closing_still_lets_the_block_finish(root):
    calls = []

    def wall():
        calls.append(True)
        if len(calls) > 1:
            raise RuntimeError("clock")
        return "2026-12-12T10:00:00.000Z"

    trace = run_trace.RunTrace(str(root), JOB, now=wall)
    ran = []

    with trace.step("combine"):
        ran.append(True)

    assert ran == [True]
    assert [event for event in events(root) if event["kind"] == "step"] == []


# ---------------------------------------------------------------- steps measured by the launcher


def test_launcher_step_records_a_step_event_with_the_launcher_actor_and_the_given_times(root, trace):
    trace.launcher_step("clone", "2026-12-12T09:59:00.000Z", "2026-12-12T09:59:03.500Z", 3.5, "ok")

    event = only_event(root, "step")
    assert event["actor"] == "launcher"
    assert event["job_id"] == JOB
    assert event["detail"] == {
        "step": "clone",
        "started_at": "2026-12-12T09:59:00.000Z",
        "ended_at": "2026-12-12T09:59:03.500Z",
        "duration_s": 3.5,
        "result": "ok",
    }


def test_launcher_step_keeps_the_failed_result(root, trace):
    trace.launcher_step("firewall", "2026-12-12T09:59:00.000Z", "2026-12-12T09:59:01.000Z", 1.0, "failed")

    assert only_event(root, "step")["detail"]["result"] == "failed"


def test_a_coordinator_step_keeps_the_orchestrator_actor(root):
    clocks = FakeClocks()

    with stepper(root, clocks).step("combine"):
        pass

    assert only_event(root, "step")["actor"] == "orchestrator"


def test_launcher_step_without_a_harness_folder_does_not_raise_and_leaves_no_event(tmp_path):
    trace = run_trace.RunTrace(str(tmp_path), JOB)

    trace.launcher_step("clone", "2026-12-12T09:59:00.000Z", "2026-12-12T09:59:03.500Z", 3.5, "ok")

    assert not (tmp_path / ".harness").exists()


def test_launcher_step_with_a_corrupt_database_does_not_raise(root, trace):
    (root / ".harness" / "traces.db").write_bytes(b"this is not a sqlite database" * 100)

    trace.launcher_step("clone", "2026-12-12T09:59:00.000Z", "2026-12-12T09:59:03.500Z", 3.5, "ok")


def test_agent_start_records_the_session_agent_stage_and_iteration(root, trace):
    trace.agent_start("fabrica:implementer", SESSION, stage=1, iteration=2)

    event = only_event(root, board.TRACE_KIND_AGENT_START)
    assert board.TRACE_KIND_AGENT_START == "agent_start"
    assert run_trace.KIND_AGENT_START == board.TRACE_KIND_AGENT_START
    assert event["actor"] == "orchestrator"
    assert event["session_id"] == SESSION
    assert event["agent_id"] == "main:" + SESSION
    assert (event["stage"], event["iteration"]) == (1, 2)
    assert event["detail"]["agent"] == "fabrica:implementer"
    assert event["detail"]["session_id"] == SESSION


def test_agent_start_with_a_model_records_it_in_the_detail(root, trace):
    trace.agent_start("fabrica:implementer", SESSION, model="opus")

    event = only_event(root, board.TRACE_KIND_AGENT_START)
    assert event["detail"] == {"agent": "fabrica:implementer", "session_id": SESSION, "model": "opus"}


def test_agent_start_without_a_model_keeps_the_detail_it_had(root, trace):
    trace.agent_start("fabrica:implementer", SESSION)

    event = only_event(root, board.TRACE_KIND_AGENT_START)
    assert event["detail"] == {"agent": "fabrica:implementer", "session_id": SESSION}


def test_agent_start_ignores_a_model_that_is_not_text(root, trace):
    trace.agent_start("fabrica:implementer", SESSION, model=5)

    event = only_event(root, board.TRACE_KIND_AGENT_START)
    assert "model" not in event["detail"]


def test_agent_start_masks_secrets_in_the_detail(root, trace):
    secret = "ghp_" + "a" * 36

    trace.agent_start("fabrica:implementer", secret)

    event = only_event(root, board.TRACE_KIND_AGENT_START)
    assert secret not in json.dumps(event["detail"])


def test_agent_records_the_context_window_of_the_run(root, trace):
    run = make_run(model="claude-opus-5-5")
    run = agent_runner.AgentRun(
        agent=run.agent, pid=run.pid, returncode=0, timed_out=False, error=None,
        result=AgentResult(
            session_id=SESSION, is_error=False, subtype="success", result="Done",
            input_tokens=1, output_tokens=1, cache_read_tokens=1, cache_write_tokens=1,
            total_cost_usd=0.25, structured_output=None,
            model_usage=(claude_command.ModelUsage("claude-opus-5-5", 1, 1, 1, 1, 0.25, 1000000),),
        ),
    )

    trace.agent(run, charge_of(run), ALLOWANCE)

    assert only_event(root, "agent_run")["detail"]["context_window"] == 1000000


def test_agent_without_a_window_records_none(root, trace):
    run = make_run()

    trace.agent(run, charge_of(run), ALLOWANCE)

    assert only_event(root, "agent_run")["detail"]["context_window"] is None
