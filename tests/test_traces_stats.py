"""Integration tests for ``traces_stats`` over a real SQLite database seeded with the store API."""

import pytest
import traces_stats
import traces_store
from traces_support import (
    HUMAN_ACTOR,
    SESSION,
    add_agent,
    add_event,
    add_tool,
    add_verdict,
    at,
)

JOB = "web"
OTHER_JOB = "other"
THIRD_JOB = "third"
APPROVED = "APROBADA"
REJECTED = "RECHAZADA"
AGENT_TOOL = "a-impl"


@pytest.fixture
def conn(tmp_path):
    (tmp_path / ".harness").mkdir()
    connection = traces_store.open_store(str(tmp_path))
    yield connection
    connection.close()


def by_key(items, key):
    return {item[key]: item for item in items}


def seed_closed_job(conn, job_id, impl_seconds, tokens=(10, 20, 30, 40, 500, 3)):
    """A job from t=0 to t=1000 with one implementer."""
    add_event(conn, "job_start", 0, job_id, detail={"title": "T", "branch": "b"})
    add_agent(conn, "impl-" + job_id, "implementer", 10, 10 + impl_seconds, job_id, tokens)
    add_event(conn, "close", 1000, job_id, detail={"result": "approved"})


def test_agent_tool_calls_returns_the_calls_of_the_agent_in_order(conn):
    add_tool(conn, "t1", AGENT_TOOL, JOB, "Bash", 1, 3, "ok")
    add_tool(conn, "t2", AGENT_TOOL, JOB, "Read", 4, 5, "error")
    add_tool(conn, "t3", "someone-else", JOB, "Bash", 4, 5, "ok")

    calls = traces_stats.agent_tool_calls(conn, AGENT_TOOL, 0)

    assert [call["tool_use_id"] for call in calls] == ["t1", "t2"]
    assert calls[0]["tool_name"] == "Bash"
    assert calls[0]["status"] == "ok"
    assert calls[0]["duration_seconds"] == 2
    assert calls[0]["result_snippet"] == "out"
    assert calls[1]["status"] == "error"


def test_agent_tool_calls_cursor_returns_only_newer_rows(conn):
    add_tool(conn, "t1", AGENT_TOOL, JOB, "Bash", 1, 3, "ok")
    add_tool(conn, "t2", AGENT_TOOL, JOB, "Read", 4, 5, "ok")
    first = traces_stats.agent_tool_calls(conn, AGENT_TOOL, 0)[0]

    calls = traces_stats.agent_tool_calls(conn, AGENT_TOOL, first["id"])

    assert [call["tool_use_id"] for call in calls] == ["t2"]


def test_agent_tool_calls_of_an_agent_without_tools_is_empty(conn):
    assert traces_stats.agent_tool_calls(conn, "nobody", 0) == []


def test_agent_tool_call_without_close_has_no_duration(conn):
    add_tool(conn, "t1", AGENT_TOOL, JOB, "Bash", 1, None, "running")

    [call] = traces_stats.agent_tool_calls(conn, AGENT_TOOL, 0)

    assert call["status"] == "running"
    assert call["duration_seconds"] is None


def test_job_stats_counts_rejections_per_stage(conn):
    add_verdict(conn, 10, JOB, 1, REJECTED, iteration=1)
    add_verdict(conn, 20, JOB, 1, REJECTED, iteration=2)
    add_verdict(conn, 30, JOB, 1, APPROVED, iteration=3)
    add_verdict(conn, 30, JOB, 2, APPROVED)

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    rejections = by_key(stats["rejections_by_stage"], "stage")
    assert rejections[1]["rejections"] == 2
    assert rejections[2]["rejections"] == 0


