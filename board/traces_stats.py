"""Read-only statistics over ``.harness/traces.db``: tool details, per-job and cross-job numbers.

The stage, iteration and wait attribution is reused from ``traces_query`` (the cascade lanes
and the harness events), never copied. Percentages and rates are ``None`` when there is nothing
to divide by, and ``None`` token totals count as 0 so unmeasured agents never break a sum.
"""

import math
import sqlite3
import statistics
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Tuple

import board
import traces_query
import traces_store

TOOL_CALL_LIMIT = 500
P95_RANK = 0.95
PERCENT = 100
KIND_VERDICT = board.TRACE_KIND_VERDICT
KIND_RESUME = board.TRACE_KIND_RESUME
KIND_REVIEW_START = board.TRACE_KIND_REVIEW_START
TOOL_CALLS_SQL = (
    "SELECT id, tool_use_id, agent_id, tool_name, input_json, result_snippet, status, "
    "started_at, ended_at FROM tool_calls WHERE agent_id = ? AND id > ? ORDER BY id LIMIT ?"
)
JOB_TOOLS_SQL = (
    "SELECT tool_name, status, COUNT(*) AS calls FROM tool_calls WHERE job_id = ? "
    "GROUP BY tool_name, status"
)
CLOSED_STATUSES = (traces_store.STATUS_OK, traces_store.STATUS_ERROR)

Row = Dict[str, Any]


def agent_tool_calls(
    conn: sqlite3.Connection, agent_id: str, after_id: int = 0, limit: int = TOOL_CALL_LIMIT
) -> List[Row]:
    """Return the tool calls of an agent with ``id > after_id`` in order (polling cursor).

    Args:
        conn: Open connection (read-only is enough).
        agent_id: Agent whose calls are wanted.
        after_id: Cursor: only calls with a greater row id are returned.
        limit: Maximum number of calls.

    Returns:
        Rows with ``id``, ``tool_use_id``, ``tool_name``, redacted ``input_json`` and
        ``result_snippet``, ``status``, ``started_at``, ``ended_at`` and the derived
        ``duration_seconds`` (``None`` while the call has no close).
    """
    calls = traces_query.query_rows(conn, TOOL_CALLS_SQL, (agent_id, after_id, limit))
    for call in calls:
        call["duration_seconds"] = traces_query.seconds_between(call["started_at"], call["ended_at"])
    return calls


