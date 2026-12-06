"""SQLite store for harness traces (``.harness/traces.db``).

Single writer API used by ``board.py`` and the trace hook. Design notes:

* The store never creates ``.harness/``: a project that does not use the harness is left
  untouched. ``open_store`` never raises; it returns ``None`` when the store is unusable.
* Every connection runs in WAL mode with ``busy_timeout`` and autocommit, so each call is
  one short transaction and concurrent processes do not block each other for long.
* Dates are ISO 8601 UTC with milliseconds. Durations are always derived
  (``ended_at - started_at``), never stored.
* Callers must redact and trim text with ``traces_redact`` before handing it over.
"""

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

HARNESS_DIR_NAME = ".harness"
DB_FILE_NAME = "traces.db"
SCHEMA_VERSION = 1
BUSY_TIMEOUT_MS = 1000
JOURNAL_MODE_WAL = "WAL"
SYNCHRONOUS_NORMAL = "NORMAL"
MAIN_AGENT_PREFIX = "main:"
ID_CHUNK_SIZE = 500
TIMESTAMP_SUFFIX = "Z"
DB_FILE_MODE = 0o600
UTC_OFFSET_SUFFIX = "+00:00"

KIND_PROMPT = "prompt"
KIND_TURN_END = "turn_end"
KIND_TOOL_DENIED = "tool_denied"
ORCHESTRATOR_TYPE = "orchestrator"

STATUS_RUNNING = "running"
STATUS_OK = "ok"
STATUS_ERROR = "error"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    project_root TEXT,
    branch TEXT,
    current_job_id TEXT,
    model TEXT,
    source TEXT,
    transcript_path TEXT,
    transcript_offset INTEGER,
    started_at TEXT,
    ended_at TEXT,
    end_reason TEXT
);
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    session_id TEXT,
    agent_type TEXT,
    description TEXT,
    job_id TEXT,
    parent_tool_use_id TEXT,
    transcript_path TEXT,
    model TEXT,
    started_at TEXT,
    ended_at TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_read_tokens INTEGER,
    cache_creation_tokens INTEGER,
    context_tokens INTEGER,
    tool_uses INTEGER
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY,
    tool_use_id TEXT NOT NULL UNIQUE,
    session_id TEXT,
    agent_id TEXT,
    job_id TEXT,
    tool_name TEXT,
    input_json TEXT,
    result_snippet TEXT,
    status TEXT NOT NULL DEFAULT '{running}' CHECK (status IN ({known})),
    started_at TEXT,
    ended_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    session_id TEXT,
    agent_id TEXT,
    job_id TEXT,
    kind TEXT NOT NULL,
    batch INTEGER,
    stage INTEGER,
    iteration INTEGER,
    actor TEXT,
    detail_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_tool_calls_agent ON tool_calls(agent_id);
