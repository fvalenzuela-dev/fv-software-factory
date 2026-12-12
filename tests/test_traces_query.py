"""Integration tests for ``traces_query`` over a real SQLite database seeded with the store API.

The queries are read-only: the database is built with ``traces_store`` and read back through
``traces_query`` with an injected clock (``now``) so every duration is deterministic.
"""

import pytest
import traces_query
import traces_store
from traces_support import (
    HUMAN_ACTOR,
    SESSION,
    add_agent,
    add_event,
    at,
)

JOB = "web"
OTHER_JOB = "other"
AGENT_MESSAGE_PROMPT = '<agent-message from="implementer">Done: 3 files changed</agent-message>'


@pytest.fixture
def conn(tmp_path):
    (tmp_path / ".harness").mkdir()
    connection = traces_store.open_store(str(tmp_path))
    yield connection
    connection.close()


def stage_set(conn, seconds, stage, status="implementing", batch=None):
    add_event(conn, "stage_set", seconds, batch=batch, stage=stage, detail={"status": status})


def review_start(conn, seconds, stage, iteration):
    add_event(
        conn, "review_start", seconds, stage=stage, iteration=iteration,
        detail={"reviewers": ["reviewer", "test-reviewer"], "stages": [stage]},
    )


def legacy_review_start(conn, seconds, batch, iteration, stages):
    """A ``review_start`` written before stages stopped being grouped (carries a batch)."""
    add_event(
        conn, "review_start", seconds, batch=batch, iteration=iteration,
        detail={"reviewers": ["reviewer", "test-reviewer"], "stages": stages},
    )


def lanes_by_id(timeline):
    return {lane["agent_id"]: lane for lane in timeline if lane["agent_id"]}


@pytest.fixture
def seeded_job(conn):
    """A planner, one stage with an implementer and two parallel reviewers."""
    add_agent(conn, "a-plan", "planner", 0, 10)
    stage_set(conn, 20, 1)
    add_agent(conn, "a-impl", "implementer", 21, 50, tokens=(10, 20, 30, 40, 500, 3))
    review_start(conn, 51, 1, 1)
    add_agent(conn, "a-rev", "reviewer", 52, 60)
    add_agent(conn, "a-trev", "test-reviewer", 52, 70)
    return conn


def test_timeline_has_one_lane_per_agent_with_derived_durations(seeded_job):
    timeline = traces_query.job_timeline(seeded_job, JOB, now=at(1000))

    lanes = lanes_by_id(timeline)
    assert len(timeline) == 4
    assert lanes["a-plan"]["duration_seconds"] == 10
    assert lanes["a-impl"]["duration_seconds"] == 29
    assert lanes["a-rev"]["duration_seconds"] == 8
    assert lanes["a-trev"]["duration_seconds"] == 18
    assert lanes["a-impl"]["started_at"] == at(21)
    assert lanes["a-impl"]["ended_at"] == at(50)


def test_timeline_lanes_are_ordered_by_start(seeded_job):
    timeline = traces_query.job_timeline(seeded_job, JOB, now=at(1000))

    starts = [lane["started_at"] for lane in timeline]
    assert starts == sorted(starts)


def test_round_stage_prefers_the_stage_column():
    assert traces_query.round_stage({"stage": 3, "detail": {"stages": [9]}}) == 3


def test_round_stage_reads_the_single_stage_of_an_old_event():
    assert traces_query.round_stage({"stage": None, "detail": {"stages": [2]}}) == 2


def test_round_stage_is_none_for_an_old_round_of_several_stages():
    assert traces_query.round_stage({"stage": None, "detail": {"stages": [1, 2]}}) is None


def test_round_stage_is_none_without_detail():
    assert traces_query.round_stage({"stage": None, "detail": {}}) is None
    assert traces_query.round_stage({"stage": None, "detail": None}) is None


def test_planner_belongs_to_stage_zero(seeded_job):
    lane = lanes_by_id(traces_query.job_timeline(seeded_job, JOB, now=at(1000)))["a-plan"]

    assert lane["stage"] == 0
    assert lane["iteration"] is None
    assert lane["batch"] is None


def test_reviewers_share_the_round_stage_and_iteration(seeded_job):
    lanes = lanes_by_id(traces_query.job_timeline(seeded_job, JOB, now=at(1000)))

    for agent_id in ("a-rev", "a-trev"):
        assert lanes[agent_id]["stage"] == 1
        assert lanes[agent_id]["iteration"] == 1
        assert lanes[agent_id]["batch"] is None
        assert "stages" not in lanes[agent_id]


def test_implementer_takes_the_stage_of_the_last_stage_set(seeded_job):
    lane = lanes_by_id(traces_query.job_timeline(seeded_job, JOB, now=at(1000)))["a-impl"]

    assert lane["stage"] == 1
    assert lane["iteration"] == 1
    assert lane["batch"] is None


def test_lane_carries_tokens_and_tool_uses(seeded_job):
    lane = lanes_by_id(traces_query.job_timeline(seeded_job, JOB, now=at(1000)))["a-impl"]

    assert lane["tokens"] == {
        "input": 10, "output": 20, "cache_read": 30, "cache_creation": 40, "context": 500,
    }
    assert lane["tool_uses"] == 3


def test_agent_without_token_totals_reports_none(seeded_job):
    lane = lanes_by_id(traces_query.job_timeline(seeded_job, JOB, now=at(1000)))["a-rev"]

    assert lane["tokens"] == {
        "input": None, "output": None, "cache_read": None, "cache_creation": None,
        "context": None,
    }


