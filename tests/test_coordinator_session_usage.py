"""Tests for ``coordinator/session_usage.py`` with a real SQLite ``traces.db`` in ``tmp_path``."""

import json
import os
import sqlite3

import pytest

import session_usage
import traces_store

START = "2026-12-12T10:00:00.000Z"
BEFORE = "2026-12-12T09:59:00.000Z"
AFTER = "2026-12-12T10:00:05.000Z"
MODEL = "claude-test"
SESSION = "sess-1"


def make_store(tmp_path):
    (tmp_path / ".harness").mkdir()
    return traces_store.open_store(str(tmp_path))


def write_transcript(path, input_tokens=100, output_tokens=50, cache_read=10, cache_creation=5):
    entry = {
        "type": "assistant",
        "message": {
            "id": "m1",
            "model": MODEL,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_read_input_tokens": cache_read,
                "cache_creation_input_tokens": cache_creation,
            },
        },
    }
    path.write_text(json.dumps(entry) + "\n", encoding="utf-8")


def add_session(conn, session_id=SESSION, started_at=AFTER, transcript_path=None):
    traces_store.upsert_session(
        conn, session_id, started_at=started_at, transcript_path=None if transcript_path is None else str(transcript_path)
    )


def add_agent_tokens(conn, session_id=SESSION, tokens=(7, 8, 9, 10)):
    agent_id = traces_store.main_agent_id(session_id)
    traces_store.upsert_agent(conn, agent_id, session_id=session_id)
    traces_store.set_agent_usage(
        conn, agent_id, input_tokens=tokens[0], output_tokens=tokens[1], cache_read_tokens=tokens[2],
        cache_creation_tokens=tokens[3], context_tokens=None, tool_uses=None,
    )


def test_the_only_new_session_gives_the_tokens_of_its_transcript(tmp_path):
    conn = make_store(tmp_path)
    transcript = tmp_path / "t.jsonl"
    write_transcript(transcript)
    add_session(conn, transcript_path=transcript)
    add_session(conn, "old", started_at=BEFORE)

    usage = session_usage.read_session_usage(str(tmp_path), None, START)

    assert usage == session_usage.SessionUsage(100, 50, 10, 5, MODEL)


def test_a_resume_id_that_exists_is_used_even_if_the_session_started_before(tmp_path):
    conn = make_store(tmp_path)
    transcript = tmp_path / "t.jsonl"
    write_transcript(transcript, input_tokens=3)
    add_session(conn, "old", started_at=BEFORE, transcript_path=transcript)
    add_session(conn, "other-new")
    add_session(conn, "other-new-2")

    usage = session_usage.read_session_usage(str(tmp_path), "old", START)

    assert usage.input_tokens == 3


@pytest.mark.parametrize("new_sessions", [[], ["a", "b"]])
def test_zero_or_several_new_sessions_give_nothing(tmp_path, new_sessions):
    conn = make_store(tmp_path)
    transcript = tmp_path / "t.jsonl"
    write_transcript(transcript)
    for name in new_sessions:
        add_session(conn, name, transcript_path=transcript)
    add_session(conn, "old", started_at=BEFORE, transcript_path=transcript)

    assert session_usage.read_session_usage(str(tmp_path), None, START) is None


def test_an_unknown_resume_id_gives_nothing(tmp_path):
    conn = make_store(tmp_path)
    add_session(conn)

    assert session_usage.read_session_usage(str(tmp_path), "missing", START) is None


def test_a_missing_transcript_uses_the_tokens_of_the_main_agent(tmp_path):
    conn = make_store(tmp_path)
    add_session(conn, transcript_path=tmp_path / "absent.jsonl")
    add_agent_tokens(conn)

    usage = session_usage.read_session_usage(str(tmp_path), None, START)

    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens) == (7, 8, 9, 10)


def test_a_symbolic_link_transcript_is_never_read(tmp_path):
    conn = make_store(tmp_path)
    real = tmp_path / "real.jsonl"
    write_transcript(real)
    link = tmp_path / "link.jsonl"
    os.symlink(real, link)
    add_session(conn, transcript_path=link)
    add_agent_tokens(conn)

    usage = session_usage.read_session_usage(str(tmp_path), None, START)

    assert usage.input_tokens == 7


def test_a_symbolic_link_transcript_without_agent_tokens_gives_nothing(tmp_path):
    conn = make_store(tmp_path)
    real = tmp_path / "real.jsonl"
    write_transcript(real)
    link = tmp_path / "link.jsonl"
    os.symlink(real, link)
    add_session(conn, transcript_path=link)

    assert session_usage.read_session_usage(str(tmp_path), None, START) is None


def test_an_empty_transcript_falls_back_to_the_main_agent(tmp_path):
    conn = make_store(tmp_path)
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("", encoding="utf-8")
    add_session(conn, transcript_path=transcript)
    add_agent_tokens(conn)

    assert session_usage.read_session_usage(str(tmp_path), None, START).output_tokens == 8


def test_an_agent_without_tokens_gives_nothing(tmp_path):
    conn = make_store(tmp_path)
    add_session(conn)
    traces_store.upsert_agent(conn, traces_store.main_agent_id(SESSION), session_id=SESSION)

    assert session_usage.read_session_usage(str(tmp_path), None, START) is None


def test_a_missing_database_gives_nothing(tmp_path):
    assert session_usage.read_session_usage(str(tmp_path), None, START) is None


def test_a_corrupt_database_gives_nothing(tmp_path):
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness" / "traces.db").write_bytes(b"not a database" * 100)

    assert session_usage.read_session_usage(str(tmp_path), None, START) is None


def test_a_database_without_tables_gives_nothing(tmp_path):
    (tmp_path / ".harness").mkdir()
    sqlite3.connect(str(tmp_path / ".harness" / "traces.db")).close()

    assert session_usage.read_session_usage(str(tmp_path), None, START) is None


def test_the_database_is_opened_read_only(tmp_path):
    conn = make_store(tmp_path)
    add_session(conn)
    before = (tmp_path / ".harness" / "traces.db").stat().st_mtime_ns

    session_usage.read_session_usage(str(tmp_path), None, START)

    assert (tmp_path / ".harness" / "traces.db").stat().st_mtime_ns == before
    assert session_usage.READ_ONLY_URI_TEMPLATE.endswith("?mode=ro")


def test_a_database_that_is_a_symbolic_link_is_not_read(tmp_path):
    conn = make_store(tmp_path)
    add_session(conn)
    add_agent_tokens(conn)
    real = tmp_path / ".harness" / "traces.db"
    moved = tmp_path / "moved.db"
    os.rename(real, moved)
    os.symlink(moved, real)

    assert session_usage.read_session_usage(str(tmp_path), None, START) is None