CREATE INDEX IF NOT EXISTS idx_events_job ON events(job_id);
CREATE INDEX IF NOT EXISTS idx_agents_job ON agents(job_id);
""".format(
    running=STATUS_RUNNING,
    known=", ".join("'" + status + "'" for status in (STATUS_RUNNING, STATUS_OK, STATUS_ERROR)),
)

SESSION_JOB_SQL = "(SELECT current_job_id FROM sessions WHERE session_id = ?)"
TOOL_CALL_CONTEXT_COLUMNS = ("session_id", "agent_id", "job_id", "tool_name")
KEEP_EXISTING_SQL = ", ".join(
    column + " = COALESCE(tool_calls." + column + ", excluded." + column + ")"
    for column in TOOL_CALL_CONTEXT_COLUMNS
)


def utc_now_iso() -> str:
    """Return the current UTC time as ISO 8601 with milliseconds (``...T10:00:00.123Z``)."""
    now = datetime.now(timezone.utc)
    return now.isoformat(timespec="milliseconds").replace(UTC_OFFSET_SUFFIX, TIMESTAMP_SUFFIX)


def main_agent_id(session_id: str) -> str:
    """Return the ``agent_id`` of the main thread of a session (the orchestrator).

    Args:
        session_id: Id of the session.

    Returns:
        ``main:<session_id>``.
    """
    return MAIN_AGENT_PREFIX + session_id


def _configure(conn: sqlite3.Connection) -> bool:
    """Apply the pragmas and create the schema on a fresh connection.

    A database already at ``SCHEMA_VERSION`` is only read (WAL is persistent in the
    file), so opening it never takes the write lock.

    Args:
        conn: A new connection to ``traces.db``.

    Returns:
        ``False`` when the database was written by a newer schema version (it is not
        touched); ``True`` once it is ready.
    """
    conn.execute("PRAGMA busy_timeout = " + str(BUSY_TIMEOUT_MS))
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        return False
    conn.execute("PRAGMA synchronous = " + SYNCHRONOUS_NORMAL)
    if version == SCHEMA_VERSION:
        return True
    conn.execute("PRAGMA journal_mode = " + JOURNAL_MODE_WAL)
    conn.executescript(SCHEMA_SQL)
    conn.execute("PRAGMA user_version = " + str(SCHEMA_VERSION))
    return True


def open_store(root: str) -> Optional[sqlite3.Connection]:
    """Open ``<root>/.harness/traces.db``, creating or migrating the schema.

    The ``.harness`` directory is never created.

    Args:
        root: Project root.

    Returns:
        An autocommit connection with rows as ``sqlite3.Row``, or ``None`` when
        ``.harness`` is missing, the file is corrupt or unreadable, or it comes from a
        newer schema version. Never raises.
    """
    conn: Optional[sqlite3.Connection] = None
    try:
        directory = Path(root) / HARNESS_DIR_NAME
        if not directory.is_dir():
            return None
        db_path = str(directory / DB_FILE_NAME)
        os.close(os.open(db_path, os.O_CREAT | os.O_RDWR, DB_FILE_MODE))
        conn = sqlite3.connect(
            db_path,
            timeout=BUSY_TIMEOUT_MS / 1000,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        if _configure(conn):
            return conn
    except (sqlite3.Error, OSError, ValueError):
        pass
    if conn is not None:
        try:
            conn.close()
        except sqlite3.Error:
            pass
    return None


def _upsert(
    conn: sqlite3.Connection,
    table: str,
    key_column: str,
    key: str,
    values: Dict[str, Any],
    insert_job_from_session: Optional[str] = None,
) -> None:
    """Insert a row or update the given columns, keeping the ones passed as ``None``.

    Args:
        conn: Open store connection.
        table: ``sessions`` or ``agents`` (internal constant, never user input).
        key_column: Primary key column of ``table``.
        key: Primary key value.
        values: Column values; ``None`` means "leave as it is".
        insert_job_from_session: When given, a new row whose ``job_id`` is ``None``
            takes the current job of that session; an existing row keeps its own job.
    """
    columns = list(values)
    placeholders = ["?"] * len(columns)
    params: List[Any] = [key] + [values[column] for column in columns]
    updates = [
        column + " = COALESCE(excluded." + column + ", " + table + "." + column + ")"
        for column in columns
    ]
    if insert_job_from_session is not None and "job_id" in values:
        position = columns.index("job_id")
        placeholders[position] = "COALESCE(?, " + SESSION_JOB_SQL + ")"
        params.insert(position + 2, insert_job_from_session)
        updates[position] = "job_id = COALESCE(?, " + table + ".job_id)"
        params.append(values["job_id"])
    sql = (
        "INSERT INTO " + table + " (" + ", ".join([key_column] + columns) + ") VALUES ("
        + ", ".join(["?"] + placeholders) + ") ON CONFLICT(" + key_column + ") DO UPDATE SET "
        + ", ".join(updates)
    )
    conn.execute(sql, params)


def upsert_session(
    conn: sqlite3.Connection,
    session_id: str,
    *,
    project_root: Optional[str] = None,
    branch: Optional[str] = None,
    current_job_id: Optional[str] = None,
    model: Optional[str] = None,
    source: Optional[str] = None,
    transcript_path: Optional[str] = None,
    transcript_offset: Optional[int] = None,
    started_at: Optional[str] = None,
    ended_at: Optional[str] = None,
    end_reason: Optional[str] = None,
) -> None:
    """Create a session or update the fields given.

    Args:
        conn: Open store connection.
        session_id: Id of the session (primary key).
        project_root: Project root of the session.
        branch: Git branch at session start.
        current_job_id: Job the session is working on.
        model: Model of the main thread.
        source: How the session started (``startup``, ``resume``...).
        transcript_path: Path of the main transcript.
        transcript_offset: Byte offset already read from the main transcript.
        started_at: ISO 8601 UTC start time.
        ended_at: ISO 8601 UTC end time.
        end_reason: Why the session ended.

    Every optional argument left as ``None`` keeps the value already stored.
    """
    values = {
        "project_root": project_root,
        "branch": branch,
        "current_job_id": current_job_id,
        "model": model,
        "source": source,
        "transcript_path": transcript_path,
        "transcript_offset": transcript_offset,
        "started_at": started_at,
        "ended_at": ended_at,
        "end_reason": end_reason,
    }
    _upsert(conn, "sessions", "session_id", session_id, values)


def set_session_job(conn: sqlite3.Connection, session_id: str, job_id: Optional[str]) -> None:
    """Set the job a session is working on.

    Args:
        conn: Open store connection.
        session_id: Session to update; an unknown session is left alone (not created).
        job_id: Job id, or ``None`` to clear it.
    """
    conn.execute("UPDATE sessions SET current_job_id = ? WHERE session_id = ?", (job_id, session_id))


def upsert_agent(
    conn: sqlite3.Connection,
    agent_id: str,
    *,
    session_id: Optional[str] = None,
    agent_type: Optional[str] = None,
    description: Optional[str] = None,
    job_id: Optional[str] = None,
    parent_tool_use_id: Optional[str] = None,
    transcript_path: Optional[str] = None,
    model: Optional[str] = None,
    started_at: Optional[str] = None,
    ended_at: Optional[str] = None,
) -> None:
    """Create an agent or update the fields given.

    A new agent without ``job_id`` inherits the current job of its session; an existing
    agent keeps its own job.

    Args:
        conn: Open store connection.
        agent_id: Id of the agent (primary key).
        session_id: Session the agent belongs to.
        agent_type: Agent type (``implementer``, ``reviewer``...).
        description: Short description of the delegated task.
        job_id: Job of the agent; inherited from the session when omitted.
        parent_tool_use_id: ``tool_use_id`` of the call that started the agent.
        transcript_path: Path of the agent transcript.
        model: Model used by the agent.
        started_at: ISO 8601 UTC start time.
        ended_at: ISO 8601 UTC end time.

    Every optional argument left as ``None`` keeps the value already stored.
    """
    values = {
        "session_id": session_id,
        "agent_type": agent_type,
        "description": description,
        "job_id": job_id,
        "parent_tool_use_id": parent_tool_use_id,
        "transcript_path": transcript_path,
        "model": model,
        "started_at": started_at,
        "ended_at": ended_at,
    }
    _upsert(conn, "agents", "agent_id", agent_id, values, insert_job_from_session=session_id)


def set_agent_usage(
    conn: sqlite3.Connection,
    agent_id: str,
    *,
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    cache_read_tokens: Optional[int],
    cache_creation_tokens: Optional[int],
    context_tokens: Optional[int],
    tool_uses: Optional[int],
) -> None:
    """Replace the token totals of an agent; an unknown agent is left alone.

    Args:
        conn: Open store connection.
        agent_id: Agent to update.
        input_tokens: Summed input tokens.
        output_tokens: Summed output tokens.
        cache_read_tokens: Summed cache read tokens.
        cache_creation_tokens: Summed cache creation tokens.
        context_tokens: Context occupation at the last turn; ``None`` when unknown.
        tool_uses: Number of tool uses.

    Unlike the upserts, ``None`` here is stored as is (it does not keep the old value).
    """
    values = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_creation_tokens": cache_creation_tokens,
        "context_tokens": context_tokens,
        "tool_uses": tool_uses,
    }
    assignments = ", ".join(column + " = ?" for column in values)
    conn.execute(
        "UPDATE agents SET " + assignments + " WHERE agent_id = ?", [*values.values(), agent_id]
    )


def start_tool_call(
    conn: sqlite3.Connection,
    tool_use_id: str,
    *,
    session_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    job_id: Optional[str] = None,
    tool_name: Optional[str] = None,
    input_json: Optional[str] = None,
    started_at: Optional[str] = None,
) -> None:
    """Record the start of a tool call; repeating the same ``tool_use_id`` keeps one row.

    The first ``started_at`` wins, the status of an already closed call is kept and a
    missing ``job_id`` is taken from the session.

    Args:
        conn: Open store connection.
        tool_use_id: Unique id of the call (``tool_use_id`` of the hook).
        session_id: Session that made the call.
        agent_id: Agent that made the call.
        job_id: Job of the call; taken from the session when omitted.
        tool_name: Tool name.
        input_json: Redacted input as JSON text.
        started_at: ISO 8601 UTC start time.

    Fields left as ``None`` keep the value already stored.
    """
    conn.execute(
        "INSERT INTO tool_calls (tool_use_id, session_id, agent_id, job_id, tool_name, "
        "input_json, status, started_at) VALUES (?, ?, ?, COALESCE(?, " + SESSION_JOB_SQL
        + "), ?, ?, ?, ?) ON CONFLICT(tool_use_id) DO UPDATE SET "
        + KEEP_EXISTING_SQL
        + ", input_json = COALESCE(tool_calls.input_json, excluded.input_json)"
        + ", started_at = COALESCE(tool_calls.started_at, excluded.started_at)",
        (
            tool_use_id, session_id, agent_id, job_id, session_id, tool_name, input_json,
            STATUS_RUNNING, started_at,
        ),
    )


def finish_tool_call(
    conn: sqlite3.Connection,
    tool_use_id: str,
    *,
    status: str,
    ended_at: Optional[str],
    result_snippet: Optional[str] = None,
    session_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    job_id: Optional[str] = None,
    tool_name: Optional[str] = None,
) -> None:
    """Close a tool call with ``ok`` or ``error``.

    Without a previous start, the row is created with a null ``started_at``; the
    context arguments only fill fields the start did not set.

    Args:
        conn: Open store connection.
        tool_use_id: Unique id of the call.
        status: ``STATUS_OK`` or ``STATUS_ERROR``.
        ended_at: ISO 8601 UTC end time.
        result_snippet: Redacted, trimmed result text.
        session_id: Session, used only when the row did not exist.
        agent_id: Agent, used only when the row did not exist.
        job_id: Job, used only when the row did not exist.
        tool_name: Tool name, used only when the row did not exist.

    Raises:
        sqlite3.IntegrityError: If ``status`` is not one of the known statuses.
    """
    conn.execute(
        "INSERT INTO tool_calls (tool_use_id, session_id, agent_id, job_id, tool_name, "
        "result_snippet, status, ended_at) VALUES (?, ?, ?, COALESCE(?, " + SESSION_JOB_SQL
        + "), ?, ?, ?, ?) ON CONFLICT(tool_use_id) DO UPDATE SET "
        + KEEP_EXISTING_SQL
        + ", result_snippet = excluded.result_snippet, status = excluded.status"
        + ", ended_at = excluded.ended_at",
        (
            tool_use_id, session_id, agent_id, job_id, session_id, tool_name, result_snippet,
            status, ended_at,
        ),
    )


def open_tool_calls(conn: sqlite3.Connection, agent_id: str) -> List[Tuple[str, Optional[str]]]:
    """List the tool calls of an agent that are still running, in the order they started.

    Args:
        conn: Open store connection.
        agent_id: Agent whose calls are listed.

    Returns:
        ``(tool_use_id, tool_name)`` pairs of the calls without a result.
    """
    rows = conn.execute(
        "SELECT tool_use_id, tool_name FROM tool_calls WHERE agent_id = ? AND status = ? "
        "ORDER BY id",
        (agent_id, STATUS_RUNNING),
    ).fetchall()
    return [(row[0], row[1]) for row in rows]


def _chunks(items: Sequence[str]) -> Iterable[Sequence[str]]:
    """Split a sequence into slices small enough for SQLite's variable limit."""
    for start in range(0, len(items), ID_CHUNK_SIZE):
        yield items[start : start + ID_CHUNK_SIZE]


