"""Read what a Claude session used from ``.harness/traces.db``, for an agent that left no output.

When an agent is cut (for example by the time limit) its JSON output is lost, so the coordinator
cannot read its cost. The trace hook already saved the session: this module finds it and reads its
tokens, first from the transcript and then from the totals of the main agent in ``traces.db``.
Nothing here writes anything: the database is opened read only, a transcript or a database that is
a symbolic link is never followed, and every failure gives ``None`` instead of raising.
"""

import os
import sqlite3
import stat
from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import quote

import traces_store
import traces_tokens

READ_ONLY_URI_TEMPLATE = "file:{path}?mode=ro"
DB_TIMEOUT_S = 1
SESSION_BY_ID_SQL = "SELECT session_id, transcript_path FROM sessions WHERE session_id = ?"
NEW_SESSIONS_SQL = "SELECT session_id, transcript_path FROM sessions WHERE started_at >= ?"
AGENT_TOKENS_SQL = (
    "SELECT input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens, model"
    " FROM agents WHERE agent_id = ?"
)
SINGLE_SESSION = 1


@dataclass(frozen=True)
class SessionUsage:
    """Tokens a session used.

    Attributes:
        input_tokens: Input tokens.
        output_tokens: Output tokens.
        cache_read_tokens: Cache read tokens.
        cache_write_tokens: Cache creation tokens.
        model: Model of the session, if known.
    """

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    model: Optional[str]

    @property
    def has_tokens(self) -> bool:
        """Whether any counter is above zero."""
        return any((self.input_tokens, self.output_tokens, self.cache_read_tokens, self.cache_write_tokens))


def _is_plain_file(path: str) -> bool:
    """Return whether ``path`` is a regular file and not a symbolic link."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _connect(root: str) -> Optional[sqlite3.Connection]:
    """Open ``<root>/.harness/traces.db`` read only, or return ``None`` if it is missing or a link."""
    path = os.path.join(root, traces_store.HARNESS_DIR_NAME, traces_store.DB_FILE_NAME)
    if not _is_plain_file(path):
        return None
    uri = READ_ONLY_URI_TEMPLATE.format(path=quote(os.path.abspath(path)))
    return sqlite3.connect(uri, uri=True, timeout=DB_TIMEOUT_S)


def _find_session(
    conn: sqlite3.Connection, resume: Optional[str], started_at: str
) -> Optional[Tuple[str, Optional[str]]]:
    """Return ``(session_id, transcript_path)`` of the session of the agent, or ``None`` if unclear."""
    if resume is not None:
        row = conn.execute(SESSION_BY_ID_SQL, (resume,)).fetchone()
        return None if row is None else (row[0], row[1])
    rows = conn.execute(NEW_SESSIONS_SQL, (started_at,)).fetchall()
    if len(rows) != SINGLE_SESSION:
        return None
    return rows[0][0], rows[0][1]


def _from_transcript(path: Optional[str]) -> Optional[SessionUsage]:
    """Read the tokens of a transcript, or ``None`` if it is not a plain file or has none."""
    if not isinstance(path, str) or not _is_plain_file(path):
        return None
    summary = traces_tokens.read_usage(path)
    usage = SessionUsage(
        summary.input_tokens, summary.output_tokens, summary.cache_read_tokens,
        summary.cache_creation_tokens, summary.model,
    )
    return usage if usage.has_tokens else None


def _count(value: object) -> int:
    """Return ``value`` as a count; anything that is not a non-negative integer is 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _from_agent(conn: sqlite3.Connection, session_id: str) -> Optional[SessionUsage]:
    """Read the totals the trace hook saved for the main agent of the session, or ``None``."""
    row = conn.execute(AGENT_TOKENS_SQL, (traces_store.main_agent_id(session_id),)).fetchone()
    if row is None:
        return None
    usage = SessionUsage(*(_count(value) for value in row[:4]), row[4] if isinstance(row[4], str) else None)
    return usage if usage.has_tokens else None


def read_session_usage(root: str, resume: Optional[str], started_at: str) -> Optional[SessionUsage]:
    """Return the tokens used by the session of an agent that left no readable output.

    Args:
        root: Project root, where ``.harness/traces.db`` lives.
        resume: Session id the agent resumed, if any; it identifies the session by itself.
        started_at: UTC time (ISO 8601, as ``traces_store.utc_now_iso``) taken before launching
            the agent; without ``resume`` the session is the only one that started at or after it.

    Returns:
        The usage, or ``None`` if the session is ambiguous or unknown, or there is no data.
        Never raises.
    """
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = _connect(root)
        if conn is None:
            return None
        session = _find_session(conn, resume, started_at)
        if session is None:
            return None
        session_id, transcript_path = session
        return _from_transcript(transcript_path) or _from_agent(conn, session_id)
    except (sqlite3.Error, OSError, ValueError):
        return None
    finally:
        if conn is not None:
            conn.close()
