"""Read-only queries over ``.harness/traces.db``: jobs, the timeline cascade and the event cursor.

Nothing here writes to the database. Durations are always derived (``ended_at - started_at``,
or ``now`` for what is still running); the clock is injected through ``now`` so results are
deterministic. Stage and iteration are attributed by time, never stored:

* ``planner`` belongs to stage 0.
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
import math
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

import board
import traces_context
import traces_store

EVENT_LIMIT = 500
KIND_PROMPT = traces_store.KIND_PROMPT
KIND_STAGE_SET = board.TRACE_KIND_STAGE_SET
KIND_REVIEW_START = board.TRACE_KIND_REVIEW_START
KIND_CLOSE = board.TRACE_KIND_CLOSE
KIND_JOB_START = board.TRACE_KIND_JOB_START
KIND_PLAN_PATH = board.TRACE_KIND_PLAN_PATH
KIND_AGENT_RUN = board.TRACE_KIND_AGENT_RUN
KIND_AGENT_START = board.TRACE_KIND_AGENT_START
SESSION_AGENT_KINDS = (KIND_AGENT_START, KIND_AGENT_RUN)
KIND_RUN_TOTALS = board.TRACE_KIND_RUN_TOTALS
KIND_RUN_END = board.TRACE_KIND_RUN_END
KIND_PHASE = board.TRACE_KIND_PHASE
KIND_GATE = board.TRACE_KIND_GATE
KIND_STEP = board.TRACE_KIND_STEP
CODE_KINDS = (KIND_PHASE, KIND_GATE, KIND_STEP)
STEP_RESULTS = (board.STEP_RESULT_OK, board.STEP_RESULT_FAILED)
CODE_ACTOR = board.TRACE_ACTOR_ORCHESTRATOR
STEP_ACTORS = (CODE_ACTOR, board.TRACE_ACTOR_LAUNCHER)
USAGE_COLUMNS = (
    ("input", "input_tokens"),
    ("output", "output_tokens"),
    ("cache_read", "cache_read_tokens"),
    ("cache_write", "cache_write_tokens"),
)
IMPLEMENTING_STATUSES = frozenset((board.STATUS_IMPLEMENTING, board.STATUS_RETURNED))
STATE_RUNNING = "running"
LANE_AGENT = "agent"
LANE_ORCHESTRATOR = "orchestrator"
LANE_CODE = "code"
CODE_TYPE = "code"
CODE_AGENT_ID_PREFIX = "code:"
ORCHESTRATOR_TYPE = traces_store.ORCHESTRATOR_TYPE
IMPLEMENTER_TYPE = "implementer"
REVIEWER_TYPES = frozenset(("reviewer", "test-reviewer"))
PLANNING_TYPES = frozenset(("planner",))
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
    "SELECT a.*, 0 AS tool_call_count, s.ended_at AS session_ended_at, s.model AS session_model FROM sessions s "
    "JOIN agents a ON a.agent_id = ? || s.session_id WHERE s.current_job_id = ? OR EXISTS "
    "(SELECT 1 FROM events e WHERE e.session_id = s.session_id AND e.job_id = ?)"
)
JOB_IDS_SQL = (
    "SELECT job_id FROM events WHERE job_id IS NOT NULL UNION "
    "SELECT job_id FROM agents WHERE job_id IS NOT NULL"
)

Row = Dict[str, Any]
SessionAgent = Tuple[str, Optional[int], Optional[int], Optional[str], Optional[int]]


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
    """Return the agent type without its plugin prefix (``fabrica:planner`` -> ``planner``)."""
    if agent_type is None:
        return None
    return agent_type.rpartition(AGENT_TYPE_SEPARATOR)[2]


def _amount(value: Any) -> Optional[float]:
    """Return ``value`` if it is a finite, non-negative number, else ``None``.

    Cost events are written by another process, so a value of any type may show up. A boolean,
    a text, a negative, ``NaN`` and an enormous integer are all treated as "not measured".
    This reader is independent of ``coordinator/spending.py`` on purpose: ``board/`` cannot
    import ``coordinator/``.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        amount = float(value)
    except OverflowError:
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