def test_rejection_moves_the_second_implementer_and_reviewers_to_iteration_two(seeded_job):
    stage_set(seeded_job, 80, 1, status="returned")
    add_agent(seeded_job, "a-impl2", "implementer", 81, 100)
    review_start(seeded_job, 101, 1, 2)
    add_agent(seeded_job, "a-rev2", "reviewer", 102, 110)

    lanes = lanes_by_id(traces_query.job_timeline(seeded_job, JOB, now=at(1000)))

    assert lanes["a-impl"]["iteration"] == 1
    assert lanes["a-impl2"]["stage"] == 1
    assert lanes["a-impl2"]["iteration"] == 2
    assert lanes["a-rev2"]["iteration"] == 2
    assert lanes["a-rev"]["iteration"] == 1


def test_a_review_of_the_previous_stage_does_not_count_for_the_next_implementer(seeded_job):
    stage_set(seeded_job, 200, 2)
    add_agent(seeded_job, "b-impl", "implementer", 201, 250)
    review_start(seeded_job, 251, 2, 1)
    add_agent(seeded_job, "b-rev", "reviewer", 252, 260)

    lanes = lanes_by_id(traces_query.job_timeline(seeded_job, JOB, now=at(1000)))

    assert (lanes["b-impl"]["stage"], lanes["b-impl"]["iteration"]) == (2, 1)
    assert (lanes["b-rev"]["stage"], lanes["b-rev"]["iteration"]) == (2, 1)
    assert lanes["a-impl"]["stage"] == 1


def test_reviewer_takes_stage_and_iteration_of_the_last_review_start(conn):
    review_start(conn, 10, 4, 2)
    add_agent(conn, "r4", "reviewer", 11, 20)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))["r4"]

    assert (lane["stage"], lane["iteration"], lane["batch"]) == (4, 2, None)


def test_reviewer_of_an_old_round_of_several_stages_keeps_its_batch(conn):
    legacy_review_start(conn, 10, 1, 1, [1, 2])
    add_agent(conn, "old-rev", "reviewer", 11, 20)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))["old-rev"]

    assert (lane["stage"], lane["iteration"], lane["batch"]) == (None, 1, 1)


def test_reviewer_of_an_old_round_of_one_stage_gets_its_stage(conn):
    legacy_review_start(conn, 10, 1, 1, [2])
    add_agent(conn, "old-rev", "reviewer", 11, 20)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))["old-rev"]

    assert lane["stage"] == 2


def test_implementer_of_an_old_batch_keeps_its_batch_and_stage(conn):
    stage_set(conn, 5, 1, batch=1)
    add_agent(conn, "old-impl", "implementer", 6, 30)
    legacy_review_start(conn, 31, 1, 1, [1])
    stage_set(conn, 40, 1, status="returned", batch=1)
    add_agent(conn, "old-impl2", "implementer", 41, 50)

    lanes = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))

    assert (lanes["old-impl"]["stage"], lanes["old-impl"]["iteration"], lanes["old-impl"]["batch"]) == (1, 1, 1)
    assert (lanes["old-impl2"]["stage"], lanes["old-impl2"]["iteration"]) == (1, 2)


def test_reviewer_without_a_previous_review_start_has_no_stage(conn):
    add_agent(conn, "lost-rev", "reviewer", 11, 20)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))["lost-rev"]

    assert (lane["stage"], lane["iteration"], lane["batch"]) == (None, None, None)


def test_direct_path_implementer_without_stage_events_has_no_stage(conn):
    add_agent(conn, "d-impl", "implementer", 5, 30)
    add_event(conn, "review_start", 31, batch=None, iteration=1, detail={"reviewers": ["reviewer"]})
    add_agent(conn, "d-rev", "reviewer", 32, 40)

    lanes = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))

    assert (lanes["d-impl"]["stage"], lanes["d-impl"]["iteration"]) == (None, 1)
    assert (lanes["d-rev"]["stage"], lanes["d-rev"]["iteration"]) == (None, 1)


def test_plugin_prefixed_agent_types_are_attributed_like_bare_ones(conn):
    add_agent(conn, "p", "harness:planner", 0, 10)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))["p"]

    assert lane["stage"] == 0
    assert lane["agent_type"] == "planner"


def test_pause_and_resume_events_no_longer_create_wait_lanes(conn):
    add_event(conn, "pause", 100, detail={"reason": "decision"})
    add_event(conn, "resume", 160, actor=HUMAN_ACTOR, detail={"decision": "approve"})
    add_agent(conn, "a-impl", "implementer", 10, 50)

    timeline = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert [lane["lane_kind"] for lane in timeline] == ["agent"]
    assert not hasattr(traces_query, "LANE_HUMAN_WAIT")


def test_turn_end_followed_by_a_human_prompt_creates_no_lane(conn):
    add_event(conn, "turn_end", 100)
    add_event(conn, "prompt", 145, actor=None, detail={"prompt": "go on"})

    assert traces_query.job_timeline(conn, JOB, now=at(1000)) == []


def test_agent_lanes_carry_no_wait_fields(conn):
    add_agent(conn, "a-impl", "implementer", 10, 50)

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert "wait_type" not in lane
    assert "actor" not in lane