def test_job_stats_ignores_pause_resume_and_human_prompts(conn):
    seed_closed_job(conn, JOB, 50)
    add_event(conn, "pause", 100, JOB, detail={"reason": "decision"})
    add_event(conn, "resume", 400, JOB, actor=HUMAN_ACTOR, detail={"decision": "approve"})
    add_event(conn, "turn_end", 500, JOB)
    add_event(conn, "prompt", 540, JOB, detail={"prompt": "continue"})

    stats = traces_stats.job_stats(conn, JOB, now=at(2000))

    assert stats["total_seconds"] == 1000
    assert "human_wait_seconds" not in stats
    assert "harness_seconds" not in stats
    assert stats["approvals"] == {"reviewers": 0}


def test_job_stats_tokens_and_time_by_agent_type(conn):
    seed_closed_job(conn, JOB, 50)
    add_agent(conn, "impl2", "implementer", 70, 100, JOB, (1, 2, 3, 4, 9, 1))
    add_agent(conn, "rev", "reviewer", 110, 120, JOB)

    stats = traces_stats.job_stats(conn, JOB, now=at(2000))

    types = by_key(stats["by_agent_type"], "agent_type")
    assert types["implementer"]["agents"] == 2
    assert types["implementer"]["tokens"] == 100 + 10
    assert types["implementer"]["seconds"] == 80
    assert types["reviewer"]["tokens"] == 0
    assert stats["tokens"] == 110


def test_job_stats_ignores_phantom_agents(conn):
    seed_closed_job(conn, JOB, 50)
    add_agent(conn, "ghost", "harness:orchestrator", None, 99, JOB)

    stats = traces_stats.job_stats(conn, JOB, now=at(2000))

    assert [item["agent_type"] for item in stats["by_agent_type"]] == ["implementer"]


def test_job_stats_tool_error_rate_ignores_running_calls(conn):
    add_tool(conn, "t1", AGENT_TOOL, JOB, "Bash", 1, 2, "ok")
    add_tool(conn, "t2", AGENT_TOOL, JOB, "Bash", 3, 4, "ok")
    add_tool(conn, "t3", AGENT_TOOL, JOB, "Read", 5, 6, "error")
    add_tool(conn, "t4", AGENT_TOOL, JOB, "Read", 7, None, "running")

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    tools = by_key(stats["tools"], "tool_name")
    assert tools["Bash"]["calls"] == 2
    assert tools["Bash"]["errors"] == 0
    assert tools["Read"]["calls"] == 2
    assert tools["Read"]["errors"] == 1
    assert tools["Read"]["error_rate"] == 1.0
    assert stats["tool_error_rate"] == pytest.approx(1 / 3)
    assert stats["tools"][0]["tool_name"] in {"Bash", "Read"}


def test_job_stats_tool_error_rate_is_none_without_closed_calls(conn):
    add_tool(conn, "t1", AGENT_TOOL, JOB, "Bash", 1, None, "running")

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert stats["tool_error_rate"] is None
    assert by_key(stats["tools"], "tool_name")["Bash"]["error_rate"] is None


def test_job_stats_counts_review_rounds_per_stage(conn):
    for seconds, stage, iteration in ((10, 1, 1), (20, 1, 2), (30, 2, 1)):
        add_event(conn, "review_start", seconds, JOB, stage=stage, iteration=iteration,
                  detail={"stages": [stage]})

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert stats["rounds_by_stage"] == [{"stage": 1, "rounds": 2}, {"stage": 2, "rounds": 1}]


def test_job_stats_has_no_rounds_by_batch(conn):
    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert "rounds_by_batch" not in stats


def test_job_stats_puts_old_rounds_of_several_stages_last_under_a_null_stage(conn):
    add_event(conn, "review_start", 10, JOB, batch=1, iteration=1, detail={"stages": [1, 2]})
    add_event(conn, "review_start", 20, JOB, batch=1, iteration=2, detail={"stages": [1, 2]})
    add_event(conn, "review_start", 30, JOB, stage=3, iteration=1, detail={"stages": [3]})

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert stats["rounds_by_stage"] == [{"stage": 3, "rounds": 1}, {"stage": None, "rounds": 2}]


def test_job_stats_reads_the_stage_of_an_old_round_of_one_stage(conn):
    add_event(conn, "review_start", 10, JOB, batch=1, iteration=1, detail={"stages": [2]})

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert stats["rounds_by_stage"] == [{"stage": 2, "rounds": 1}]


