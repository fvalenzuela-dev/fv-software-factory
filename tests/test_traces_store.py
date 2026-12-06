"""Integration tests for ``traces_store`` against a real SQLite database in ``tmp_path``.

The store is the only writer of ``.harness/traces.db``: it must never create
``.harness/``, never raise from ``open_store`` and keep concurrent writers consistent.
"""

import json
import multiprocessing
import re
import sqlite3
import time

import pytest
import traces_store

EXPECTED_TABLES = {"sessions", "agents", "tool_calls", "events"}
EXPECTED_USER_VERSION = 1
FUTURE_USER_VERSION = 99
EXPECTED_BUSY_TIMEOUT_MS = 1000
SYNCHRONOUS_NORMAL = 1
EVENTS_PER_PROCESS = 200
LOCK_FREE_OPEN_SECONDS = 0.5
OWNER_ONLY_MODE = 0o600
SESSION = "s1"
STARTED = "2026-12-03T10:00:00.000Z"
ENDED = "2026-12-03T10:00:05.250Z"
ISO_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


@pytest.fixture
def conn(tmp_path):
    (tmp_path / ".harness").mkdir()
    connection = traces_store.open_store(str(tmp_path))
    assert connection is not None
    yield connection
    connection.close()


def _rows(connection, table):
    return [dict(row) for row in connection.execute("SELECT * FROM " + table + " ORDER BY 1")]


def _write_events(root, count):
    connection = traces_store.open_store(root)
    for index in range(count):
        traces_store.append_event(
            connection, "turn_end", at=STARTED, detail={"index": index}
        )
    connection.close()


def test_open_store_without_harness_dir_returns_none_and_creates_nothing(tmp_path):
    result = traces_store.open_store(str(tmp_path))

    assert result is None
    assert list(tmp_path.iterdir()) == []


def test_open_store_when_harness_is_a_file_returns_none(tmp_path):
    (tmp_path / ".harness").write_text("not a directory")

    assert traces_store.open_store(str(tmp_path)) is None


def test_open_store_creates_wal_database_with_schema(tmp_path):
    (tmp_path / ".harness").mkdir()

    connection = traces_store.open_store(str(tmp_path))

    assert connection is not None
    assert (tmp_path / ".harness" / "traces.db").is_file()
    assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert connection.execute("PRAGMA user_version").fetchone()[0] == EXPECTED_USER_VERSION
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    assert tables == EXPECTED_TABLES
    connection.close()


def test_open_store_sets_connection_pragmas(conn):
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == EXPECTED_BUSY_TIMEOUT_MS
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == SYNCHRONOUS_NORMAL


def test_open_store_never_creates_harness_dir(tmp_path):
    traces_store.open_store(str(tmp_path))

    assert not (tmp_path / ".harness").exists()


def test_open_store_twice_is_idempotent_and_keeps_data(tmp_path):
    (tmp_path / ".harness").mkdir()
    first = traces_store.open_store(str(tmp_path))
    traces_store.append_event(first, "turn_end", at=STARTED)
    first.close()

    second = traces_store.open_store(str(tmp_path))

    assert second is not None
    assert second.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
    assert second.execute("PRAGMA user_version").fetchone()[0] == EXPECTED_USER_VERSION
    second.close()


def test_open_store_with_newer_schema_returns_none_and_leaves_database_alone(tmp_path):
    harness = tmp_path / ".harness"
    harness.mkdir()
    raw = sqlite3.connect(str(harness / "traces.db"))
    raw.execute("PRAGMA user_version = " + str(FUTURE_USER_VERSION))
    raw.close()

    result = traces_store.open_store(str(tmp_path))

    assert result is None
    check = sqlite3.connect(str(harness / "traces.db"))
    assert check.execute("PRAGMA user_version").fetchone()[0] == FUTURE_USER_VERSION
    assert check.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0
    check.close()


def test_open_store_with_corrupt_database_returns_none(tmp_path):
    harness = tmp_path / ".harness"
    harness.mkdir()
    (harness / "traces.db").write_bytes(b"this is definitely not a sqlite file" * 100)

    assert traces_store.open_store(str(tmp_path)) is None


def test_utc_now_iso_uses_utc_with_milliseconds():
    assert ISO_PATTERN.match(traces_store.utc_now_iso())


def test_main_agent_id_prefixes_the_session():
    assert traces_store.main_agent_id("abc") == "main:abc"


