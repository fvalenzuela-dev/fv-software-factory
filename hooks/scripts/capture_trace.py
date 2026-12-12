#!/usr/bin/env python3
"""Capture hook that records sessions, agents and tool calls in ``.harness/traces.db``.

One script serves every captured event (``SessionStart``, ``UserPromptSubmit``,
``PreToolUse``, ``PostToolUse``, ``PostToolUseFailure``, ``SubagentStart``,
``SubagentStop``, ``Stop`` and ``SessionEnd``) and dispatches on ``hook_event_name``.
It only writes when the project already has a ``.harness/`` folder, redacts and trims
everything through ``traces_redact`` and stores it through ``traces_store``.

The hook is informative and never blocks: it prints nothing (in ``SessionStart`` and
``UserPromptSubmit`` the ``stdout`` would be injected as context), always exits with
code 0 and swallows every error. ``HARNESS_TRACES=off`` turns it off. It runs with
``python3 -I -S`` and must stay compatible with Python 3.9.
"""

import json
import os
import sys
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, Optional, Sequence

BOARD_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "board"
)
if BOARD_DIR not in sys.path:
    sys.path.insert(0, BOARD_DIR)

traces_redact: Any = None
traces_store: Any = None

SUCCESS_EXIT_CODE = 0
TRACES_SWITCH_VARIABLE = "HARNESS_TRACES"
TRACES_OFF_VALUE = "off"
PROJECT_DIR_VARIABLE = "CLAUDE_PROJECT_DIR"

EVENT_SESSION_START = "SessionStart"
EVENT_PROMPT = "UserPromptSubmit"
EVENT_PRE_TOOL = "PreToolUse"
EVENT_POST_TOOL = "PostToolUse"
EVENT_TOOL_FAILURE = "PostToolUseFailure"
EVENT_SUBAGENT_START = "SubagentStart"
EVENT_SUBAGENT_STOP = "SubagentStop"
EVENT_STOP = "Stop"
EVENT_SESSION_END = "SessionEnd"

KIND_SESSION_START = "session_start"
KIND_SUBAGENT_START = "subagent_start"
KIND_SUBAGENT_STOP = "subagent_stop"
KIND_SESSION_END = "session_end"

BASH_TOOL = "Bash"
BOARD_SCRIPT = "board.py"
JOB_ID_OPTION = "--id"
BRANCH_OPTION = "--branch"
PLAN_PATH_COMMAND = "plan-path"
OPTION_PREFIX = "-"
OPTION_ASSIGN = "="
SEGMENT_PUNCTUATION = frozenset("();<>|&")

GIT_DIR_NAME = ".git"
GIT_HEAD_NAME = "HEAD"
HEAD_REF_PREFIX = "ref: refs/heads/"
HARNESS_DIR_NAME = ".harness"
BOARD_FILE_NAME = "board.json"
UTF8 = "utf-8"
EMPTY_TOTALS = (0, 0, 0, 0, None, 0)
CONTEXT_INDEX = 4

Payload = Dict[str, Any]
Handler = Callable[[Any, Payload, str], None]


def load_storage() -> None:
    """Import the redaction and storage modules (and with them ``sqlite3``) on first use.

    They are loaded only once the project is known to use the harness, so a project
    without ``.harness/`` does not pay for these imports on every hook call.
    """
    global traces_redact, traces_store
    import traces_redact as redact_module
    import traces_store as store_module

    traces_redact = redact_module
    traces_store = store_module


def text_field(payload: Payload, key: str) -> Optional[str]:
    """Return ``payload[key]`` when it is a non-empty string, else ``None``."""
    value = payload.get(key)
    return value if isinstance(value, str) and value else None


