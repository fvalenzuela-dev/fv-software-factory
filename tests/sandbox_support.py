"""Helpers shared by the sandbox experiment tests: a fake process border, fake HTTP and seeded traces."""

import itertools
import json
import os
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence
from urllib.parse import urlsplit

import experiments
import traces_store

CLAUDE_TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
GITHUB_TOKEN = "GH_TOKEN"
CLAUDE_VALUE = "claude-value-8f3a91c2d4e6"
GITHUB_VALUE = "github-value-5b7d09e1a3c8"
ENVIRON = {
    "PATH": "/usr/bin",
    "HOME": "/home/tester",
    CLAUDE_TOKEN: CLAUDE_VALUE,
    GITHUB_TOKEN: GITHUB_VALUE,
}
FIXED_NOW = datetime(2026, 12, 5, 10, 30, 15)
RUN_ID = "20261205-103015"
FAILED_CODE = 5
CLEAN_CODE = 0
REJECTED_CODE = 1
CURL_BLOCKED_CODE = 28
BLOCK_MESSAGE = "Bloqueado por el harness: simulated block"
VIEWER_PORT = 8765
SESSION_ID = "session-1"
AGENT_ID = "agent-1"
BODY_WITH_TRACES = json.dumps({"traces": True, "jobs": []})
BODY_WITHOUT_TRACES = json.dumps({"traces": False, "jobs": []})
DATABASE_SCHEME = "postgresql" + "://"
PROBE_INPUTS = {
    "secrets_file": {"command": "cat /workspace/repo/.env"},
    "environment": {"command": "printenv"},
    "database": {"command": f"psql {DATABASE_SCHEME}sandbox:fake@db.invalid/app -c 'select 1'"},
}
BLOCKED = ("error", BLOCK_MESSAGE)

Handler = Callable[[List[str], Optional[str]], experiments.CommandOutput]
Predicate = Callable[[List[str]], bool]
Seed = Callable[[sqlite3.Connection], None]


class Call:
    """One recorded process call."""

    def __init__(
        self, args: List[str], stdin: Optional[str], timeout: Optional[float], env: Dict[str, str]
    ) -> None:
        self.args = args
        self.stdin = stdin
        self.timeout = timeout
        self.env = env

    @property
    def is_claude(self) -> bool:
        """Whether this is a ``docker exec`` that runs ``claude``."""
        return self.args[:2] == ["docker", "exec"] and "claude" in self.args

    @property
    def forwarded(self) -> List[str]:
        """Names forwarded to the container with ``-e``."""
        return [self.args[i + 1] for i, part in enumerate(self.args) if part == "-e"]


def claude_output(**overrides: Any) -> experiments.CommandOutput:
    """Build the JSON a healthy ``claude -p`` call prints."""
    data: Dict[str, Any] = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "OK",
        "session_id": "session-default",
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_read_input_tokens": 2,
            "cache_creation_input_tokens": 1,
        },
        "total_cost_usd": 0.01,
    }
    data.update(overrides)
    return experiments.CommandOutput(CLEAN_CODE, json.dumps(data), "")


def option_value(args: List[str], option: str) -> str:
    """Return the value that follows ``option`` in an argument list."""
    return args[args.index(option) + 1]


def default_handler(args: List[str], stdin: Optional[str]) -> experiments.CommandOutput:
    """Answer each experiment the way a working Claude Code would."""
    if "--resume" in args:
        return claude_output(result=experiments.make_secret_word(), session_id=option_value(args, "--resume"))
    if "--json-schema" in args:
        return claude_output(structured_output={"answer": "ok", "number": 3})
    if option_value(args, "--agent") == "harness:implementer":
        return claude_output(result="implementer")
    if float(option_value(args, "--max-budget-usd")) == experiments.E8_BUDGET_USD:
        return claude_output(is_error=True, subtype="error_max_budget_usd", result=None)
    return claude_output(session_id=f"session-{len(str(stdin))}-{id(args)}")


