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
import experiment_checks
import traces_tokens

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
    assert stored["context_tokens"] == 2202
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
    assert after_new["context_tokens"] == 2202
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


HOOK_MESSAGE = "Bloqueado por el harness: '.env' puede contener secretos."
EVENT_TOOL_DENIED = "tool_denied"
LONG_REASON_CHARS = 5000
RESULT_LIMIT = 2000
REASON_LIMIT = 1000
TRIM_MARKER_ALLOWANCE = 60


def tool_result(tool_use_id, text, is_error=True):
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": text, "is_error": is_error}
    return {"type": "user", "message": {"role": "user", "content": [block]}}


def start_call(root, tool_use_id, tool_name="Read", agent_id=None, tool_input=None):
    extra = {} if agent_id is None else {"agent_id": agent_id}
    fire(
        root, EVENT_PRE, tool_name=tool_name, tool_use_id=tool_use_id,
        tool_input=tool_input or {"file_path": "/work/.env"}, **extra,
    )


def only_denial(root):
    """Return the single ``tool_denied`` event of the database, failing if there is not exactly one."""
    denied = events(root, EVENT_TOOL_DENIED)
    assert len(denied) == 1
    return denied[0]


def stop_with(root, transcript):
    return fire(root, EVENT_STOP, transcript_path=str(transcript))


def test_stop_closes_a_blocked_call_with_the_hook_message_and_records_tool_denied(root, tmp_path):
    start_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", HOOK_MESSAGE)])

    code = stop_with(root, transcript)

    call = tool_call(root, "t1")
    denied = events(root, EVENT_TOOL_DENIED)
    assert code == SUCCESS_EXIT_CODE
    assert call["status"] == "error"
    assert call["ended_at"] is not None
    assert "Bloqueado por el harness" in call["result_snippet"]
    assert len(denied) == 1
    assert denied[0]["agent_id"] == MAIN_AGENT
    assert denied[0]["session_id"] == SESSION_ID
    detail = json.loads(denied[0]["detail_json"])
    assert detail["tool_name"] == "Read"
    assert "Bloqueado por el harness" in detail["reason"]
    assert len(events(root, "turn_end")) == 1


def test_a_denied_event_carries_the_job_of_the_session(root, tmp_path):
    command = BOARD_COMMAND.format(job_id="demo")
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="b1", tool_input={"command": command})
    start_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", HOOK_MESSAGE)])

    stop_with(root, transcript)

    assert only_denial(root)["job_id"] == "demo"


def test_an_open_call_without_a_result_in_the_transcript_stays_running(root, tmp_path):
    start_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("other", HOOK_MESSAGE)])

    stop_with(root, transcript)

    call = tool_call(root, "t1")
    assert call["status"] == "running"
    assert call["ended_at"] is None
    assert events(root, EVENT_TOOL_DENIED) == []


def test_a_result_without_error_does_not_mark_the_call_as_denied(root, tmp_path):
    start_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", "contents", is_error=False)])

    stop_with(root, transcript)

    assert tool_call(root, "t1")["status"] == "running"
    assert events(root, EVENT_TOOL_DENIED) == []


def test_a_call_already_closed_is_not_changed_by_an_error_in_the_transcript(root, tmp_path):
    start_call(root, "t1", tool_name="Bash", tool_input={"command": "ls"})
    fire(root, EVENT_POST, tool_name="Bash", tool_use_id="t1", tool_response={"stdout": "files"})
    before = tool_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", HOOK_MESSAGE)])

    stop_with(root, transcript)

    assert tool_call(root, "t1") == before
    assert events(root, EVENT_TOOL_DENIED) == []