def finite_sum(values: Sequence[Optional[float]]) -> Optional[float]:
    """Return the sum of the values (``None`` counts 0), or ``None`` if the sum is not finite."""
    total = sum(value or 0 for value in values)
    return total if math.isfinite(total) else None


def _text(value: Any) -> Optional[str]:
    """Return ``value`` when it is a text, else ``None``."""
    return value if isinstance(value, str) else None


def agent_costs(events: Sequence[Row]) -> List[Row]:
    """Return one cost row per ``agent_run`` event, in event order.

    Args:
        events: Events of one job (``fetch_job_events``).

    Returns:
        Rows with ``agent`` (without plugin prefix), ``model``, ``stage``, ``iteration``, the four
        token counters (``input_tokens``, ``output_tokens``, ``cache_read_tokens``,
        ``cache_write_tokens``), ``cost_usd``, ``cost_source``, ``duration_seconds`` and ``error``;
        anything missing or malformed is ``None``.
    """
    rows = []
    for event in events:
        if event["kind"] != KIND_AGENT_RUN:
            continue
        detail = event["detail"]
        usage = detail.get("usage")
        usage = usage if isinstance(usage, dict) else {}
        agent = _text(detail.get("agent"))
        row = {
            "agent": bare_agent_type(agent),
            "model": _text(detail.get("model")),
            "stage": event["stage"],
            "iteration": event["iteration"],
            "cost_usd": _amount(detail.get("cost_usd")),
            "cost_source": _text(detail.get("cost_source")),
            "duration_seconds": _amount(detail.get("duration_s")),
            "error": _text(detail.get("error")),
        }
        for key, column in USAGE_COLUMNS:
            row[column] = _amount(usage.get(key))
        rows.append(row)
    return rows


def run_cost(events: Sequence[Row], rows: Sequence[Row]) -> Row:
    """Return the cost of the whole run.

    The cost is ``spent_usd`` of the last valid ``run_totals`` (``final`` true: the figure of
    the spending meter); without one, the sum of the rows (``final`` false: the run may still be
    going). Tokens are always the sum of the rows. With neither rows nor totals ``cost_usd`` is
    ``None``, never 0.

    Args:
        events: Events of one job.
        rows: Result of ``agent_costs`` for the same events.

    Returns:
        ``cost_usd``, ``remaining_usd``, ``elapsed_seconds``, ``agents``, the four token sums and
        ``final``.
    """
    totals = [event["detail"] for event in events if event["kind"] == KIND_RUN_TOTALS]
    last = totals[-1] if totals else {}
    spent = _amount(last.get("spent_usd"))
    if spent is not None:
        cost = spent
    elif rows:
        cost = finite_sum([row["cost_usd"] for row in rows])
    else:
        cost = None
    summary = {
        "cost_usd": cost,
        "remaining_usd": _amount(last.get("remaining_usd")),
        "elapsed_seconds": _amount(last.get("elapsed_s")),
        "agents": len(rows),
        "final": spent is not None,
    }
    for _, column in USAGE_COLUMNS:
        summary[column] = finite_sum([row[column] for row in rows])
    return summary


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


def token_detail(agents: Sequence[Row]) -> Dict[str, Optional[int]]:
    """Sum the consumed token counters by key over the agents.

    Args:
        agents: Agent rows of one job.

    Returns:
        ``{key: total}`` for each of ``CONSUMED_TOKEN_KEYS``; a key no agent measured stays ``None``.
    """
    totals: Dict[str, Optional[int]] = {key: None for key in CONSUMED_TOKEN_KEYS}
    for agent in agents:
        for key, value in agent_tokens(agent).items():
            if key in totals and value is not None:
                totals[key] = (totals[key] or 0) + value
    return totals