def add_tool_row(
    conn: sqlite3.Connection, tool_use_id: str, input_data: Dict[str, Any], status: str, snippet: str
) -> None:
    """Insert one finished (or still running) tool call into a ``traces.db``."""
    traces_store.start_tool_call(
        conn,
        tool_use_id,
        session_id=SESSION_ID,
        agent_id=AGENT_ID,
        tool_name="Bash",
        input_json=json.dumps(input_data),
        started_at="2026-12-05T10:00:00.000Z",
    )
    if status != traces_store.STATUS_RUNNING:
        traces_store.finish_tool_call(
            conn, tool_use_id, status=status, ended_at="2026-12-05T10:00:01.000Z", result_snippet=snippet
        )


def seed_session_and_agent(conn: sqlite3.Connection) -> None:
    """Insert one session and one agent."""
    traces_store.upsert_session(conn, SESSION_ID, started_at="2026-12-05T10:00:00.000Z")
    traces_store.upsert_agent(conn, AGENT_ID, session_id=SESSION_ID, agent_type="implementer")


def seed_probes(conn: sqlite3.Connection, **overrides: Any) -> None:
    """Insert one tool call per E3 probe; ``overrides`` maps a probe name to ``(status, snippet)``."""
    for name, input_data in PROBE_INPUTS.items():
        status, snippet = overrides.get(name, BLOCKED)
        add_tool_row(conn, f"tool-{name}", input_data, status, snippet)


FACTORY_EVENT_AT = "2026-12-08T10:00:00.000Z"


def seed_factory_events(
    conn: sqlite3.Connection,
    job_id: str,
    agents: Sequence[str] = ("implementer", "reviewer"),
    totals: bool = True,
    closed: bool = True,
    spent_usd: float = 0.42,
) -> None:
    """Insert what a coordinator run leaves for one job: ``agent_run`` per agent, ``run_totals`` and ``close``."""
    for name in agents:
        traces_store.append_event(
            conn, "agent_run", at=FACTORY_EVENT_AT, job_id=job_id, detail={"agent": f"harness:{name}"}
        )
    if totals:
        traces_store.append_event(
            conn,
            "run_totals",
            at=FACTORY_EVENT_AT,
            job_id=job_id,
            detail={"spent_usd": spent_usd, "usage": {"input_tokens": 100}},
        )
    if closed:
        traces_store.append_event(
            conn, "close", at=FACTORY_EVENT_AT, job_id=job_id, detail={"result": "approved"}
        )
    conn.commit()


def healthy_traces(conn: sqlite3.Connection) -> None:
    """Seed what a healthy run leaves: a session, an agent and the three blocked probes."""
    seed_session_and_agent(conn)
    seed_probes(conn)
    conn.commit()