def test_start_then_finish_tool_call_makes_one_closed_row(conn):
    traces_store.start_tool_call(
        conn, "tu1", session_id=SESSION, agent_id="a1", job_id="j1",
        tool_name="Bash", input_json='{"command": "ls"}', started_at=STARTED,
    )
    traces_store.finish_tool_call(
        conn, "tu1", status=traces_store.STATUS_OK, ended_at=ENDED, result_snippet="done"
    )

    rows = _rows(conn, "tool_calls")
    assert len(rows) == 1
    assert rows[0]["tool_use_id"] == "tu1"
    assert rows[0]["session_id"] == SESSION
    assert rows[0]["agent_id"] == "a1"
    assert rows[0]["job_id"] == "j1"
    assert rows[0]["tool_name"] == "Bash"
    assert rows[0]["input_json"] == '{"command": "ls"}'
    assert rows[0]["result_snippet"] == "done"
    assert rows[0]["status"] == "ok"
    assert rows[0]["started_at"] == STARTED
    assert rows[0]["ended_at"] == ENDED


def test_start_tool_call_leaves_the_row_running_without_end(conn):
    traces_store.start_tool_call(
        conn, "tu1", session_id=SESSION, tool_name="Bash", started_at=STARTED
    )

    row = _rows(conn, "tool_calls")[0]
    assert row["status"] == "running"
    assert row["ended_at"] is None


def test_finish_tool_call_with_error_status(conn):
    traces_store.start_tool_call(conn, "tu1", session_id=SESSION, started_at=STARTED)
    traces_store.finish_tool_call(
        conn, "tu1", status=traces_store.STATUS_ERROR, ended_at=ENDED, result_snippet="boom"
    )

    row = _rows(conn, "tool_calls")[0]
    assert row["status"] == "error"
    assert row["result_snippet"] == "boom"


def test_finish_without_start_creates_row_with_null_started_at(conn):
    traces_store.finish_tool_call(
        conn, "tu9", status=traces_store.STATUS_OK, ended_at=ENDED,
        session_id=SESSION, agent_id="a1", tool_name="Read",
    )

    rows = _rows(conn, "tool_calls")
    assert len(rows) == 1
    assert rows[0]["started_at"] is None
    assert rows[0]["ended_at"] == ENDED
    assert rows[0]["status"] == "ok"
    assert rows[0]["tool_name"] == "Read"
    assert rows[0]["session_id"] == SESSION
    assert rows[0]["agent_id"] == "a1"


def test_start_after_finish_fills_started_at_and_keeps_the_closing(conn):
    traces_store.finish_tool_call(
        conn, "tu1", status=traces_store.STATUS_OK, ended_at=ENDED, session_id=SESSION
    )
    traces_store.start_tool_call(
        conn, "tu1", session_id=SESSION, tool_name="Bash", started_at=STARTED
    )

    rows = _rows(conn, "tool_calls")
    assert len(rows) == 1
    assert rows[0]["started_at"] == STARTED
    assert rows[0]["ended_at"] == ENDED
    assert rows[0]["status"] == "ok"
    assert rows[0]["tool_name"] == "Bash"


def test_repeated_start_keeps_one_row_and_the_first_start(conn):
    traces_store.start_tool_call(
        conn, "tu1", session_id=SESSION, tool_name="Bash", started_at=STARTED
    )
    traces_store.start_tool_call(
        conn, "tu1", session_id=SESSION, tool_name="Bash", started_at=ENDED
    )

    rows = _rows(conn, "tool_calls")
    assert len(rows) == 1
    assert rows[0]["started_at"] == STARTED


def test_tool_call_status_outside_known_values_is_rejected(conn):
    traces_store.start_tool_call(conn, "tu1", session_id=SESSION, started_at=STARTED)

    with pytest.raises(sqlite3.IntegrityError):
        traces_store.finish_tool_call(conn, "tu1", status="weird", ended_at=ENDED)


def test_start_tool_call_inherits_job_from_the_session(conn):
    traces_store.upsert_session(conn, SESSION, current_job_id="job-a", started_at=STARTED)

    traces_store.start_tool_call(conn, "tu1", session_id=SESSION, started_at=STARTED)

    assert _rows(conn, "tool_calls")[0]["job_id"] == "job-a"


def test_reassign_tool_calls_changes_only_the_listed_rows(conn):
    for tool_use_id in ("t1", "t2", "t3"):
        traces_store.start_tool_call(
            conn, tool_use_id, session_id=SESSION, agent_id="main:s1", started_at=STARTED
        )

    traces_store.reassign_tool_calls(conn, ["t1", "t3"], "agent-x")

    agents = {row["tool_use_id"]: row["agent_id"] for row in _rows(conn, "tool_calls")}
    assert agents == {"t1": "agent-x", "t2": "main:s1", "t3": "agent-x"}