def session_agents(events: Sequence[Row]) -> Dict[str, SessionAgent]:
    """Map each coordinator session to ``(agent, stage, iteration, model, window)`` from the launch events.

    ``agent_start`` (before the agent runs) and ``agent_run`` (when it ends) both count, so a
    running agent already has its row. The last event of a session wins (a resumed session has
    several), but an ``agent_start`` without a model or a window keeps the one an earlier event brought. An event whose
    ``detail.agent`` or ``detail.session_id`` is not a text is ignored; a ``detail.model`` that
    is not a text becomes ``None``.

    Args:
        events: Events of one job (``fetch_job_events``).

    Returns:
        ``{session_id: (agent without plugin prefix, stage, iteration, model, reported context window)}``.
    """
    sessions: Dict[str, SessionAgent] = {}
    for event in events:
        if event["kind"] not in SESSION_AGENT_KINDS:
            continue
        agent = _text(event["detail"].get("agent"))
        session_id = _text(event["detail"].get("session_id"))
        if agent is not None and session_id is not None:
            model = _text(event["detail"].get("model"))
            window = traces_context.valid_window(event["detail"].get("context_window"))
            if event["kind"] == KIND_AGENT_START and session_id in sessions:
                model = sessions[session_id][3] if model is None else model
                window = sessions[session_id][4] if window is None else window
            sessions[session_id] = (bare_agent_type(agent), event["stage"], event["iteration"], model, window)
    return sessions


def _context_fields(context_tokens: Optional[int], reported: Optional[int], *models: Optional[str]) -> Row:
    """Return the ``context_*`` keys of a lane: occupation, window (reported or of the table) and percent."""
    window = traces_context.resolve_window(reported, *models)
    return {
        "context_tokens": context_tokens,
        "context_window": window,
        "context_percent": traces_context.context_percent(context_tokens, window),
    }


def _agent_lane(
    agent: Row,
    events: Sequence[Row],
    now: str,
    sessions: Optional[Dict[str, SessionAgent]] = None,
) -> Row:
    """Build the timeline lane of an agent row.

    A main session that has an ``agent_run`` in ``sessions`` is the lane of that agent; one without
    it stays the orchestrator lane (old data or an interactive session).
    """
    is_main = agent["agent_id"].startswith(traces_store.MAIN_AGENT_PREFIX)
    launched = (sessions or {}).get(agent["session_id"]) if is_main else None
    model: Optional[str] = None
    reported_window: Optional[int] = None
    if launched is not None:
        agent_type, stage, iteration, model, reported_window = launched
        batch = None
        if stage is None:
            stage, iteration, batch = _attribution(agent_type, agent["started_at"], events)
    elif is_main:
        agent_type = ORCHESTRATOR_TYPE
        stage, iteration, batch = None, None, None
    else:
        agent_type = bare_agent_type(agent["agent_type"])
        stage, iteration, batch = _attribution(agent_type, agent["started_at"], events)
    ended_at = agent.get("session_ended_at") if is_main else agent["ended_at"]
    tokens = agent_tokens(agent)
    lane = {
        "lane_kind": LANE_ORCHESTRATOR if is_main and launched is None else LANE_AGENT,
        "agent_id": agent["agent_id"],
        "agent_type": agent_type,
        "description": agent["description"],
        "stage": stage,
        "iteration": iteration,
        "batch": batch,
        "model": model,
        "tokens": tokens,
        "tool_uses": agent["tool_uses"],
    }
    lane.update(_context_fields(tokens["context"], reported_window, model, agent.get("model"), agent.get("session_model")))
    lane.update(_span(agent["started_at"], ended_at, now))
    return lane


def _text_or_none(value: Any) -> Optional[str]:
    """Return ``value`` if it is a text, else ``None``."""
    return value if isinstance(value, str) else None


