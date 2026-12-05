"""Read-only queries over ``.harness/traces.db``: jobs, the timeline cascade and the event cursor.

Nothing here writes to the database. Durations are always derived (``ended_at - started_at``,
or ``now`` for what is still running); the clock is injected through ``now`` so results are
deterministic. Stage and iteration are attributed by time, never stored:

* ``architect-howard`` and ``planner`` belong to stage 0.
* An ``implementer`` belongs to the stage of the last ``stage_set`` (``implementing`` or
  ``returned``) before its start; its iteration is 1 + the ``review_start`` events of that
  stage before it.
* A reviewer belongs to the last ``review_start`` before its start (stage and iteration of
  that round).

Events written before stages stopped being grouped carry a ``batch`` and no ``stage``:
``round_stage`` still resolves the stage of a round of one stage from ``detail.stages``, and a
round of several stages has no stage, so its lane keeps the ``batch`` (the dashboard shows it
as historical). New events leave ``batch`` empty.

Real sessions leave some noise that is handled here: a phantom agent (a ``SubagentStop``
without ``SubagentStart``: no start, no tools) is ignored, a sub-agent result that comes back as
a prompt (``<agent-message ...``) is flagged ``internal`` and never counts as a person's answer,
and the main agent has no ``ended_at`` (the orchestrator lane ends with its session).
"""

import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

import board
import traces_store

EVENT_LIMIT = 500
KIND_PROMPT = traces_store.KIND_PROMPT
KIND_TURN_END = traces_store.KIND_TURN_END
KIND_STAGE_SET = board.TRACE_KIND_STAGE_SET
KIND_REVIEW_START = board.TRACE_KIND_REVIEW_START
KIND_PAUSE = board.TRACE_KIND_PAUSE
KIND_RESUME = board.TRACE_KIND_RESUME
KIND_CLOSE = board.TRACE_KIND_CLOSE
KIND_JOB_START = board.TRACE_KIND_JOB_START
KIND_PLAN_PATH = board.TRACE_KIND_PLAN_PATH
IMPLEMENTING_STATUSES = frozenset((board.STATUS_IMPLEMENTING, board.STATUS_RETURNED))
STATE_RUNNING = "running"
STATE_PAUSED = "paused"
LANE_AGENT = "agent"
LANE_ORCHESTRATOR = "orchestrator"
LANE_HUMAN_WAIT = "human_wait"
WAIT_FORMAL = "formal"
WAIT_INFORMAL = "informal"
ORCHESTRATOR_TYPE = traces_store.ORCHESTRATOR_TYPE
IMPLEMENTER_TYPE = "implementer"
REVIEWER_TYPES = frozenset(("reviewer", "test-reviewer"))
PLANNING_TYPES = frozenset(("architect-howard", "planner"))
PLANNING_STAGE = 0
AGENT_MESSAGE_PREFIX = "<agent-message"
AGENT_TYPE_SEPARATOR = ":"
TOKEN_COLUMNS = (
    ("input", "input_tokens"),
    ("output", "output_tokens"),
    ("cache_read", "cache_read_tokens"),
    ("cache_creation", "cache_creation_tokens"),
    ("context", "context_tokens"),
)
CONSUMED_TOKEN_KEYS = ("input", "output", "cache_read", "cache_creation")

JOB_AGENTS_SQL = (
    "SELECT a.*, (SELECT COUNT(*) FROM tool_calls t WHERE t.agent_id = a.agent_id) "
    "AS tool_call_count FROM agents a WHERE a.job_id = ? AND a.agent_id NOT LIKE ?"
)
MAIN_AGENTS_SQL = (
    "SELECT a.*, 0 AS tool_call_count, s.ended_at AS session_ended_at FROM sessions s "
    "JOIN agents a ON a.agent_id = ? || s.session_id WHERE s.current_job_id = ? OR EXISTS "
    "(SELECT 1 FROM events e WHERE e.session_id = s.session_id AND e.job_id = ?)"
)
JOB_IDS_SQL = (
    "SELECT job_id FROM events WHERE job_id IS NOT NULL UNION "
    "SELECT job_id FROM agents WHERE job_id IS NOT NULL"
)

Row = Dict[str, Any]