def reassign_tool_calls(
    conn: sqlite3.Connection, tool_use_ids: Sequence[str], agent_id: str
) -> None:
    """Move the tool calls with the given ``tool_use_id`` values to another agent.

    Args:
        conn: Open store connection.
        tool_use_ids: ``tool_use_id`` values to move; an empty list changes nothing. Long
            lists are split into blocks of ``ID_CHUNK_SIZE`` ids, one statement each, to
            stay under SQLite's variable limit.
        agent_id: Agent that takes the calls.
    """
    for chunk in _chunks(list(tool_use_ids)):
        marks = ", ".join("?" * len(chunk))
        conn.execute(
            "UPDATE tool_calls SET agent_id = ? WHERE tool_use_id IN (" + marks + ")",
            [agent_id] + list(chunk),
        )


def append_event(
    conn: sqlite3.Connection,
    kind: str,
    *,
    at: str,
    session_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    job_id: Optional[str] = None,
    batch: Optional[int] = None,
    stage: Optional[int] = None,
    iteration: Optional[int] = None,
    actor: Optional[str] = None,
    detail: Optional[Dict[str, Any]] = None,
) -> int:
    """Append an event to the log.

    Args:
        conn: Open store connection.
        kind: Event kind (``session_start``, ``verdict``...).
        at: ISO 8601 UTC timestamp.
        session_id: Session that produced it, if any.
        agent_id: Agent that produced it, if any.
        job_id: Job it belongs to, if any.
        batch: Batch number, if any.
        stage: Stage number, if any.
        iteration: Review iteration, if any.
        actor: Who decided: ``orchestrator`` or ``reviewer:<name>``.
        detail: Extra data, stored as JSON.

    Returns:
        The id of the new row; ids only grow, so they work as a polling cursor.
    """
    detail_json = None if detail is None else json.dumps(detail, ensure_ascii=False)
    cursor = conn.execute(
        "INSERT INTO events (at, session_id, agent_id, job_id, kind, batch, stage, "
        "iteration, actor, detail_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (at, session_id, agent_id, job_id, kind, batch, stage, iteration, actor, detail_json),
    )
    return int(cursor.lastrowid)