def step_rows(events: Sequence[Row]) -> List[Row]:
    """Return the ``step`` events of the coordinator and of the launcher as rows, with each field type checked.

    Args:
        events: Events of the job.

    Returns:
        One row per ``step`` event of the coordinator or the launcher, in order: ``step``, ``started_at``,
        ``ended_at``, ``duration_seconds``, ``result``, ``detail``, ``stage``, ``iteration`` and ``actor``. A field with an
        unexpected type or value is ``None``.
    """
    rows = []
    for event in events:
        if event["kind"] != KIND_STEP or event["actor"] not in STEP_ACTORS:
            continue
        detail = event["detail"] if isinstance(event["detail"], dict) else {}
        result = detail.get("result")
        rows.append(
            {
                "step": _text_or_none(detail.get("step")),
                "started_at": _text_or_none(detail.get("started_at")),
                "ended_at": _text_or_none(detail.get("ended_at")),
                "duration_seconds": _amount(detail.get("duration_s")),
                "result": result if result in STEP_RESULTS else None,
                "detail": _text_or_none(detail.get("detail")),
                "stage": event["stage"],
                "iteration": event["iteration"],
                "actor": event["actor"],
            }
        )
    return rows


def time_split(events: Sequence[Row]) -> Row:
    """Return the seconds spent by the coordinator's code (``step``) and by the agents (``agent_run``).

    Args:
        events: Events of the job.

    Returns:
        ``python_seconds`` and ``agents_seconds``: the sum of the valid ``duration_s`` of each kind of
        event, or ``None`` if there is none.
    """
    steps = [
        row["duration_seconds"]
        for row in step_rows(events)
        if row["actor"] == CODE_ACTOR and row["duration_seconds"] is not None
    ]
    runs = [
        _amount(event["detail"].get("duration_s"))
        for event in events
        if event["kind"] == KIND_AGENT_RUN and isinstance(event["detail"], dict)
    ]
    valid_runs = [value for value in runs if value is not None]
    return {
        "python_seconds": finite_sum(steps) if steps else None,
        "agents_seconds": finite_sum(valid_runs) if valid_runs else None,
    }


def _is_code_event(event: Row) -> bool:
    """Return whether ``event`` belongs to the code lane: a coordinator event or a launcher ``step``."""
    if event["kind"] not in CODE_KINDS:
        return False
    if event["kind"] == KIND_STEP:
        return event["actor"] in STEP_ACTORS
    return event["actor"] == CODE_ACTOR


def code_lane(job_id: str, events: Sequence[Row], now: str) -> Optional[Row]:
    """Build the synthetic "code" lane: the Python coordinator's ``phase``, ``gate`` and ``step`` events.

    Args:
        job_id: Job id (part of the lane id).
        events: Events of the job.
        now: ISO 8601 UTC "current time" for a job that has not closed yet.

    Returns:
        The lane, running until the job closes, or ``None`` if the job has no such events.
    """
    own = [event for event in events if _is_code_event(event)]
    if not own:
        return None
    closed = any(event["kind"] == KIND_CLOSE for event in events)
    lane = {
        "lane_kind": LANE_CODE,
        "agent_id": CODE_AGENT_ID_PREFIX + job_id,
        "agent_type": CODE_TYPE,
        "description": None,
        "stage": None,
        "iteration": None,
        "batch": None,
        "model": None,
        "tokens": None,
        "tool_uses": len(own),
        "steps": step_rows(own),
    }
    lane.update(_span(own[0]["at"], own[-1]["at"] if closed else None, now))
    return lane


