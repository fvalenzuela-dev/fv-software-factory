"""Helpers shared by the trace query tests: a seeded ``traces.db`` built with the store API."""

from datetime import datetime, timedelta, timezone

import traces_store

SESSION = "s1"
JOB = "web"
BASE_TIME = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone.utc)
HUMAN_ACTOR = "human"
ORCHESTRATOR_ACTOR = "orchestrator"


def at(seconds):
    """Return the ISO timestamp ``seconds`` after the base time."""
    moment = BASE_TIME + timedelta(seconds=seconds)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def add_agent(conn, agent_id, agent_type, start, end, job_id=JOB, tokens=None, **fields):
    """Create an agent; ``tokens`` is ``(input, output, cache_read, cache_creation, context, tools)``."""
    traces_store.upsert_agent(
        conn, agent_id, session_id=SESSION, agent_type=agent_type, job_id=job_id,
        started_at=None if start is None else at(start),
        ended_at=None if end is None else at(end), **fields,
    )
    if tokens is not None:
        traces_store.set_agent_usage(
            conn, agent_id, input_tokens=tokens[0], output_tokens=tokens[1],
            cache_read_tokens=tokens[2], cache_creation_tokens=tokens[3],
            context_tokens=tokens[4], tool_uses=tokens[5],
        )


def add_event(
    conn, kind, seconds, job_id=JOB, actor=ORCHESTRATOR_ACTOR, session_id=SESSION, **fields
):
    return traces_store.append_event(
        conn, kind, at=at(seconds), session_id=session_id, job_id=job_id, actor=actor, **fields
    )


def add_tool(conn, tool_use_id, agent_id, job_id, name, start, end, status):
    """Create a tool call; ``end=None`` leaves it running (without close)."""
    traces_store.start_tool_call(
        conn, tool_use_id, session_id=SESSION, agent_id=agent_id, job_id=job_id,
        tool_name=name, input_json="{}", started_at=at(start),
    )
    if end is not None:
        traces_store.finish_tool_call(
            conn, tool_use_id, status=status, ended_at=at(end), result_snippet="out"
        )


def add_verdict(conn, seconds, job_id, stage, result, reviewer="reviewer", iteration=1, batch=1):
    add_event(
        conn, "verdict", seconds, job_id, actor="reviewer:" + reviewer, batch=batch, stage=stage,
        iteration=iteration, detail={"result": result},
    )