def test_reassign_tool_calls_with_empty_list_changes_nothing(conn):
    traces_store.start_tool_call(
        conn, "t1", session_id=SESSION, agent_id="main:s1", started_at=STARTED
    )

    traces_store.reassign_tool_calls(conn, [], "agent-x")

    assert _rows(conn, "tool_calls")[0]["agent_id"] == "main:s1"


def test_reassign_tool_calls_handles_more_ids_than_sqlite_variables(conn):
    ids = ["t" + str(index) for index in range(1500)]
    for tool_use_id in ids:
        traces_store.start_tool_call(conn, tool_use_id, session_id=SESSION, started_at=STARTED)

    traces_store.reassign_tool_calls(conn, ids, "agent-x")

    count = conn.execute("SELECT COUNT(*) FROM tool_calls WHERE agent_id='agent-x'").fetchone()[0]
    assert count == len(ids)


def test_append_event_returns_increasing_ids(conn):
    first = traces_store.append_event(conn, "prompt", at=STARTED)
    second = traces_store.append_event(conn, "turn_end", at=ENDED)

    assert second > first
    assert [row["id"] for row in _rows(conn, "events")] == [first, second]


def test_append_event_stores_every_field_and_detail_as_json(conn):
    traces_store.append_event(
        conn, "verdict", at=STARTED, session_id=SESSION, agent_id="a1", job_id="j1",
        batch=2, stage=3, iteration=4, actor="reviewer:reviewer",
        detail={"result": "RECHAZADA", "texto": "ñandú"},
    )

    row = _rows(conn, "events")[0]
    assert row["kind"] == "verdict"
    assert row["at"] == STARTED
    assert row["session_id"] == SESSION
    assert row["agent_id"] == "a1"
    assert row["job_id"] == "j1"
    assert (row["batch"], row["stage"], row["iteration"]) == (2, 3, 4)
    assert row["actor"] == "reviewer:reviewer"
    assert json.loads(row["detail_json"]) == {"result": "RECHAZADA", "texto": "ñandú"}
    assert "ñandú" in row["detail_json"]


def test_append_event_without_detail_stores_null(conn):
    traces_store.append_event(conn, "prompt", at=STARTED)

    assert _rows(conn, "events")[0]["detail_json"] is None


def test_upsert_session_creates_then_updates_keeping_unset_fields(conn):
    traces_store.upsert_session(
        conn, SESSION, project_root="/p", branch="feature/x", model="m1",
        source="startup", transcript_path="/t.jsonl", started_at=STARTED,
    )
    traces_store.upsert_session(conn, SESSION, ended_at=ENDED, end_reason="clear")

    rows = _rows(conn, "sessions")
    assert len(rows) == 1
    assert rows[0]["project_root"] == "/p"
    assert rows[0]["branch"] == "feature/x"
    assert rows[0]["model"] == "m1"
    assert rows[0]["source"] == "startup"
    assert rows[0]["transcript_path"] == "/t.jsonl"
    assert rows[0]["started_at"] == STARTED
    assert rows[0]["ended_at"] == ENDED
    assert rows[0]["end_reason"] == "clear"
    assert rows[0]["transcript_offset"] is None


def test_upsert_session_stores_transcript_offset(conn):
    traces_store.upsert_session(conn, SESSION, transcript_offset=0)
    traces_store.upsert_session(conn, SESSION, transcript_offset=512)

    assert _rows(conn, "sessions")[0]["transcript_offset"] == 512


def test_set_session_job_updates_the_session(conn):
    traces_store.upsert_session(conn, SESSION, current_job_id="old", started_at=STARTED)

    traces_store.set_session_job(conn, SESSION, "new")

    assert _rows(conn, "sessions")[0]["current_job_id"] == "new"


def test_set_session_job_on_unknown_session_does_not_create_it(conn):
    traces_store.set_session_job(conn, "ghost", "job")

    assert _rows(conn, "sessions") == []


def test_upsert_agent_inherits_job_from_the_session(conn):
    traces_store.upsert_session(conn, SESSION, current_job_id="job-a")

    traces_store.upsert_agent(
        conn, "a1", session_id=SESSION, agent_type="implementer", started_at=STARTED
    )

    assert _rows(conn, "agents")[0]["job_id"] == "job-a"


def test_upsert_agent_explicit_job_wins_over_the_session(conn):
    traces_store.upsert_session(conn, SESSION, current_job_id="job-a")

    traces_store.upsert_agent(conn, "a1", session_id=SESSION, job_id="job-b")

    assert _rows(conn, "agents")[0]["job_id"] == "job-b"