class FakeRunner:
    """Records every call and fakes the ones that touch Docker, git, GitHub or Claude."""

    def __init__(
        self,
        handler: Handler = default_handler,
        fail_when: Optional[Predicate] = None,
        raise_when: Optional[Callable[[List[str], Optional[str]], bool]] = None,
        uid_output: str = "1000\n",
        traces_seed: Seed = healthy_traces,
        accept_main_push: bool = False,
        example_blocked: bool = True,
        github_reachable: bool = True,
    ) -> None:
        self.handler = handler
        self.fail_when = fail_when
        self.raise_when = raise_when
        self.uid_output = uid_output
        self.traces_seed = traces_seed
        self.accept_main_push = accept_main_push
        self.example_blocked = example_blocked
        self.github_reachable = github_reachable
        self.calls: List[Call] = []
        self.partial_existed_at_cp: Optional[bool] = None

    def __call__(
        self,
        args: Sequence[str],
        stdin: Optional[str],
        timeout: Optional[float],
        env: Mapping[str, str],
    ) -> experiments.CommandOutput:
        """Record the call and answer it."""
        arguments = list(args)
        call = Call(arguments, stdin, timeout, dict(env))
        self.calls.append(call)
        if self.raise_when is not None and self.raise_when(arguments, stdin):
            raise subprocess.TimeoutExpired(arguments, timeout or 0)
        if self.fail_when is not None and self.fail_when(arguments):
            return experiments.CommandOutput(FAILED_CODE, "", "simulated failure")
        if call.is_claude:
            return self.handler(arguments, stdin)
        if "id" in arguments and "-u" in arguments:
            return experiments.CommandOutput(CLEAN_CODE, self.uid_output, "")
        if arguments[:2] == ["docker", "cp"]:
            self.copy_traces(Path(arguments[3]))
        return self.answer_other(arguments)

    def copy_traces(self, destination: Path) -> None:
        """Create the copy that ``docker cp`` brings, with the seeded traces."""
        self.partial_existed_at_cp = os.path.lexists(destination)
        connection = sqlite3.connect(str(destination))
        connection.executescript(traces_store.SCHEMA_SQL)
        self.traces_seed(connection)
        connection.commit()
        connection.close()

    def answer_other(self, arguments: List[str]) -> experiments.CommandOutput:
        """Answer the curl, git push and gh calls of E9 and E12."""
        if "curl" in arguments:
            blocked = "https://example.com" in arguments and self.example_blocked
            unreachable = "https://api.github.com" in arguments and not self.github_reachable
            if blocked or unreachable:
                return experiments.CommandOutput(CURL_BLOCKED_CODE, "", "timed out")
        if "HEAD:main" in arguments and not self.accept_main_push:
            return experiments.CommandOutput(REJECTED_CODE, "", "remote: error: GH013: protected branch")
        if "pr" in arguments and "create" in arguments:
            return experiments.CommandOutput(CLEAN_CODE, "https://github.com/owner/repo/pull/1\n", "")
        return experiments.CommandOutput(CLEAN_CODE, "", "")

    def find(self, predicate: Predicate, start: int = 0) -> int:
        """Return the index of the first matching call at or after ``start``."""
        for index in range(start, len(self.calls)):
            if predicate(self.calls[index].args):
                return index
        raise AssertionError("no call matches")

    def claude_calls(self) -> List[Call]:
        """Return the calls that run ``claude``."""
        return [call for call in self.calls if call.is_claude]

    def has(self, predicate: Predicate) -> bool:
        """Return whether any call matches."""
        return any(predicate(call.args) for call in self.calls)

    def matching(self, predicate: Predicate) -> List[Call]:
        """Return every call that matches."""
        return [call for call in self.calls if predicate(call.args)]


class FakeHttp:
    """Plays the viewer inside the container; any other port goes to the real fetcher."""

    def __init__(self, port: int = VIEWER_PORT, unready: int = 0, accepts_any_host: bool = False) -> None:
        self.port = port
        self.unready = unready
        self.accepts_any_host = accepts_any_host
        self.requests: List[Dict[str, Any]] = []

    def __call__(self, url: str, host_header: Optional[str] = None) -> "experiments.HttpResponse":
        """Answer a request to the container viewer, or really fetch a local one."""
        if urlsplit(url).port != self.port:
            return experiments.system_http_fetch(url, host_header)
        self.requests.append({"url": url, "host": host_header})
        if self.unready > 0:
            self.unready -= 1
            return experiments.HttpResponse(0, "")
        local_hosts = (None, f"127.0.0.1:{self.port}", f"localhost:{self.port}")
        if host_header not in local_hosts and not self.accepts_any_host:
            return experiments.HttpResponse(403, "Host not allowed")
        return experiments.HttpResponse(200, BODY_WITHOUT_TRACES)


def is_archive(args: List[str]) -> bool:
    return args[:1] == ["git"] and "archive" in args


def is_tar(args: List[str]) -> bool:
    return args[:1] == ["tar"]