def test_rejections_of_new_data_count_per_stage_and_iteration(conn):
    add_verdict(conn, 10, JOB, 1, REJECTED, batch=None)
    add_verdict(conn, 11, JOB, 1, REJECTED, reviewer="test-reviewer", batch=None)
    add_verdict(conn, 20, JOB, 1, REJECTED, iteration=2, batch=None)

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert by_key(stats["rejections_by_stage"], "stage")[1]["rejections"] == 2


def test_job_stats_counts_only_reviewer_approvals(conn):
    add_verdict(conn, 10, JOB, 1, APPROVED)
    add_verdict(conn, 11, JOB, 2, APPROVED, reviewer="test-reviewer")
    add_verdict(conn, 12, JOB, 3, REJECTED)

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert stats["approvals"] == {"reviewers": 2}


def test_job_stats_of_an_unknown_job_is_empty_without_errors(conn):
    stats = traces_stats.job_stats(conn, "missing", now=at(100))

    assert stats["total_seconds"] is None
    assert stats["tokens"] == 0
    assert stats["by_agent_type"] == []
    assert stats["tools"] == []
    assert stats["tool_error_rate"] is None
    assert stats["approvals"] == {"reviewers": 0}


def test_overall_stats_median_and_p95_of_agent_durations(conn):
    for job_id, seconds in (("j1", 10), ("j2", 20), ("j3", 30)):
        seed_closed_job(conn, job_id, seconds)

    stats = traces_stats.overall_stats(conn, now=at(2000))

    implementer = by_key(stats["agent_durations"], "agent_type")["implementer"]
    assert stats["job_count"] == 3
    assert implementer["count"] == 3
    assert implementer["median_seconds"] == 20
    assert implementer["p95_seconds"] == 30


def test_overall_stats_with_one_job_median_equals_p95(conn):
    seed_closed_job(conn, JOB, 42)

    stats = traces_stats.overall_stats(conn, now=at(2000))

    implementer = by_key(stats["agent_durations"], "agent_type")["implementer"]
    assert implementer["median_seconds"] == implementer["p95_seconds"] == 42


def test_overall_stats_without_jobs_has_zeros_and_none(conn):
    stats = traces_stats.overall_stats(conn, now=at(2000))

    assert stats["job_count"] == 0
    assert stats["agent_durations"] == []
    assert stats["avg_tokens_per_job"] is None
    assert stats["avg_rejections_per_stage"] is None
    assert "human_wait_percent" not in stats
    assert stats["approvals"] == {"reviewers": 0}


def test_overall_stats_average_tokens_per_job(conn):
    seed_closed_job(conn, "j1", 10, tokens=(10, 0, 0, 0, 1, 1))
    seed_closed_job(conn, "j2", 10, tokens=(30, 0, 0, 0, 1, 1))

    stats = traces_stats.overall_stats(conn, now=at(2000))

    assert stats["avg_tokens_per_job"] == 20


def test_overall_stats_average_rejections_per_stage(conn):
    add_verdict(conn, 10, OTHER_JOB, 1, REJECTED, iteration=1)
    add_verdict(conn, 11, OTHER_JOB, 1, REJECTED, iteration=2)
    add_verdict(conn, 12, OTHER_JOB, 1, APPROVED, iteration=3)
    add_verdict(conn, 13, THIRD_JOB, 1, APPROVED)

    stats = traces_stats.overall_stats(conn, now=at(2000))

    assert stats["avg_rejections_per_stage"] == 1


def test_overall_stats_counts_only_reviewer_approvals_and_has_no_person_wait(conn):
    add_verdict(conn, 10, JOB, 1, APPROVED)
    add_verdict(conn, 11, OTHER_JOB, 1, APPROVED)
    add_event(conn, "pause", 15, OTHER_JOB, detail={"reason": "decision"})
    add_event(conn, "resume", 20, OTHER_JOB, actor=HUMAN_ACTOR, detail={"decision": "approve"})

    stats = traces_stats.overall_stats(conn, now=at(2000))

    assert stats["approvals"] == {"reviewers": 2}
    assert "human_wait_percent" not in stats


