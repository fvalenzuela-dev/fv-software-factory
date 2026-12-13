"""Tests for the cost readers of ``traces_query`` and the cost statistics of ``traces_stats``.

The database is built with ``traces_store`` (local SQLite) and read back through the readers;
the events mirror what ``coordinator/run_trace.py`` writes (``agent_run`` and ``run_totals``).
"""

import board
import pytest
import traces_query
import traces_stats
import traces_store
from traces_support import add_agent, add_event

JOB = "web"
OTHER_JOB = "other"
THIRD_JOB = "third"
PLANNER = "harness:planner"
IMPLEMENTER = "harness:implementer"
SOURCE_REPORTED = "reported"
SOURCE_ESTIMATED = "estimated"
USAGE_A = {"input": 10, "output": 20, "cache_read": 30, "cache_write": 40}
USAGE_B = {"input": 1, "output": 2, "cache_read": 3, "cache_write": 4}
ROW_KEYS = {
    "agent", "model", "stage", "iteration", "input_tokens", "output_tokens", "cache_read_tokens",
    "cache_write_tokens", "cost_usd", "cost_source", "duration_seconds", "error",
}
TOTAL_KEYS = {
    "cost_usd", "remaining_usd", "elapsed_seconds", "agents", "input_tokens", "output_tokens",
    "cache_read_tokens", "cache_write_tokens", "final",
}


@pytest.fixture
def conn(tmp_path):
    (tmp_path / ".harness").mkdir()
    connection = traces_store.open_store(str(tmp_path))
    yield connection
    connection.close()


def agent_run(conn, seconds, job=JOB, stage=None, iteration=None, **detail):
    base = {
        "agent": IMPLEMENTER, "model": "claude-x", "error": None, "usage": dict(USAGE_A),
        "cost_usd": 0.25, "cost_source": SOURCE_REPORTED, "duration_s": 12.5,
    }
    base.update(detail)
    add_event(conn, "agent_run", seconds, job, stage=stage, iteration=iteration, detail=base)


def run_totals(conn, seconds, job=JOB, **detail):
    base = {"spent_usd": 0.5, "remaining_usd": 4.5, "elapsed_s": 120, "agents": 2}
    base.update(detail)
    add_event(conn, "run_totals", seconds, job, detail=base)


def events_of(conn, job=JOB):
    return traces_query.fetch_job_events(conn, job)


def costs_of(conn, job=JOB):
    events = events_of(conn, job)
    rows = traces_query.agent_costs(events)
    return rows, traces_query.run_cost(events, rows)


def test_kind_constants_live_in_board():
    assert board.TRACE_KIND_AGENT_RUN == "agent_run"
    assert board.TRACE_KIND_RUN_TOTALS == "run_totals"


def test_agent_costs_returns_one_row_per_agent_run_in_order(conn):
    agent_run(conn, 1, stage=0, agent=PLANNER, cost_usd=0.1, duration_s=3.0, usage=USAGE_B)
    agent_run(conn, 2, stage=1, iteration=2, error="timeout", cost_source=SOURCE_ESTIMATED)

    rows = traces_query.agent_costs(events_of(conn))

    assert [row["agent"] for row in rows] == ["planner", "implementer"]
    assert set(rows[0]) == ROW_KEYS
    assert rows[0]["cost_usd"] == 0.1
    assert rows[0]["duration_seconds"] == 3.0
    assert rows[0]["input_tokens"] == 1 and rows[0]["cache_write_tokens"] == 4
    assert rows[0]["stage"] == 0 and rows[0]["iteration"] is None
    assert rows[1]["stage"] == 1 and rows[1]["iteration"] == 2
    assert rows[1]["model"] == "claude-x"
    assert rows[1]["cost_source"] == SOURCE_ESTIMATED
    assert rows[1]["error"] == "timeout"
    assert rows[1]["output_tokens"] == 20 and rows[1]["cache_read_tokens"] == 30


@pytest.mark.parametrize("bad", [None, -1, True, "0.3", [1]])
def test_agent_costs_turns_an_invalid_number_into_none(conn, bad):
    agent_run(conn, 1, cost_usd=bad, duration_s=bad, usage={"input": bad, "output": 2})

    [row] = traces_query.agent_costs(events_of(conn))

    assert row["cost_usd"] is None
    assert row["duration_seconds"] is None
    assert row["input_tokens"] is None
    assert row["output_tokens"] == 2
    assert row["cache_read_tokens"] is None


def test_agent_costs_turns_an_enormous_integer_into_none(conn):
    agent_run(conn, 1, cost_usd=10**400)

    [row] = traces_query.agent_costs(events_of(conn))

    assert row["cost_usd"] is None


def test_agent_costs_with_a_usage_that_is_not_an_object_leaves_the_counters_none(conn):
    agent_run(conn, 1, usage=["x"])

    [row] = traces_query.agent_costs(events_of(conn))

    assert [row[key] for key in ROW_KEYS if key.endswith("_tokens")] == [None] * 4