def test_architect_howard_is_not_attributed_to_the_planning_stage(conn):
    add_agent(conn, "arch", "architect-howard", 0, 10)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))["arch"]

    assert lane["stage"] is None
    assert lane["iteration"] is None
    assert traces_query.PLANNING_TYPES == frozenset(("planner",))


def test_running_agent_lasts_until_now_and_is_marked_running(conn):
    add_agent(conn, "live", "implementer", 10, None)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(70)))["live"]

    assert lane["running"] is True
    assert lane["ended_at"] is None
    assert lane["duration_seconds"] == 60


def test_finished_agent_is_not_running(seeded_job):
    lane = lanes_by_id(traces_query.job_timeline(seeded_job, JOB, now=at(1000)))["a-plan"]

    assert lane["running"] is False


def test_agents_of_another_job_in_the_same_session_do_not_appear(seeded_job):
    add_agent(seeded_job, "x-impl", "implementer", 5, 9, job_id=OTHER_JOB)

    timeline = traces_query.job_timeline(seeded_job, JOB, now=at(1000))

    assert "x-impl" not in lanes_by_id(timeline)


def test_phantom_agent_without_start_or_tools_is_ignored(seeded_job):
    add_agent(seeded_job, "ghost", "harness:orchestrator", None, 99)

    timeline = traces_query.job_timeline(seeded_job, JOB, now=at(1000))

    assert "ghost" not in lanes_by_id(timeline)
    assert len(timeline) == 4


def test_agent_without_start_but_with_tool_calls_is_kept_without_duration(conn):
    add_agent(conn, "odd", "implementer", None, 99)
    traces_store.start_tool_call(conn, "tu1", session_id=SESSION, agent_id="odd", tool_name="Bash")

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(1000)))["odd"]

    assert lane["duration_seconds"] is None
    assert lane["batch"] is None


def test_orchestrator_lane_comes_from_the_main_agent_of_the_job_session(conn):
    traces_store.upsert_session(
        conn, SESSION, current_job_id=JOB, started_at=at(0), ended_at=at(500)
    )
    traces_store.upsert_agent(
        conn, "main:s1", session_id=SESSION, agent_type="orchestrator", job_id=None,
        started_at=at(0),
    )

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert lane["lane_kind"] == "orchestrator"
    assert lane["agent_id"] == "main:s1"
    assert lane["ended_at"] == at(500)
    assert lane["duration_seconds"] == 500
    assert lane["running"] is False


def test_orchestrator_of_an_open_session_is_running(conn):
    traces_store.upsert_session(conn, SESSION, current_job_id=JOB, started_at=at(0))
    traces_store.upsert_agent(
        conn, "main:s1", session_id=SESSION, agent_type="orchestrator", started_at=at(0)
    )

    [lane] = traces_query.job_timeline(conn, JOB, now=at(90))

    assert lane["running"] is True
    assert lane["duration_seconds"] == 90


def test_main_agent_of_a_session_on_another_job_is_not_in_the_timeline(conn):
    traces_store.upsert_session(conn, SESSION, current_job_id=OTHER_JOB, started_at=at(0))
    traces_store.upsert_agent(
        conn, "main:s1", session_id=SESSION, agent_type="orchestrator", started_at=at(0)
    )

    assert traces_query.job_timeline(conn, JOB, now=at(90)) == []


def test_unknown_job_has_an_empty_timeline(seeded_job):
    assert traces_query.job_timeline(seeded_job, "missing", now=at(1000)) == []


def test_empty_database_has_no_jobs_and_no_events(conn):
    assert traces_query.list_jobs(conn, now=at(10)) == []
    assert traces_query.job_events(conn, JOB, 0) == []


def test_list_jobs_summarizes_a_closed_job(seeded_job):
    add_event(seeded_job, "job_start", 1, detail={"title": "Web traces", "branch": "feature/web"})
    add_event(seeded_job, "close", 300, detail={"result": "approved"})

    [job] = traces_query.list_jobs(seeded_job, now=at(1000))

    assert job["job_id"] == JOB
    assert job["title"] == "Web traces"
    assert job["branch"] == "feature/web"
    assert job["status"] == "approved"
    assert job["started_at"] == at(1)
    assert job["ended_at"] == at(300)
    assert job["duration_seconds"] == 299
    assert job["agent_count"] == 4
    assert job["tokens"] == 100


def test_list_jobs_marks_open_jobs_as_running_even_with_pause_events(conn):
    add_event(conn, "job_start", 1, detail={"title": "Open", "branch": "feature/web"})
    add_event(conn, "job_start", 5, job_id=OTHER_JOB, detail={"title": "Old", "branch": "x"})
    add_event(conn, "pause", 9, job_id=OTHER_JOB, detail={"reason": "decision"})

    jobs = {job["job_id"]: job for job in traces_query.list_jobs(conn, now=at(61))}

    assert jobs[JOB]["status"] == "running"
    assert jobs[JOB]["ended_at"] is None
    assert jobs[JOB]["duration_seconds"] == 60
    assert jobs[OTHER_JOB]["status"] == "running"
    assert not hasattr(traces_query, "STATE_PAUSED")


def test_list_jobs_after_a_pause_and_resume_is_running(conn):
    add_event(conn, "pause", 9)
    add_event(conn, "resume", 20, actor=HUMAN_ACTOR)

    [job] = traces_query.list_jobs(conn, now=at(61))

    assert job["status"] == "running"