def percentile_rank(values: Sequence[float], fraction: float) -> Optional[float]:
    """Return the nearest-rank percentile of ``values``; ``None`` when there are none."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(math.ceil(fraction * len(ordered)) - 1, 0)]


def _tool_stats(conn: sqlite3.Connection, job_id: str) -> Tuple[List[Row], Optional[float]]:
    """Return calls and errors per tool and the overall error rate (errors / closed calls)."""
    calls: Dict[str, int] = defaultdict(int)
    errors: Dict[str, int] = defaultdict(int)
    closed: Dict[str, int] = defaultdict(int)
    for row in traces_query.query_rows(conn, JOB_TOOLS_SQL, (job_id,)):
        name = row["tool_name"]
        calls[name] += row["calls"]
        if row["status"] in CLOSED_STATUSES:
            closed[name] += row["calls"]
        if row["status"] == traces_store.STATUS_ERROR:
            errors[name] += row["calls"]
    tools = [
        {
            "tool_name": name, "calls": calls[name], "errors": errors[name],
            "error_rate": errors[name] / closed[name] if closed[name] else None,
        }
        for name in sorted(calls, key=lambda tool: (-calls[tool], str(tool)))
    ]
    total_closed = sum(closed.values())
    return tools, sum(errors.values()) / total_closed if total_closed else None


def _agent_type_stats(timeline: Sequence[Row]) -> List[Row]:
    """Aggregate agents, derived seconds and consumed tokens per agent type."""
    totals: Dict[str, Row] = {}
    for lane in timeline:
        if lane["lane_kind"] == traces_query.LANE_HUMAN_WAIT:
            continue
        entry = totals.setdefault(
            lane["agent_type"],
            {"agent_type": lane["agent_type"], "agents": 0, "seconds": 0, "tokens": 0},
        )
        entry["agents"] += 1
        entry["seconds"] += lane["duration_seconds"] or 0
        entry["tokens"] += traces_query.consumed_tokens(lane["tokens"])
    return sorted(totals.values(), key=lambda entry: str(entry["agent_type"]))


def _numeric_order(value: Optional[int]) -> Tuple[bool, int]:
    """Sort key that orders numbers numerically and puts ``None`` last."""
    return value is None, value or 0


def _verdict_counts(events: Sequence[Row]) -> Tuple[Dict[Optional[int], int], int]:
    """Return rejections per stage and the number of approved verdicts.

    A verdict re-registered by the same reviewer for the same stage and iteration replaces
    the previous one (the last wins); the (old) batch is part of the key, so a stage reviewed
    again in another batch keeps both; new events have no batch. A rejection is counted per
    round, like ``board.json``: once per (batch, stage, iteration) with at least one rejecting
    reviewer. Every stage with a verdict appears, even with 0 rejections.
    """
    latest: Dict[Tuple[Optional[int], Optional[str], Optional[int], Optional[int]], Optional[str]] = {}
    for event in events:
        if event["kind"] == KIND_VERDICT:
            key = (event["batch"], event["actor"], event["stage"], event["iteration"])
            latest[key] = event["detail"].get("result")
    rejections: Dict[Optional[int], int] = defaultdict(int)
    rejected_rounds = {
        (batch, stage, iteration)
        for (batch, _, stage, iteration), result in latest.items()
        if result == board.VERDICT_REJECTED
    }
    for _, _, stage, _ in latest:
        rejections[stage] += 0
    for _, stage, _ in rejected_rounds:
        rejections[stage] += 1
    approved = sum(result == board.VERDICT_APPROVED for result in latest.values())
    return rejections, approved


def _job_data(conn: sqlite3.Connection, job_id: str, now: str) -> Tuple[List[Row], Row]:
    """Return the cascade lanes of a job and its statistics, computed once."""
    timeline = traces_query.job_timeline(conn, job_id, now)
    events = traces_query.fetch_job_events(conn, job_id)
    summary = traces_query.job_summary(conn, job_id, now)
    waits = sum(
        lane["duration_seconds"] or 0 for lane in timeline
        if lane["lane_kind"] == traces_query.LANE_HUMAN_WAIT
    )
    total = summary["duration_seconds"]
    rejections, approved = _verdict_counts(events)
    rounds: Dict[Optional[int], int] = defaultdict(int)
    for event in events:
        if event["kind"] == KIND_REVIEW_START:
            rounds[traces_query.round_stage(event)] += 1
    human_approvals = sum(
        event["kind"] == KIND_RESUME and event["detail"].get("decision") == board.DECISION_APPROVE
        for event in events
    )
    tools, error_rate = _tool_stats(conn, job_id)
    stats = {
        "job_id": job_id,
        "total_seconds": total,
        "harness_seconds": None if total is None else max(total - waits, 0),
        "human_wait_seconds": waits,
        "tokens": summary["tokens"],
        "by_agent_type": _agent_type_stats(timeline),
        "rounds_by_stage": [
            {"stage": stage, "rounds": rounds[stage]} for stage in sorted(rounds, key=_numeric_order)
        ],
        "rejections_by_stage": [
            {"stage": stage, "rejections": rejections[stage]}
            for stage in sorted(rejections, key=_numeric_order)
        ],
        "tools": tools,
        "tool_error_rate": error_rate,
        "approvals": {"reviewers": approved, "human": human_approvals},
    }
    return timeline, stats


def job_stats(conn: sqlite3.Connection, job_id: str, now: Optional[str] = None) -> Row:
    """Return the statistics of one job.

    Args:
        conn: Open connection (read-only is enough).
        job_id: Job id; an unknown job gives empty lists, zeros and ``None``.
        now: ISO 8601 UTC "current time" for what is still running.

    Returns:
        ``total_seconds``, ``harness_seconds`` (total minus waits for a person),
        ``human_wait_seconds``, consumed ``tokens``, ``by_agent_type`` (agents, seconds,
        tokens), ``rounds_by_stage`` (``None`` for old rounds of several stages),
        ``rejections_by_stage`` (``RECHAZADA`` verdicts),
        ``tools`` (calls, errors, error rate), ``tool_error_rate`` (errors / closed calls;
        running calls do not count) and ``approvals`` (approved verdicts vs ``resume approve``;
        ``reviewers`` counts the ``APROBADA`` verdicts of every round, and the old ones keep their
        batch in the key, so a stage re-reviewed and approved in another batch adds 2).
    """
    return _job_data(conn, job_id, now or traces_store.utc_now_iso())[1]


def _unique_agent_lanes(timelines: Sequence[Sequence[Row]]) -> List[Row]:
    """Return the agent lanes of all jobs, each ``agent_id`` once (first job wins).

    The main agent of a session shows up in every job the session touched; counting it per
    job would repeat its tokens and duration.
    """
    seen = set()
    lanes = []
    for timeline in timelines:
        for lane in timeline:
            if lane["lane_kind"] != traces_query.LANE_HUMAN_WAIT and lane["agent_id"] not in seen:
                seen.add(lane["agent_id"])
                lanes.append(lane)
    return lanes


def _durations_by_type(lanes: Sequence[Row]) -> List[Row]:
    """Median and p95 of the agent durations per agent type."""
    durations: Dict[str, List[float]] = defaultdict(list)
    for lane in lanes:
        if lane["duration_seconds"] is not None:
            durations[lane["agent_type"]].append(lane["duration_seconds"])
    return [
        {
            "agent_type": agent_type,
            "count": len(values),
            "median_seconds": statistics.median(values),
            "p95_seconds": percentile_rank(values, P95_RANK),
        }
        for agent_type, values in sorted(durations.items(), key=lambda item: str(item[0]))
    ]


def overall_stats(conn: sqlite3.Connection, now: Optional[str] = None) -> Row:
    """Return the statistics across all jobs, counting each agent once.

    The orchestrator of a session is shared by every job the session touched, so it is
    deduplicated by ``agent_id`` in the durations and the token average.

    Args:
        conn: Open connection (read-only is enough).
        now: ISO 8601 UTC "current time" for what is still running.

    Returns:
        ``job_count``, ``agent_durations`` (count, median and p95 seconds per agent type),
        ``avg_tokens_per_job`` (tokens of every agent counted once, over the number of
        jobs), ``avg_rejections_per_stage`` (rejections over the (job, stage) pairs that
        got a verdict), ``human_wait_percent`` (share of the total
        time spent waiting for a person) and ``approvals`` (reviewers vs person; reviewer
        approvals are counted per old batch, see ``job_stats``). Rates are
        ``None`` when there is nothing to divide by.
    """
    current = now or traces_store.utc_now_iso()
    jobs = traces_query.list_jobs(conn, current)
    data = [_job_data(conn, job["job_id"], current) for job in jobs]
    lanes = _unique_agent_lanes([timeline for timeline, _ in data])
    all_stats = [stats for _, stats in data]
    stage_entries = [entry for stats in all_stats for entry in stats["rejections_by_stage"]]
    total_seconds = sum(stats["total_seconds"] or 0 for stats in all_stats)
    return {
        "job_count": len(all_stats),
        "agent_durations": _durations_by_type(lanes),
        "avg_tokens_per_job": (
            sum(traces_query.consumed_tokens(lane["tokens"]) for lane in lanes) / len(all_stats)
            if all_stats
            else None
        ),
        "avg_rejections_per_stage": (
            sum(entry["rejections"] for entry in stage_entries) / len(stage_entries)
            if stage_entries
            else None
        ),
        "human_wait_percent": (
            PERCENT * sum(stats["human_wait_seconds"] for stats in all_stats) / total_seconds
            if total_seconds
            else None
        ),
        "approvals": {
            "reviewers": sum(stats["approvals"]["reviewers"] for stats in all_stats),
            "human": sum(stats["approvals"]["human"] for stats in all_stats),
        },
    }