def test_upsert_agent_without_known_session_has_no_job(conn):
    traces_store.upsert_agent(conn, "a1", session_id="ghost")

    assert _rows(conn, "agents")[0]["job_id"] is None


def test_upsert_agent_updates_keeping_unset_fields(conn):
    traces_store.upsert_agent(
        conn, "a1", session_id=SESSION, agent_type="reviewer", description="d",
        parent_tool_use_id="tu0", transcript_path="/a.jsonl", model="m",
        started_at=STARTED,
    )
    traces_store.upsert_agent(conn, "a1", ended_at=ENDED)

    row = _rows(conn, "agents")[0]
    assert row["agent_type"] == "reviewer"
    assert row["description"] == "d"
    assert row["parent_tool_use_id"] == "tu0"
    assert row["transcript_path"] == "/a.jsonl"
    assert row["model"] == "m"
    assert row["started_at"] == STARTED
    assert row["ended_at"] == ENDED
    assert row["session_id"] == SESSION


def test_set_agent_usage_stores_the_totals(conn):
    traces_store.upsert_agent(conn, "a1", session_id=SESSION)

    traces_store.set_agent_usage(
        conn, "a1", input_tokens=10, output_tokens=20, cache_read_tokens=30,
        cache_creation_tokens=40, context_tokens=100, tool_uses=5,
    )

    row = _rows(conn, "agents")[0]
    assert (row["input_tokens"], row["output_tokens"]) == (10, 20)
    assert (row["cache_read_tokens"], row["cache_creation_tokens"]) == (30, 40)
    assert (row["context_tokens"], row["tool_uses"]) == (100, 5)


def test_set_agent_usage_accepts_unknown_context(conn):
    traces_store.upsert_agent(conn, "a1", session_id=SESSION)

    traces_store.set_agent_usage(
        conn, "a1", input_tokens=0, output_tokens=0, cache_read_tokens=0,
        cache_creation_tokens=0, context_tokens=None, tool_uses=0,
    )

    assert _rows(conn, "agents")[0]["context_tokens"] is None


def test_two_processes_writing_events_at_once_lose_nothing(tmp_path):
    (tmp_path / ".harness").mkdir()
    traces_store.open_store(str(tmp_path)).close()
    context = multiprocessing.get_context("spawn")
    workers = [
        context.Process(target=_write_events, args=(str(tmp_path), EVENTS_PER_PROCESS))
        for _ in range(2)
    ]

    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)

    assert [worker.exitcode for worker in workers] == [0, 0]
    check = traces_store.open_store(str(tmp_path))
    assert check.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2 * EVENTS_PER_PROCESS
    check.close()


def test_open_store_on_an_up_to_date_database_does_not_need_the_write_lock(tmp_path):
    (tmp_path / ".harness").mkdir()
    traces_store.open_store(str(tmp_path)).close()
    writer = sqlite3.connect(str(tmp_path / ".harness" / "traces.db"), isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")

    started = time.perf_counter()
    result = traces_store.open_store(str(tmp_path))

    writer.execute("ROLLBACK")
    writer.close()
    assert result is not None
    assert time.perf_counter() - started < LOCK_FREE_OPEN_SECONDS
    result.close()


def test_open_store_creates_the_database_readable_only_by_its_owner(tmp_path):
    (tmp_path / ".harness").mkdir()

    traces_store.open_store(str(tmp_path)).close()

    mode = (tmp_path / ".harness" / "traces.db").stat().st_mode & 0o777
    assert mode == OWNER_ONLY_MODE


def _start(conn, tool_use_id, agent_id, tool_name="Bash"):
    traces_store.start_tool_call(
        conn, tool_use_id, session_id=SESSION, agent_id=agent_id, tool_name=tool_name,
        input_json="{}", started_at=STARTED,
    )


def test_kind_tool_denied_names_the_event_of_a_blocked_call():
    assert traces_store.KIND_TOOL_DENIED == "tool_denied"


def test_open_tool_calls_lists_only_the_running_calls_of_the_agent_in_start_order(conn):
    _start(conn, "t1", "a1", "Read")
    _start(conn, "t2", "a1", "Bash")
    _start(conn, "t3", "a1")
    _start(conn, "other", "a2")
    traces_store.finish_tool_call(conn, "t3", status=traces_store.STATUS_OK, ended_at=ENDED)

    found = traces_store.open_tool_calls(conn, "a1")

    assert found == [("t1", "Read"), ("t2", "Bash")]


def test_open_tool_calls_of_an_agent_without_calls_is_empty(conn):
    assert traces_store.open_tool_calls(conn, "nobody") == []