def test_list_jobs_does_not_count_phantom_agents(seeded_job):
    add_agent(seeded_job, "ghost", "harness:orchestrator", None, 99)
    add_event(seeded_job, "job_start", 1, detail={"title": "T", "branch": "b"})

    [job] = traces_query.list_jobs(seeded_job, now=at(1000))

    assert job["agent_count"] == 4


def test_list_jobs_tokens_are_none_safe(conn):
    add_agent(conn, "a", "planner", 0, 5)
    add_event(conn, "plan_path", 0, detail={"branch": "feature/web", "plan": "web.md"})

    [job] = traces_query.list_jobs(conn, now=at(10))

    assert job["tokens"] == 0
    assert job["branch"] == "feature/web"
    assert job["title"] is None


def test_list_jobs_newest_first(conn):
    add_event(conn, "job_start", 10, job_id="old", detail={"title": "Old", "branch": "a"})
    add_event(conn, "job_start", 90, job_id="new", detail={"title": "New", "branch": "b"})

    ids = [job["job_id"] for job in traces_query.list_jobs(conn, now=at(100))]

    assert ids == ["new", "old"]


def test_job_events_returns_only_newer_ids_in_order(conn):
    ids = [add_event(conn, "turn_end", number) for number in range(5)]
    add_event(conn, "turn_end", 9, job_id=OTHER_JOB)

    events = traces_query.job_events(conn, JOB, ids[1])

    assert [event["id"] for event in events] == ids[2:]
    assert events[0]["kind"] == "turn_end"
    assert events[0]["at"] == at(2)


def test_job_events_parse_detail_and_flag_internal_prompts(conn):
    add_event(conn, "prompt", 1, detail={"prompt": AGENT_MESSAGE_PROMPT})
    add_event(conn, "prompt", 2, detail={"prompt": "hello"})
    add_event(conn, "turn_end", 3)

    internal, human, other = traces_query.job_events(conn, JOB, 0)

    assert internal["internal"] is True
    assert human["internal"] is False
    assert other["internal"] is False
    assert human["detail"] == {"prompt": "hello"}
    assert other["detail"] == {}


def test_job_events_are_limited_to_500(conn):
    for number in range(520):
        add_event(conn, "turn_end", number % 60)

    events = traces_query.job_events(conn, JOB, 0)

    assert len(events) == 500
    assert events[-1]["id"] == 500


def test_job_events_tolerate_corrupt_detail(conn):
    conn.execute(
        "INSERT INTO events (at, job_id, kind, detail_json) VALUES (?, ?, 'prompt', 'not json')",
        (at(1), JOB),
    )

    [event] = traces_query.job_events(conn, JOB, 0)

    assert event["detail"] == {}
    assert event["internal"] is False


def test_orchestrator_lane_survives_when_the_session_moves_to_another_job(conn):
    traces_store.upsert_session(conn, SESSION, current_job_id=JOB, started_at=at(0))
    traces_store.upsert_agent(
        conn, "main:s1", session_id=SESSION, agent_type="orchestrator", started_at=at(0)
    )
    add_event(conn, "turn_end", 10)
    traces_store.set_session_job(conn, SESSION, OTHER_JOB)
    add_event(conn, "job_start", 20, job_id=OTHER_JOB, detail={"title": "B", "branch": "b"})

    first = traces_query.job_timeline(conn, JOB, now=at(100))
    second = traces_query.job_timeline(conn, OTHER_JOB, now=at(100))

    assert [lane["agent_id"] for lane in first] == ["main:s1"]
    assert [lane["agent_id"] for lane in second] == ["main:s1"]
    assert traces_query.list_jobs(conn, now=at(100))[-1]["agent_count"] == 1


def test_agent_of_another_type_has_no_stage_or_iteration(conn):
    stage_set(conn, 5, 1)
    review_start(conn, 6, 1, 1)
    add_agent(conn, "x-explorer", "explorer", 10, 20)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))["x-explorer"]

    assert (lane["stage"], lane["iteration"], lane["batch"]) == (None, None, None)


def test_implementer_of_an_old_batch_with_several_stages_since_the_last_review_has_no_stage(conn):
    stage_set(conn, 5, 1, batch=1)
    stage_set(conn, 6, 2, batch=1)
    add_agent(conn, "old-impl", "implementer", 7, 30)

    lane = lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(100)))["old-impl"]

    assert (lane["stage"], lane["iteration"], lane["batch"]) == (None, 1, 1)


RUN_ID = "web-20261212-101500"
PR_URL = "https://github.com/owner/repo/pull/7"
LAUNCHER_ACTOR = "launcher"


def test_job_summary_carries_run_id_and_pr_url_of_the_latest_run_end(conn):
    add_event(conn, "job_start", 1, detail={"title": "Web", "branch": "feature/web"})
    add_event(conn, "run_end", 5, actor=LAUNCHER_ACTOR, detail={"run_id": "old-run", "pr_url": None})
    add_event(conn, "run_end", 9, actor=LAUNCHER_ACTOR, detail={"run_id": RUN_ID, "pr_url": PR_URL})

    [job] = traces_query.list_jobs(conn, now=at(1000))

    assert job["run_id"] == RUN_ID
    assert job["pr_url"] == PR_URL


def test_job_summary_without_run_end_has_no_run_id_and_no_pr_url(conn):
    add_event(conn, "job_start", 1, detail={"title": "Web", "branch": "feature/web"})

    [job] = traces_query.list_jobs(conn, now=at(1000))

    assert job["run_id"] is None
    assert job["pr_url"] is None