def job_timeline(conn: sqlite3.Connection, job_id: str, now: Optional[str] = None) -> List[Row]:
    """Return the lanes of the cascade of a job ordered by start.

    Lanes are the agents of the job (a coordinator session with an ``agent_run`` is the lane of
    that agent; one without it is the orchestrator lane), plus a ``code`` lane with the
    coordinator's ``phase`` and ``gate`` events when there are any; each
    with start, end, derived duration, ``running`` flag, tokens and the stage and iteration
    attributed by time (``batch`` only for old grouped rounds).

    Args:
        conn: Open connection (read-only is enough).
        job_id: Job id; an unknown job has no lanes.
        now: ISO 8601 UTC "current time" used for what is still running.

    Returns:
        Lane dictionaries with ``lane_kind`` (``orchestrator``, ``agent`` or ``code``).
    """
    current = now or traces_store.utc_now_iso()
    events = fetch_job_events(conn, job_id)
    sessions = session_agents(events)
    lanes = [_agent_lane(agent, events, current, sessions) for agent in job_agent_rows(conn, job_id)]
    synthetic = code_lane(job_id, events, current)
    if synthetic is not None:
        lanes.append(synthetic)
    return sorted(lanes, key=lambda lane: lane["started_at"] or "")


def _job_status(events: Sequence[Row]) -> str:
    """Return the closing result, else ``running``."""
    for event in reversed(events):
        if event["kind"] == KIND_CLOSE:
            return event["detail"].get("result") or STATE_RUNNING
    return STATE_RUNNING


def _first_detail(events: Sequence[Row], key: str) -> Optional[Any]:
    """Return the latest non-empty ``detail[key]`` among ``job_start`` and ``plan_path`` events."""
    for event in reversed(events):
        if event["kind"] in (KIND_JOB_START, KIND_PLAN_PATH) and event["detail"].get(key):
            return event["detail"][key]
    return None


def _run_end_text(events: Sequence[Row], key: str) -> Optional[str]:
    """Return ``detail[key]`` of the latest ``run_end`` event when it is text, else ``None``."""
    for event in reversed(events):
        if event["kind"] == KIND_RUN_END:
            value = event["detail"].get(key)
            return value if isinstance(value, str) else None
    return None


def job_summary(conn: sqlite3.Connection, job_id: str, now: str, costs: Optional[Row] = None) -> Row:
    """Build the list entry of one job.

    Args:
        conn: Open connection.
        job_id: Job id.
        now: ISO 8601 UTC "current time" used when the job is still open.
        costs: Result of ``run_cost`` for the job if the caller already has it.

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
        "run_id": _run_end_text(events, "run_id"),
        "pr_url": _run_end_text(events, "pr_url"),
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_seconds": span["duration_seconds"],
        "tokens": sum(consumed_tokens(agent_tokens(agent)) for agent in agents),
        "tokens_detail": token_detail(agents),
        "agent_count": len(agents),
        "cost_usd": (costs or run_cost(events, agent_costs(events)))["cost_usd"],
    }


def list_jobs(conn: sqlite3.Connection, now: Optional[str] = None) -> List[Row]:
    """List the jobs found in the traces, newest first.

    Args:
        conn: Open connection (read-only is enough).
        now: ISO 8601 UTC "current time" used for jobs that are still open.

    Returns:
        One dictionary per job with ``job_id``, ``title``, ``branch``, ``status``
        (``running`` or the closing result), ``started_at``, ``ended_at``,
        ``duration_seconds``, ``tokens`` (consumed, ``None`` counted as 0), ``tokens_detail`` (``input``, ``output``,
        ``cache_read`` and ``cache_creation`` summed over the agents; ``None`` for a key nobody measured), ``agent_count`` and
        ``cost_usd`` (``None`` when the job has no cost events), and ``run_id`` and ``pr_url`` (from the
        latest ``run_end`` event; ``None`` when there is none or the value is not text).
    """
    current = now or traces_store.utc_now_iso()
    jobs = [job_summary(conn, row["job_id"], current) for row in query_rows(conn, JOB_IDS_SQL)]
    return sorted(jobs, key=lambda job: job["started_at"] or "", reverse=True)