@contextmanager
def transaction(conn: Any) -> Iterator[None]:
    """Run the block as one write transaction (``BEGIN IMMEDIATE`` ... ``COMMIT``).

    ``traces_store`` works in autocommit, so the hook opens the transaction itself to
    leave one transaction per hook call. Any error rolls back and propagates.

    Args:
        conn: Open store connection.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def option_value(tokens: Sequence[str], option: str) -> Optional[str]:
    """Return the value of ``option`` in ``tokens`` (``--id x`` or ``--id=x``), if any."""
    for index, token in enumerate(tokens):
        if token == option:
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            if following is not None and not following.startswith(OPTION_PREFIX):
                return following
        elif token.startswith(option + OPTION_ASSIGN):
            return token[len(option) + len(OPTION_ASSIGN):]
    return None


def board_arguments(command: str) -> Optional[Sequence[str]]:
    """Return the arguments that follow ``board.py`` in a shell command, or ``None``.

    Only the command segment that holds ``board.py`` is kept (it ends at ``;``, ``&&``,
    ``||`` or a pipe).
    """
    import shlex

    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    for index, token in enumerate(tokens):
        if os.path.basename(token) == BOARD_SCRIPT:
            arguments = []
            for argument in tokens[index + 1:]:
                if set(argument) <= SEGMENT_PUNCTUATION:
                    break
                arguments.append(argument)
            return arguments
    return None


def job_id_from_command(command: Any) -> Optional[str]:
    """Return the job a ``board.py`` invocation refers to, or ``None``.

    The id comes from ``--id``; for ``plan-path`` it is derived from ``--branch`` with the
    same rule as ``board.py`` (``board.plan_job_id``), which is also the validator of ids.

    Args:
        command: Shell command of a ``Bash`` tool call.

    Returns:
        The job id, or ``None`` when the command is not a ``board.py`` call with a valid id.
    """
    if not isinstance(command, str) or BOARD_SCRIPT not in command:
        return None
    arguments = board_arguments(command)
    if arguments is None:
        return None
    try:
        import board

        job_id = option_value(arguments, JOB_ID_OPTION)
        if job_id is not None:
            return board.check_job_id(job_id)
        branch = option_value(arguments, BRANCH_OPTION)
        if PLAN_PATH_COMMAND in arguments and branch is not None:
            return board.plan_job_id(branch)
    except Exception:
        return None
    return None


def read_branch(root: str) -> Optional[str]:
    """Return the current branch read from ``.git/HEAD`` (no ``git`` subprocess)."""
    try:
        with open(os.path.join(root, GIT_DIR_NAME, GIT_HEAD_NAME), encoding=UTF8) as handle:
            head = handle.read().strip()
    except OSError:
        return None
    if head.startswith(HEAD_REF_PREFIX):
        return head[len(HEAD_REF_PREFIX):] or None
    return None


def open_job_for_branch(root: str, branch: Optional[str]) -> Optional[str]:
    """Return the id of the open job of ``board.json`` that works on ``branch``."""
    if branch is None:
        return None
    try:
        with open(os.path.join(root, HARNESS_DIR_NAME, BOARD_FILE_NAME), encoding=UTF8) as handle:
            jobs = json.load(handle).get("jobs")
    except (OSError, ValueError, AttributeError, RecursionError):
        return None
    if not isinstance(jobs, list):
        return None
    for job in jobs:
        if isinstance(job, dict) and job.get("branch") == branch and job.get("result") is None:
            return text_field(job, "id")
    return None


def session_job(conn: Any, session_id: str) -> Optional[str]:
    """Return the job the session is working on, if known."""
    row = conn.execute(
        "SELECT current_job_id FROM sessions WHERE session_id = ?", (session_id,)
    ).fetchone()
    return row[0] if row else None


def ensure_session(conn: Any, payload: Payload, root: str) -> Optional[str]:
    """Create the session and its main agent when they do not exist yet.

    This covers a hook installed in the middle of a session (no ``SessionStart`` seen).

    Args:
        conn: Open store connection.
        payload: Hook payload.
        root: Project root.

    Returns:
        The session id, or ``None`` when the payload has none.
    """
    session_id = text_field(payload, "session_id")
    if session_id is None:
        return None
    known = conn.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    if known is None:
        now = traces_store.utc_now_iso()
        traces_store.upsert_session(
            conn, session_id, project_root=root,
            transcript_path=text_field(payload, "transcript_path"), started_at=now,
        )
        traces_store.upsert_agent(
            conn, traces_store.main_agent_id(session_id), session_id=session_id,
            agent_type=traces_store.ORCHESTRATOR_TYPE, started_at=now,
        )
    return session_id


def record_event(conn: Any, kind: str, session_id: str, agent_id: str, **detail: Any) -> None:
    """Append an event of the session (with the job it is working on) to the log."""
    traces_store.append_event(
        conn, kind, at=traces_store.utc_now_iso(), session_id=session_id, agent_id=agent_id,
        job_id=session_job(conn, session_id), detail=detail or None,
    )


def handle_session_start(conn: Any, payload: Payload, root: str) -> None:
    """Register the session with its branch, model and, when known, its job."""
    session_id = ensure_session(conn, payload, root)
    if session_id is None:
        return
    branch = read_branch(root)
    traces_store.upsert_session(
        conn, session_id, branch=branch, current_job_id=open_job_for_branch(root, branch),
        model=text_field(payload, "model"), source=text_field(payload, "source"),
        transcript_path=text_field(payload, "transcript_path"),
    )
    record_event(
        conn, KIND_SESSION_START, session_id, traces_store.main_agent_id(session_id),
        source=text_field(payload, "source"),
    )


def handle_prompt(conn: Any, payload: Payload, root: str) -> None:
    """Record that the person sent a prompt (redacted and trimmed)."""
    session_id = ensure_session(conn, payload, root)
    if session_id is None:
        return
    prompt = traces_redact.redact_text(payload.get("prompt"), traces_redact.PROMPT_LIMIT)
    record_event(
        conn, traces_store.KIND_PROMPT, session_id, traces_store.main_agent_id(session_id), prompt=prompt
    )


def tool_agent_id(payload: Payload, session_id: str) -> str:
    """Return the agent of a tool call: the one in the payload, else the main thread."""
    return text_field(payload, "agent_id") or traces_store.main_agent_id(session_id)


def handle_pre_tool(conn: Any, payload: Payload, root: str) -> None:
    """Open a tool call and, for a ``board.py`` command, fix the job of the session."""
    session_id = ensure_session(conn, payload, root)
    if session_id is None:
        return
    tool_name = text_field(payload, "tool_name")
    tool_input = payload.get("tool_input")
    if tool_name == BASH_TOOL and isinstance(tool_input, dict):
        job_id = job_id_from_command(tool_input.get("command"))
        if job_id is not None:
            traces_store.upsert_session(conn, session_id, current_job_id=job_id)
    tool_use_id = text_field(payload, "tool_use_id")
    if tool_use_id is None:
        return
    redacted = traces_redact.redact_tool_input(tool_name, tool_input)
    traces_store.start_tool_call(
        conn, tool_use_id, session_id=session_id, agent_id=tool_agent_id(payload, session_id),
        tool_name=tool_name, input_json=json.dumps(redacted, ensure_ascii=False),
        started_at=traces_store.utc_now_iso(),
    )


def close_tool_call(conn: Any, payload: Payload, root: str, status: str, snippet: str) -> None:
    """Close the tool call of the payload with ``status`` and a redacted result."""
    session_id = ensure_session(conn, payload, root)
    tool_use_id = text_field(payload, "tool_use_id")
    if session_id is None or tool_use_id is None:
        return
    traces_store.finish_tool_call(
        conn, tool_use_id, status=status, ended_at=traces_store.utc_now_iso(),
        result_snippet=snippet, session_id=session_id,
        agent_id=tool_agent_id(payload, session_id), tool_name=text_field(payload, "tool_name"),
    )


def read_live_usage(conn: Any, payload: Payload, root: str) -> None:
    """Update the tokens and the context of the main agent from its transcript, with no events.

    Only the main agent's calls trigger it (a payload with ``agent_id`` belongs to a sub-agent,
    whose tokens are read when it stops). The read is incremental and idempotent, so ``Stop`` and
    ``SessionEnd`` can read the same transcript later without adding anything twice. A transcript
    that cannot be read leaves the totals as they were.
    """
    transcript_path = text_field(payload, "transcript_path")
    if text_field(payload, "agent_id") is not None or not transcript_path:
        return
    session_id = ensure_session(conn, payload, root)
    if session_id is None:
        return
    try:
        add_main_usage(conn, session_id, transcript_path)
    except OSError:
        return


def handle_post_tool(conn: Any, payload: Payload, root: str) -> None:
    """Close a tool call that finished well and refresh the live usage of the main agent."""
    snippet = traces_redact.redact_tool_result(
        text_field(payload, "tool_name"), payload.get("tool_response")
    )
    close_tool_call(conn, payload, root, traces_store.STATUS_OK, snippet)
    read_live_usage(conn, payload, root)


def handle_tool_failure(conn: Any, payload: Payload, root: str) -> None:
    """Close a tool call that failed, keeping its trimmed error, and refresh the live usage."""
    snippet = traces_redact.redact_text(payload.get("error"), traces_redact.RESULT_LIMIT)
    close_tool_call(conn, payload, root, traces_store.STATUS_ERROR, snippet)
    read_live_usage(conn, payload, root)


def handle_subagent_start(conn: Any, payload: Payload, root: str) -> None:
    """Register a sub-agent; it inherits the job of its session."""
    session_id = ensure_session(conn, payload, root)
    agent_id = text_field(payload, "agent_id")
    if session_id is None or agent_id is None:
        return
    traces_store.upsert_agent(
        conn, agent_id, session_id=session_id, agent_type=text_field(payload, "agent_type"),
        started_at=traces_store.utc_now_iso(),
    )
    record_event(
        conn, KIND_SUBAGENT_START, session_id, agent_id,
        agent_type=text_field(payload, "agent_type"),
    )


def store_agent_transcript(conn: Any, agent_id: str, transcript_path: str) -> int:
    """Store the tokens and description of a sub-agent and move its tool calls to it.

    Returns:
        The number of tool uses found in the sub-agent transcript.
    """
    import traces_tokens

    usage = traces_tokens.read_usage(transcript_path, include_sidechain=True)
    meta = traces_tokens.read_agent_meta(transcript_path)
    traces_store.upsert_agent(
        conn, agent_id, transcript_path=transcript_path,
        model=usage.model or (meta.model if meta else None),
        agent_type=meta.agent_type if meta else None,
        description=meta.description if meta else None,
        parent_tool_use_id=meta.tool_use_id if meta else None,
    )
    traces_store.set_agent_usage(
        conn, agent_id, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_creation_tokens=usage.cache_creation_tokens,
        context_tokens=usage.context_tokens, tool_uses=usage.tool_uses,
    )
    traces_store.reassign_tool_calls(conn, usage.tool_use_ids, agent_id)
    return usage.tool_uses


def close_denied_calls(conn: Any, session_id: str, agent_id: str, transcript_path: str) -> None:
    """Close the calls of an agent that never got a result because a hook blocked them.

    A ``PreToolUse`` hook that blocks a call prevents ``PostToolUse`` and
    ``PostToolUseFailure``, so the call stays ``running``. The transcript still holds its
    ``tool_result`` with ``is_error``. Each open call found there is closed as ``error`` with
    the hook message (redacted and trimmed) and a ``tool_denied`` event is recorded. Open
    calls without an error result stay open. The transcript is read only when the agent
    has open calls. Used by ``Stop``, ``SubagentStop`` and ``SessionEnd`` (through
    ``sweep_main_transcript``).

    Args:
        conn: Open store connection.
        session_id: Session of the agent.
        agent_id: Agent whose open calls are closed.
        transcript_path: Transcript that holds the results of those calls.
    """
    import traces_tokens

    open_calls = traces_store.open_tool_calls(conn, agent_id)
    if not open_calls:
        return
    errors = traces_tokens.read_tool_errors(transcript_path, [call[0] for call in open_calls])
    for tool_use_id, tool_name in open_calls:
        if tool_use_id not in errors:
            continue
        traces_store.finish_tool_call(
            conn, tool_use_id, status=traces_store.STATUS_ERROR, ended_at=traces_store.utc_now_iso(),
            result_snippet=traces_redact.redact_text(errors[tool_use_id], traces_redact.RESULT_LIMIT),
        )
        record_event(
            conn, traces_store.KIND_TOOL_DENIED, session_id, agent_id, tool_name=tool_name,
            reason=traces_redact.redact_text(errors[tool_use_id], traces_redact.INPUT_LIMIT),
        )


def handle_subagent_stop(conn: Any, payload: Payload, root: str) -> None:
    """Close a sub-agent, read its tokens from its transcript and claim its tool calls."""
    session_id = ensure_session(conn, payload, root)
    agent_id = text_field(payload, "agent_id")
    if session_id is None or agent_id is None:
        return
    traces_store.upsert_agent(
        conn, agent_id, session_id=session_id, agent_type=text_field(payload, "agent_type"),
        ended_at=traces_store.utc_now_iso(),
    )
    transcript_path = text_field(payload, "agent_transcript_path")
    tool_uses = None
    if transcript_path:
        tool_uses = store_agent_transcript(conn, agent_id, transcript_path)
        close_denied_calls(conn, session_id, agent_id, transcript_path)
    record_event(
        conn, KIND_SUBAGENT_STOP, session_id, agent_id,
        agent_type=text_field(payload, "agent_type"), tool_uses=tool_uses,
    )


def add_main_usage(conn: Any, session_id: str, transcript_path: str) -> None:
    """Add to the main agent the tokens written to the main transcript since the last read.

    A transcript that restarted (the new offset is behind the stored one) replaces the
    totals instead of adding to them.
    """
    import traces_tokens

    main_id = traces_store.main_agent_id(session_id)
    stored = conn.execute(
        "SELECT transcript_offset FROM sessions WHERE session_id = ?", (session_id,)
    ).fetchone()
    previous_offset = (stored[0] if stored else None) or 0
    usage = traces_tokens.read_usage(transcript_path, previous_offset)
    restarted = usage.offset < previous_offset
    row = conn.execute(
        "SELECT input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens, "
        "context_tokens, tool_uses FROM agents WHERE agent_id = ?", (main_id,)
    ).fetchone()
    totals = EMPTY_TOTALS if restarted or row is None else tuple(row)
    input_tokens, output_tokens, cache_read, cache_creation, context, tool_uses = (
        value or 0 if index != CONTEXT_INDEX else value for index, value in enumerate(totals)
    )
    traces_store.set_agent_usage(
        conn, main_id,
        input_tokens=input_tokens + usage.input_tokens,
        output_tokens=output_tokens + usage.output_tokens,
        cache_read_tokens=cache_read + usage.cache_read_tokens,
        cache_creation_tokens=cache_creation + usage.cache_creation_tokens,
        context_tokens=usage.context_tokens if usage.context_tokens is not None else context,
        tool_uses=tool_uses + usage.tool_uses,
    )
    if usage.model is not None:
        traces_store.upsert_agent(conn, main_id, model=usage.model)
    traces_store.upsert_session(
        conn, session_id, transcript_path=transcript_path, transcript_offset=usage.offset
    )


def sweep_main_transcript(conn: Any, session_id: str, transcript_path: str) -> None:
    """Read the main transcript: add the new tokens and close the calls a hook blocked.

    Both steps are idempotent (tokens advance by offset and only ``running`` calls are
    closed), so ``Stop`` and ``SessionEnd`` can sweep the same transcript. Only the calls
    of the main agent are closed; sub-agents have their own transcript.
    """
    add_main_usage(conn, session_id, transcript_path)
    close_denied_calls(conn, session_id, traces_store.main_agent_id(session_id), transcript_path)


def handle_stop(conn: Any, payload: Payload, root: str) -> None:
    """Record the end of a main-thread turn and read the new tokens of the main transcript."""
    session_id = ensure_session(conn, payload, root)
    if session_id is None:
        return
    transcript_path = text_field(payload, "transcript_path")
    if transcript_path:
        sweep_main_transcript(conn, session_id, transcript_path)
    record_event(conn, traces_store.KIND_TURN_END, session_id, traces_store.main_agent_id(session_id))


def stored_transcript(conn: Any, session_id: str) -> Optional[str]:
    """Return the transcript path the session already saved, if any."""
    row = conn.execute(
        "SELECT transcript_path FROM sessions WHERE session_id = ?", (session_id,)
    ).fetchone()
    return row[0] if row and row[0] else None


def handle_session_end(conn: Any, payload: Payload, root: str) -> None:
    """Sweep the main transcript, then close the session with its reason.

    In ``claude -p`` sessions ``Stop`` leaves no trace, so the sweep (tokens of the main
    agent and calls blocked by a hook) also runs here, over the transcript of the payload
    or, when it has none, the one stored in the session. No ``turn_end`` is recorded.
    """
    session_id = ensure_session(conn, payload, root)
    if session_id is None:
        return
    transcript_path = text_field(payload, "transcript_path") or stored_transcript(conn, session_id)
    if transcript_path:
        sweep_main_transcript(conn, session_id, transcript_path)
    reason = text_field(payload, "reason")
    traces_store.upsert_session(
        conn, session_id, ended_at=traces_store.utc_now_iso(), end_reason=reason
    )
    record_event(
        conn, KIND_SESSION_END, session_id, traces_store.main_agent_id(session_id), reason=reason
    )


HANDLERS: Dict[str, Handler] = {
    EVENT_SESSION_START: handle_session_start,
    EVENT_PROMPT: handle_prompt,
    EVENT_PRE_TOOL: handle_pre_tool,
    EVENT_POST_TOOL: handle_post_tool,
    EVENT_TOOL_FAILURE: handle_tool_failure,
    EVENT_SUBAGENT_START: handle_subagent_start,
    EVENT_SUBAGENT_STOP: handle_subagent_stop,
    EVENT_STOP: handle_stop,
    EVENT_SESSION_END: handle_session_end,
}


def run(stdin_text: Optional[str], environ: Dict[str, str]) -> None:
    """Parse the payload and store what its event describes; errors propagate to ``main``."""
    if environ.get(TRACES_SWITCH_VARIABLE, "").strip().lower() == TRACES_OFF_VALUE:
        return
    text = sys.stdin.read() if stdin_text is None else stdin_text
    payload = json.loads(text)
    if not isinstance(payload, dict):
        return
    handler = HANDLERS.get(payload.get("hook_event_name"))
    root = environ.get(PROJECT_DIR_VARIABLE) or text_field(payload, "cwd")
    if handler is None or not root:
        return
    if not os.path.isdir(os.path.join(root, HARNESS_DIR_NAME)):
        return
    load_storage()
    conn = traces_store.open_store(root)
    if conn is None:
        return
    try:
        with transaction(conn):
            handler(conn, payload, root)
    finally:
        conn.close()


def main(stdin_text: Optional[str] = None, environ: Optional[Dict[str, str]] = None) -> int:
    """Hook entry point: never prints and always returns 0.

    Args:
        stdin_text: The JSON payload; read from ``stdin`` when ``None``.
        environ: Environment variables; ``os.environ`` when ``None``.

    Returns:
        ``0``, whatever happens.
    """
    try:
        run(stdin_text, os.environ if environ is None else environ)
    except Exception:
        pass
    return SUCCESS_EXIT_CODE


if __name__ == "__main__":
    sys.exit(main())