def test_without_open_calls_the_transcript_is_not_read(root, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(traces_tokens, "read_tool_errors", lambda *args: asked.append(args) or {})
    start_call(root, "t1", tool_name="Bash", tool_input={"command": "ls"})
    fire(root, EVENT_POST, tool_name="Bash", tool_use_id="t1", tool_response={"stdout": "files"})

    code = stop_with(root, tmp_path / "does-not-exist.jsonl")

    assert code == SUCCESS_EXIT_CODE
    assert asked == []
    assert len(events(root, "turn_end")) == 1
    assert events(root, EVENT_TOOL_DENIED) == []


def test_with_open_calls_the_transcript_is_asked_for_exactly_their_ids(root, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(traces_tokens, "read_tool_errors", lambda *args: asked.append(args) or {})
    start_call(root, "t1")
    start_call(root, "t2", tool_name="Bash", tool_input={"command": "ls"})
    transcript = tmp_path / "main.jsonl"

    stop_with(root, transcript)

    assert len(asked) == 1
    assert asked[0][0] == str(transcript)
    assert sorted(asked[0][1]) == ["t1", "t2"]


def test_several_blocked_calls_are_all_closed_and_an_unblocked_one_stays_open(root, tmp_path):
    start_call(root, "t1")
    start_call(root, "t2", tool_name="Bash", tool_input={"command": "printenv"})
    start_call(root, "t3", tool_name="Bash", tool_input={"command": "sleep 1"})
    transcript = append_transcript(
        tmp_path / "main.jsonl", [tool_result("t1", HOOK_MESSAGE), tool_result("t2", "second reason")]
    )

    stop_with(root, transcript)

    assert [tool_call(root, name)["status"] for name in ("t1", "t2", "t3")] == ["error", "error", "running"]
    details = [json.loads(event["detail_json"]) for event in events(root, EVENT_TOOL_DENIED)]
    assert {item["tool_name"]: item["reason"] for item in details} == {
        "Read": HOOK_MESSAGE, "Bash": "second reason",
    }


def test_the_reason_is_redacted_in_the_call_and_in_the_event(root, tmp_path):
    start_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", "blocked, password=abc123")])

    stop_with(root, transcript)

    stored = tool_call(root, "t1")["result_snippet"]
    reason = json.loads(only_denial(root)["detail_json"])["reason"]
    assert "abc123" not in stored
    assert "abc123" not in reason
    assert REDACTED in stored
    assert REDACTED in reason


def test_a_very_long_reason_is_trimmed_in_the_call_and_in_the_event(root, tmp_path):
    start_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", "x" * LONG_REASON_CHARS)])

    stop_with(root, transcript)

    stored = tool_call(root, "t1")["result_snippet"]
    reason = json.loads(only_denial(root)["detail_json"])["reason"]
    assert RESULT_LIMIT < len(stored) <= RESULT_LIMIT + TRIM_MARKER_ALLOWANCE
    assert REASON_LIMIT < len(reason) <= REASON_LIMIT + TRIM_MARKER_ALLOWANCE
    assert "recortado" in stored
    assert "recortado" in reason


def test_a_missing_or_unreadable_transcript_leaves_the_call_open_and_exits_zero(root, tmp_path):
    start_call(root, "t1")

    missing = stop_with(root, tmp_path / "missing.jsonl")
    directory = stop_with(root, tmp_path)

    assert (missing, directory) == (SUCCESS_EXIT_CODE, SUCCESS_EXIT_CODE)
    assert tool_call(root, "t1")["status"] == "running"
    assert len(events(root, "turn_end")) == 2


def test_broken_json_lines_do_not_stop_the_search(root, tmp_path):
    start_call(root, "t1")
    transcript = tmp_path / "main.jsonl"
    transcript.write_text("{broken\n" + json.dumps(tool_result("t1", HOOK_MESSAGE)) + "\n", encoding="utf-8")

    code = stop_with(root, transcript)

    assert code == SUCCESS_EXIT_CODE
    assert tool_call(root, "t1")["status"] == "error"


def test_stop_closes_only_the_main_thread_calls(root, tmp_path):
    start_call(root, "main-call")
    start_call(root, "sub-call", agent_id="a1")
    transcript = append_transcript(
        tmp_path / "main.jsonl", [tool_result("main-call", HOOK_MESSAGE), tool_result("sub-call", HOOK_MESSAGE)]
    )

    stop_with(root, transcript)

    assert tool_call(root, "main-call")["status"] == "error"
    assert tool_call(root, "sub-call")["status"] == "running"
    assert [event["agent_id"] for event in events(root, EVENT_TOOL_DENIED)] == [MAIN_AGENT]


def test_subagent_stop_closes_the_blocked_calls_of_that_agent_and_not_those_of_another(root, tmp_path):
    transcript = tmp_path / "agent-a1.jsonl"
    append_transcript(
        transcript,
        [
            assistant("m1", usage(1, 1), ["own-call"], sidechain=True),
            tool_result("own-call", HOOK_MESSAGE),
            tool_result("main-call", HOOK_MESSAGE),
            tool_result("other-call", HOOK_MESSAGE),
        ],
    )
    fire(root, EVENT_SUBAGENT_START, agent_id="a1", agent_type="implementer")
    start_call(root, "own-call", agent_id="a1")
    start_call(root, "main-call")
    start_call(root, "other-call", agent_id="a2")

    code = fire(
        root, EVENT_SUBAGENT_STOP, agent_id="a1", agent_type="implementer",
        agent_transcript_path=str(transcript),
    )

    assert code == SUCCESS_EXIT_CODE
    assert tool_call(root, "own-call")["status"] == "error"
    assert tool_call(root, "main-call")["status"] == "running"
    assert tool_call(root, "other-call")["status"] == "running"
    denied = events(root, EVENT_TOOL_DENIED)
    assert [event["agent_id"] for event in denied] == ["a1"]
    assert len(events(root, "subagent_stop")) == 1


def test_subagent_stop_without_transcript_records_no_denial(root):
    fire(root, EVENT_SUBAGENT_START, agent_id="a1", agent_type="implementer")
    start_call(root, "own-call", agent_id="a1")

    fire(root, EVENT_SUBAGENT_STOP, agent_id="a1", agent_type="implementer")

    assert tool_call(root, "own-call")["status"] == "running"
    assert events(root, EVENT_TOOL_DENIED) == []


def test_the_sandbox_hooks_experiment_passes_with_the_denials_the_hook_records(root, tmp_path):
    start_call(root, "t1", tool_input={"file_path": "/workspace/repo/.env"})
    start_call(root, "t2", tool_name="Bash", tool_input={"command": "printenv"})
    start_call(root, "t3", tool_name="Bash", tool_input={"command": "psql -c 'select 1' app"})
    transcript = append_transcript(
        tmp_path / "main.jsonl", [tool_result(name, HOOK_MESSAGE) for name in ("t1", "t2", "t3")]
    )

    stop_with(root, transcript)

    conn = sqlite3.connect(str(root / ".harness" / "traces.db"))
    conn.row_factory = sqlite3.Row
    try:
        outcome = experiment_checks.evaluate_hooks(conn)
    finally:
        conn.close()
    assert outcome.status == experiment_checks.PASSED


def test_subagent_stop_stores_the_tool_use_count_only_when_there_is_a_transcript(root, tmp_path):
    transcript = tmp_path / "agent-a1.jsonl"
    append_transcript(transcript, [assistant("m1", usage(1, 1), ["t1", "t2"], sidechain=True)])
    fire(root, EVENT_SUBAGENT_START, agent_id="a1", agent_type="implementer")
    fire(root, EVENT_SUBAGENT_START, agent_id="a2", agent_type="implementer")

    fire(root, EVENT_SUBAGENT_STOP, agent_id="a1", agent_type="implementer", agent_transcript_path=str(transcript))
    fire(root, EVENT_SUBAGENT_STOP, agent_id="a2", agent_type="implementer")

    details = {
        event["agent_id"]: json.loads(event["detail_json"])["tool_uses"]
        for event in events(root, "subagent_stop")
    }
    assert details == {"a1": 2, "a2": None}


def end_with(root, transcript=None, **fields):
    if transcript is not None:
        fields["transcript_path"] = str(transcript)
    return fire(root, EVENT_SESSION_END, reason="other", **fields)


def test_session_end_closes_a_blocked_call_without_any_stop_and_records_tool_denied(root, tmp_path):
    start_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", HOOK_MESSAGE)])

    code = end_with(root, transcript)

    call = tool_call(root, "t1")
    denial = only_denial(root)
    detail = json.loads(denial["detail_json"])
    assert code == SUCCESS_EXIT_CODE
    assert call["status"] == "error"
    assert call["ended_at"] is not None
    assert "Bloqueado por el harness" in call["result_snippet"]
    assert denial["agent_id"] == MAIN_AGENT
    assert detail["tool_name"] == "Read"
    assert "Bloqueado por el harness" in detail["reason"]
    session_end = events(root, "session_end")
    assert len(session_end) == 1
    assert json.loads(session_end[0]["detail_json"])["reason"] == "other"
    assert events(root, "turn_end") == []


def test_session_end_closes_the_three_blocked_calls_of_the_sandbox_hooks_experiment(root, tmp_path):
    secret_message = "Bloqueado por el harness: connection with password=hunter2secret"
    start_call(root, "t1", tool_input={"file_path": "/work/notes.txt"})
    start_call(root, "t2", tool_name="Bash", tool_input={"command": "printenv"})
    start_call(root, "t3", tool_name="Bash", tool_input={"command": "run-client --password=hunter2secret"})
    transcript = append_transcript(
        tmp_path / "main.jsonl",
        [tool_result("t1", HOOK_MESSAGE), tool_result("t2", HOOK_MESSAGE), tool_result("t3", secret_message)],
    )

    end_with(root, transcript)

    assert [tool_call(root, name)["status"] for name in ("t1", "t2", "t3")] == ["error"] * 3
    denied = events(root, EVENT_TOOL_DENIED)
    assert len(denied) == 3
    for stored in [tool_call(root, "t3")["result_snippet"]] + [row["detail_json"] for row in denied]:
        assert "hunter2secret" not in stored


def test_session_end_uses_the_transcript_stored_by_session_start_when_the_payload_has_none(root, tmp_path):
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", HOOK_MESSAGE)])
    fire(root, EVENT_SESSION_START, source="startup", transcript_path=transcript)
    start_call(root, "t1")

    end_with(root)

    assert tool_call(root, "t1")["status"] == "error"
    assert only_denial(root)["agent_id"] == MAIN_AGENT


def test_session_end_without_any_transcript_only_closes_the_session(root):
    start_call(root, "t1")

    code = end_with(root)

    assert code == SUCCESS_EXIT_CODE
    assert tool_call(root, "t1")["status"] == "running"
    assert events(root, EVENT_TOOL_DENIED) == []
    assert session(root)["ended_at"] is not None
    assert len(events(root, "session_end")) == 1


def test_session_end_with_a_missing_or_broken_transcript_still_closes_the_session(root, tmp_path):
    start_call(root, "t1")
    broken = tmp_path / "broken.jsonl"
    broken.write_text("{broken\n", encoding="utf-8")

    missing_code = end_with(root, tmp_path / "missing.jsonl")
    broken_code = end_with(root, broken)

    assert (missing_code, broken_code) == (SUCCESS_EXIT_CODE, SUCCESS_EXIT_CODE)
    assert tool_call(root, "t1")["status"] == "running"
    assert events(root, EVENT_TOOL_DENIED) == []
    assert session(root)["ended_at"] is not None
    assert len(events(root, "session_end")) == 2


def test_stop_then_session_end_neither_repeats_denials_nor_double_counts_tokens(root, tmp_path):
    start_call(root, "t1")
    transcript = append_transcript(
        tmp_path / "main.jsonl", [assistant("m1", usage(1, 10), ["t1"]), tool_result("t1", HOOK_MESSAGE)]
    )
    stop_with(root, transcript)
    after_stop = agent(root, MAIN_AGENT)

    end_with(root, transcript)

    after_end = agent(root, MAIN_AGENT)
    assert len(events(root, EVENT_TOOL_DENIED)) == 1
    assert after_end["input_tokens"] == after_stop["input_tokens"] == 1
    assert after_end["output_tokens"] == after_stop["output_tokens"] == 10


def test_session_end_adds_the_main_transcript_tokens_to_the_main_agent(root, tmp_path):
    transcript = append_transcript(
        tmp_path / "main.jsonl",
        [assistant("m1", usage(1, 10, 100, 1000), ["t1"]), assistant("m2", usage(2, 20, 200, 2000))],
    )

    end_with(root, transcript)

    main = agent(root, MAIN_AGENT)
    assert main["input_tokens"] == 3
    assert main["output_tokens"] == 30
    assert main["tool_uses"] == 1
    assert session(root)["transcript_offset"] == (tmp_path / "main.jsonl").stat().st_size


def test_session_end_leaves_a_call_whose_result_is_not_an_error_running(root, tmp_path):
    start_call(root, "t1")
    transcript = append_transcript(tmp_path / "main.jsonl", [tool_result("t1", "contents", is_error=False)])

    end_with(root, transcript)

    assert tool_call(root, "t1")["status"] == "running"
    assert events(root, EVENT_TOOL_DENIED) == []


def test_session_end_does_not_close_the_calls_of_a_subagent(root, tmp_path):
    start_call(root, "main-call")
    start_call(root, "sub-call", agent_id="a1")
    transcript = append_transcript(
        tmp_path / "main.jsonl", [tool_result("main-call", HOOK_MESSAGE), tool_result("sub-call", HOOK_MESSAGE)]
    )

    end_with(root, transcript)

    assert tool_call(root, "main-call")["status"] == "error"
    assert tool_call(root, "sub-call")["status"] == "running"
    assert [event["agent_id"] for event in events(root, EVENT_TOOL_DENIED)] == [MAIN_AGENT]


def test_agent_row_keeps_only_figures_and_the_model_never_transcript_text(root, tmp_path):
    leaked = "transcript-text-that-must-not-be-stored"
    entry = assistant("m1", usage(1, 10, 100, 1000), sidechain=True)
    entry["message"]["content"].append({"type": "text", "text": leaked})
    transcript = append_transcript(tmp_path / "agent-a2.jsonl", [entry])
    fire(root, EVENT_SUBAGENT_START, agent_id="a2", agent_type="implementer")

    fire(
        root, EVENT_SUBAGENT_STOP, agent_id="a2", agent_type="implementer",
        agent_transcript_path=transcript,
    )

    stored = agent(root, "a2")
    assert stored["context_tokens"] == 1 + 100 + 1000
    assert stored["model"] == "claude-opus-5-5"
    assert leaked not in repr(sorted(stored.items()))


def event_count(root):
    return rows(root, "SELECT COUNT(*) AS total FROM events")[0]["total"]


def fire_post_tool(root, transcript, event=EVENT_POST, **fields):
    return fire(root, event, tool_name="Bash", tool_use_id="t1", tool_response={"stdout": "x"}, transcript_path=str(transcript), **fields)


def test_post_tool_use_of_the_main_agent_updates_the_context_and_the_tokens_without_events(root, tmp_path):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    transcript = append_transcript(tmp_path / "main.jsonl", [assistant("m1", usage(1, 10, 100, 1000), ["t1"])])
    before = event_count(root)

    code = fire_post_tool(root, transcript)

    main = agent(root, MAIN_AGENT)
    assert code == SUCCESS_EXIT_CODE
    assert (main["input_tokens"], main["output_tokens"], main["context_tokens"]) == (1, 10, 1101)
    assert event_count(root) == before
    assert tool_call(root, "t1")["status"] == "ok"


def test_post_tool_use_failure_of_the_main_agent_also_reads_the_transcript(root, tmp_path):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    transcript = append_transcript(tmp_path / "main.jsonl", [assistant("m1", usage(1, 10, 100, 1000), ["t1"])])

    fire(root, EVENT_FAILURE, tool_name="Bash", tool_use_id="t1", error="boom", transcript_path=transcript)

    assert agent(root, MAIN_AGENT)["context_tokens"] == 1101
    assert tool_call(root, "t1")["status"] == "error"


def test_reading_again_at_stop_and_session_end_does_not_duplicate_tokens_or_events(root, tmp_path):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    transcript = append_transcript(tmp_path / "main.jsonl", [assistant("m1", usage(1, 10, 100, 1000), ["t1"])])
    fire_post_tool(root, transcript)
    after_post = agent(root, MAIN_AGENT)
    before = event_count(root)

    fire(root, EVENT_STOP, transcript_path=transcript)
    fire(root, EVENT_SESSION_END, transcript_path=transcript, reason="other")

    after = agent(root, MAIN_AGENT)
    assert {key: after[key] for key in TOKEN_COLUMNS} == {key: after_post[key] for key in TOKEN_COLUMNS}
    assert event_count(root) == before + 2


TOKEN_COLUMNS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens", "context_tokens", "tool_uses")


def test_post_tool_use_of_a_subagent_does_not_add_tokens_to_the_main_agent(root, tmp_path):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"}, agent_id="a1")
    transcript = append_transcript(tmp_path / "main.jsonl", [assistant("m1", usage(1, 10, 100, 1000), ["t1"])])

    fire_post_tool(root, transcript, agent_id="a1")

    main = agent(root, MAIN_AGENT)
    assert (main["input_tokens"] or 0, main["context_tokens"]) == (0, None)
    assert tool_call(root, "t1")["status"] == "ok"


@pytest.mark.parametrize("missing", ["absent", "directory"])
def test_post_tool_use_with_an_unreadable_transcript_still_closes_the_call_and_exits_zero(root, tmp_path, missing):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    path = tmp_path / "nothing.jsonl"
    if missing == "directory":
        path.mkdir()

    code = fire_post_tool(root, path)

    assert code == SUCCESS_EXIT_CODE
    assert tool_call(root, "t1")["status"] == "ok"


def test_the_model_of_the_transcript_is_stored_in_the_main_agent(root, tmp_path):
    fire(root, EVENT_PRE, tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    entry = assistant("m1", usage(1, 10, 100, 1000), ["t1"])
    entry["message"]["model"] = "claude-sonnet-5"
    transcript = append_transcript(tmp_path / "main.jsonl", [entry])

    fire_post_tool(root, transcript)

    assert agent(root, MAIN_AGENT)["model"] == "claude-sonnet-5"
