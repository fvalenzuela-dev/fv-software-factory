"""Integration tests for the ``capture_trace`` hook, run in-process against a real SQLite file.

Each test builds a project root with ``.harness/`` in ``tmp_path``, fires hook payloads with
the shape documented for Claude Code and reads ``.harness/traces.db`` back. Whatever the
input, the hook must return 0 and print nothing (in ``SessionStart`` and
``UserPromptSubmit`` its ``stdout`` would be injected as context).
"""

import io
import json
import sqlite3

import pytest

import capture_trace

SESSION_ID = "s1"
MAIN_AGENT = "main:s1"
SUCCESS_EXIT_CODE = 0
EVENT_SESSION_START = "SessionStart"
EVENT_PROMPT = "UserPromptSubmit"
EVENT_PRE = "PreToolUse"
EVENT_POST = "PostToolUse"
EVENT_FAILURE = "PostToolUseFailure"
EVENT_SUBAGENT_START = "SubagentStart"
EVENT_SUBAGENT_STOP = "SubagentStop"
EVENT_STOP = "Stop"
EVENT_SESSION_END = "SessionEnd"
BEARER_TOKEN = "abc123def456"
REDACTED = "[REDACTADO]"
BOARD_COMMAND = (
    'python3 "/opt/harness/board/board.py" --root /work/app job-start --id {job_id} '
    '--title "Demo" --branch feature/{job_id} --path completo --stage "1|First|1"'
)
CORRUPT_DB_BYTES = b"this is not a sqlite database" * 50


@pytest.fixture(autouse=True)
def silent_stdout(capsys):
    """Fail any test during which the hook printed something."""
    yield
    assert capsys.readouterr().out == ""


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    (project / ".harness").mkdir(parents=True)
    return project


def fire(root, event, environ=None, **fields):
    """Run the hook with a payload for ``event`` and return its exit code."""
    payload = {"session_id": SESSION_ID, "cwd": str(root), "hook_event_name": event}
    payload.update(fields)
    env = {"CLAUDE_PROJECT_DIR": str(root)}
    env.update(environ or {})
    return capture_trace.main(json.dumps(payload), env)


def rows(root, sql, params=()):
    conn = sqlite3.connect(str(root / ".harness" / "traces.db"))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def tool_call(root, tool_use_id):
    found = rows(root, "SELECT * FROM tool_calls WHERE tool_use_id = ?", (tool_use_id,))
    assert len(found) == 1
    return found[0]


def agent(root, agent_id):
    found = rows(root, "SELECT * FROM agents WHERE agent_id = ?", (agent_id,))
    assert len(found) == 1
    return found[0]


def session(root):
    found = rows(root, "SELECT * FROM sessions WHERE session_id = ?", (SESSION_ID,))
    assert len(found) == 1
    return found[0]


def events(root, kind):
    return rows(root, "SELECT * FROM events WHERE kind = ? ORDER BY id", (kind,))


def usage(input_tokens=0, output_tokens=0, cache_read=0, cache_creation=0):
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_input_tokens": cache_read,
        "cache_creation_input_tokens": cache_creation,
    }


def assistant(message_id, token_usage, tool_use_ids=(), sidechain=False):
    blocks = [{"type": "tool_use", "id": item, "name": "Bash", "input": {}} for item in tool_use_ids]
    message = {"id": message_id, "model": "claude-opus-5-5", "content": blocks, "usage": token_usage}
    return {"type": "assistant", "isSidechain": sidechain, "message": message}


def append_transcript(path, entries):
    with open(path, "a", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")
    return str(path)


def test_pre_and_post_tool_use_leave_one_finished_call(root):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "echo hi"})
    fire(
        root, EVENT_POST, tool_name="Bash", tool_use_id="t1",
        tool_input={"command": "echo hi"}, tool_response={"stdout": "hi"},
    )

    call = tool_call(root, "t1")

    assert call["status"] == "ok"
    assert call["started_at"] is not None
    assert call["ended_at"] is not None
    assert call["tool_name"] == "Bash"
    assert "echo hi" in call["input_json"]
    assert "hi" in call["result_snippet"]