@pytest.mark.parametrize("detail", [{"run_id": 7, "pr_url": ["x"]}, {"run_id": RUN_ID, "pr_url": 3.5}, {}])
def test_job_summary_ignores_run_end_values_that_are_not_text(conn, detail):
    add_event(conn, "job_start", 1, detail={"title": "Web", "branch": "feature/web"})
    add_event(conn, "run_end", 9, actor=LAUNCHER_ACTOR, detail=detail)

    [job] = traces_query.list_jobs(conn, now=at(1000))

    assert job["run_id"] == (RUN_ID if detail.get("run_id") == RUN_ID else None)
    assert job["pr_url"] is None


def test_run_end_event_does_not_change_the_status_or_create_lanes(seeded_job):
    add_event(seeded_job, "job_start", 1, detail={"title": "Web", "branch": "feature/web"})
    add_event(seeded_job, "run_end", 9, actor=LAUNCHER_ACTOR, detail={"run_id": RUN_ID, "pr_url": None})

    [job] = traces_query.list_jobs(seeded_job, now=at(1000))

    assert job["status"] == "running"
    assert job["agent_count"] == 4
    assert len(traces_query.job_timeline(seeded_job, JOB, now=at(1000))) == 4


def add_main_agent(conn, session_id, start=0, end=500):
    """A main agent row (and its session) attached to ``JOB``."""
    traces_store.upsert_session(
        conn, session_id, current_job_id=JOB, started_at=at(start), ended_at=at(end)
    )
    traces_store.upsert_agent(
        conn, traces_store.main_agent_id(session_id), session_id=session_id,
        agent_type=traces_store.ORCHESTRATOR_TYPE, started_at=at(start),
    )
    traces_store.set_agent_usage(
        conn, traces_store.main_agent_id(session_id), input_tokens=7, output_tokens=8,
        cache_read_tokens=9, cache_creation_tokens=10, context_tokens=11, tool_uses=4,
    )


def agent_run(conn, seconds, session_id, agent, stage=None, iteration=None, detail=None):
    """An ``agent_run`` event of the coordinator for the session of a launched agent."""
    payload = {"agent": agent, "session_id": session_id} if detail is None else detail
    add_event(
        conn, "agent_run", seconds, session_id=session_id,
        agent_id=traces_store.main_agent_id(session_id), stage=stage, iteration=iteration,
        detail=payload,
    )


def test_main_session_with_an_agent_run_becomes_the_agent_lane(conn):
    add_main_agent(conn, "s-plan")
    agent_run(conn, 400, "s-plan", "fabrica:planner", stage=0)

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert lane["lane_kind"] == "agent"
    assert lane["agent_type"] == "planner"
    assert lane["stage"] == 0
    assert lane["agent_id"] == "main:s-plan"
    assert lane["tokens"]["input"] == 7
    assert lane["tool_uses"] == 4


def test_agent_run_gives_the_stage_and_iteration_of_the_event(conn):
    add_main_agent(conn, "s-impl")
    agent_run(conn, 400, "s-impl", "fabrica:implementer", stage=1, iteration=2)

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert (lane["lane_kind"], lane["agent_type"]) == ("agent", "implementer")
    assert (lane["stage"], lane["iteration"]) == (1, 2)


def test_agent_run_without_stage_falls_back_to_the_attribution_of_the_type(conn):
    add_main_agent(conn, "s-plan")
    agent_run(conn, 400, "s-plan", "fabrica:planner")

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert lane["stage"] == 0


def test_main_session_without_agent_run_stays_the_orchestrator(conn):
    add_main_agent(conn, "s-old")

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert lane["lane_kind"] == "orchestrator"
    assert lane["agent_type"] == "orchestrator"
    assert lane["stage"] is None


@pytest.mark.parametrize(
    "detail",
    [
        {"agent": 7, "session_id": "s-bad"},
        {"agent": None, "session_id": "s-bad"},
        {"session_id": "s-bad"},
        {"agent": "fabrica:planner", "session_id": 3},
        {"agent": "fabrica:planner"},
    ],
)
def test_agent_run_with_unusable_agent_or_session_is_ignored(conn, detail):
    add_main_agent(conn, "s-bad")
    agent_run(conn, 400, "s-bad", None, detail=detail)

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert lane["lane_kind"] == "orchestrator"


def test_resumed_session_uses_the_last_agent_run(conn):
    add_main_agent(conn, "s-impl")
    agent_run(conn, 300, "s-impl", "fabrica:implementer", stage=1, iteration=1)
    agent_run(conn, 400, "s-impl", "fabrica:implementer", stage=1, iteration=2)

    timeline = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert [(lane["agent_type"], lane["iteration"]) for lane in timeline] == [("implementer", 2)]


def add_code_events(conn, with_close):
    add_event(conn, "phase", 10, detail={"phase": "planning"})
    add_event(conn, "gate", 20, detail={"gate": "tdd"})
    add_event(conn, "phase", 30, detail={"phase": "closing"})
    add_event(conn, "stage_set", 15, stage=1, detail={"status": "implementing"})
    if with_close:
        add_event(conn, "close", 40, detail={"result": "approved"})


def code_lanes(timeline):
    return [lane for lane in timeline if lane["lane_kind"] == "code"]