def test_overall_stats_skips_agents_without_a_duration(conn):
    add_event(conn, "job_start", 0, JOB, detail={})
    add_agent(conn, "odd", "implementer", None, 5, JOB)
    traces_store.start_tool_call(conn, "tu", session_id=SESSION, agent_id="odd", tool_name="Bash")

    stats = traces_stats.overall_stats(conn, now=at(100))

    assert stats["agent_durations"] == []


def test_two_reviewers_rejecting_the_same_round_count_one_rejection(conn):
    add_verdict(conn, 10, JOB, 1, REJECTED, reviewer="reviewer")
    add_verdict(conn, 11, JOB, 1, REJECTED, reviewer="test-reviewer")

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert by_key(stats["rejections_by_stage"], "stage")[1]["rejections"] == 1


def test_a_re_registered_verdict_counts_once_and_the_last_one_wins(conn):
    add_verdict(conn, 10, JOB, 1, REJECTED)
    add_verdict(conn, 20, JOB, 1, APPROVED)
    add_verdict(conn, 30, JOB, 2, REJECTED)
    add_verdict(conn, 31, JOB, 2, REJECTED)

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    rejections = by_key(stats["rejections_by_stage"], "stage")
    assert rejections[1]["rejections"] == 0
    assert rejections[2]["rejections"] == 1
    assert stats["approvals"]["reviewers"] == 1


def test_reviewer_approvals_are_counted_per_reviewer_stage_and_iteration(conn):
    add_verdict(conn, 10, JOB, 1, APPROVED)
    add_verdict(conn, 11, JOB, 1, APPROVED)
    add_verdict(conn, 12, JOB, 1, APPROVED, reviewer="test-reviewer")
    add_verdict(conn, 13, JOB, 1, APPROVED, iteration=2)

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert stats["approvals"]["reviewers"] == 3


def test_stages_and_batches_are_sorted_numerically_with_none_last(conn):
    for stage in (10, 2, None):
        add_verdict(conn, 10, JOB, stage, REJECTED)
    for stage in (10, 2, None):
        add_event(conn, "review_start", 20, JOB, stage=stage, iteration=1, detail={})

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert [item["stage"] for item in stats["rejections_by_stage"]] == [2, 10, None]
    assert [item["stage"] for item in stats["rounds_by_stage"]] == [2, 10, None]


MAIN_AGENT = "main:" + SESSION
MAIN_TOKENS = (1000, 0, 0, 0, 1, 1)


def seed_shared_orchestrator(conn):
    """Two jobs touched by the same session: its main agent shows up in both timelines."""
    seed_closed_job(conn, "j1", 10)
    seed_closed_job(conn, "j2", 10)
    traces_store.upsert_session(conn, SESSION, started_at=at(0))
    add_agent(conn, MAIN_AGENT, "orchestrator", 0, None, None, MAIN_TOKENS)


def test_overall_stats_count_the_shared_orchestrator_once_in_agent_durations(conn):
    seed_shared_orchestrator(conn)

    stats = traces_stats.overall_stats(conn, now=at(2000))

    orchestrator = by_key(stats["agent_durations"], "agent_type")["orchestrator"]
    assert orchestrator["count"] == 1
    assert by_key(stats["agent_durations"], "agent_type")["implementer"]["count"] == 2


def test_overall_stats_count_the_shared_orchestrator_tokens_once_in_the_average(conn):
    seed_shared_orchestrator(conn)

    stats = traces_stats.overall_stats(conn, now=at(2000))

    assert stats["avg_tokens_per_job"] == (100 + 100 + 1000) / 2


def test_the_same_stage_rejected_in_two_batches_counts_both_rejections(conn):
    add_verdict(conn, 10, JOB, 1, REJECTED, batch=1)
    add_verdict(conn, 20, JOB, 1, REJECTED, batch=2)

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert by_key(stats["rejections_by_stage"], "stage")[1]["rejections"] == 2


