"""End-to-end tests for the ``capture_trace`` hook script and its ``hooks.json`` registration.

The script runs in a subprocess exactly as Claude Code runs it (``python3 -I -S``) with the
payload on ``stdin``; the registration tests protect the security hooks from edits.
"""

import json
import os
import sqlite3
import subprocess
import sys

import pytest

REPOSITORY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(REPOSITORY_ROOT, "hooks", "scripts", "capture_trace.py")
HOOKS_JSON_PATH = os.path.join(REPOSITORY_ROOT, "hooks", "hooks.json")
SUCCESS_EXIT_CODE = 0
SCRIPT_NAME = "capture_trace.py"
HOOK_TIMEOUT_SECONDS = 5
ASYNC_EVENTS = ("PostToolUse", "PostToolUseFailure", "Stop", "SubagentStop", "SessionEnd")
SYNC_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "SubagentStart")
CAPTURED_EVENTS = ASYNC_EVENTS + SYNC_EVENTS
SECURITY_COMMAND_TEMPLATE = 'python3 "${{CLAUDE_PLUGIN_ROOT}}/hooks/scripts/{name}"'
ORIGINAL_GROUPS = {
    "SessionStart": {
        "matcher": "startup",
        "hooks": [
            {
                "type": "command",
                "command": SECURITY_COMMAND_TEMPLATE.format(name="check_plugin_update.py"),
                "timeout": 10,
            }
        ],
    },
    "PreToolUse": {
        "matcher": "*",
        "hooks": [
            {
                "type": "command",
                "command": SECURITY_COMMAND_TEMPLATE.format(name="protect_secrets.py"),
                "timeout": 10,
            },
            {
                "type": "command",
                "command": SECURITY_COMMAND_TEMPLATE.format(name="block_remote_databases.py"),
                "timeout": 10,
            },
        ],
    },
}


def run_hook(stdin_text, root, extra_env=None):
    env = {"PATH": os.environ.get("PATH", ""), "CLAUDE_PROJECT_DIR": str(root)}
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, "-I", "-S", SCRIPT_PATH],
        input=stdin_text, capture_output=True, text=True, env=env, timeout=30,
    )


def payload(event, **fields):
    body = {"session_id": "s1", "cwd": "/unused", "hook_event_name": event}
    body.update(fields)
    return json.dumps(body)


def load_hooks():
    with open(HOOKS_JSON_PATH, encoding="utf-8") as handle:
        return json.load(handle)["hooks"]


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    (project / ".harness").mkdir(parents=True)
    return project


def test_script_records_a_tool_call_end_to_end_with_no_output(root):
    pre = payload("PreToolUse", tool_name="Bash", tool_use_id="t1", tool_input={"command": "echo hi"})
    post = payload(
        "PostToolUse", tool_name="Bash", tool_use_id="t1",
        tool_input={"command": "echo hi"}, tool_response={"stdout": "hi"},
    )

    first = run_hook(pre, root)
    second = run_hook(post, root)

    assert (first.returncode, first.stdout, first.stderr) == (SUCCESS_EXIT_CODE, "", "")
    assert (second.returncode, second.stdout, second.stderr) == (SUCCESS_EXIT_CODE, "", "")
    conn = sqlite3.connect(str(root / ".harness" / "traces.db"))
    stored = conn.execute("SELECT status, tool_name, agent_id FROM tool_calls").fetchall()
    conn.close()
    assert stored == [("ok", "Bash", "main:s1")]


@pytest.mark.parametrize(
    "stdin_text",
    ["", "not json", "[]", payload("Mystery"), payload("SessionStart", source="startup")],
)
def test_script_stays_silent_and_exits_zero_for_any_input(root, stdin_text):
    result = run_hook(stdin_text, root)

    assert result.returncode == SUCCESS_EXIT_CODE
    assert result.stdout == ""


def test_script_without_harness_folder_creates_nothing(tmp_path):
    project = tmp_path / "plain"
    project.mkdir()

    result = run_hook(payload("SessionStart", source="startup"), project)

    assert result.returncode == SUCCESS_EXIT_CODE
    assert result.stdout == ""
    assert list(project.iterdir()) == []


def test_script_with_traces_off_writes_nothing(root):
    result = run_hook(payload("SessionStart", source="startup"), root, {"HARNESS_TRACES": "off"})

    assert result.returncode == SUCCESS_EXIT_CODE
    assert not (root / ".harness" / "traces.db").exists()


def test_existing_hook_entries_are_unchanged_and_still_first():
    hooks = load_hooks()

    assert hooks["SessionStart"][0] == ORIGINAL_GROUPS["SessionStart"]
    assert hooks["PreToolUse"][0] == ORIGINAL_GROUPS["PreToolUse"]


def trace_hooks(event):
    return [h for g in load_hooks().get(event, []) for h in g["hooks"] if SCRIPT_NAME in h["command"]]


@pytest.mark.parametrize("event", CAPTURED_EVENTS)
def test_every_captured_event_registers_the_trace_hook_once(event):
    found = trace_hooks(event)

    assert len(found) == 1
    assert "python3 -I -S" in found[0]["command"]
    assert "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/capture_trace.py" in found[0]["command"]


@pytest.mark.parametrize("event", ASYNC_EVENTS)
def test_events_that_do_not_need_to_block_run_async(event):
    assert [hook.get("async") for hook in trace_hooks(event)] == [True]


@pytest.mark.parametrize("event", SYNC_EVENTS)
def test_the_other_events_run_sync_with_a_five_second_timeout(event):
    found = trace_hooks(event)

    assert [hook.get("async") for hook in found] == [None]
    assert [hook.get("timeout") for hook in found] == [HOOK_TIMEOUT_SECONDS]