def test_phase_and_gate_events_make_the_code_lane(conn):
    add_code_events(conn, with_close=True)

    [lane] = code_lanes(traces_query.job_timeline(conn, JOB, now=at(1000)))

    assert lane["agent_id"] == "code:" + JOB
    assert lane["agent_type"] == "code"
    assert lane["started_at"] == at(10)
    assert lane["ended_at"] == at(30)
    assert lane["duration_seconds"] == 20
    assert lane["running"] is False
    assert lane["tool_uses"] == 3
    assert lane["tokens"] is None


def test_code_lane_without_close_is_running_until_now(conn):
    add_code_events(conn, with_close=False)

    [lane] = code_lanes(traces_query.job_timeline(conn, JOB, now=at(100)))

    assert lane["running"] is True
    assert lane["ended_at"] is None
    assert lane["duration_seconds"] == 90


def test_code_lane_ignores_events_of_other_actors_and_jobs(conn):
    add_event(conn, "phase", 10, actor="human", detail={})
    add_event(conn, "phase", 10, OTHER_JOB, detail={})

    assert code_lanes(traces_query.job_timeline(conn, JOB, now=at(100))) == []


def test_job_without_phase_or_gate_events_has_no_code_lane(conn):
    add_event(conn, "stage_set", 10, stage=1, detail={"status": "implementing"})

    assert code_lanes(traces_query.job_timeline(conn, JOB, now=at(100))) == []


def test_agent_lane_carries_the_model_of_its_agent_run(conn):
    add_main_agent(conn, "s-impl")
    agent_run(
        conn, 400, "s-impl", None,
        detail={"agent": "fabrica:implementer", "session_id": "s-impl", "model": "claude-sonnet-5-5"},
    )

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert lane["model"] == "claude-sonnet-5-5"


def test_resumed_session_carries_the_model_of_the_last_agent_run(conn):
    add_main_agent(conn, "s-impl")
    agent_run(
        conn, 300, "s-impl", None,
        detail={"agent": "fabrica:implementer", "session_id": "s-impl", "model": "claude-haiku-4"},
    )
    agent_run(
        conn, 400, "s-impl", None,
        detail={"agent": "fabrica:implementer", "session_id": "s-impl", "model": "claude-opus-4"},
    )

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert lane["model"] == "claude-opus-4"


@pytest.mark.parametrize("model", [None, 7, ["opus"], {"name": "opus"}])
def test_agent_run_without_a_text_model_gives_a_lane_with_model_none(conn, model):
    add_main_agent(conn, "s-impl")
    agent_run(
        conn, 400, "s-impl", None,
        detail={"agent": "fabrica:implementer", "session_id": "s-impl", "model": model},
    )

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert "model" in lane
    assert lane["model"] is None


def test_agent_run_without_the_model_key_gives_a_lane_with_model_none(conn):
    add_main_agent(conn, "s-plan")
    agent_run(conn, 400, "s-plan", "fabrica:planner")

    [lane] = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert lane["model"] is None


def test_orchestrator_and_code_lanes_carry_model_none(conn):
    add_main_agent(conn, "s-old")
    add_code_events(conn, with_close=True)

    timeline = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert {lane["lane_kind"] for lane in timeline} == {"orchestrator", "code"}
    assert [lane["model"] for lane in timeline] == [None, None]


def context_lane(conn, agent_id="a-ctx"):
    return lanes_by_id(traces_query.job_timeline(conn, JOB, now=at(1000)))[agent_id]


def test_subagent_lane_carries_context_tokens_window_and_percent(conn):
    add_agent(conn, "a-ctx", "implementer", 0, 10, tokens=(1, 2, 3, 4, 100000, 1), model="claude-sonnet-4-5")

    lane = context_lane(conn)

    assert lane["context_tokens"] == 100000
    assert lane["context_window"] == 200000
    assert lane["context_percent"] == 50.0


def test_subagent_with_unknown_model_keeps_tokens_without_window(conn):
    add_agent(conn, "a-ctx", "implementer", 0, 10, tokens=(1, 2, 3, 4, 1234, 1), model="modelo-raro")

    lane = context_lane(conn)

    assert lane["context_tokens"] == 1234
    assert lane["context_window"] is None
    assert lane["context_percent"] is None


def test_agent_without_measured_context_has_the_three_keys_as_none(conn):
    add_agent(conn, "a-ctx", "implementer", 0, 10)

    lane = context_lane(conn)

    assert (lane["context_tokens"], lane["context_window"], lane["context_percent"]) == (None, None, None)


def test_main_agent_run_model_with_1m_mark_gives_the_long_window(conn):
    add_main_agent(conn, "s-long")
    agent_run(
        conn, 400, "s-long", "fabrica:planner", stage=0,
        detail={"agent": "fabrica:planner", "session_id": "s-long", "model": "claude-opus-4-1[1m]"},
    )

    lane = context_lane(conn, "main:s-long")

    assert lane["context_tokens"] == 11
    assert lane["context_window"] == 1000000


def test_main_agent_falls_back_to_the_session_model(conn):
    traces_store.upsert_session(conn, "s-fb", current_job_id=JOB, started_at=at(0), model="claude-opus-4-1")
    traces_store.upsert_agent(
        conn, traces_store.main_agent_id("s-fb"), session_id="s-fb",
        agent_type=traces_store.ORCHESTRATOR_TYPE, started_at=at(0),
    )
    traces_store.set_agent_usage(
        conn, traces_store.main_agent_id("s-fb"), input_tokens=1, output_tokens=1,
        cache_read_tokens=1, cache_creation_tokens=1, context_tokens=50000, tool_uses=0,
    )

    lane = context_lane(conn, "main:s-fb")

    assert lane["context_window"] == 200000
    assert lane["context_percent"] == 25.0