def test_agent_costs_turns_wrong_text_types_into_none(conn):
    agent_run(conn, 1, agent=7, model=["m"], cost_source=3, error=9)

    [row] = traces_query.agent_costs(events_of(conn))

    assert row["agent"] is None
    assert row["model"] is None
    assert row["cost_source"] is None
    assert row["error"] is None


def test_agent_costs_ignores_other_kinds_and_other_jobs(conn):
    agent_run(conn, 1, job=OTHER_JOB)
    add_event(conn, "phase", 2, JOB, detail={"phase": "x"})
    agent_run(conn, 3, agent=PLANNER)

    rows, _ = costs_of(conn)

    assert [row["agent"] for row in rows] == ["planner"]


def test_without_cost_events_there_are_no_rows_and_no_cost(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})

    rows, total = costs_of(conn)

    assert rows == []
    assert set(total) == TOTAL_KEYS
    assert total["cost_usd"] is None
    assert total["final"] is False
    assert total["agents"] == 0


def test_run_totals_gives_the_final_cost_and_the_tokens_are_the_row_sums(conn):
    agent_run(conn, 1, cost_usd=0.2, usage=USAGE_A)
    agent_run(conn, 2, cost_usd=0.28, usage=USAGE_B)
    run_totals(conn, 3)

    _, total = costs_of(conn)

    assert total["cost_usd"] == 0.5
    assert total["remaining_usd"] == 4.5
    assert total["elapsed_seconds"] == 120
    assert total["final"] is True
    assert total["agents"] == 2
    assert total["input_tokens"] == 11 and total["output_tokens"] == 22
    assert total["cache_read_tokens"] == 33 and total["cache_write_tokens"] == 44


def test_the_last_run_totals_wins(conn):
    agent_run(conn, 1)
    run_totals(conn, 2, spent_usd=0.5)
    run_totals(conn, 3, spent_usd=0.75)

    _, total = costs_of(conn)

    assert total["cost_usd"] == 0.75


def test_an_invalid_run_totals_falls_back_to_the_sum_of_the_rows(conn):
    agent_run(conn, 1, cost_usd=0.2)
    agent_run(conn, 2, cost_usd=0.3)
    run_totals(conn, 3, spent_usd=-1, remaining_usd="x", elapsed_s=None)

    _, total = costs_of(conn)

    assert total["cost_usd"] == pytest.approx(0.5)
    assert total["final"] is False
    assert total["remaining_usd"] is None
    assert total["elapsed_seconds"] is None


def test_without_run_totals_the_cost_is_the_partial_sum(conn):
    agent_run(conn, 1, cost_usd=0.2)
    agent_run(conn, 2, cost_usd=None)

    _, total = costs_of(conn)

    assert total["cost_usd"] == 0.2
    assert total["final"] is False
    assert total["agents"] == 2


def test_only_run_totals_without_rows_still_reports_the_final_cost(conn):
    run_totals(conn, 1, spent_usd=0.4)

    _, total = costs_of(conn)

    assert total["cost_usd"] == 0.4
    assert total["final"] is True
    assert total["input_tokens"] == 0


def test_list_jobs_carries_the_cost_of_each_job(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})
    add_event(conn, "job_start", 0, OTHER_JOB, detail={"title": "T"})
    agent_run(conn, 1, cost_usd=0.3)
    add_agent(conn, "x", "implementer", 1, 2, OTHER_JOB)

    jobs = {job["job_id"]: job for job in traces_query.list_jobs(conn)}

    assert jobs[JOB]["cost_usd"] == 0.3
    assert jobs[OTHER_JOB]["cost_usd"] is None


def test_job_stats_carries_the_cost_rows_and_the_total(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})
    agent_run(conn, 1, stage=1, cost_usd=0.2)
    run_totals(conn, 2, spent_usd=0.25)

    stats = traces_stats.job_stats(conn, JOB)

    assert [row["cost_usd"] for row in stats["costs"]["agents"]] == [0.2]
    assert stats["costs"]["total"]["cost_usd"] == 0.25
    assert stats["costs"]["total"]["final"] is True


def test_job_stats_without_cost_events_has_empty_costs(conn):
    stats = traces_stats.job_stats(conn, JOB)

    assert stats["costs"]["agents"] == []
    assert stats["costs"]["total"]["cost_usd"] is None


def test_overall_stats_sums_the_cost_of_the_jobs_that_have_one(conn):
    for job, spent in ((JOB, 0.5), (OTHER_JOB, 1.0)):
        add_event(conn, "job_start", 0, job, detail={"title": "T"})
        agent_run(conn, 1, job=job, cost_usd=spent)
        run_totals(conn, 2, job=job, spent_usd=spent)
    add_event(conn, "job_start", 0, THIRD_JOB, detail={"title": "T"})

    stats = traces_stats.overall_stats(conn)

    assert stats["cost_usd"] == 1.5
    assert stats["avg_job_cost_usd"] == 0.75