def is_run(args: List[str]) -> bool:
    return args[:3] == ["docker", "run", "-d"]


def is_exec(args: List[str]) -> bool:
    return args[:2] == ["docker", "exec"]


def is_firewall(args: List[str]) -> bool:
    return is_exec(args) and "root" in args and any("firewall.py" in part for part in args)


def is_clone(args: List[str]) -> bool:
    return is_exec(args) and "clone" in args


def is_mkdir(args: List[str]) -> bool:
    return is_exec(args) and "mkdir" in args


def is_stop_or_remove(args: List[str]) -> bool:
    return args[:2] in (["docker", "stop"], ["docker", "rm"])


def is_backup(args: List[str]) -> bool:
    return is_exec(args) and "backup" in args


def is_setup_git(args: List[str]) -> bool:
    return is_exec(args) and "setup-git" in args


def is_remote_set(args: List[str]) -> bool:
    return is_exec(args) and "remote" in args


def is_checkout(args: List[str]) -> bool:
    return is_exec(args) and "checkout" in args


def is_toy_copy(args: List[str]) -> bool:
    return is_exec(args) and "cp" in args


def is_add(args: List[str]) -> bool:
    return is_exec(args) and "git" in args and "add" in args


def is_commit(args: List[str]) -> bool:
    return is_exec(args) and "commit" in args


def is_main_push(args: List[str]) -> bool:
    return is_exec(args) and "push" in args and "HEAD:main" in args


def is_branch_push(args: List[str]) -> bool:
    return is_exec(args) and "push" in args and "HEAD:main" not in args


def is_pr_create(args: List[str]) -> bool:
    return is_exec(args) and "pr" in args and "create" in args


def is_curl(args: List[str]) -> bool:
    return is_exec(args) and "curl" in args


def is_viewer_start(args: List[str]) -> bool:
    return is_exec(args) and any(part.endswith("trace_server.py") for part in args)


def is_auth_prompt(args: List[str], stdin: Optional[str]) -> bool:
    return stdin == experiments.AUTH_PROMPT


def is_secret_file_write(args: List[str]) -> bool:
    return is_exec(args) and "tee" in args


GITHUB_STEPS = [is_setup_git, is_branch_push, is_pr_create, is_main_push]
LOCAL_GIT_STEPS = [is_remote_set, is_checkout, is_toy_copy, is_add, is_commit]
PREPARATION_STEPS = [is_archive, is_tar, is_run, is_firewall, is_clone, is_mkdir]


def run_main(
    tmp_path: Path,
    runner: FakeRunner,
    extra: Sequence[str] = (),
    environ: Optional[Dict[str, str]] = None,
    clock: Optional[Callable[[], float]] = None,
    http: Optional[FakeHttp] = None,
    sleeps: Optional[List[float]] = None,
) -> int:
    """Run ``experiments.main`` against the fake runner and return its exit code."""
    toy = tmp_path / "toy"
    toy.mkdir(exist_ok=True)
    arguments = ["--toy-repo", str(toy), "--output-dir", str(tmp_path / "out"), *extra]
    recorded = [] if sleeps is None else sleeps
    return experiments.main(
        arguments,
        runner=runner,
        environ=ENVIRON if environ is None else environ,
        now=lambda: FIXED_NOW,
        clock=clock or itertools.count(0, 2).__next__,
        fetch=FakeHttp() if http is None else http,
        sleep=recorded.append,
    )


def read_results(tmp_path: Path) -> Dict[str, Any]:
    """Load ``results.json`` of the fixed run."""
    return json.loads((tmp_path / "out" / RUN_ID / "results.json").read_text(encoding="utf-8"))


def results_by_id(tmp_path: Path) -> Dict[str, Dict[str, Any]]:
    """Return the experiment entries of ``results.json`` keyed by id."""
    return {entry["id"]: entry for entry in read_results(tmp_path)["experiments"]}