def test_a_verdict_of_another_batch_does_not_replace_a_rejection(conn):
    add_verdict(conn, 10, JOB, 1, REJECTED, batch=1)
    add_verdict(conn, 20, JOB, 1, APPROVED, batch=2)

    stats = traces_stats.job_stats(conn, JOB, now=at(100))

    assert by_key(stats["rejections_by_stage"], "stage")[1]["rejections"] == 1
    assert stats["approvals"]["reviewers"] == 1


def seed_code_and_agent_session(conn):
    add_event(conn, "phase", 5, detail={"phase": "planning"})
    add_event(conn, "gate", 900, detail={"gate": "tdd"})
    add_event(conn, "close", 1000, detail={"result": "approved"})
    traces_store.upsert_session(conn, "s-plan", current_job_id=JOB, started_at=at(0), ended_at=at(200))
    traces_store.upsert_agent(
        conn, "main:s-plan", session_id="s-plan", agent_type="orchestrator", started_at=at(0)
    )
    traces_store.set_agent_usage(
        conn, "main:s-plan", input_tokens=10, output_tokens=20, cache_read_tokens=30,
        cache_creation_tokens=40, context_tokens=1, tool_uses=2,
    )
    add_event(
        conn, "agent_run", 200, session_id="s-plan", agent_id="main:s-plan", stage=0,
        detail={"agent": "fabrica:planner", "session_id": "s-plan"},
    )


def test_job_stats_does_not_count_the_code_lane_as_an_agent(conn):
    seed_code_and_agent_session(conn)

    by_type = by_key(traces_stats.job_stats(conn, JOB, now=at(2000))["by_agent_type"], "agent_type")

    assert "code" not in by_type
    assert by_type["planner"]["agents"] == 1
    assert by_type["planner"]["tokens"] == 100


def test_overall_stats_ignores_the_code_lane_in_durations_and_token_average(conn):
    seed_code_and_agent_session(conn)

    stats = traces_stats.overall_stats(conn, now=at(2000))

    assert [row["agent_type"] for row in stats["agent_durations"]] == ["planner"]
    assert stats["avg_tokens_per_job"] == 100


def add_step(conn, seconds, duration):
    add_event(
        conn, "step", seconds, job_id=JOB,
        detail={"step": "combine", "started_at": at(seconds), "ended_at": at(seconds + 1),
                "duration_s": duration, "result": "ok"},
    )


def add_agent_run(conn, seconds, duration):
    add_event(conn, "agent_run", seconds, job_id=JOB, detail={"agent": "implementer", "duration_s": duration})


def test_job_stats_time_split_sums_steps_and_agent_runs(conn):
    add_step(conn, 10, 3)
    add_step(conn, 20, 2)
    add_agent_run(conn, 30, 40)
    add_agent_run(conn, 40, 20)

    split = traces_stats.job_stats(conn, JOB, now=at(1000))["time_split"]

    assert split == {"python_seconds": 5.0, "agents_seconds": 60.0}


def test_job_stats_time_split_is_none_without_steps_or_agent_runs(conn):
    add_event(conn, "phase", 10, job_id=JOB, detail={"phase": "planning"})

    split = traces_stats.job_stats(conn, JOB, now=at(1000))["time_split"]

    assert split == {"python_seconds": None, "agents_seconds": None}


def test_job_stats_time_split_ignores_malformed_durations(conn):
    add_step(conn, 10, "3")
    add_step(conn, 20, 2)
    add_agent_run(conn, 30, -5)

    split = traces_stats.job_stats(conn, JOB, now=at(1000))["time_split"]

    assert split == {"python_seconds": 2.0, "agents_seconds": None}


def test_job_stats_of_an_unknown_job_has_an_empty_time_split(conn):
    split = traces_stats.job_stats(conn, "nope", now=at(1000))["time_split"]

    assert split == {"python_seconds": None, "agents_seconds": None}