def test_overall_stats_without_costs_has_none(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})

    stats = traces_stats.overall_stats(conn)

    assert stats["cost_usd"] is None
    assert stats["avg_job_cost_usd"] is None


def test_agent_costs_keeps_a_zero_as_a_measured_value(conn):
    agent_run(conn, 1, cost_usd=0, duration_s=0, usage={"input": 0})

    [row] = traces_query.agent_costs(events_of(conn))

    assert row["cost_usd"] == 0
    assert row["duration_seconds"] == 0
    assert row["input_tokens"] == 0
    assert row["output_tokens"] is None


HUGE = 10**308


def test_agent_costs_returns_floats_for_every_measured_number(conn):
    agent_run(conn, 1, cost_usd=HUGE, duration_s=3, usage={"input": 7})

    [row] = traces_query.agent_costs(events_of(conn))

    assert isinstance(row["cost_usd"], float)
    assert isinstance(row["duration_seconds"], float)
    assert isinstance(row["input_tokens"], float)


def test_run_cost_mixes_a_huge_integer_with_floats_without_failing(conn):
    agent_run(conn, 1, cost_usd=HUGE)
    agent_run(conn, 2, cost_usd=0.5)

    _, total = costs_of(conn)

    assert total["cost_usd"] == 1e308


def test_run_cost_is_none_when_the_sum_overflows(conn):
    agent_run(conn, 1, cost_usd=HUGE, usage={"input": HUGE})
    agent_run(conn, 2, cost_usd=1.7e308, usage={"input": 1.7e308})

    _, total = costs_of(conn)

    assert total["cost_usd"] is None
    assert total["input_tokens"] is None
    assert total["output_tokens"] == 0


def test_list_jobs_gives_none_when_the_cost_overflows(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})
    agent_run(conn, 1, cost_usd=HUGE)
    agent_run(conn, 2, cost_usd=HUGE)

    [job] = traces_query.list_jobs(conn)

    assert job["cost_usd"] is None


def test_overall_stats_gives_none_when_the_costs_overflow(conn):
    for job in (JOB, OTHER_JOB):
        add_event(conn, "job_start", 0, job, detail={"title": "T"})
        run_totals(conn, 1, job=job, spent_usd=HUGE)

    stats = traces_stats.overall_stats(conn)

    assert stats["cost_usd"] is None
    assert stats["avg_job_cost_usd"] is None


def test_overall_stats_with_two_huge_jobs_below_the_limit_still_adds_up(conn):
    for job, spent in ((JOB, HUGE), (OTHER_JOB, 0.5)):
        add_event(conn, "job_start", 0, job, detail={"title": "T"})
        run_totals(conn, 1, job=job, spent_usd=spent)

    stats = traces_stats.overall_stats(conn)

    assert stats["cost_usd"] == 1e308
    assert stats["avg_job_cost_usd"] == 5e307


TOKEN_DETAIL_KEYS = {"input", "output", "cache_read", "cache_creation"}


def only_job(conn):
    [job] = traces_query.list_jobs(conn, now="2026-12-03T11:00:00Z")
    return job


def test_list_jobs_sums_the_token_detail_by_key_counting_none_as_zero(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})
    add_agent(conn, "a1", "implementer", 1, 2, tokens=(10, 3, 100, 7, 0, 0))
    add_agent(conn, "a2", "reviewer", 3, 4, tokens=(5, None, 50, 0, 0, 0))

    job = only_job(conn)

    assert job["tokens_detail"] == {"input": 15, "output": 3, "cache_read": 150, "cache_creation": 7}
    assert job["tokens"] == 175


def test_list_jobs_token_detail_is_none_per_key_without_data(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})
    add_agent(conn, "a1", "implementer", 1, 2)

    job = only_job(conn)

    assert set(job["tokens_detail"]) == TOKEN_DETAIL_KEYS
    assert set(job["tokens_detail"].values()) == {None}
    assert job["tokens"] == 0


def test_list_jobs_token_detail_keeps_none_only_for_the_keys_without_data(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})
    add_agent(conn, "a1", "implementer", 1, 2, tokens=(4, None, None, None, 0, 0))

    job = only_job(conn)

    assert job["tokens_detail"] == {"input": 4, "output": None, "cache_read": None, "cache_creation": None}


def test_list_jobs_token_detail_changes_while_the_job_is_running(conn):
    add_event(conn, "job_start", 0, JOB, detail={"title": "T"})
    add_agent(conn, "a1", "implementer", 1, 2, tokens=(1, 1, 1, 1, 0, 0))
    before = only_job(conn)

    add_agent(conn, "a2", "reviewer", 3, 4, tokens=(2, 2, 2, 2, 0, 0))
    after = only_job(conn)

    assert before["tokens_detail"]["input"] == 1
    assert after["tokens_detail"] == {"input": 3, "output": 3, "cache_read": 3, "cache_creation": 3}
    assert after["status"] == "running"