def add_step(conn, seconds, name="combine", duration=2.5, result="ok", detail_text=None, stage=None, iteration=None, **over):
    payload = {
        "step": name, "started_at": at(seconds), "ended_at": at(seconds + 2),
        "duration_s": duration, "result": result,
    }
    if detail_text is not None:
        payload["detail"] = detail_text
    payload.update(over)
    return add_event(conn, "step", seconds, stage=stage, iteration=iteration, detail=payload)


def test_step_events_join_the_code_lane_and_show_up_as_steps(conn):
    add_event(conn, "phase", 10, detail={"phase": "planning"})
    add_event(conn, "gate", 20, detail={"gate": "tdd"})
    add_step(conn, 30, "combine", 2.5, "ok", stage=1, iteration=2)
    add_step(conn, 40, "push", 1.0, "failed", "rechazado")

    [lane] = code_lanes(traces_query.job_timeline(conn, JOB, now=at(1000)))

    assert lane["tool_uses"] == 4
    assert lane["steps"] == [
        {"step": "combine", "started_at": at(30), "ended_at": at(32), "duration_seconds": 2.5,
         "result": "ok", "detail": None, "stage": 1, "iteration": 2, "actor": "orchestrator"},
        {"step": "push", "started_at": at(40), "ended_at": at(42), "duration_seconds": 1.0,
         "result": "failed", "detail": "rechazado", "stage": None, "iteration": None, "actor": "orchestrator"},
    ]


def test_a_malformed_step_gives_none_fields_and_does_not_break_the_timeline(conn):
    add_step(conn, 10, duration="2", started_at=5)
    add_step(conn, 20, duration=float("nan"), result="maybe")
    add_step(conn, 30, duration=-1)

    [lane] = code_lanes(traces_query.job_timeline(conn, JOB, now=at(1000)))

    first, second, third = lane["steps"]
    assert (first["duration_seconds"], first["started_at"]) == (None, None)
    assert (second["duration_seconds"], second["result"]) == (None, None)
    assert third["duration_seconds"] is None


def test_old_data_with_only_phase_and_gate_has_an_empty_steps_list(conn):
    add_code_events(conn, with_close=True)

    [lane] = code_lanes(traces_query.job_timeline(conn, JOB, now=at(1000)))

    assert lane["steps"] == []
    assert lane["tool_uses"] == 3


def test_step_events_of_other_actors_are_not_steps(conn):
    add_event(conn, "phase", 10, detail={})
    add_event(conn, "step", 20, actor="human", detail={"step": "x"})

    [lane] = code_lanes(traces_query.job_timeline(conn, JOB, now=at(1000)))

    assert lane["steps"] == []


def test_step_constants():
    assert traces_query.KIND_STEP == "step"
    assert traces_query.KIND_STEP in traces_query.CODE_KINDS


def add_step_of(conn, seconds, actor, duration, name="clone"):
    add_event(
        conn,
        "step",
        seconds,
        actor=actor,
        detail={
            "step": name,
            "started_at": at(seconds),
            "ended_at": at(seconds + duration),
            "duration_s": duration,
            "result": "ok",
        },
    )


def test_code_lane_lists_the_steps_of_the_launcher_and_of_the_coordinator_with_their_actor(conn):
    add_step_of(conn, 5, "launcher", 2, "docker_run")
    add_step_of(conn, 10, "orchestrator", 3, "suite_base")

    [lane] = code_lanes(traces_query.job_timeline(conn, JOB, now=at(100)))

    assert [(row["step"], row["actor"]) for row in lane["steps"]] == [
        ("docker_run", "launcher"),
        ("suite_base", "orchestrator"),
    ]
    assert lane["tool_uses"] == 2
    assert lane["started_at"] == at(5)


def test_a_job_with_only_launcher_steps_has_the_code_lane(conn):
    add_step_of(conn, 5, "launcher", 2)

    assert len(code_lanes(traces_query.job_timeline(conn, JOB, now=at(100)))) == 1


def test_time_split_python_seconds_ignores_the_steps_of_the_launcher(conn):
    add_step_of(conn, 5, "launcher", 40)
    add_step_of(conn, 10, "orchestrator", 3)
    events = traces_query.fetch_job_events(conn, JOB)

    assert traces_query.time_split(events)["python_seconds"] == 3


def test_time_split_python_seconds_is_none_with_only_launcher_steps(conn):
    add_step_of(conn, 5, "launcher", 40)
    events = traces_query.fetch_job_events(conn, JOB)

    assert traces_query.time_split(events)["python_seconds"] is None


def agent_start(conn, seconds, session_id, agent, stage=None, iteration=None, detail=None):
    """An ``agent_start`` event: the coordinator launched the agent of the session."""
    payload = {"agent": agent, "session_id": session_id} if detail is None else detail
    add_event(
        conn, "agent_start", seconds, session_id=session_id,
        agent_id=traces_store.main_agent_id(session_id), stage=stage, iteration=iteration,
        detail=payload,
    )