def query_rows(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> List[Row]:
    """Run a ``SELECT`` and return its rows as dictionaries, whatever the row factory."""
    cursor = conn.execute(sql, params)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _parse_time(value: Optional[str]) -> Optional[datetime]:
    """Parse an ISO 8601 UTC timestamp; ``None`` when it is missing or malformed."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace(traces_store.TIMESTAMP_SUFFIX, traces_store.UTC_OFFSET_SUFFIX))
    except ValueError:
        return None


def seconds_between(started_at: Optional[str], ended_at: Optional[str]) -> Optional[float]:
    """Return the seconds from ``started_at`` to ``ended_at``, or ``None`` if either is unusable.

    Args:
        started_at: ISO 8601 UTC start.
        ended_at: ISO 8601 UTC end.
    """
    start = _parse_time(started_at)
    end = _parse_time(ended_at)
    if start is None or end is None:
        return None
    return max((end - start).total_seconds(), 0.0)


def is_internal_prompt(detail: Row) -> bool:
    """Tell whether a ``prompt`` event is a sub-agent result and not a person's message."""
    prompt = detail.get("prompt")
    return isinstance(prompt, str) and prompt.lstrip().startswith(AGENT_MESSAGE_PREFIX)


def _event(row: Row) -> Row:
    """Turn an ``events`` row into the public event: parsed ``detail`` and ``internal`` flag."""
    try:
        detail = json.loads(row.pop("detail_json") or "{}")
    except (TypeError, ValueError):
        detail = {}
    row["detail"] = detail if isinstance(detail, dict) else {}
    row["internal"] = row["kind"] == KIND_PROMPT and is_internal_prompt(row["detail"])
    return row


def fetch_job_events(
    conn: sqlite3.Connection, job_id: str, after_id: int = 0, limit: Optional[int] = None
) -> List[Row]:
    """Return the events of a job with ``id > after_id`` in order, optionally limited.

    Args:
        conn: Open connection (read-only is enough).
        job_id: Job whose events are wanted.
        after_id: Cursor: only events with a greater id are returned.
        limit: Maximum number of events; ``None`` for all.

    Returns:
        Events with ``id``, ``at``, ``session_id``, ``agent_id``, ``job_id``, ``kind``,
        ``batch``, ``stage``, ``iteration``, ``actor``, parsed ``detail`` and ``internal``.
    """
    sql = "SELECT * FROM events WHERE job_id = ? AND id > ? ORDER BY id"
    params: List[Any] = [job_id, after_id]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return [_event(row) for row in query_rows(conn, sql, params)]


def job_events(conn: sqlite3.Connection, job_id: str, after_id: int = 0) -> List[Row]:
    """Return up to ``EVENT_LIMIT`` events of a job newer than the cursor ``after_id``."""
    return fetch_job_events(conn, job_id, after_id, EVENT_LIMIT)


def bare_agent_type(agent_type: Optional[str]) -> Optional[str]:
    """Return the agent type without its plugin prefix (``harness:planner`` -> ``planner``)."""
    if agent_type is None:
        return None
    return agent_type.rpartition(AGENT_TYPE_SEPARATOR)[2]


def _is_phantom(agent: Row) -> bool:
    """Tell whether an agent row is a ghost: no start, no tool calls and no tool uses."""
    return (
        agent["started_at"] is None
        and not agent["tool_call_count"]
        and not agent["tool_uses"]
    )


def job_agent_rows(conn: sqlite3.Connection, job_id: str) -> List[Row]:
    """Return the agents of a job (sub-agents and the main agents of its sessions).

    Phantom agents are left out so they do not inflate counts.

    Args:
        conn: Open connection.
        job_id: Job id.
    """
    main_pattern = traces_store.MAIN_AGENT_PREFIX + "%"
    agents = query_rows(conn, JOB_AGENTS_SQL, (job_id, main_pattern))
    mains = query_rows(conn, MAIN_AGENTS_SQL, (traces_store.MAIN_AGENT_PREFIX, job_id, job_id))
    return [agent for agent in agents + mains if not _is_phantom(agent)]


def round_stage(event: Row) -> Optional[int]:
    """Return the stage a ``review_start`` round belongs to, or ``None`` when it has none.

    This is the only place that resolves the stage of a round: the ``stage`` column of new
    events, or the single element of ``detail.stages`` of an old event of one stage.
    """
    if event["stage"] is not None:
        return event["stage"]
    stages = (event["detail"] or {}).get("stages")
    if isinstance(stages, list) and len(stages) == 1:
        return stages[0]
    return None


def _reviews_of_round(
    reviews: Sequence[Row], stage: Optional[int], batch: Optional[int]
) -> List[Row]:
    """Return the ``review_start`` events of the same stage (or old batch) as a round."""
    if batch is not None:
        return [event for event in reviews if event["batch"] == batch]
    return [
        event for event in reviews if event["batch"] is None and round_stage(event) == stage
    ]


def _implementer_round(
    before: Sequence[Row], reviews: Sequence[Row]
) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    """Return ``(stage, iteration, batch)`` of an implementer from the events before its start."""
    sets = [
        event for event in before
        if event["kind"] == KIND_STAGE_SET and event["detail"].get("status") in IMPLEMENTING_STATUSES
    ]
    last = sets[-1] if sets else None
    stage = last["stage"] if last else None
    batch = last["batch"] if last else None
    if batch is not None:
        batch_reviews = _reviews_of_round(reviews, None, batch)
        window_start = batch_reviews[-1]["at"] if batch_reviews else ""
        stages = {
            event["stage"] for event in sets
            if event["batch"] == batch and event["at"] >= window_start and event["stage"] is not None
        }
        stage = stage if len(stages) == 1 else None
    return stage, 1 + len(_reviews_of_round(reviews, stage, batch)), batch


def _attribution(
    agent_type: Optional[str], started_at: Optional[str], events: Sequence[Row]
) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    """Return ``(stage, iteration, batch)`` of an agent from the harness events of its job.

    ``batch`` is only set for agents of rounds written before stages stopped being grouped.
    """
    if agent_type in PLANNING_TYPES:
        return PLANNING_STAGE, None, None
    if started_at is None:
        return None, None, None
    before = [event for event in events if event["at"] <= started_at]
    reviews = [event for event in before if event["kind"] == KIND_REVIEW_START]
    if agent_type in REVIEWER_TYPES:
        if not reviews:
            return None, None, None
        last = reviews[-1]
        return round_stage(last), last["iteration"], last["batch"]
    if agent_type != IMPLEMENTER_TYPE:
        return None, None, None
    return _implementer_round(before, reviews)


def _span(started_at: Optional[str], ended_at: Optional[str], now: str) -> Row:
    """Return ``started_at``, ``ended_at``, ``duration_seconds`` and ``running`` of an interval."""
    running = ended_at is None
    return {
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_seconds": seconds_between(started_at, now if running else ended_at),
        "running": running,
    }


def agent_tokens(agent: Row) -> Dict[str, Optional[int]]:
    """Return the token totals of an agent row (``None`` for what was never measured)."""
    return {key: agent[column] for key, column in TOKEN_COLUMNS}


def consumed_tokens(tokens: Dict[str, Optional[int]]) -> int:
    """Return input + output + cache read + cache creation, counting ``None`` as 0."""
    return sum(tokens[key] or 0 for key in CONSUMED_TOKEN_KEYS)


def _agent_lane(agent: Row, events: Sequence[Row], now: str) -> Row:
    """Build the timeline lane of an agent row."""
    is_main = agent["agent_id"].startswith(traces_store.MAIN_AGENT_PREFIX)
    agent_type = ORCHESTRATOR_TYPE if is_main else bare_agent_type(agent["agent_type"])
    stage, iteration, batch = (
        (None, None, None) if is_main else _attribution(agent_type, agent["started_at"], events)
    )
    ended_at = agent.get("session_ended_at") if is_main else agent["ended_at"]
    lane = {
        "lane_kind": LANE_ORCHESTRATOR if is_main else LANE_AGENT,
        "agent_id": agent["agent_id"],
        "agent_type": agent_type,
        "description": agent["description"],
        "stage": stage,
        "iteration": iteration,
        "batch": batch,
        "tokens": agent_tokens(agent),
        "tool_uses": agent["tool_uses"],
        "actor": None,
        "wait_type": None,
    }
    lane.update(_span(agent["started_at"], ended_at, now))
    return lane


def _wait_lane(wait_type: str, started_at: str, ended_at: Optional[str], now: str) -> Row:
    """Build the lane of a wait for a person."""
    lane = {
        "lane_kind": LANE_HUMAN_WAIT,
        "agent_id": None,
        "agent_type": None,
        "description": None,
        "stage": None,
        "iteration": None,
        "batch": None,
        "tokens": None,
        "tool_uses": None,
        "actor": board.TRACE_ACTOR_HUMAN,
        "wait_type": wait_type,
    }
    lane.update(_span(started_at, ended_at, now))
    return lane


def _formal_waits(events: Sequence[Row], now: str) -> List[Row]:
    """Waits from each ``pause`` to the next ``resume`` (open when never resumed)."""
    waits: List[Row] = []
    opened: Optional[str] = None
    for event in events:
        if event["kind"] == KIND_PAUSE and opened is None:
            opened = event["at"]
        elif event["kind"] == KIND_RESUME and opened is not None:
            waits.append(_wait_lane(WAIT_FORMAL, opened, event["at"], now))
            opened = None
    if opened is not None:
        waits.append(_wait_lane(WAIT_FORMAL, opened, None, now))
    return waits


def _informal_waits(events: Sequence[Row], formal: Sequence[Row], now: str) -> List[Row]:
    """Waits from a main-thread ``turn_end`` to the next prompt typed by a person.

    A sub-agent result (internal prompt) means the orchestrator goes on working, so it
    cancels the pending wait; waits that start inside a formal one are not counted twice.
    """
    pending: Dict[Optional[str], str] = {}
    waits: List[Row] = []
    for event in events:
        session = event["session_id"]
        if event["kind"] == KIND_TURN_END:
            pending[session] = event["at"]
        elif event["kind"] == KIND_PROMPT:
            started_at = pending.pop(session, None)
            if started_at is not None and not event["internal"]:
                waits.append(_wait_lane(WAIT_INFORMAL, started_at, event["at"], now))
    return [wait for wait in waits if not _inside_any(wait["started_at"], formal)]


def _inside_any(moment: str, waits: Sequence[Row]) -> bool:
    """Tell whether ``moment`` falls inside any of the given wait intervals."""
    return any(
        wait["started_at"] <= moment and (wait["ended_at"] is None or moment <= wait["ended_at"])
        for wait in waits
    )


def job_timeline(conn: sqlite3.Connection, job_id: str, now: Optional[str] = None) -> List[Row]:
    """Return the lanes of the cascade of a job ordered by start.

    Lanes are the orchestrator (one per session of the job), every agent of the job and the
    waits for a person, each with start, end, derived duration, ``running`` flag, tokens and
    the stage and iteration attributed by time (``batch`` only for old grouped rounds).

    Args:
        conn: Open connection (read-only is enough).
        job_id: Job id; an unknown job has no lanes.
        now: ISO 8601 UTC "current time" used for what is still running.

    Returns:
        Lane dictionaries with ``lane_kind`` (``orchestrator``, ``agent`` or ``human_wait``).
    """
    current = now or traces_store.utc_now_iso()
    events = fetch_job_events(conn, job_id)
    formal = _formal_waits(events, current)
    lanes = [_agent_lane(agent, events, current) for agent in job_agent_rows(conn, job_id)]
    lanes += formal + _informal_waits(events, formal, current)
    return sorted(lanes, key=lambda lane: lane["started_at"] or "")


def _job_status(events: Sequence[Row]) -> str:
    """Return the closing result, ``paused`` while a pause is open, else ``running``."""
    for event in reversed(events):
        if event["kind"] == KIND_CLOSE:
            return event["detail"].get("result") or STATE_RUNNING
        if event["kind"] == KIND_PAUSE:
            return STATE_PAUSED
        if event["kind"] == KIND_RESUME:
            return STATE_RUNNING
    return STATE_RUNNING


def _first_detail(events: Sequence[Row], key: str) -> Optional[Any]:
    """Return the latest non-empty ``detail[key]`` among ``job_start`` and ``plan_path`` events."""
    for event in reversed(events):
        if event["kind"] in (KIND_JOB_START, KIND_PLAN_PATH) and event["detail"].get(key):
            return event["detail"][key]
    return None


def job_summary(conn: sqlite3.Connection, job_id: str, now: str) -> Row:
    """Build the list entry of one job.

    Args:
        conn: Open connection.
        job_id: Job id.
        now: ISO 8601 UTC "current time" used when the job is still open.

    Returns:
        The dictionary described in ``list_jobs`` for this job.
    """
    events = fetch_job_events(conn, job_id)
    agents = job_agent_rows(conn, job_id)
    started_at = min(
        [event["at"] for event in events] or [a["started_at"] for a in agents if a["started_at"]],
        default=None,
    )
    closed = [event for event in events if event["kind"] == KIND_CLOSE]
    ended_at = closed[-1]["at"] if closed else None
    span = _span(started_at, ended_at, now)
    return {
        "job_id": job_id,
        "title": _first_detail(events, "title"),
        "branch": _first_detail(events, "branch"),
        "status": _job_status(events),
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_seconds": span["duration_seconds"],
        "tokens": sum(consumed_tokens(agent_tokens(agent)) for agent in agents),
        "agent_count": len(agents),
    }


def list_jobs(conn: sqlite3.Connection, now: Optional[str] = None) -> List[Row]:
    """List the jobs found in the traces, newest first.

    Args:
        conn: Open connection (read-only is enough).
        now: ISO 8601 UTC "current time" used for jobs that are still open.

    Returns:
        One dictionary per job with ``job_id``, ``title``, ``branch``, ``status``
        (``running``, ``paused`` or the closing result), ``started_at``, ``ended_at``,
        ``duration_seconds``, ``tokens`` (consumed, ``None`` counted as 0) and ``agent_count``.
    """
    current = now or traces_store.utc_now_iso()
    jobs = [job_summary(conn, row["job_id"], current) for row in query_rows(conn, JOB_IDS_SQL)]
    return sorted(jobs, key=lambda job: job["started_at"] or "", reverse=True)