HEAVY_MODULES = ("sqlite3", "traces_store", "traces_redact")
IMPORT_PROBE = (
    "import sys, json; sys.path.insert(0, {script_dir!r}); import capture_trace; "
    "code = capture_trace.main({payload!r}, {environ!r}); "
    "print(json.dumps([code, [name for name in {heavy!r} if name in sys.modules]]))"
)


def loaded_heavy_modules(root, environ):
    """Run the hook in a fresh interpreter and return the heavy modules it ended up importing."""
    payload = json.dumps(
        {"session_id": "s1", "cwd": str(root), "hook_event_name": "SessionStart"}
    )
    probe = IMPORT_PROBE.format(
        script_dir=os.path.dirname(SCRIPT_PATH), payload=payload, environ=environ,
        heavy=HEAVY_MODULES,
    )
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", probe], capture_output=True, text=True, timeout=30,
    )
    code, loaded = json.loads(result.stdout)
    assert code == SUCCESS_EXIT_CODE
    return loaded


def test_hook_imports_no_storage_modules_in_a_project_without_harness_dir(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()

    loaded = loaded_heavy_modules(root, {"CLAUDE_PROJECT_DIR": str(root)})

    assert loaded == []


def test_hook_imports_no_storage_modules_when_traces_are_off(tmp_path):
    root = tmp_path / "off"
    (root / ".harness").mkdir(parents=True)

    loaded = loaded_heavy_modules(
        root, {"CLAUDE_PROJECT_DIR": str(root), "HARNESS_TRACES": "off"}
    )

    assert loaded == []


def test_hook_still_loads_storage_modules_when_harness_dir_exists(tmp_path):
    root = tmp_path / "used"
    (root / ".harness").mkdir(parents=True)

    loaded = loaded_heavy_modules(root, {"CLAUDE_PROJECT_DIR": str(root)})

    assert set(loaded) == set(HEAVY_MODULES)


def test_script_closes_a_blocked_call_from_the_transcript_with_no_output(root, tmp_path):
    block = {
        "type": "tool_result", "tool_use_id": "t1", "is_error": True,
        "content": "Bloqueado por el harness: password=abc123",
    }
    transcript = tmp_path / "main.jsonl"
    transcript.write_text(
        json.dumps({"type": "user", "message": {"role": "user", "content": [block]}}) + "\n", encoding="utf-8"
    )
    pre = payload("PreToolUse", tool_name="Read", tool_use_id="t1", tool_input={"file_path": "/work/.env"})
    stop = payload("Stop", transcript_path=str(transcript))

    first = run_hook(pre, root)
    second = run_hook(stop, root)

    assert (first.returncode, first.stdout, first.stderr) == (SUCCESS_EXIT_CODE, "", "")
    assert (second.returncode, second.stdout, second.stderr) == (SUCCESS_EXIT_CODE, "", "")
    conn = sqlite3.connect(str(root / ".harness" / "traces.db"))
    stored = conn.execute("SELECT status, result_snippet FROM tool_calls").fetchall()
    kinds = [row[0] for row in conn.execute("SELECT kind FROM events ORDER BY id")]
    conn.close()
    assert stored[0][0] == "error"
    assert "Bloqueado por el harness" in stored[0][1]
    assert "abc123" not in stored[0][1]
    assert "tool_denied" in kinds


def test_script_session_end_closes_a_blocked_call_with_no_output(root, tmp_path):
    block = {
        "type": "tool_result", "tool_use_id": "t1", "is_error": True,
        "content": "Bloqueado por el harness: password=abc123",
    }
    transcript = tmp_path / "main.jsonl"
    transcript.write_text(
        json.dumps({"type": "user", "message": {"role": "user", "content": [block]}}) + "\n", encoding="utf-8"
    )
    pre = payload("PreToolUse", tool_name="Read", tool_use_id="t1", tool_input={"file_path": "/work/notes.txt"})
    end = payload("SessionEnd", reason="other", transcript_path=str(transcript))

    first = run_hook(pre, root)
    second = run_hook(end, root)

    assert (first.returncode, first.stdout, first.stderr) == (SUCCESS_EXIT_CODE, "", "")
    assert (second.returncode, second.stdout, second.stderr) == (SUCCESS_EXIT_CODE, "", "")
    conn = sqlite3.connect(str(root / ".harness" / "traces.db"))
    stored = conn.execute("SELECT status, result_snippet FROM tool_calls").fetchall()
    kinds = [row[0] for row in conn.execute("SELECT kind FROM events ORDER BY id")]
    conn.close()
    assert stored[0][0] == "error"
    assert "abc123" not in stored[0][1]
    assert kinds.count("tool_denied") == 1
    assert "session_end" in kinds


def test_post_tool_use_with_a_transcript_runs_as_a_process_exits_zero_and_prints_nothing(root, tmp_path):
    transcript = tmp_path / "main.jsonl"
    usage = {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 4}
    line = {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "content": [], "usage": usage}}
    transcript.write_text(json.dumps(line) + "\n", encoding="utf-8")
    pre = payload("PreToolUse", tool_name="Bash", tool_use_id="t1", tool_input={"command": "ls"})
    post = payload("PostToolUse", tool_name="Bash", tool_use_id="t1", tool_response={"stdout": "x"}, transcript_path=str(transcript))

    run_hook(pre, root)
    result = run_hook(post, root)

    assert (result.returncode, result.stdout, result.stderr) == (SUCCESS_EXIT_CODE, "", "")
    conn = sqlite3.connect(str(root / ".harness" / "traces.db"))
    stored = conn.execute("SELECT context_tokens FROM agents WHERE agent_id = ?", ("main:s1",)).fetchall()
    conn.close()
    assert stored == [(8,)]