def test_tool_input_secrets_are_redacted_before_storing(root):
    command = "curl -H 'Authorization: Bearer " + BEARER_TOKEN + "' https://example.test"

    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": command})

    stored = tool_call(root, "t1")["input_json"]
    assert BEARER_TOKEN not in stored
    assert REDACTED in stored
    assert "https://example.test" in stored


def test_write_content_and_read_result_are_never_stored(root):
    fire(
        root, EVENT_PRE, tool_name="Write", tool_use_id="w1",
        tool_input={"file_path": "/work/a.py", "content": "FILE_BODY_MARKER" * 50},
    )
    fire(
        root, EVENT_POST, tool_name="Read", tool_use_id="r1",
        tool_input={"file_path": "/work/b.py"},
        tool_response={"file": {"content": "LINE_ONE\nLINE_TWO\n"}},
    )

    write_call = tool_call(root, "w1")
    read_call = tool_call(root, "r1")

    assert "FILE_BODY_MARKER" not in write_call["input_json"]
    assert "/work/a.py" in write_call["input_json"]
    assert read_call["result_snippet"] == "lines: 2"


def test_failure_closes_the_call_with_error_and_trimmed_text(root):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "false"})
    fire(
        root, EVENT_FAILURE, tool_name="Bash", tool_use_id="t1",
        tool_input={"command": "false"}, error="boom " * 1000,
    )

    call = tool_call(root, "t1")

    assert call["status"] == "error"
    assert call["result_snippet"].startswith("boom")
    assert "recortado" in call["result_snippet"]


def test_post_before_pre_keeps_the_closed_status_and_fills_the_start(root):
    fire(
        root, EVENT_POST, tool_name="Bash", tool_use_id="t1",
        tool_input={"command": "ls"}, tool_response={"stdout": "x"},
    )
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})

    call = tool_call(root, "t1")

    assert call["status"] == "ok"
    assert call["started_at"] is not None
    assert call["ended_at"] is not None


def test_tool_call_belongs_to_the_agent_in_the_payload_or_to_the_main_thread(root):
    fire(
        root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"},
        agent_id="agent-xyz", agent_type="implementer",
    )
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t2", tool_input={"command": "ls"})

    assert tool_call(root, "t1")["agent_id"] == "agent-xyz"
    assert tool_call(root, "t2")["agent_id"] == MAIN_AGENT


def test_a_tool_event_without_tool_use_id_stores_no_call_and_exits_zero(root):
    code = fire(root, EVENT_PRE, tool_name="Bash", tool_input={"command": "ls"})

    assert code == SUCCESS_EXIT_CODE
    assert rows(root, "SELECT * FROM tool_calls") == []


def test_first_event_creates_the_session_and_the_main_agent(root):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"},
         transcript_path="/tmp/main.jsonl")

    stored = session(root)
    main_agent = agent(root, MAIN_AGENT)

    assert stored["project_root"] == str(root)
    assert stored["transcript_path"] == "/tmp/main.jsonl"
    assert stored["started_at"] is not None
    assert main_agent["agent_type"] == "orchestrator"
    assert main_agent["session_id"] == SESSION_ID