def test_session_agents_reads_an_agent_start_alone():
    events = [
        {"kind": "agent_start", "stage": 1, "iteration": 2,
         "detail": {"agent": "fabrica:implementer", "session_id": "S"}},
    ]

    assert traces_query.session_agents(events) == {"S": ("implementer", 1, 2, None, None)}


def test_session_agents_agent_run_after_agent_start_wins_with_its_model():
    events = [
        {"kind": "agent_start", "stage": 1, "iteration": 1,
         "detail": {"agent": "fabrica:implementer", "session_id": "S"}},
        {"kind": "agent_run", "stage": 1, "iteration": 1,
         "detail": {"agent": "fabrica:implementer", "session_id": "S", "model": "claude-x"}},
    ]

    assert traces_query.session_agents(events) == {"S": ("implementer", 1, 1, "claude-x", None)}


def test_session_agents_resume_start_takes_the_new_iteration_and_keeps_the_model():
    events = [
        {"kind": "agent_run", "stage": 1, "iteration": 1,
         "detail": {"agent": "fabrica:implementer", "session_id": "S", "model": "claude-x"}},
        {"kind": "agent_start", "stage": 1, "iteration": 2,
         "detail": {"agent": "fabrica:implementer", "session_id": "S"}},
    ]

    assert traces_query.session_agents(events) == {"S": ("implementer", 1, 2, "claude-x", None)}


@pytest.mark.parametrize(
    "detail",
    [{"agent": 7, "session_id": "S"}, {"agent": "fabrica:planner", "session_id": 3}, {"session_id": "S"}],
)
def test_session_agents_ignores_an_agent_start_with_unusable_texts(detail):
    events = [{"kind": "agent_start", "stage": None, "iteration": None, "detail": detail}]

    assert traces_query.session_agents(events) == {}


def test_running_agent_with_only_an_agent_start_is_an_agent_lane_not_the_orchestrator(conn):
    add_main_agent(conn, "s-impl")
    agent_start(conn, 400, "s-impl", "fabrica:implementer", stage=1, iteration=1)

    timeline = traces_query.job_timeline(conn, JOB, now=at(1000))

    assert [(lane["lane_kind"], lane["agent_type"]) for lane in timeline] == [("agent", "implementer")]
    assert timeline[0]["agent_id"] == "main:s-impl"
    assert (timeline[0]["stage"], timeline[0]["iteration"]) == (1, 1)


def launched_lane(conn, session_id, model, window, tokens=78696):
    traces_store.upsert_session(conn, session_id, current_job_id=JOB, started_at=at(0), ended_at=at(500))
    agent_id = traces_store.main_agent_id(session_id)
    traces_store.upsert_agent(
        conn, agent_id, session_id=session_id, agent_type=traces_store.ORCHESTRATOR_TYPE, started_at=at(0)
    )
    traces_store.set_agent_usage(
        conn, agent_id, input_tokens=1, output_tokens=1, cache_read_tokens=1,
        cache_creation_tokens=1, context_tokens=tokens, tool_uses=0,
    )
    detail = {"agent": "fabrica:implementer", "session_id": session_id, "model": model}
    if window is not None:
        detail["context_window"] = window
    agent_run(conn, 400, session_id, "fabrica:implementer", stage=1, iteration=1, detail=detail)
    return context_lane(conn, agent_id)


def test_session_agents_reads_the_reported_window_and_keeps_it_in_a_later_start():
    events = [
        {"kind": "agent_run", "stage": 1, "iteration": 1,
         "detail": {"agent": "fabrica:implementer", "session_id": "S", "model": "m", "context_window": 500000}},
        {"kind": "agent_start", "stage": 1, "iteration": 2,
         "detail": {"agent": "fabrica:implementer", "session_id": "S"}},
    ]

    assert traces_query.session_agents(events) == {"S": ("implementer", 1, 2, "m", 500000)}


def test_lane_of_a_5x_model_without_reported_window_uses_the_corrected_table(conn):
    lane = launched_lane(conn, "s-opus", "claude-opus-5-5", None)

    assert lane["context_window"] == 1000000
    assert lane["context_percent"] == 7.9


def test_lane_uses_the_window_reported_by_the_agent_run(conn):
    lane = launched_lane(conn, "s-rep", "claude-sonnet-4-5", 500000, tokens=100000)

    assert lane["context_window"] == 500000
    assert lane["context_percent"] == 20.0


def test_lane_ignores_an_invalid_reported_window(conn):
    lane = launched_lane(conn, "s-bad", "claude-sonnet-4-5", True, tokens=100000)

    assert lane["context_window"] == 200000
    assert lane["context_percent"] == 50.0


def test_lane_of_an_unknown_model_without_window_has_no_percent(conn):
    lane = launched_lane(conn, "s-unk", "modelo-raro", None)

    assert lane["context_window"] is None
    assert lane["context_percent"] is None


def test_session_agents_a_later_start_with_a_window_replaces_the_previous_one():
    events = [
        {"kind": "agent_run", "stage": 1, "iteration": 1,
         "detail": {"agent": "fabrica:implementer", "session_id": "S", "model": "m", "context_window": 500000}},
        {"kind": "agent_start", "stage": 1, "iteration": 2,
         "detail": {"agent": "fabrica:implementer", "session_id": "S", "model": "n", "context_window": 700000}},
    ]

    assert traces_query.session_agents(events) == {"S": ("implementer", 1, 2, "n", 700000)}