def test_subagent_lifecycle_records_tokens_description_and_reassigns_tools(root, tmp_path):
    transcript = tmp_path / "agent-a1.jsonl"
    append_transcript(
        transcript,
        [
            assistant("m1", usage(1, 10, 100, 1000), ["t1", "t2"], sidechain=True),
            assistant("m2", usage(2, 20, 200, 2000), sidechain=True),
        ],
    )
    (tmp_path / "agent-a1.meta.json").write_text(
        json.dumps({"agentType": "implementer", "description": "Stage 5", "toolUseId": "toolu_parent"}),
        encoding="utf-8",
    )
    fire(root, EVENT_SUBAGENT_START, agent_id="a1", agent_type="implementer")
    for tool_use_id in ("t1", "t2", "t3"):
        fire(root, EVENT_PRE, tool_name="Bash", tool_use_id=tool_use_id, tool_input={"command": "ls"})

    fire(
        root, EVENT_SUBAGENT_STOP, agent_id="a1", agent_type="implementer",
        agent_transcript_path=str(transcript),
    )

    stored = agent(root, "a1")
    assert stored["agent_type"] == "implementer"
    assert stored["started_at"] is not None
    assert stored["ended_at"] is not None
    assert stored["input_tokens"] == 3
    assert stored["output_tokens"] == 30
    assert stored["cache_read_tokens"] == 300
    assert stored["cache_creation_tokens"] == 3000
    assert stored["context_tokens"] == 2222
    assert stored["tool_uses"] == 2
    assert stored["description"] == "Stage 5"
    assert stored["parent_tool_use_id"] == "toolu_parent"
    assert tool_call(root, "t1")["agent_id"] == "a1"
    assert tool_call(root, "t2")["agent_id"] == "a1"
    assert tool_call(root, "t3")["agent_id"] == MAIN_AGENT
    assert [event["agent_id"] for event in events(root, "subagent_start")] == ["a1"]
    assert [event["agent_id"] for event in events(root, "subagent_stop")] == ["a1"]


def test_subagent_stop_without_transcript_only_closes_the_agent(root):
    fire(root, EVENT_SUBAGENT_START, agent_id="a1", agent_type="reviewer")

    code = fire(root, EVENT_SUBAGENT_STOP, agent_id="a1", agent_type="reviewer")

    stored = agent(root, "a1")
    assert code == SUCCESS_EXIT_CODE
    assert stored["ended_at"] is not None
    assert stored["input_tokens"] is None


@pytest.mark.parametrize(
    "command, expected",
    [
        (BOARD_COMMAND.format(job_id="web-trazas"), "web-trazas"),
        ("python3 /x/board/board.py --root /r plan-path --branch feature/abc --date 20261203", "abc"),
        ("python3 /x/board/board.py --root /r plan-path --branch fix/bug-1 --date 20261203", "bug-1"),
        ("python3 /x/board.py stage-set --id=demo --stage 1 --status implementing", "demo"),
        ("cd /app && python3 /x/board.py verdict --id demo --stage 1; echo done", "demo"),
        ("python3 /x/board.py plan-path --branch main --date 20261203", None),
        ("python3 /x/board.py plan-path --branch", None),
        ("python3 /x/board.py job-start --id", None),
        ("echo --id demo", None),
        ("cat board/board.py", None),
        ("python3 /x/board.py job-start --id 'unterminated", None),
        ("", None),
    ],
)
def test_job_id_from_command_reads_the_board_invocation(command, expected):
    assert capture_trace.job_id_from_command(command) == expected


def test_board_command_sets_the_session_job_and_later_agents_inherit_it(root):
    fire(
        root, EVENT_PRE, tool_name="Bash", tool_use_id="t1",
        tool_input={"command": BOARD_COMMAND.format(job_id="web-trazas")},
    )
    fire(root, EVENT_SUBAGENT_START, agent_id="a1", agent_type="planner")
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t2", tool_input={"command": "ls"})

    assert session(root)["current_job_id"] == "web-trazas"
    assert tool_call(root, "t1")["job_id"] == "web-trazas"
    assert tool_call(root, "t2")["job_id"] == "web-trazas"
    assert agent(root, "a1")["job_id"] == "web-trazas"


def test_plan_path_command_derives_the_job_from_the_branch(root):
    command = "python3 /x/board/board.py --root /r plan-path --branch feature/abc --date 20261203"

    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": command})

    assert session(root)["current_job_id"] == "abc"


def test_a_non_bash_tool_never_changes_the_session_job(root):
    fire(
        root, EVENT_PRE, tool_name="Read", tool_use_id="t1",
        tool_input={"command": BOARD_COMMAND.format(job_id="other")},
    )

    assert session(root)["current_job_id"] is None


def write_head(root, text):
    (root / ".git").mkdir(exist_ok=True)
    (root / ".git" / "HEAD").write_text(text, encoding="utf-8")


def write_board(root, jobs):
    (root / ".harness" / "board.json").write_text(
        json.dumps({"schema_version": 1, "jobs": jobs}), encoding="utf-8"
    )


def test_session_start_takes_the_job_of_an_open_job_with_the_same_branch(root):
    write_head(root, "ref: refs/heads/feature/abc\n")
    write_board(
        root,
        [
            {"id": "old", "branch": "feature/abc", "result": "approved"},
            {"id": "abc", "branch": "feature/abc", "result": None},
            {"id": "zzz", "branch": "feature/zzz", "result": None},
        ],
    )

    fire(root, EVENT_SESSION_START, source="startup", model="claude-opus-5-5",
         transcript_path="/tmp/main.jsonl")

    stored = session(root)
    assert stored["current_job_id"] == "abc"
    assert stored["branch"] == "feature/abc"
    assert stored["source"] == "startup"
    assert stored["model"] == "claude-opus-5-5"
    assert [event["job_id"] for event in events(root, "session_start")] == ["abc"]


@pytest.mark.parametrize(
    "head_text, board_text",
    [
        ("0123456789abcdef0123456789abcdef01234567\n", None),
        ("ref: refs/heads/feature/abc\n", "{not json"),
        ("ref: refs/heads/feature/abc\n", json.dumps({"jobs": "nope"})),
        ("ref: refs/heads/feature/abc\n", json.dumps({"jobs": [3, {"id": "abc"}]})),
        (None, None),
    ],
)
def test_session_start_without_a_usable_branch_or_board_leaves_the_job_empty(root, head_text, board_text):
    if head_text is not None:
        write_head(root, head_text)
    if board_text is not None:
        (root / ".harness" / "board.json").write_text(board_text, encoding="utf-8")

    code = fire(root, EVENT_SESSION_START, source="startup")

    assert code == SUCCESS_EXIT_CODE
    assert session(root)["current_job_id"] is None


def test_session_start_creates_the_database_when_only_harness_exists(root):
    assert not (root / ".harness" / "traces.db").exists()

    fire(root, EVENT_SESSION_START, source="startup")

    assert (root / ".harness" / "traces.db").exists()
    assert len(events(root, "session_start")) == 1


def test_resuming_a_session_keeps_its_first_start_time(root):
    fire(root, EVENT_SESSION_START, source="startup")
    first = session(root)["started_at"]

    fire(root, EVENT_SESSION_START, source="resume")

    assert session(root)["started_at"] == first
    assert session(root)["source"] == "resume"


def test_stop_counts_only_new_main_transcript_tokens_each_time(root, tmp_path):
    transcript = tmp_path / "main.jsonl"
    append_transcript(transcript, [assistant("m1", usage(1, 10, 100, 1000), ["t1"])])
    fire(root, EVENT_STOP, transcript_path=str(transcript))
    after_first = agent(root, MAIN_AGENT)

    fire(root, EVENT_STOP, transcript_path=str(transcript))
    after_repeat = agent(root, MAIN_AGENT)
    append_transcript(transcript, [assistant("m2", usage(2, 20, 200, 2000), ["t2"])])
    fire(root, EVENT_STOP, transcript_path=str(transcript))
    after_new = agent(root, MAIN_AGENT)

    assert after_first["input_tokens"] == 1
    assert after_repeat["input_tokens"] == 1
    assert after_repeat["output_tokens"] == 10
    assert after_new["input_tokens"] == 3
    assert after_new["output_tokens"] == 30
    assert after_new["cache_read_tokens"] == 300
    assert after_new["cache_creation_tokens"] == 3000
    assert after_new["context_tokens"] == 2222
    assert after_new["tool_uses"] == 2
    assert session(root)["transcript_offset"] == transcript.stat().st_size
    assert len(events(root, "turn_end")) == 3


def test_stop_with_a_rotated_transcript_replaces_the_totals_instead_of_adding(root, tmp_path):
    transcript = tmp_path / "main.jsonl"
    append_transcript(
        transcript,
        [assistant("m1", usage(5, 50, 500, 5000)), assistant("m2", usage(5, 50, 500, 5000))],
    )
    fire(root, EVENT_STOP, transcript_path=str(transcript))
    transcript.write_text("", encoding="utf-8")
    append_transcript(transcript, [assistant("m9", usage(1, 1, 1, 1))])

    fire(root, EVENT_STOP, transcript_path=str(transcript))

    assert agent(root, MAIN_AGENT)["input_tokens"] == 1


def test_stop_without_a_transcript_only_records_the_turn_end(root):
    code = fire(root, EVENT_STOP)

    assert code == SUCCESS_EXIT_CODE
    assert len(events(root, "turn_end")) == 1
    assert agent(root, MAIN_AGENT)["input_tokens"] is None


def test_prompt_event_stores_the_text_trimmed_to_300_and_redacted(root):
    prompt = "password=hunter2 " + "a" * 500

    fire(root, EVENT_PROMPT, prompt=prompt)

    detail = json.loads(events(root, "prompt")[0]["detail_json"])
    assert "hunter2" not in detail["prompt"]
    assert REDACTED in detail["prompt"]
    assert "recortado" in detail["prompt"]
    assert len(detail["prompt"]) < 400
    assert events(root, "prompt")[0]["agent_id"] == MAIN_AGENT


def test_session_end_records_the_end_time_and_reason(root):
    fire(root, EVENT_SESSION_START, source="startup")

    fire(root, EVENT_SESSION_END, reason="logout")

    stored = session(root)
    assert stored["ended_at"] is not None
    assert stored["end_reason"] == "logout"
    assert len(events(root, "session_end")) == 1


def test_without_harness_nothing_is_created(tmp_path):
    project = tmp_path / "plain"
    project.mkdir()

    code = fire(project, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})

    assert code == SUCCESS_EXIT_CODE
    assert list(project.iterdir()) == []


def test_traces_off_writes_nothing(root):
    code = fire(
        root, EVENT_PRE, environ={"HARNESS_TRACES": "off"},
        tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"},
    )

    assert code == SUCCESS_EXIT_CODE
    assert not (root / ".harness" / "traces.db").exists()


def test_the_project_root_falls_back_to_the_payload_cwd(root):
    payload = {
        "session_id": SESSION_ID, "cwd": str(root), "hook_event_name": EVENT_PRE,
        "tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "ls"},
    }

    code = capture_trace.main(json.dumps(payload), {})

    assert code == SUCCESS_EXIT_CODE
    assert tool_call(root, "t1")["tool_name"] == "Bash"


@pytest.mark.parametrize(
    "stdin_text",
    [None, "", "   ", "not json", "[]", "3", json.dumps({"hook_event_name": "Mystery", "session_id": "s1"}),
     json.dumps({"session_id": "s1"}), json.dumps({"hook_event_name": EVENT_PRE})],
)
def test_bad_input_exits_zero_without_output(root, stdin_text, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin_text or ""))

    code = capture_trace.main(stdin_text, {"CLAUDE_PROJECT_DIR": str(root)})

    assert code == SUCCESS_EXIT_CODE


def test_a_corrupt_database_exits_zero_without_output(root):
    (root / ".harness" / "traces.db").write_bytes(CORRUPT_DB_BYTES)

    code = fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})

    assert code == SUCCESS_EXIT_CODE


def test_a_locked_database_exits_zero_and_writes_nothing(root):
    fire(root, EVENT_SESSION_START, source="startup")
    blocker = sqlite3.connect(str(root / ".harness" / "traces.db"), isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    try:
        code = fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()

    assert code == SUCCESS_EXIT_CODE
    assert rows(root, "SELECT * FROM tool_calls") == []


def test_a_failing_handler_is_swallowed(root, monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setitem(capture_trace.HANDLERS, EVENT_PRE, explode)

    code = fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})

    assert code == SUCCESS_EXIT_CODE
